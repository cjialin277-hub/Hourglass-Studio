"""Build 137. Synthetic subprocesses and urllib responses, no live accounts or sockets."""
import io
import json
import os
import re
import shutil
import struct
import subprocess as sp
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import urllib.response
import wave
import zlib
from email.message import Message
from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import providers as p

VIDEO = b'xxxxftyp'+b'v'*300
SOURCE = 'https://api.vidmuse.ai/result'
TARGET = 'https://cdn.sandcdn.com:443/file?signature=synthetic'
FFMPEG = shutil.which('ffmpeg')


class Cloud(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.movie = self.root/'raw.mp4'
        self.voice = self.root/'voice.wav'
        self.fake = self.root/'vidmuse'
        env = dict(ORYN_PROVIDER_FIXTURE=str(self.fake), HOME=folder.name, PATH='/usr/bin:/bin',
                   ELEVENLABS_API_KEY='environment-TTS', ELEVENLABS_CREATIVE_TOKEN='environment-MCP')
        for ctx in (patch.dict(os.environ,env,clear=True),patch.object(p.time,'sleep'),
                    patch('urllib.request.getproxies',return_value={}),
                    patch('urllib.request.HTTPSHandler.https_open',side_effect=AssertionError('forbid live HTTPS')),
                    patch('urllib.request.HTTPHandler.http_open',side_effect=AssertionError('forbid live HTTP'))):
            ctx.start()
            self.addCleanup(ctx.stop)

    def make_profile(self,reply,code=0):
        self.fake.write_text("""#!/usr/bin/python3 -IB
import os,sys
assert sys.argv[1:]==['profile','get','-o','json']
assert os.environ['VIDMUSE_BASE_URL']=='https://vidmuse.ai'
assert not any(k.startswith('ELEVENLABS_') for k in os.environ)
print(%r,file=sys.stderr if %d else sys.stdout)
sys.exit(%d)
""" % (reply,code,code))
        self.fake.chmod(0o700)

    def test_profile(self):
        self.assertEqual(p.vidmuse_status()['state'],'unavailable')
        for reply,code,state in [('{"id":"synthetic-account"}',0,'ready'),
                                 ('{"code":"AUTH_DENIED"}',0,'login'),
                                 ('not logged in synthetic-account',1,'login'),
                                 ('{"error":"network"}',1,'unavailable')]:
            self.make_profile(reply,code)
            result = p.vidmuse_status()
            self.assertEqual(set(result),{'state','message'})
            self.assertEqual(result['state'],state)
            self.assertNotIn('synthetic-account',str(result))

    def test_temporary_credentials(self):
        for temporary in (True,False):
            recipe=dict(tts='eleven',voice='testVoice')
            if temporary:
                recipe.update(_elevenKey='temporary-TTS',_creativeToken='temporary-MCP')
            origin='temporary-' if temporary else 'environment-'
            def convert(cmd,seconds):
                self.assertNotIn(origin,str(cmd))
                with wave.open(str(cmd[-1]),'wb') as f:
                    f.setparams((1,2,48000,0,'NONE','not compressed'))
                    f.writeframes(b'\0\1'*4800)
            def wire(url,data,headers,**kwargs):
                self.assertNotIn(origin,url+str(data))
                if url.endswith('testVoice/with-timestamps'):
                    self.assertEqual(headers['xi-api-key'],origin+'TTS')
                    return {},b'audio'
                self.assertTrue(url.endswith('/mcp-creative'))
                self.assertEqual(headers['Authorization'],'Bearer '+origin+'MCP')
                return {},b'{"id":1,"result":{"protocolVersion":"2025-06-18"}}'
            with patch.object(p,'_run',side_effect=convert),patch.object(p,'_http',side_effect=wire):
                p.speak(['合成测试'],recipe,self.voice)
                self.assertTrue(callable(p._creative(recipe)))
                self.assertNotIn(origin.encode(),self.voice.read_bytes())
        with patch.dict(os.environ,{},clear=True),self.assertRaises(p.Fatal):
            p._creative({})
        with self.assertRaises(p.Fatal):
            p._creative({'_creativeToken':'invalid\ncredential'})

    def test_credentials_do_not_travel_to_writers(self):
        recipe=dict(engine='agy',model='synthetic',_elevenKey='temporary-TTS',_creativeToken='temporary-MCP')
        with patch.object(p,'_cli',return_value='{"shots":[{"line":"测试"}]}') as cli:
            p.draft(dict(title='演示'),recipe)
            self.assertNotIn('temporary-',str(cli.call_args))
            with self.assertRaises(RuntimeError):
                p.draft(dict(title='temporary-TTS'),recipe)
            self.assertEqual(cli.call_count,1)
            cli.return_value='{"shots":[{"line":"temporary-MCP"}]}'
            with self.assertRaises(RuntimeError) as error:
                p.draft(dict(title='演示'),recipe)
            self.assertNotIn('temporary-',str(error.exception))
            self.assertEqual(cli.call_count,2)

    def test_tts_already_generated(self):
        with patch.object(p,'_http',return_value=({},b'bad audio')) as paid,patch.object(p,'_run',return_value=''):
            err=p.submit_poll_retry_or_fallback(lambda n:p.speak(['测试'],dict(tts='eleven',voice='test'),self.voice),lambda e:e)
            self.assertIsInstance(err,p.DeliveryError)
            self.assertEqual(paid.call_count,1)

    def test_access_errors(self):
        for body in ['{"code":"AUTH_DENIED"}','{"status_code":403}','{"data":{"httpStatus":"401"}}',
                     '{"taskStatus":403}', '{"error_code":"LOGIN_INVALID"}','HTTP/2 401','HTTP 402',
                     'LOGIN_REQUIRED','LOGIN_DENIED','LOGIN_FAILED','LOGIN_EXPIRED','unauthorized',
                     'unauthenticated','not logged in','insufficient_quota','billing_hard_limit_reached',
                     'not enough credits','payment_required','quota_exceeded','insufficient funds','积分不足']:
            with self.subTest(body=body),patch.object(p,'_vidmuse',return_value=body) as client,self.assertRaises(p.Fatal):
                p.submit_poll_retry_or_fallback(lambda n:p._vm(['run'],10),lambda e:None)
            self.assertEqual(client.call_count,1)
        for code in (400,422,429):
            body=io.BytesIO(b'{"detail":{"status":"quota_exceeded","account":"synthetic"}}'+b' '*65536)
            exc=urllib.error.HTTPError('https://api.elevenlabs.io',code,'error',{},body)
            with patch.object(body,'read',wraps=body.read) as read,patch('urllib.request.HTTPSHandler.https_open',side_effect=exc):
                with self.assertRaises(p.Fatal) as error:
                    p._http('https://api.elevenlabs.io',b'{}',{'xi-api-key':'mock'})
                self.assertNotIn('synthetic',str(error.exception))
                self.assertTrue(body.closed)
                read.assert_called_once_with(16384)

    def test_proxy_and_authenticated_redirect_refusal(self):
        proxy='http://127.0.0.1:31777'
        recipe=dict(engine='api',apiBase='https://api.openai.com/v1',model='test',_apiKey='temporary-key')
        def handler(req):
            self.assertEqual(req.host,'127.0.0.1:31777')
            self.assertEqual(req._tunnel_host,'api.openai.com')
            return self.response(req,307,TARGET)
        with patch('urllib.request.getproxies',return_value={'https':proxy}),patch('urllib.request.proxy_bypass',return_value=False), \
             patch('urllib.request.HTTPSHandler.https_open',side_effect=handler) as wire:
            with self.assertRaises(RuntimeError):
                p.draft(dict(title='合成'),recipe)
            self.assertEqual(wire.call_count,1)

    @staticmethod
    def response(req,status=200,target=None):
        headers=Message()
        if target:
            headers['Location']=target
        reply=urllib.response.addinfourl(io.BytesIO(VIDEO),headers,req.full_url,status)
        reply.msg='simulated'
        return reply

    def test_redirect_each_hop(self):
        middle='https://assets.r2.cloudflarestorage.com/media'
        end='https://storage.googleapis.com/approved'
        seen=[]
        def handler(req):
            seen.append(req.full_url)
            self.assertEqual(req.get_method(),'GET')
            self.assertFalse(req.has_header('Authorization'))
            self.assertFalse(req.has_header('Xi-api-key'))
            if req.full_url==SOURCE:
                return self.response(req,302,TARGET)
            if req.full_url==TARGET:
                return self.response(req,307,middle)
            if req.full_url==middle:
                return self.response(req,302,end)
            return self.response(req)
        with patch('urllib.request.HTTPSHandler.https_open',side_effect=handler):
            p._download(SOURCE,self.movie,p.CDN)
        self.assertEqual(seen,[SOURCE,TARGET,middle,end])
        self.assertEqual(self.movie.read_bytes(),VIDEO)
        self.assertEqual(len(list(self.root.iterdir())),1)

    def test_redirect_reject(self):
        for dest in ('https://foreign.invalid/file','http://cdn.sandcdn.com/a','https://sandcdn.com:9443/a',
                     'https://user@vidmuse.ai/file','https://sandcdn.com.bad.test/a','https://notsandcdn.com/a'):
            with self.subTest(dest=dest):
                seen=[]
                def handler(req):
                    seen.append(req.full_url)
                    return self.response(req,307,dest)
                with patch('urllib.request.HTTPSHandler.https_open',side_effect=handler),self.assertRaises(p.DeliveryError):
                    p._download(SOURCE,self.movie,p.CDN)
                self.assertEqual(seen,[SOURCE]*3)
                self.assertFalse(self.movie.exists())

    def vm_batch(self,response):
        def cli(args,timeout):
            if args[0]=='run':
                return {'taskId':'T137'}
            return response
        with patch.object(p,'_vm',side_effect=cli) as vm:
            fallback=Mock(side_effect=lambda e:e)
            result=p.submit_poll_retry_or_fallback(lambda n:p.cloud({'line':'测试'},{'videoModel':'sim'},self.movie,None,120),fallback)
            self.assertEqual([c.args[0][0] for c in vm.call_args_list],['run','result'])
            self.assertEqual(fallback.call_count,int(isinstance(result,p.DeliveryError)))
            return result

    def test_download_retry_without_generation(self):
        for events,kind in [([TimeoutError(),({},b'bad'),({},VIDEO)],str),
                            ([TimeoutError()]*3,p.DeliveryError),([p.Fatal('expired URL')]*3,p.DeliveryError)]:
            with patch.object(p,'_http',side_effect=events) as wire:
                result=self.vm_batch(dict(status='success',result=[TARGET]))
                self.assertIsInstance(result,kind)
                self.assertEqual([call.args[0] for call in wire.call_args_list],[TARGET]*3)
                if kind is str:
                    self.assertEqual(self.movie.read_bytes(),VIDEO)
                    self.movie.unlink()
                self.assertFalse(self.movie.exists())
        with patch.object(p,'_download',side_effect=TimeoutError()):
            self.assertIsInstance(self.vm_batch([TARGET]),p.DeliveryError)

    def test_no_result_never_repurchase(self):
        for obj in [[],None,{},dict(status='done',result=[]),dict(data=dict(taskStatus='success')),
                    dict(state='success',taskId='wrong',url=TARGET),dict(status='complete',video='https://bad.invalid/a')]:
            self.assertIsInstance(self.vm_batch(obj),p.DeliveryError)
        self.assertFalse(issubclass(p.DeliveryError,p.Fatal))

    def test_status_lost_keeps_original_task(self):
        for failures,kind in [([TimeoutError(),ConnectionError(),json.dumps([TARGET])],str),
                              ([TimeoutError()]*3,p.DeliveryError),(['']*3,p.DeliveryError),
                              (['{"error":"network"}']*3,p.DeliveryError)]:
            with patch.object(p,'_vidmuse',side_effect=['{"taskId":"T137"}']+failures) as vm,patch.object(p,'_http',return_value=({},VIDEO)):
                result=p.submit_poll_retry_or_fallback(lambda n:p.cloud({'line':'测试'},{'videoModel':'sim'},self.movie,None,120),lambda e:e)
                self.assertIsInstance(result,kind)
                self.assertEqual([call.args[0][1] for call in vm.call_args_list],['run','result','result','result'])
                self.assertTrue(all(call.args[0][-1]=='T137' for call in vm.call_args_list[1:]))

    def test_confirmed_failure_and_pending_deadline(self):
        for state,count,kind,elapsed in [('pending',1,p.DeliveryError,1),('failed',3,p._GenerationFailed,0)]:
            with self.subTest(state=state):
                clock=[0]
                def nap(duration): clock[0]+=duration
                answers=[s for n in range(1,4) for s in (json.dumps({'taskId':'A0'+str(n)}),json.dumps({'state':state}))]
                with patch.object(p,'_vidmuse',side_effect=answers) as vm,patch.object(p.time,'monotonic',side_effect=lambda:clock[0]),patch.object(p.time,'sleep',side_effect=nap):
                    result=p.submit_poll_retry_or_fallback(lambda n:p.cloud({'line':'测试'},{'videoModel':'sim','cloudTimeout':1},self.movie,None,120),lambda e:e)
                self.assertIsInstance(result,kind)
                self.assertEqual([call.args[0][1] for call in vm.call_args_list],['run','result']*count)
                self.assertEqual(clock,[elapsed])

    def test_avatar_accepted(self):
        host=self.root/'host.jpg'
        host.write_bytes(b'\xff\xd8'+b'p'*200)
        self.voice.write_bytes(b'RIFF0000WAVE'+b'v'*150)
        for case in ('empty','timeout','good','failed-lookup','quota-lookup','lost-status','recovered-status'):
            calls=[]
            def tool(operation,**params):
                name=operation
                calls.append(name)
                if name=='create_flow':return dict(flow_id='F')
                if name=='create_asset_upload':return dict(asset_id=params['name'],upload_url='https://storage.googleapis.com/synthetic')
                if name=='finalize_asset_upload':return dict(status='ready',node_id='N')
                if name=='generate_video':
                    self.assertEqual(params['model_parameters']['aspect_ratio'],'9:16')
                    return dict(session_ids=['S'])
                if name=='get_flow_run_status':
                    if case=='lost-status' or case=='recovered-status' and calls.count(name)<3:
                        raise TimeoutError()
                    row=dict(status='completed',id='G')
                    if case in ('timeout','good','recovered-status'):row['content_url']=TARGET
                    return dict(generations=[row])
                if case=='failed-lookup':raise TimeoutError()
                if case=='quota-lookup':return dict(error='insufficient_quota')
                return {}
            def wire(url,*args,**kwargs):
                if kwargs.get('method')=='PUT':return {},b''
                if url.endswith('/mcp-creative'):
                    message=json.loads(args[0])
                    self.assertEqual(args[1]['Authorization'],'Bearer temporary-MCP')
                    if message['method']=='notifications/initialized':
                        return {},b''
                    if message['method']=='initialize':
                        row={'protocolVersion':'2025-06-18'}
                    else:
                        request=message['params']
                        row={'structuredContent':tool(request['name'].removeprefix('creative_'),**request['arguments'])}
                    return {},json.dumps({'id':message['id'],'result':row}).encode()
                if case=='timeout':raise TimeoutError()
                return {},VIDEO
            with patch.object(p,'_http',side_effect=wire) as client:
                if case=='quota-lookup':
                    with self.assertRaises(p.Fatal):
                        p.submit_poll_retry_or_fallback(lambda n:p.cloud(dict(track='avatar'),dict(presenter=str(host),aspect='9:16',_creativeToken='temporary-MCP'),self.movie,self.voice,140),lambda e:e)
                    self.assertEqual(calls.count('generate_video'),1)
                    continue
                result=p.submit_poll_retry_or_fallback(lambda n:p.cloud(dict(track='avatar'),dict(presenter=str(host),aspect='9:16',_creativeToken='temporary-MCP'),self.movie,self.voice,140),lambda e:e)
            self.assertEqual(calls.count('generate_video'),1)
            self.assertEqual(sum(c.args[0]==TARGET for c in client.call_args_list),{'good':1,'recovered-status':1,'timeout':3}.get(case,0))
            self.assertEqual(calls.count('get_flow_run_status'),3 if case.endswith('status') else 1)
            self.assertIsInstance(result,str if case in ('good','recovered-status') else p.DeliveryError)

    @unittest.skipUnless(FFMPEG,'local ffmpeg unavailable')
    def test_ffmpeg_first_frame(self):
        def chunk(name,data):
            return struct.pack('!I',len(data))+name+data+struct.pack('!I',zlib.crc32(name+data))
        valid=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',32,32,8,2,0,0,0))
        valid+=chunk(b'IDAT',zlib.compress((b'\0'+bytes(range(96)))*32))+chunk(b'IEND',b'')
        for content,expected in [(valid,['text_to_image','image_to_video','text_to_video']),
                                 (valid[:33],['text_to_image','text_to_video'])]:
            movie=self.root/('test%d.mp4'%len(content))
            calls=[]
            def render(params,out,*args):
                self.assertEqual(params['aspect_ratio'],'9:16')
                kind=params['generation_type']
                calls.append(kind)
                if kind=='text_to_image':
                    out.write_bytes(content)
                elif kind=='image_to_video':
                    raise RuntimeError('input image rejected')
                else:
                    self.assertNotIn('image_urls',params)
                    return 'success'
            recipe=dict(imageModel='sim',videoModel='sim',aspect='9:16')
            with patch.dict(os.environ,{'PATH':str(Path(FFMPEG).parent)+':/usr/bin:/bin'}),patch.object(p,'_render_vm',side_effect=render):
                result=p.submit_poll_retry_or_fallback(lambda n:p.cloud({'line':'测试'},recipe,movie,None,120),lambda e:e)
            self.assertEqual(calls,expected)
            self.assertEqual(result,'success')

    def test_parse_and_retry(self):
        fence=chr(96)*3
        answer='说明 {v2.2} 和 {"shots":[]}\n'+fence+'json\n{"shots":[{"line":"演示"}]}\n'+fence
        for engine in ('agy','gemini','mcode','claude'):
            encoded=json.dumps({'response':answer},indent=2)
            with patch.object(p.shutil,'which',return_value=engine),patch.object(p,'_run',return_value='ExperimentalWarning\n{}\n'+encoded+'\nend') as run:
                result=p.draft(dict(title='主题'),dict(engine=engine))
                self.assertEqual(result['shots'][0]['line'],'演示')
                self.assertEqual(run.call_count,1)
        for entries in (['{bad','{"shots":[null]}',answer],[TimeoutError(),RuntimeError('HTTP 502'),answer]):
            with patch.object(p,'_cli',side_effect=entries) as cli:
                self.assertEqual(p.draft(dict(title='题'),dict(engine='agy'))['shots'][0]['line'],'演示')
                self.assertEqual(cli.call_count,3)
        with patch.object(p,'_cli',side_effect=p.Fatal('quota')) as cli,self.assertRaises(p.Fatal):
            p.draft(dict(title='主题'),dict(engine='agy'))
        self.assertEqual(cli.call_count,1)

    def test_scene_contract(self):
        source=(p.HERE/'looks'/'orynStageKit22.mjs').read_text()
        for name in ('chassis','glassPlate','checkSlot','dashedFrame','lockClamp','loopTrack','scopeWindow',
                     'gear','miniServer','balanceScale','thresholdGate','roundBox','circle','line','bezierStream'):
            arities=[len(re.search(r'(?m)^(?:    |  function )?'+name+r'\(([^)]*)\)',text)[1].split(',')) for text in (source,p.SCENE)]
            self.assertEqual(*arities,name)
        for ban in ('#hex','rgba()','Object','Date','字符串下标','Math.random','kit.ctx'):
            self.assertIn(ban,p.SCENE)

    def test_wait_timeout_discards_pid(self):
        proc=Mock(pid=987654,returncode=None)
        proc.communicate.side_effect=sp.TimeoutExpired('mock',1)
        proc.wait.side_effect=sp.TimeoutExpired('mock',.5)
        p._active_groups.add(proc.pid)
        with patch.object(p,'_spawn',return_value=proc),patch.object(p,'_stop_groups') as stop,self.assertRaises(TimeoutError):
            p._run(['mock'])
        self.assertNotIn(proc.pid,p._active_groups)
        stop.assert_called_once_with((proc.pid,))
        proc.stdin.close.assert_called_once()


if __name__=='__main__':
    unittest.main(verbosity=2)

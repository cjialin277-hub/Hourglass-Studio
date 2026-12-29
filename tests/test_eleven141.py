"""Offline G1 contract checks. Run with an extracted candidate .app or put its Helpers on PATH.
The provider is simulated, including the consent browser. Real localhost callback, form exchange,
MCP SSE frames, uploads, codec conversions and film/redo execution run in a disposable workspace.
"""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
from http.client import HTTPConnection, IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer, HTTPServer
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess as sp
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import parse_qs, urlencode, urlsplit
import urllib.request
import uuid
import wave

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / 'executor'
if __name__ == '__main__' and len(sys.argv)>1 and sys.argv[1].endswith('.app'):
    app = Path(sys.argv.pop(1)).resolve()
    assert app.name == 'Oryn.app' and 'Applications' not in app.parts
    CODE = app / 'Contents/Resources'
    os.environ['PATH'] = f"{app}/Contents/Helpers:/usr/bin:/bin"
sys.path.insert(0, str(CODE))
import conductor
import eleven_oauth as auth
import media
import pipeline
import production
import providers

CLIENT = 'https://cjialin277-hub.github.io/Hourglass-Studio/elevenlabs-client.json'
ISSUER = 'https://api.us.elevenlabs.io'
AUTH = 'https://elevenlabs.io/app/oauth/authorize'
TOKEN = ISSUER+'/v1/oauth/token'
API = 'https://api.elevenlabs.io'
RESOURCE = API+'/v1/mcp-creative'
RETURN = 'http://127.0.0.1:49328/oauth/callback'
SCOPE = 'flows image_video_generation text_to_speech user_read'
CDN = 'https://cdn.elevenlabs.io/'
CALLBACK = ('127.0.0.1',49328)
VOICE = 'TestVoice_019'
DEFAULT = 'eleven_multilingual_v2'
V4 = 'eleven_v4'
ACCESS, REFRESH, ROTATED, NEXT, STATIC, KEY, WORKSPACE, CODEWORD = [
    'offline-fixture-'+name for name in ('initial','refresh','new','next','static','api','workspace','code')]


def meta():
    return {
        CLIENT:dict(client_id=CLIENT,redirect_uris=[RETURN],token_endpoint_auth_method='none'),
        ISSUER+'/.well-known/oauth-authorization-server':dict(issuer=ISSUER,authorization_endpoint=AUTH,
            token_endpoint=TOKEN,client_id_metadata_document_supported=True,
            code_challenge_methods_supported=['S256'],scopes_supported=SCOPE.split()),
        API+'/.well-known/oauth-protected-resource/v1/mcp-creative':dict(
            resource=RESOURCE,authorization_servers=[ISSUER],scopes_supported=SCOPE.split())
    }


def oauth(expiry=3600):
    return dict(access=ACCESS,refresh=REFRESH,expiry=int(time.time())+expiry)


def local_only(sock,target):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        assert target[0] == '127.0.0.1', 'test blocked a non-loopback connection'
    return connect(sock,target)


connect = socket.socket.connect


class LocalAPI(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def respond(self):
        service = self.server.service
        raw = self.rfile.read(int(self.headers.get('Content-Length',0)))
        try:
            status, body, headers = service.dispatch(self.command,self.path,raw,self.headers)
        except Exception as error:
            service.errors.append((self.path,type(error).__name__,str(error)))
            status, body, headers = 500, {}, {}
        if not isinstance(body,bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        hold = service.stream_end and headers.get('Content-Type')=='text/event-stream'
        if hold:
            self.send_header('Connection','keep-alive')
        else:
            self.send_header('Content-Length',str(len(body)))
        self.send_header('Content-Type',headers.pop('Content-Type','application/json'))
        for k,v in headers.items():
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(body)
        if hold:
            self.wfile.flush()
            service.stream_end.wait(6)
            self.close_connection=True

    do_GET = do_POST = do_PUT = respond


class Loopback(ExitStack):
    """A synthetic ElevenLabs service with no browser/network/keychain dependency."""
    def __init__(self,folder):
        super().__init__()
        self.root = Path(folder).resolve()
        assert self.root.is_relative_to('/private/tmp') and 'hourglass studio' not in str(self.root).lower()
        self.photo = self.root/'synthetic.jpg'
        self.mp4 = self.root/'synthetic.mp4'
        self.calls = []
        self.tools = []
        self.errors = []
        self.metadata = meta()
        self.grants, self.rest, self.uploads = [], [], {}
        self.voice_status = self.rest_status = 200
        self.media_status = 200
        self.stream_end = None
        self.refresh_status = 200
        self.voices = [dict(voice_id=VOICE,name='示例音色',category='generated',owner=WORKSPACE),
                       dict(voice_id='../invalid',name='invalid')]
        self.server = ThreadingHTTPServer(('127.0.0.1',0),LocalAPI)
        self.server.service = self
        self.url = 'http://127.0.0.1:%d' % self.server.server_port

    def recipe(self,**changes):
        rec = dict(engine='local',voice=VOICE,voiceModel=V4,tts='eleven',rate=220,
                   presenter=str(self.photo),_elevenOAuth=oauth(),cloudTimeout=10)
        rec.update(changes)
        return rec

    def __enter__(self):
        super().__enter__()
        self.callback(self.server.server_close)
        self.enter_context(patch.dict(os.environ,{'ORYN_TEST_LOOPBACK':'1','ORYN_ISOLATED_PATH':'1'}))
        self.enter_context(patch.object(socket.socket,'connect',local_only))
        self.enter_context(patch.object(urllib.request,'getproxies',return_value={}))
        self.enter_context(patch.object(auth,'open_browser',side_effect=AssertionError('browser not expected')))
        original = providers._http
        def wire(url,*args,**kw):
            if url in self.metadata:
                local = self.url+'/meta/'+str(list(self.metadata).index(url))
            else:
                assert url.startswith((API+'/',CDN)) or url==TOKEN, 'unknown endpoint'
                local = self.url+urlsplit(url).path
            return original(local,*args,**kw)
        self.enter_context(patch.object(providers,'_http',side_effect=wire))
        worker = threading.Thread(target=self.server.serve_forever,args=(.01,),daemon=True)
        worker.start()
        self.callback(self.server.shutdown)
        return self

    def assets(self):
        # Test tones and moving color bars only, no real presenter or remote services.
        media.ff('-f','lavfi','-i','testsrc2=size=320x180:rate=30:duration=2',
                 '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',self.mp4)
        media.ff('-i',self.mp4,'-frames:v','1',self.photo)
        for n in (1,2):
            media.ff('-f','lavfi','-i',f'sine=frequency={n*310}:duration={n*.67}',
                     '-ar','44100','-ac','2','-c:a','libmp3lame',self.root/f'tone{n}.mp3')

    def dispatch(self,method,path,raw,h):
        self.calls.append((method,path))
        bearer,key = h.get('Authorization'),h.get('xi-api-key')
        assert not (bearer and key)
        if path.startswith('/meta/'):
            assert method=='GET' and not bearer and not key
            return 200,list(self.metadata.values())[int(path.split('/')[-1])],{}
        if path=='/v1/oauth/token':
            assert method=='POST' and not bearer and not key
            assert 'application/x-www-form-urlencoded' in h.get('Content-Type','')
            query = parse_qs(raw.decode())
            assert query['client_id']==[CLIENT] and query['resource']==[RESOURCE]
            self.grants.append(query)
            if query['grant_type']==['authorization_code']:
                assert query['code']==[CODEWORD] and query['redirect_uri']==[RETURN]
                token,refresh = ACCESS,REFRESH
            else:
                assert query['grant_type']==['refresh_token'] and query['refresh_token']==[REFRESH]
                if self.refresh_status!=200:
                    return self.refresh_status,dict(error='invalid_grant',description=REFRESH),{}
                token,refresh = ROTATED,NEXT
            return 200,dict(access_token=token,refresh_token=refresh,expires_in=3600,
                            token_type='Bearer',scope=SCOPE),{}
        if path.startswith('/upload/'):
            assert method=='PUT' and not bearer and not key
            self.uploads[h['Content-Type']]=raw
            return 200,b'',{}
        if path in ('/tone1.mp3','/tone2.mp3','/synthetic.mp4'):
            assert method=='GET' and not bearer and not key
            return self.media_status,(self.root/path[1:]).read_bytes(),{}
        assert (bearer in ['Bearer '+s for s in (ACCESS,STATIC,ROTATED)]) or key==KEY
        if path=='/v1/user':
            assert method=='GET'
            return 200,dict(workspace_id=WORKSPACE,subscription=dict(tier='creator',
                                  character_count=250,character_limit=2000)),{}
        if path=='/v1/voices':
            assert method=='GET'
            return self.voice_status,dict(voices=self.voices) if self.voice_status==200 else dict(error='insufficient_scope'),{}
        assert method=='POST'
        data=json.loads(raw)
        if path=='/v1/text-to-speech/'+VOICE+'/with-timestamps':
            self.rest.append((key,bearer,data))
            if self.rest_status!=200:
                return self.rest_status,dict(error='insufficient_scope' if self.rest_status==403 else 'model_not_found'),{}
            return 200,(self.root/'tone1.mp3').read_bytes(),{'Content-Type':'audio/mpeg'}
        assert path=='/v1/mcp-creative' and bearer and not key
        assert data['jsonrpc']=='2.0'
        if data['method']=='initialize':
            result = dict(protocolVersion='2025-06-18',capabilities={},serverInfo={'name':'test','version':'1'})
        else:
            assert h['Mcp-Session-Id']=='session-fixture' and h['MCP-Protocol-Version']=='2025-06-18'
            if data['method']=='notifications/initialized':
                assert 'id' not in data
                return 202,b'',{}
            assert data['method']=='tools/call'
            name = data['params']['name']
            args = data['params']['arguments']
            self.tools.append((name,args,bearer))
            row = self.tool(name,args)
            result = (dict(content=[dict(type='text',text=json.dumps(row))]) if name=='creative_get_flow_run_status'
                      else dict(structuredContent=row))
        reply=json.dumps(dict(jsonrpc='2.0',id=data['id'],result=result))
        body=(': keepalive\n\ndata: {"id":0,"result":{}}\n\nevent: message\ndata: '+
              reply.replace(', "result":',',\ndata: "result":',1)+'\n\n').encode()
        return 200,body,{'Content-Type':'text/event-stream','Mcp-Session-Id':'session-fixture'}

    def tool(self,name,args):
        if name=='voices_list_mine':
            assert args.get('limit')==100
            return dict(voices=self.voices)
        if name=='creative_get_flow_node_types':
            return dict(node_types=[dict(type='video-generation',available_models=[dict(id='heygen-avatar6')])])
        if name=='creative_create_flow':
            return dict(flow_id='flow-fixture')
        if name=='creative_create_asset_upload':
            return dict(asset_id=args['name'],upload_url=CDN+'upload/'+args['name'])
        if name=='creative_finalize_asset_upload':
            return dict(status='ready',node_id=args['asset_id']+'-node')
        assert args['flow_id']=='flow-fixture'
        if name=='creative_generate_speech':
            assert args['voice_id']==VOICE and args['generations_count']==1
            return dict(session_ids=['speech2' if '修改' in args['prompt'] else 'speech1'])
        if name=='creative_generate_video':
            assert len(args['connect_from'])==2 and args['generations_count']==1
            return dict(session_ids=['video'])
        assert name=='creative_get_flow_run_status'
        session,=args['session_ids']
        file={'video':'synthetic.mp4','speech1':'tone1.mp3','speech2':'tone2.mp3'}[session]
        if session=='speech2':
            return dict(session_ids=[session],flow_id=args['flow_id'],status='completed',
                        generations=[dict(id='G',status='completed')],
                        media=[dict(generation_id='G',kind='audio',master_url=CDN+file)])
        return dict(session_ids=[session],flow_id=args['flow_id'],status='completed',
                    generations=[dict(id='G',status='completed',content_url=CDN+file)])

    def args(self,name):
        return [a for n,a,_ in self.tools if n==name]

    def clean(self,root):
        assert not self.errors,self.errors
        for f in Path(root).rglob('*'):
            if f.is_file():
                raw = f.read_bytes()
                assert not any(t.encode() in raw for t in (
                    ACCESS,REFRESH,ROTATED,NEXT,STATIC,KEY,WORKSPACE,CODEWORD)),f.name


def callback(values, path='/oauth/callback', host=None):
    c=HTTPConnection(*CALLBACK,timeout=3)
    try:
        headers={} if host is None else {'Host':host}
        c.request('GET',path+'?'+urlencode(values,doseq=True),headers=headers)
        reply=c.getresponse()
        return reply.status,reply.headers,reply.read()
    finally:
        c.close()


class Eleven141(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='oryn-g1-',dir='/private/tmp')
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
        self.root=self.folder/'workspace'
        self.root.mkdir()
        self.s=Loopback(self.folder)
        self.s.__enter__()
        self.addCleanup(self.s.close)
        self.addCleanup(self.s.clean,self.root)

    def run_op(self,op,**kw):
        return production.dispatch(self.root,dict(op=op,**kw),'--job')

    def consent(self,cancel=False):
        futures=[]
        def clicked(url):
            query=parse_qs(urlsplit(url).query)
            state=query['state'][0]
            ok=dict(code=CODEWORD,iss=ISSUER,state=state)
            if cancel:
                return [callback(dict(state=state,error='access_denied'))]
            return [callback(dict(ok,state='other')),
                    callback(dict(ok,state=[state,state])),
                    callback(dict(ok,iss='https://other.invalid')),
                    callback(ok,host='localhost:49328'), callback(ok,path='/wrong'),
                    callback(ok)]
        # A regression in the callback handler must fail the test, never wait five minutes.
        start=time.monotonic()
        with ThreadPoolExecutor(1) as pool, patch.object(auth,'time',wraps=time) as clock, \
              patch.object(auth,'open_browser',side_effect=lambda u:futures.append(pool.submit(clicked,u))) as browser:
            clock.monotonic.side_effect=lambda:time.monotonic()+(301 if time.monotonic()-start>6 else 0)
            if cancel:
                with self.assertRaisesRegex(ValueError,'取消'):
                    self.run_op('elevenOAuthLogin')
                result=None
            else:
                result=self.run_op('elevenOAuthLogin')
            browser.assert_called_once()
            url=browser.call_args.args[0]
            replies=futures[0].result()
        for status,headers,body in replies:
            self.assertIn("default-src 'none'",headers.get('Content-Security-Policy',''))
            self.assertEqual(headers.get('Cache-Control'),'no-store')
            self.assertNotIn(CODEWORD.encode(),body)
        self.assertEqual([r[0] for r in replies],[200] if cancel else [400]*5+[200])
        return result,url

    def test_pkce_callback_login_and_redacted_account(self):
        result,url=self.consent()
        self.assertTrue(url.startswith(AUTH+'?'))
        authz=parse_qs(urlsplit(url).query)
        self.assertGreaterEqual(len(authz['state'][0]),32)
        grant,=self.s.grants
        verifier=grant['code_verifier'][0]
        self.assertRegex(verifier,r'^[a-zA-Z0-9_~.-]{43,128}$')
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        for k,v in dict(client_id=CLIENT,redirect_uri=RETURN,response_type='code',scope=SCOPE,
                        resource=RESOURCE,code_challenge_method='S256',code_challenge=challenge).items():
            self.assertEqual(authz[k],[v])
        self.assertNotIn(verifier,url)
        self.assertEqual(self.s.calls[:5],[('GET',f'/meta/{i}') for i in range(3)]+
                         [('POST','/v1/oauth/token'),('GET','/v1/user')])
        secret=result['_elevenOAuth']
        self.assertEqual((secret['access'],secret['refresh']),(ACCESS,REFRESH))
        self.assertAlmostEqual(secret['expiry'],time.time()+3600,delta=8)
        summary=json.loads((self.root/'Catalogs/elevenlabs-account.json').read_bytes())
        self.assertEqual(result['account'],summary)
        self.assertGreater(summary.pop('checkedAt'),time.time()-15)
        self.assertEqual(summary,dict(connected=True,tier='creator',used=250,limit=2000,
                                      avatarModels=['heygen-avatar6']))

    def test_metadata_occupied_deny_timeout_all_release(self):
        with HTTPServer(CALLBACK,BaseHTTPRequestHandler):
            with self.assertRaisesRegex(ValueError,'占用|尚未完成'):
                self.run_op('elevenOAuthLogin')
        self.assertFalse(self.s.calls)
        self.s.metadata[ISSUER+'/.well-known/oauth-authorization-server']['code_challenge_methods_supported']=['plain']
        with self.assertRaisesRegex(ValueError,'变更|取消'):
            self.run_op('elevenOAuthLogin')
        auth.open_browser.assert_not_called()
        self.s.metadata=meta()
        self.consent(cancel=True)
        with patch.object(auth,'time',wraps=time) as clock,patch.object(auth,'open_browser'):
            clock.monotonic.side_effect=[0,300]
            with self.assertRaisesRegex(ValueError,'超时'):
                self.run_op('elevenOAuthLogin')
        with HTTPServer(CALLBACK,BaseHTTPRequestHandler):
            self.assertFalse(self.s.grants)

    def test_cancel_waiting_worker_releases_callback_port(self):
        app=[str(CODE.parents[1])] if CODE.name=='Resources' else []
        with sp.Popen([sys.executable,'-IBu',__file__,*app,'--wait'],stdout=sp.PIPE,
                      start_new_session=True,text=True) as worker:
            try:
                self.assertTrue(select.select([worker.stdout],[],[],8)[0])
                self.assertEqual(worker.stdout.readline().strip(),'waiting')
                with self.assertRaises(OSError):
                    HTTPServer(CALLBACK,BaseHTTPRequestHandler).server_close()
                worker.terminate()
                self.assertEqual(worker.wait(timeout=4),128+signal.SIGTERM)
                with HTTPServer(CALLBACK,BaseHTTPRequestHandler):
                    pass
            finally:
                if worker.poll() is None:
                    worker.kill()

    def test_refresh_concurrency_window_and_redacted_failure(self):
        fresh=dict(_elevenOAuth=oauth(300))
        self.assertEqual(auth.access(fresh),ACCESS)
        self.assertFalse(self.s.calls)
        stale=dict(_elevenOAuth=oauth(100))
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(auth.access,[stale]*16)),[ROTATED]*16)
        self.assertEqual(len(self.s.grants),1)
        self.assertEqual(stale['_elevenOAuth']['refresh'],NEXT)
        self.s.refresh_status=400
        error=production.request(self.root,dict(op='elevenAccount',_elevenOAuth=oauth(-10)))
        self.assertFalse(error['ok'])
        self.assertEqual(error['kind'],'Fatal')
        self.assertNotIn(REFRESH,str(error))
        self.assertFalse(self.s.tools)

    def test_voices_rest_then_mcp_and_rotated_secret(self):
        voices=[dict(id=VOICE,name='示例音色',category='generated')]
        self.assertEqual(self.run_op('elevenVoices',_elevenKey=KEY),dict(voices=voices))
        self.assertFalse(self.s.tools)
        self.s.voice_status=403
        result=self.run_op('elevenVoices',_elevenOAuth=oauth(-10))
        self.assertEqual(result['voices'],voices)
        self.assertEqual(result['_elevenOAuth']['refresh'],NEXT)
        self.assertEqual(self.s.tools,[('voices_list_mine',dict(limit=100),'Bearer '+ROTATED)])
        self.assertEqual(json.loads((self.root/'Catalogs/elevenlabs-voices.json').read_bytes()),voices)
        self.assertEqual(len(self.s.grants),1)
        self.s.voice_status=500
        result=self.run_op('elevenVoices',_elevenOAuth=oauth(-10))
        self.assertIn('error',result)
        self.assertEqual(result['_elevenOAuth']['refresh'],NEXT)
        self.assertEqual(json.loads((self.root/'Catalogs/elevenlabs-voices.json').read_bytes()),voices)

    def wav(self,path):
        with wave.open(str(path),'rb') as w:
            self.assertEqual((w.getnchannels(),w.getsampwidth(),w.getframerate()),(1,2,48000))
            self.assertGreater(w.getnframes(),2400)
            return w.getnframes()

    def test_stream_open_and_refresh_during_session(self):
        self.s.stream_end=threading.Event()
        recipe=self.s.recipe()
        def work():
            tool=providers._creative(recipe)
            tool('create_flow',name='Oryn')
            recipe['_elevenOAuth']['expiry']=time.time()-10
            return tool('get_flow_node_types')
        with ThreadPoolExecutor(1) as pool:
            try:
                result=pool.submit(work).result(timeout=3)
                self.assertTrue(result['node_types'])
                self.assertEqual([h for _,_,h in self.s.tools],['Bearer '+ACCESS,'Bearer '+ROTATED])
                self.assertEqual(len(self.s.grants),1)
            finally:
                self.s.stream_end.set()

    def test_credential_readiness(self):
        import shutil
        # The unpackaged tree has no Helpers sibling. Point only helper discovery at the test kit.
        source=CODE/'production.py'
        if CODE.name!='Resources':
            source=Path(shutil.which('ffmpeg')).resolve().parents[1]/'Resources'/'production.py'
        with patch.object(production,'__file__',str(source)):
            self.assertFalse(self.run_op('readiness',tts='eleven')['ready'])
            for field in ('hasElevenOAuth','hasElevenKey','hasCreativeToken'):
                self.assertTrue(self.run_op('readiness',tts='eleven',**{field:True})['ready'])
        self.assertFalse(self.s.calls)

    def test_rest_api_key_oauth_fallback_and_static_mcp(self):
        self.s.assets()
        out=self.root/'test.wav'
        def speak(**kw):
            providers.speak(['离线语音测试'],self.s.recipe(**kw),out)
            self.wav(out)
        for model in (DEFAULT,'eleven_v3','eleven_flash_v2_5','future-model.1'):
            speak(_elevenOAuth=None,_elevenKey=KEY,voiceModel=model)
            self.assertEqual(self.s.rest[-1],(KEY,None,dict(text='离线语音测试',model_id=model)))
        speak(voiceModel='eleven_v3')
        self.assertEqual(self.s.rest[-1][:2],(None,'Bearer '+ACCESS))
        self.assertFalse(self.s.tools)
        self.s.rest_status=403
        speak(voiceModel='eleven_v3')
        self.assertEqual(self.s.args('creative_generate_speech')[-1]['model_id'],'eleven_v3')
        speak(_elevenOAuth=None,_creativeToken=STATIC)
        self.assertEqual(self.s.tools[-1][-1],'Bearer '+STATIC)
        speak(_elevenKey=KEY)
        self.assertEqual(self.s.tools[-1][-1],'Bearer '+ACCESS)
        self.assertEqual([d['model_id'] for d in self.s.args('creative_generate_speech')],['eleven_v3',V4,V4])
        self.assertEqual(len(self.s.rest),6)

    def test_rejections_do_not_submit_or_overwrite(self):
        path=self.root/'before.wav'
        path.write_bytes(b'unchanged')
        def speak(**kw):
            providers.speak(['原声'],self.s.recipe(**kw),path)
        for invalid in ('../bad','x'*81):
            with self.assertRaises((ValueError,providers.Fatal)):
                speak(voiceModel=invalid)
        self.assertFalse(self.s.calls)
        for status in (400,404):
            self.s.rest_status=status
            with self.assertRaisesRegex(providers.Fatal,'登录.*(v2|v3)'):
                speak(_elevenOAuth=None,_elevenKey=KEY)
        self.s.rest_status=402
        with self.assertRaisesRegex(providers.Fatal,'额度'):
            providers.submit_poll_retry_or_fallback(lambda n:speak(voiceModel='eleven_v3'),self.fail)
        self.assertEqual(len(self.s.rest),3)
        self.assertFalse(self.s.tools)
        self.assertEqual(path.read_bytes(),b'unchanged')

    def test_expired_voice_query_uses_available_key(self):
        self.s.refresh_status=400
        result=self.run_op('elevenVoices',_elevenOAuth=oauth(-10),_elevenKey=KEY)
        self.assertEqual(result['voices'],[dict(id=VOICE,name='示例音色',category='generated')])
        self.assertEqual(self.s.calls.count(('GET','/v1/voices')),1)
        self.assertNotIn('_elevenOAuth',result)
        self.assertFalse(self.s.tools)

    def test_rest_paid_response_read_interruption(self):
        for truncated in (True,False):
            out=self.root/'bad.wav'
            response=MagicMock(status=200,headers={'Content-Length':'160'})
            response.__enter__.return_value=response
            if truncated:
                response.read.side_effect=IncompleteRead(b'audio')
            else:
                response.read.return_value=b'audio'
            with patch.object(urllib.request.OpenerDirector,'open',return_value=response) as send:
                issue=providers.submit_poll_retry_or_fallback(lambda _:providers.speak(['演示'],
                    self.s.recipe(_elevenOAuth=None,_elevenKey=KEY,voiceModel=DEFAULT),out),lambda e:e)
            self.assertIsInstance(issue,providers.DeliveryError)
            self.assertEqual(send.call_count,1)
            self.assertFalse(out.exists())

    def test_mcp_failed_stream_or_unusable_generation(self):
        dispatch=self.s.dispatch
        for case in ('stream','wrong-id','missing','refused'):
            purchased=[]
            def mock(method,path,raw,headers):
                msg=json.loads(raw)
                if msg['params'].get('name')=='creative_generate_video':
                    purchased.append(msg['id'])
                    if case=='stream':
                        return 200,b'data: incomplete',{'Content-Type':'text/event-stream'}
                    if case=='wrong-id':
                        return 200,dict(id=-1,result={}),{}
                    if case=='refused':
                        return 200,dict(id=msg['id'],error=dict(code=123,message='rejected')),{}
                    content=dict(session_ids=['one'],all_completed=True,media=[dict(kind='video',url=CDN+'synthetic.mp4')])
                    return 200,dict(id=msg['id'],result=dict(structuredContent=content)),{}
                return dispatch(method,path,raw,headers)
            def attempt(_):
                tool=providers._creative(self.s.recipe())
                data=tool('generate_video',flow_id='test')
                return providers._creative_result(tool,'test',data,self.root/'empty.mp4',1,'video')
            with patch.object(self.s,'dispatch',side_effect=mock):
                error=providers.submit_poll_retry_or_fallback(attempt,lambda exc:exc)
            self.assertEqual(len(purchased),3 if case=='refused' else 1)
            self.assertEqual(isinstance(error,providers.DeliveryError),case!='refused')
            self.assertNotIn(('GET','/synthetic.mp4'),self.s.calls)

    def test_mcp_delivery_failure_never_rebuys_speech(self):
        (self.folder/'tone1.mp3').write_bytes(b'unavailable')
        self.s.media_status=503
        out=self.root/'bad.wav'
        err=providers.submit_poll_retry_or_fallback(
            lambda n:providers.speak(['离线合成'],self.s.recipe(),out),lambda exc:exc)
        self.assertIsInstance(err,providers.DeliveryError)
        self.assertEqual(len(self.s.args('creative_generate_speech')),1)
        self.assertEqual(self.s.calls.count(('GET','/tone1.mp3')),3)
        self.assertFalse(out.exists())

    def test_mismatched_session_not_consumed_and_media_alternate_result(self):
        self.s.assets()
        tool=self.s.tool
        def mismatched(name,args):
            row=tool(name,args)
            if name=='creative_get_flow_run_status':
                row['session_ids']=['unrelated']
            return row
        out=self.root/'master.wav'
        with patch.object(self.s,'tool',side_effect=mismatched):
            with self.assertRaises(providers.DeliveryError):
                providers.speak(['离线合成'],self.s.recipe(),out)
        self.assertNotIn(('GET','/tone1.mp3'),self.s.calls)
        providers.speak(['修改内容'],self.s.recipe(),out)
        self.assertGreater(self.wav(out),48000)

    def test_expired_auto_batch_real_mux_and_single_shot_revoice(self):
        self.s.assets()
        pipeline.init(self.root)
        topics=[dict(title='回环演示'+str(i),shots=[dict(track='avatar',line='原片演示。')]) for i in (1,2)]
        recipe=self.s.recipe(_elevenOAuth=oauth(-10))
        # An avatar error must fail the assertion, never open the WebKit fallback window.
        with patch.object(conductor.stage_webkit,'render',side_effect=AssertionError('unexpected fallback')):
            batch=self.run_op('automate',sessionId=str(uuid.uuid4()),autoTarget=2,cruiseMode=0,
                              autoPullMonitor=False,topics=topics,recipe=recipe)
            self.assertEqual(batch['complete'],2,batch.get('summary'))
            self.assertEqual(recipe['_elevenOAuth']['refresh'],NEXT)
            self.assertEqual(len(self.s.grants),1)
            self.assertEqual(len(self.s.args('creative_generate_video')),2)
            before=batch['films'][0]
            old=Path(before['path'])
            digest=hashlib.sha256(old.read_bytes()).digest()
            photo=self.s.photo.read_bytes()
            self.s.photo.unlink()
            changed=self.run_op('redo',id=before['id'],expectedPath=str(old),index=0,line='修改后的台词。',
                                recipe=dict(recipe,voice='unused',tts='local',voiceModel=DEFAULT,
                                            presenter=str(self.folder/'other-missing.jpg'),avatarModel='wrong-avatar'))
        self.assertEqual(hashlib.sha256(old.read_bytes()).digest(),digest)
        self.assertNotEqual(str(old),changed['path'])
        for row in batch['films']+[changed]:
            self.assertEqual((row['state'],row['fallback']),('awaiting_human',0))
            folder=Path(row['folder'])
            plan=json.loads((folder/'clock.json').read_bytes())
            self.assertEqual((plan['voice'],plan['tts'],plan['voiceModel']),(VOICE,'eleven',V4))
            shot=plan['shots'][0]
            self.assertEqual(shot['portraitSHA'],hashlib.sha256(photo).hexdigest())
            self.assertEqual(Path(shot['presenterRef']).name,shot['presenterRef'])
            self.assertEqual((self.root/'Presenters'/shot['presenterRef']).read_bytes(),photo)
            self.wav(folder/'master.wav')
            media.visual(row['path'],plan['frames'],audio=True)
        self.assertTrue(plan['edit']['revoiced'])
        self.assertEqual(plan['shots'][0]['line'],'修改后的台词。')
        self.assertGreater(changed['duration'],before['duration']+.4)
        self.assertFalse(self.s.rest)
        self.assertEqual(len(self.s.grants),1)
        self.assertEqual({bearer for _,_,bearer in self.s.tools},{'Bearer '+ROTATED})
        speech=self.s.args('creative_generate_speech')
        self.assertEqual([r['prompt'] for r in speech],['原片演示。','原片演示。','修改后的台词。'])
        for tts in speech:
            self.assertEqual((tts['model_id'],tts['model_parameters']),(V4,dict(language_code='zh')))
        video=self.s.args('creative_generate_video')
        self.assertEqual([v['model_id'] for v in video],['heygen-avatar6']*3)
        self.assertEqual(self.s.uploads['image/jpeg'],photo)
        self.assertEqual(self.s.uploads['audio/wav'],(folder/'voice-000.wav').read_bytes())
        self.assertEqual(sum(method=='PUT' for method,_ in self.s.calls),6)


if __name__=='__main__':
    if not __debug__ or os.environ.get('ORYN_TEST_LOOPBACK')!='1':
        raise SystemExit('Use env -i and ORYN_TEST_LOOPBACK=1 with assertions enabled.')
    home=Path(os.environ['HOME']).resolve()
    if not home.is_relative_to('/private/tmp') or home==Path('/private/tmp'):
        raise SystemExit('Point HOME to a disposable directory inside /private/tmp.')
    def isolate(event,args):
        if event=='subprocess.Popen' and Path(args[0]).name in ('security','open'):
            raise AssertionError('No browser / real Keychain permitted')
    sys.addaudithook(isolate)
    if sys.argv[1:]==['--wait']:
        signal.signal(signal.SIGTERM,production.terminate)
        with Loopback(home),patch.object(auth,'open_browser',side_effect=lambda _:print('waiting',flush=True)):
            auth.login()
    else:
        unittest.main(verbosity=2)

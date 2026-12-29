"""Isolated VidMuse contracts: synthetic CLI, real argument vectors, no browser or remote work.

vidmuse141.json is a ten-row projection of the public model list, raw input SHA-256
ab5b21b96cb6287efaf7878d0f53c6342f13916125039e7b6c6cff48b2afb1eb.
"""
import copy
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CODE = HERE.parent/'executor'
if __name__=='__main__' and len(sys.argv)>1 and Path(sys.argv[1]).is_dir():
    CODE = Path(sys.argv.pop(1)).resolve()
    if CODE.suffix=='.app':
        CODE = CODE/'Contents/Resources'
    assert 'Applications' not in CODE.parts and (CODE/'vidmuse_catalog.py').is_file()
sys.path.insert(0,str(CODE))
import conductor
import production
import providers as p
import vidmuse_catalog as vm

CASES = json.loads((HERE/'vidmuse141.json').read_bytes())
VERIFY = 'https://vidmuse.ai/api/v1/cli/auth/verify?user_code=TEST-0123'
FAKE = r'''#!/usr/bin/python3 -IB
from pathlib import Path
import json,os,sys,time
home=Path(os.environ['HOME'])
assert home.is_relative_to('/private/tmp') and home.name=='home'
assert os.environ['VIDMUSE_BASE_URL']=='https://vidmuse.ai'
assert sys.argv[-2:]==['-o','json']
assert not any(k.startswith('ELEVENLABS_') for k in os.environ)
args=sys.argv[1:-2]
with (home/'calls').open('a') as f: f.write(json.dumps(args)+'\n')
state=json.loads((home/'state').read_bytes())
if args[:2]==['model','run']:
    assert args[2:4]==['--async','--param'] and len(args)==5
    print(json.dumps({'task_id':'synthetic-141'}))
elif args==['model','result','synthetic-141']:
    print(json.dumps({'task_id':'synthetic-141','status':'success','output':'https://vidmuse.ai/fixture'}))
elif args==['login','--device','--complete'] and state.get('pause'):
    (home/'child').write_text(str(os.getpid()))
    time.sleep(40)
else:
    print(json.dumps(state[' '.join(args)]))
'''


class VidMuse(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='vidmuse-141-',dir='/private/tmp')
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.home=self.base/'home'
        self.root=self.base/'workspace'
        self.home.mkdir()
        self.root.mkdir()
        self.file=self.root/'Catalogs/vidmuse-models.json'
        self.cli=self.base/'vidmuse'
        self.cli.write_text(FAKE)
        self.cli.chmod(0o700)
        self.start({'model list':CASES,'profile get':{'id':'redact-account'},
                    'plan get':[{'memberShipName':'Plus','intervalType':'MONTHLY'}],
                    'credits get':{'availableCredits':1234.5},
                    'login --device --start':{'verification_uri_complete':VERIFY,'device_code':'redact-device'},
                    'login --device --complete':{'success':True,'token':'redact-token'}})
        for stub in (patch.object(tempfile,'tempdir',str(self.base)),
                patch.dict(os.environ,dict(HOME=str(self.home),TMPDIR=str(self.base),
                PATH='/usr/bin:/bin',ORYN_PROVIDER_FIXTURE=str(self.cli)),clear=True),
                patch.object(p,'_http',side_effect=AssertionError('Unexpected network')),
                patch.object(vm,'_open',side_effect=AssertionError('Unexpected browser'))):
            stub.start()
            self.addCleanup(stub.stop)
        self.images=[]
        for n in range(4):
            path=self.base/('sample-%d.png'%n)
            path.write_bytes(b'fake-png-for-argument-check')
            self.images.append(path)

    def start(self,state):
        self.state=state
        (self.home/'state').write_text(json.dumps(state))

    def request(self,op):
        return production.dispatch(self.root,dict(op=op),'--job')

    def calls(self):
        return [json.loads(s) for s in (self.home/'calls').read_text().splitlines()]

    def test_profile_credits_and_optional_downgrade(self):
        result=self.request('vidmuseStatus')
        self.assertEqual(result,dict(state='ready',message='VidMuse 已登录 · Plus 月订阅 · 可用积分 1234.5'))
        self.assertCountEqual(self.calls(),[['profile','get'],['plan','get'],['credits','get']])
        origin=p._vidmuse
        def missing(args,timeout):
            if args[0]=='credits':
                self.assertLessEqual(timeout,5)
                raise TimeoutError()
            return origin(args,timeout)
        with patch.object(p,'_vidmuse',side_effect=missing):
            self.assertEqual(p.vidmuse_status(),dict(state='ready',message='VidMuse 海外站已登录'))
        self.start({'profile get':{'error':{'code':'AUTH_EXPIRED'}}})
        self.assertEqual(self.request('vidmuseStatus')['state'],'login')

    def test_device_verification_strict_url(self):
        for value in (VERIFY,'请打开 '+VERIFY+' 授权',{'data':{'link':VERIFY}},['测试（'+VERIFY+'）']):
            self.assertEqual(vm._verification(json.dumps(value)),VERIFY)
        for bad in (VERIFY+'#another',VERIFY+'&x=bad',VERIFY+'/path',VERIFY+'%20bad',VERIFY+'x'*36,
                    VERIFY.replace('TEST-0123','abc'),VERIFY.replace('https','http'),
                    VERIFY.replace('.ai/','.ai:443/'),VERIFY.replace('.ai/','.ai.evil.test/'),
                    'https://other.test/?url='+VERIFY,'attack'+VERIFY,VERIFY+' '+VERIFY+'2',
                    VERIFY.replace('vidmuse.ai','foo@vidmuse.ai')):
            with self.subTest(example=bad), self.assertRaises(ValueError):
                vm._verification(json.dumps({'link':bad}))
        self.start({'login --device --start':{'url':VERIFY+'&extra=1'}})
        with self.assertRaises(ValueError):
            self.request('vidmuseLogin')
        vm._open.assert_not_called()
        self.assertEqual(self.calls(),[['login','--device','--start']])

    def test_device_login_refresh_and_no_profile_or_auth_cache(self):
        vm._open.side_effect=None
        result=self.request('vidmuseLogin')
        vm._open.assert_called_once_with(VERIFY)
        self.assertEqual(result['state'],'ready')
        self.assertEqual(self.calls()[:3],[['login','--device','--start'],['login','--device','--complete'],['profile','get']])
        self.assertEqual(self.calls()[-1],['model','list'])
        self.assertEqual(result['models'],CASES['data'])
        self.assertEqual(json.loads(self.file.read_bytes()),result['models'])
        for secret in ('redact-',VERIFY,'TEST-0123'):
            self.assertNotIn(secret,str(result)+self.file.read_text())
        self.assertEqual([f for f in self.root.rglob('*') if f.is_file()],[self.file])
        self.start({**self.state,'model list':{'error':'synthetic'}})
        self.assertEqual(self.request('vidmuseLogin')['state'],'ready')
        self.assertEqual(json.loads(self.file.read_bytes()),result['models'])

    def test_device_metadata_plus_unique_complete_uri(self):
        base=VERIFY.split('?')[0]
        pair=dict(verification_uri=base,verification_uri_complete=VERIFY)
        self.start({**self.state,'login --device --start':{'data':pair}})
        vm._open.side_effect=None
        self.assertEqual(self.request('vidmuseLogin')['state'],'ready')
        vm._open.assert_called_once_with(VERIFY)
        for invalid in (dict(verification_uri=base),
                        dict(pair,verification_uri=base+'?'),
                        dict(pair,verification_uri=base+'#fragment'),
                        dict(pair,verification_uri='https://other.invalid/'),
                        dict(pair,verification_uri_complete=base),
                        dict(pair,verification_uri_complete=VERIFY+'&extra=1'),
                        dict(pair,link=VERIFY+'2'),
                        dict(pair,link=base)):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                vm._verification(json.dumps(invalid))

    def test_complete_timeout_reaps_cli_group(self):
        self.start({**self.state,'pause':True})
        vm._open.side_effect=None
        actual=p._vidmuse
        def short(args,seconds):
            if args[-1]=='--complete':
                self.assertEqual(seconds,120)
                seconds=.35
            return actual(args,seconds)
        with patch.object(p,'_vidmuse',side_effect=short), self.assertRaisesRegex(ValueError,'超时'):
            self.request('vidmuseLogin')
        self.assertFalse(p._active_groups)
        self.assertEqual(len(self.calls()),2)
        self.assertFalse(self.file.exists())

    def test_cancel_worker_releases_cli(self):
        self.start({**self.state,'pause':True})
        child=self.home/'child'
        with subprocess.Popen([sys.executable,'-IB',__file__,str(CODE),'--wait'],
                              stdin=subprocess.DEVNULL,start_new_session=True) as worker:
            try:
                deadline=time.monotonic()+6
                while not child.exists() and time.monotonic()<deadline:
                    time.sleep(.03)
                self.assertTrue(child.exists())
                worker.terminate()
                self.assertEqual(worker.wait(timeout=4),128+signal.SIGTERM)
                pid=int(child.read_text())
                deadline=time.monotonic()+2
                while time.monotonic()<deadline:
                    try:os.kill(pid,0)
                    except ProcessLookupError:break
                    time.sleep(.02)
                else:self.fail('Device verification survived cancellation')
                self.assertFalse(self.file.exists())
            finally:
                if worker.poll() is None:
                    worker.kill()

    def test_catalog_allowlist_and_atomic_retention(self):
        payload=copy.deepcopy(CASES)
        first=payload['data'][0]
        first.update(owner='redact-user',priceItems=['redact-price'])
        first['options']['url']='redact-url'
        first['capabilities']['access_token']='redact-token'
        payload['data'].append(dict(name='ignore',type='audio'))
        self.start({'model list':payload})
        self.assertEqual(self.request('vidmuseCatalog')['models'],CASES['data'])
        before=self.file.read_bytes()
        self.assertNotIn(b'redact-',before)
        self.start({'model list':{'data':[]}})
        with self.assertRaises(ValueError):
            self.request('vidmuseCatalog')
        self.assertEqual(before,self.file.read_bytes())
        self.file.unlink()
        elsewhere=self.home/'unrelated'
        elsewhere.write_bytes(b'original')
        self.file.symlink_to(elsewhere)
        self.start({'model list':payload})
        with self.assertRaises(ValueError):
            self.request('vidmuseCatalog')
        self.assertEqual(elsewhere.read_bytes(),b'original')

    def params(self):
        return [json.loads(args[4]) for args in self.calls() if args[:2]==['model','run']]

    def check(self,params,rows):
        row=next(r for r in rows if r['name']==params['model_name'])
        options=row['options']
        mode=params['generation_type']
        required=options['required_params'][mode]
        self.assertTrue(set(required)<=params.keys())
        self.assertFalse(set(params)-{'model_name','generation_type'}-set(options['supported_params'])-set(required))
        for group in options.get('required_one_of_params',{}).get(mode,[]):
            self.assertTrue(any(params.get(field) for field in group))
        if options.get('resolution_options'):
            self.assertIn(params['resolution'],options['resolution_options'])
        if options.get('duration_options'):
            self.assertIn(params['duration'],options['duration_options'])
            self.assertGreater(params['duration'],0)

    def test_wire_cloud_and_canvas(self):
        self.request('vidmuseCatalog')
        def submit(name,mode,count):
            image=mode=='edit'
            node=dict(kind='vidmuse_image' if image else 'vidmuse_video',model=name,mode=mode,duration=35,resolution='720p')
            p.canvas_media(node,'演示',self.images[:count],self.base/'out.bin',dict(_workspace=self.root))
            row=self.params()[-1]
            self.check(row,CASES['data'])
            return row
        actual=p._run
        def run(args,**kw):
            return '' if args[0]=='ffmpeg' else actual(args,**kw)
        with patch.object(p,'_download',side_effect=lambda u,path,*_:Path(path).write_bytes(b'demo')),patch.object(p,'_run',side_effect=run):
            for name,expected,mode in [('magi-2','magi-2','reference_to_video'),
                ('seedance-2.6','seedance-2.6/frame_to_video','image_to_video'),
                ('fal-ai/veo3.1','fal-ai/veo3.1/image-to-video','image_to_video'),
                ('kling-v4.5-preview','kling-v4.5-preview/frame-to-video','image_to_video')]:
                for with_still in (False,True):
                    output=self.base/'out.mp4'
                    output.with_suffix('.jpg').unlink(missing_ok=True)
                    recipe=dict(videoModel=name,_workspace=str(self.root))
                    if with_still:recipe['imageModel']='nano-banana-3/text-to-image'
                    p.cloud(dict(line='测试片'),recipe,output,None,120)
                    row=self.params()[-1]
                    self.check(row,CASES['data'])
                    self.assertEqual(row['model_name'],expected if with_still else name)
                    self.assertEqual(row['generation_type'],mode if with_still else 'text_to_video')
                    if with_still:self.check(self.params()[-2],CASES['data'])
                    if name in ('magi-2','kling-v4.5-preview'):self.assertEqual(row['resolution'],'1080p')
                    if name=='seedance-2.6':self.assertEqual('aspect_ratio' in row,not with_still)
                    if name=='fal-ai/veo3.1' and with_still:self.assertEqual(row['duration'],8)
            row=submit('seedance-2.6','first_last_frame',2)
            self.assertEqual((row['model_name'],row['generation_type'],row['duration']),('seedance-2.6/frame_to_video','images_to_video',30))
            self.assertEqual(row['image_urls'],list(map(str,self.images[:2])))
            self.assertNotIn('aspect_ratio',row)
            row=submit('seedance-2.6','reference_to_video',2)
            self.assertEqual(row['elements'],[{'reference_image_urls':[str(path)]} for path in self.images[:2]])
            for n in range(1,5):
                row=submit('nano-banana-3/text-to-image','edit',n)
                self.assertEqual(row['model_name'],'nano-banana-3/edit')
                self.assertEqual(row['generation_type'],'image_to_image' if n==1 else 'images_to_image')
                self.assertEqual(row['image_urls'],list(map(str,self.images[:n])))
        self.assertEqual(len(self.params()),18)

    def test_future_family_and_fixture_passthrough(self):
        params=dict(model_name='next/v3',generation_type='image_to_video',duration=7,prompt='x',
                    image_urls=['image'],resolution='720p',aspect_ratio='9:16',custom='original')
        original=copy.deepcopy(params)
        self.assertEqual(p._adapt_vidmuse_params(params,CASES),original)
        rows=[dict(name='next/v3',type='video',options=dict(required_params={'text_to_video':['prompt']})),
              dict(name='next/v3/frame-to-video',type='video',
                options=dict(required_params={'image_to_video':['prompt','image_urls']},
                supported_params=['image_urls','duration','resolution'],resolution_options=['480p','1440p'],
                resolution='1440p',duration_options=[-1,4,8]))]
        self.assertEqual(p._adapt_vidmuse_params(params,rows),dict(model_name='next/v3/frame-to-video',
                         generation_type='image_to_video',image_urls=['image'],prompt='x',resolution='1440p',duration=8))
        self.assertEqual(params,original)
        with self.assertRaises(ValueError):
            p._adapt_vidmuse_params(dict(params,model_name='magi-2',image_urls=[]),CASES)

    def test_online_route_supersedes_bundled_spelling(self):
        rows=copy.deepcopy(CASES['data'])
        old='seedance-2.6/frame_to_video'
        current='seedance-2.6/frame-to-video'
        frame=next(row for row in rows if row['name']==old)
        frame['name']=current
        frame['options']['resolution_options']=['1080p']
        for mode,count in (('image_to_video',1),('images_to_video',2)):
            params=dict(model_name='seedance-2.6',generation_type=mode,prompt='测试',
                        image_urls=['first','last'][:count],resolution='720p',duration=5,aspect_ratio='9:16')
            result=p._adapt_vidmuse_params(params,rows)
            self.assertEqual(result['model_name'],current)
            self.assertEqual(result['resolution'],'1080p')
            self.assertNotIn('aspect_ratio',result)
            self.assertEqual(result['image_urls'],params['image_urls'])
            self.check(result,rows)
            self.assertEqual(p._adapt_vidmuse_params(params,[]),params)
            with patch.dict(os.environ,{},clear=True):
                self.assertEqual(p._adapt_vidmuse_params(params,[])['model_name'],old)
                self.assertEqual(p._adapt_vidmuse_params(dict(params,model_name=old),rows)['model_name'],current)

    def test_first_last_frame_is_never_a_reference_request(self):
        os.environ.pop('ORYN_PROVIDER_FIXTURE')
        online=json.loads((HERE/'vidmuse142.json').read_bytes())
        for catalog in ([],online):
            for name,single,reference in (
                    ('magi-2',('magi-2','reference_to_video'),'magi-2'),
                    ('fal-ai/veo3.1',('fal-ai/veo3.1/image-to-video','image_to_video'),
                     'fal-ai/veo3.1/reference-to-video')):
                with self.subTest(model=name,online=bool(catalog)):
                    def route(mode,count):
                        request=dict(model_name=name,generation_type=mode,prompt='演示',duration=5,
                                     aspect_ratio='16:9',image_urls=['first','last'][:count])
                        row=p._adapt_vidmuse_params(request,catalog)
                        self.assertEqual(row['image_urls'],request['image_urls'])
                        return row['model_name'],row['generation_type']
                    self.assertEqual(route('image_to_video',1),single)
                    self.assertEqual(route('reference_to_video',2),(reference,'reference_to_video'))
                    with self.assertRaisesRegex(ValueError,'^该 VidMuse 模型不支持所选生成方式，请更换模型或调整参考图$'):
                        route('images_to_video',2)

    def test_offline_curated_routes(self):
        os.environ.pop('ORYN_PROVIDER_FIXTURE')
        rows=list(vm._presets().values())
        self.assertEqual(len(rows),35)
        for entry in rows:
            name=entry['name']
            for mode in entry['options']['required_params']:
                params=dict(model_name=name,generation_type=mode,prompt='x',aspect_ratio='16:9',resolution='720p')
                if entry['type']=='image':params['num_images']=1
                else:params['duration']=1
                if not mode.startswith('text_to'):
                    params['image_urls']=['a','b'] if mode.startswith('images_') else ['a']
                final=p._adapt_vidmuse_params(params,[])
                self.assertEqual(final['model_name'],name)
                self.check(final,rows)


if __name__=='__main__':
    if not __debug__:raise SystemExit('Use assertions')
    def isolated(event,args):
        if event=='socket.connect' or event=='subprocess.Popen' and Path(args[0]).name=='open':
            raise AssertionError('No browser or live provider access permitted')
    sys.addaudithook(isolated)
    if sys.argv[1:]==['--wait']:
        assert Path(os.environ['HOME']).is_relative_to('/private/tmp')
        assert Path(os.environ['ORYN_PROVIDER_FIXTURE']).parent==Path(os.environ['HOME']).parent
        signal.signal(signal.SIGTERM,production.terminate)
        with patch.object(vm,'_open',return_value=None):
            vm.login()
    else:
        unittest.main(verbosity=2)

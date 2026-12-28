"""Offline adapters. No user credentials, real CLIs, network, or paid submissions."""
import json, os, sys, tempfile, unittest, signal, subprocess as sp, time, wave
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import providers as p


class Provider(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        blank = patch.dict(os.environ,dict(HOME=folder.name,PATH=folder.name+':/usr/bin:/bin'),clear=True)
        blank.start()
        self.addCleanup(blank.stop)
        no_network = patch.object(p.urllib.request,'build_opener',side_effect=AssertionError('external request'))
        no_network.start()
        self.addCleanup(no_network.stop)
        self.topic = dict(title='调整，成本？')

    def test_local(self):
        self.assertEqual(p.draft(self.topic,{})['shots'][0]['line'], self.topic['title'])
        self.assertEqual(len(p.draft({'description':'长句拆成两镜。第二镜！'}, {})['shots']),2)
        self.assertEqual(p.draft({'summary':'电池价格上浮 1.8 倍。'}, {})['shots'][0]['line'],'电池价格上浮 1.8 倍。')
        with self.assertRaises(ValueError):
            p.draft({},{})

    def test_cli(self):
        for engine in p.ENGINES:
            with self.subTest(engine=engine):
                client = self.root/engine
                client.write_text('''#!/usr/bin/python3 -I
import os,sys,json
e=os.path.basename(sys.argv[0])
assert os.environ.get("ELEVENLABS_API_KEY")==None
prompt=sys.argv[-1] if e=="agy" else sys.stdin.read()
assert "调整，成本？" in prompt
text=json.dumps({"shots":[{"line":"全角，半角.","track":"code","code":"scene"}]})
sys.stderr.write("x"*2_500_000)
if e=="codex":
 print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":text}}))
 print(json.dumps({"type":"turn.completed"}))
elif e=="opencode":
 assert json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])["permission"]["*"]=="deny"
 for part in (text[:11],text[11:]):
  print(json.dumps({"type":"text","part":{"type":"text","text":part}}))
else:
 print(json.dumps({{"mcode":"finalAnswer","gemini":"response"}.get(e,"result"):text}))
''')
                client.chmod(0o700)
                with patch.dict(os.environ,{'ELEVENLABS_API_KEY':'dummy'}):
                    answer = p.draft(self.topic,dict(engine=engine,model='example-1'))
                self.assertEqual(answer['shots'][0]['line'],'全角，半角.')

    def test_fix(self):
        with patch.object(p,'_cli',return_value='\x60\x60\x60json\n{"code":"scene"}\n\x60\x60\x60') as cli:
            self.assertEqual(p.fix_code({},dict(engine='local',motionEngine='agy',motionModel='demo'),'syntax'), 'scene')
            self.assertEqual(cli.call_args.args[1]['model'],'demo')
            self.assertEqual(cli.call_count,1)

    def test_timeout(self):
        t=time.monotonic()
        with self.assertRaises(TimeoutError):
            p._run(['/bin/sh','-c','trap "" TERM; /bin/sleep 30 & wait'],seconds=.25)
        self.assertLess(time.monotonic()-t,2)

    def test_nested_session_shutdown(self):
        """Emulate a worker timeout with three independent, stubborn families."""
        launcher = self.root/'worker.py'
        launcher.write_text("""import os, signal, sys, threading
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import providers as p

def stop(signum, frame):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.killpg(os.getpgrp(), signal.SIGTERM)
    p.stop_children()
    p.stop_children()
    os._exit(143)

signal.signal(signal.SIGTERM,stop)
def spawn(i):
    p._run(['/bin/sh','-c','trap "" TERM; /bin/sleep 30 & echo $$ $! > "$1"; wait', 'dummy', sys.argv[2]+str(i)],seconds=15)

for i in (1,2):
    threading.Thread(target=spawn,args=(i,)).start()
spawn(0)
""")
        prefix = str(self.root/'family')
        worker=sp.Popen([sys.executable,'-IB',launcher,str(Path(p.__file__).parent),prefix],
                        stdout=sp.DEVNULL,stderr=sp.DEVNULL,start_new_session=True)
        groups=[]
        try:
            end=time.monotonic()+8
            while time.monotonic()<end:
                files=[Path(prefix+str(i)) for i in range(3)]
                if all(f.exists() and len(f.read_text().split())==2 for f in files):
                    break
                time.sleep(.01)
            groups=[tuple(map(int,f.read_text().split())) for f in files]
            self.assertEqual(len(set(groups)),3)
            for leader, sub in groups:
                self.assertEqual(os.getpgid(leader),leader)
                self.assertEqual(os.getpgid(sub),leader)
            start=time.monotonic()
            os.killpg(worker.pid,signal.SIGTERM)
            self.assertEqual(worker.wait(timeout=1.35),143)
            pending={pid for pair in groups for pid in pair}
            while pending and time.monotonic()-start<1.45:
                for pid in tuple(pending):
                    try:
                        os.kill(pid,0)
                    except ProcessLookupError:
                        pending.remove(pid)
                if pending:
                    time.sleep(.01)
            self.assertFalse(pending,pending)
            print('nested cleanup: 3 groups / 6 descendants in %.3fs' % (time.monotonic()-start))
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=1)
            for leader, _ in groups:
                try:
                    os.killpg(leader,signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_early_leader_exit(self):
        """An apparently successful command must not leak a detached pipe writer."""
        pid = int(p._run(['/bin/sh','-c','trap "" TERM; /bin/sleep 30 & echo $!']))
        end=time.monotonic()+1.0
        while time.monotonic()<end:
            try:
                os.kill(pid,0)
            except ProcessLookupError:
                break
            time.sleep(.01)
        else:
            self.fail('grandchild survived CLI exit')
        self.assertFalse(p._active_groups)

    def test_retries(self):
        for failures in range(4):
            called=[]
            def attempt(n):
                called.append(n)
                if n<=failures:
                    raise TimeoutError()
                return 'video'
            kind=p.submit_poll_retry_or_fallback(attempt,lambda exc:'card')
            self.assertEqual(kind,'video' if failures<3 else 'card')
            self.assertEqual(called,list(range(1,min(4,2+failures))))
        for why in ('HTTP 401','{"code":403}','quota_exceeded','余额不足'):
            count=[]
            def denied(n):
                count.append(n)
                p._failure(why)
            with self.assertRaises(p.Fatal):
                p.submit_poll_retry_or_fallback(denied,lambda exc:None)
            self.assertEqual(count,[1])

    def test_vm(self):
        out=self.root/'one.mp4'
        commands=[]
        def cli(cmd,seconds):
            commands.append(cmd)
            if cmd[0]=='run':
                return {'data':{'taskId':'T0001'}}
            self.assertEqual(cmd,['result','T0001'])
            if len(commands)==2:
                return dict(state='running')
            return ['https://render.vidmuse.ai/a']
        with patch.object(p,'_vm',side_effect=cli),patch.object(p,'_http',return_value=({},b'1234ftyp'+b'a'*300)),patch.object(p.time,'sleep'):
            self.assertEqual(p.cloud({'line':'试片'},dict(videoModel='sim'),out,None,160),'T0001')
            self.assertEqual(sum(c[0]=='run' for c in commands),1)
            self.assertTrue(out.exists())
        self.assertEqual([c[0] for c in commands],['run','result','result'])
        with self.assertRaises(ValueError):
            p._trusted('https://invalidvidmuse.ai/a',p.CDN)

    def test_still(self):
        movie=self.root/'shot.mp4'
        pic=movie.with_suffix('.jpg')
        calls=[]
        def render(params,out,*args):
            calls.append(params['generation_type'])
            if out==pic:
                pic.write_bytes(b'frame')
                return 'thumb123'
            if params['generation_type']=='image_to_video':
                self.assertEqual(params['image_urls'],[str(pic.resolve())])
            else:
                self.assertNotIn('image_urls',params)
            raise RuntimeError('stalled')
        with patch.object(p,'_run',return_value=''),patch.object(p,'_render_vm',side_effect=render):
            mode=p.submit_poll_retry_or_fallback(lambda n:p.cloud(dict(line='正文'),dict(videoModel='test',imageModel='test'),movie,None,120),
                lambda exc:'push' if pic.is_file() else 'card')
        self.assertEqual(mode,'push')
        self.assertEqual(calls,['text_to_image','image_to_video','text_to_video','text_to_video'])

    def test_avatar(self):
        jpg, wav, out = [self.root/name for name in ('host.jpg','voice.wav','out.mp4')]
        jpg.write_bytes(b'\xff\xd8'+b'P'*200)
        wav.write_bytes(b'RIFF0000WAVE'+b'a'*320)
        calls=[]
        def fake(tool,**params):
            calls.append(tool)
            if tool=='create_flow':return {'flow_id':'F1'}
            if tool=='create_asset_upload':return {'asset_id':params['name'],'upload_url':'https://storage.googleapis.com/mock'}
            if tool=='finalize_asset_upload':return {'status':'ready','node_id':params['asset_id']}
            if tool=='generate_video':
                self.assertEqual(params['connect_from'],['host.jpg','speech.wav'])
                return {'session_ids':['S1']}
            self.assertEqual(tool,'get_flow_run_status')
            self.assertTrue(0<params.pop('_timeout')<=45)
            self.assertEqual(params,dict(session_ids=['S1'],flow_id='F1'))
            return {'generations':[{'status':'ready','id':'test','content_url':'https://storage.googleapis.com/out'}]}
        with patch.object(p,'_creative',return_value=fake),patch.object(p,'_http',return_value=({},b'0000ftyp'+b'x'*200)),patch.object(p.time,'sleep'):
            self.assertEqual(p.cloud(dict(track='avatar'),dict(presenter=str(jpg)),out,wav,120),'S1')
        self.assertTrue(out.is_file())
        self.assertEqual(calls.count('generate_video'),1)

    def test_silent(self):
        out=self.root/'voice.wav'
        def silent(cmd,seconds):
            with wave.open(str(cmd[cmd.index('-o')+1]),'wb') as w:
                w.setparams((1,2,48000,0,'NONE','not compressed'))
        with patch.object(p,'_run',side_effect=silent),self.assertRaises(RuntimeError):
            p.speak(['第一句。'],{},out)
        self.assertFalse(out.exists())

if __name__=='__main__':
    unittest.main(verbosity=2)

"""Loopback-only integration. Test material replaces inference, never TTS/render/validation."""
import contextlib
import hashlib
import http.server
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import providers as p


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send_json(self,obj,status=200):
        data=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        if status==307:
            self.send_header('Location','/v1/rejected')
        self.end_headers()
        self.wfile.write(data)

    def use(self):
        self.server.paths.append(self.path)
        return self.headers.get('Authorization')=='Bearer '+self.server.key

    def do_GET(self):
        if not self.use() or self.path!='/v1/models':
            return self.send_json({},403)
        self.send_json(dict(data=[
            dict(id='wrong',vision=False),
            dict(id='offline-test',architecture={'input_modalities':['text','image']})]))

    def do_POST(self):
        if not self.use() or self.path!='/v1/chat/completions':
            return self.send_json({},401)
        obj=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        model=obj['model']
        prompt=obj['messages'][0]['content']
        self.server.models.append(model)
        self.server.hadCode.append('createScene' in prompt)
        if self.server.key in prompt or set(obj)!={'messages','model','stream'}:
            return self.send_json({},400)
        if model.startswith('status-'):
            return self.send_json(dict(error=self.server.key),int(model.split('-')[1]))
        if model=='quota':
            return self.send_json(dict(error={'code':'insufficient_quota','details':self.server.key}),429)
        if model=='recover' and self.server.models.count(model)<3:
            return self.send_json(dict(error='rate_limited'),429)
        if model=='no-output':
            return self.send_json(dict(choices=[]))
        if model=='echo':
            return self.send_json(dict(choices=[dict(message=dict(content=self.server.key))]))
        if model=='huge':
            return self.send_json(dict(junk='x'*4_000_001))
        if model in ('repair','animate'):
            generated=dict(code='export function createScene(kit,spec){return (frame,t,p)=>{kit.gear(p,0,.15,14,t)}}')
        else:
            if '题材数据 ' not in prompt or 'shots' not in prompt or 'line' not in prompt:
                return self.send_json({},422)
            topic=json.loads(prompt.rsplit('题材数据 ',1)[1])
            title=topic['title']
            if '光纤' in title:
                question,answer='光纤很细，光怎样拐弯？','合适的角度让光在里面反射。'
            elif '散热' in title:
                question,answer='散热片为什么有许多薄片？','接触空气的面积越大，热量越容易散开。'
            else:
                question,answer=title,topic['summary'] or '从一个可观察的现象开始。'
            generated=dict(title=title,shots=[
                dict(line=question,track='card',title=title,visual=question),
                dict(line=answer,track='card',title='原理',visual=answer)])
            if model=='writer':
                generated['shots'][0].update(track='code',code='inline')
        text=json.dumps(generated,ensure_ascii=False)
        answer=[dict(type='text',text=text)] if model=='structured' else text
        self.send_json(dict(choices=[dict(finish_reason='stop',message=dict(role='assistant',content=answer))]))


@contextlib.contextmanager
def loopback():
    with http.server.ThreadingHTTPServer(('127.0.0.1',0),Stub) as server:
        server.paths=[]
        server.models=[]
        server.hadCode=[]
        server.key=secrets.token_urlsafe(32)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.03},daemon=True)
        thread.start()
        try:
            yield server,dict(engine='api',model='offline-test',apiBase='http://127.0.0.1:%d/v1'%server.server_port,
                              _apiKey=server.key, voice='Tingting', rate=240)
        finally:
            server.shutdown()
            thread.join()


class DirectTests(unittest.TestCase):
    def setUp(self):
        stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ,{'ORYN_TEST_LOOPBACK':'1','NO_PROXY':'127.0.0.1','PATH':'/usr/bin:/bin'},clear=True))
        self.server,self.recipe=stack.enter_context(loopback())
        self.topic={'title':'光纤里的光'}

    def test_origins(self):
        for base in p._API_BASES:
            self.assertEqual(p._endpoint(dict(apiBase=base+'/')),base)
        invalid=['http://api.openai.com/v1','https://api.openai.com.evil/v1','https://user@api.openai.com/v1',
                 'https://openrouter.ai/api/v1?x=1','https://api.deepseek.com/v1#fragment',
                 'https://api.openai.com:1234/v1','https://127.0.0.1/v1','http://127.0.0.2:8080/v1',
                 'http://127.0.0.1:80/v1/../v1','http://127.0.0.1:99999/v1','file:///tmp/unused']
        for base in invalid:
            with self.assertRaises(p.Fatal):
                p._endpoint(dict(apiBase=base))
        with patch.dict(os.environ,{'ORYN_TEST_LOOPBACK':''}),self.assertRaises(p.Fatal):
            p._endpoint(self.recipe)
        self.assertEqual(self.server.paths,[])

    def test_no_cli(self):
        with patch.object(p,'_cli',side_effect=AssertionError('CLI should not be called')):
            for model in ('offline-test','structured'):
                result=p.draft(self.topic,dict(self.recipe,model=model))
                self.assertEqual(len(result['shots']),2)
            recipe=dict(self.recipe,engine='local',motionEngine='api',motionModel='repair')
            self.assertIn('createScene',p.fix_code(result['shots'][0],recipe,'syntax error'))
        self.assertEqual(self.server.paths,['/v1/chat/completions']*3)

    def test_topic_and_motion(self):
        request = dict(self.recipe,model='writer')
        one = p.draft(self.topic,request)
        self.assertEqual(one['shots'][0]['code'],'inline')
        with self.assertRaises(ValueError):
            p.make_code(one['shots'][0],request)
        separate = dict(request,motionEngine='api',motionModel='animate')
        two=p.draft({'title':'芯片散热原理'},separate)
        self.assertNotEqual(two['shots'][1]['line'],one['shots'][1]['line'])
        scene=two['shots'][0]
        self.assertNotIn('code',scene)
        scene['code']=p.make_code(scene,separate)
        self.assertIn('createScene',scene['code'])
        self.assertIn('createScene',p.fix_code(scene,separate,'syntax'))
        local=dict(separate,motionEngine='local')
        with self.assertRaises(ValueError):
            p.make_code(scene,local)
        with self.assertRaises(ValueError):
            p.fix_code(scene,local,'test')
        self.assertEqual(self.server.models,['writer','writer','animate','animate'])
        self.assertEqual(self.server.hadCode,[True,False,True,True])

    def test_cli_key_isolation(self):
        with patch.object(p,'_cli',return_value='{"shots":[{"line":"光纤"}]}') as cli:
            p.draft(self.topic,dict(self.recipe,engine='codex'))
            self.assertFalse('_apiKey' in cli.call_args.args[1] or self.server.key in str(cli.call_args))

    @patch.object(time,'sleep',return_value=None)
    def test_errors(self,_):
        for model,error,count in [('status-401',p.Fatal,1),('status-403',p.Fatal,1),('status-402',p.Fatal,1),
                                  ('status-429',RuntimeError,3),('status-503',RuntimeError,3),('status-307',RuntimeError,1),
                                  ('quota',p.Fatal,1),('echo',RuntimeError,1),('huge',RuntimeError,1),('no-output',ValueError,3)]:
            before=len(self.server.paths)
            with self.subTest(model=model),self.assertRaises(error) as failed:
                p.draft(self.topic,dict(self.recipe,model=model))
            self.assertNotIn(self.server.key,str(failed.exception))
            self.assertEqual(self.server.paths[before:],['/v1/chat/completions']*count,model)
        self.assertEqual(len(p.draft(self.topic,dict(self.recipe,model='recover'))['shots']),2)
        self.assertEqual(self.server.models.count('recover'),3)

    def test_input_metadata(self):
        for metadata,expected in [
            ({'capabilities':{'input':{'image':True}}},True),
            ({'capabilities':{'output':['image']}},None),
            ({'input_modalities':['text']},False),
            ({'inputModalities':['image/jpeg','audio']},True),
            ({'supportsVision':True,'input':['text']},None),
            ({'vision':'true'},None),({'vision':1},None),({'vision':False},False),
            ({'id':'other','vision':True},None),({'architecture':{'output_modalities':['image']}},None)]:
            self.assertIs(p.capabilities(self.recipe,metadata)['vision'],expected)
        self.assertEqual(self.server.paths,[])
        self.assertEqual(p.capabilities(self.recipe,probe=True),dict(vision=True,source='catalog'))
        self.assertEqual(p.capabilities(dict(self.recipe,model='missing'),probe=True),dict(vision=None,source='unknown'))
        self.assertEqual(self.server.paths,['/v1/models']*2)


def candidate(app,dest):
    app, dest = Path(app).resolve(),Path(dest).resolve()
    assert app.name=='Oryn.app' and 'Applications' not in app.parts
    assert 'Hourglass Studio' not in dest.parts
    dest.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(dir=dest,prefix='run-')).resolve()
    home=work/'home'
    home.mkdir(mode=0o700)
    project=work/'project'
    project.mkdir(mode=0o700)
    env=dict(ORYN_TEST_LOOPBACK='1',ORYN_ISOLATED_PATH='1',NO_PROXY='127.0.0.1',HOME=str(home),CFFIXED_USER_HOME=str(home),TMPDIR=str(home),
             LANG='en_US.UTF-8',PATH='/usr/bin:/bin:/usr/sbin:/sbin')
    assert all(shutil.which(name,path=env['PATH']) is None for name in p.ENGINES)
    with loopback() as (server,recipe):
        start=time.monotonic()
        q=dict(op='produce',topics=['光纤里的光'],recipe=recipe)
        child=subprocess.run([app/'Contents/MacOS/Oryn','--job',project],input=json.dumps(q)+'\n',
                             capture_output=True,text=True,env=env,timeout=180)
        elapsed=round(time.monotonic()-start,3)
        assert server.key not in child.stdout+child.stderr
        assert child.returncode==0,child.returncode
        response=json.loads(child.stdout)
        assert response['ok'],response.get('error')
        row=response['value']
        assert row['state']=='awaiting_human'
        film=Path(row['path']).resolve()
        assert project in film.parents and film.is_file()
        clock=json.loads((film.parent/'clock.json').read_bytes())
        assert len(clock['shots'])==2 and clock['shots'][0]['line']=='光纤很细，光怎样拐弯？'
        assert clock['physical']['resolution']=='1920x1080' and clock['physical']['fps']==60
        assert clock['physical']['audioSeconds']>0 and clock['physical']['moving']>0
        assert server.paths==['/v1/chat/completions']
        for f in work.rglob('*'):
            if f.is_file() and not f.is_symlink():
                assert server.key.encode() not in f.read_bytes()
        shutil.copyfile(film,dest/'api.mp4')
        evidence=dict(inference='synthetic loopback chat completions',calls=server.paths,externalCalls=0,
                      commandLineEnginesAvailable=0,shots=2,elapsed=elapsed,noKeyInFilesOrOutput=True,
                      sha256=hashlib.sha256(film.read_bytes()).hexdigest(),**clock['physical'])
        (dest/'direct.json').write_text(json.dumps(evidence,indent=2))
        print('PASS',evidence)


if __name__=='__main__':
    if sys.argv[1:2]==['--candidate']:
        candidate(*sys.argv[2:])
    else:
        unittest.main(verbosity=2)

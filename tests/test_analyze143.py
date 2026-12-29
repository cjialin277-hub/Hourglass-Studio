"""Offline visual API transport, private CLI handoff, malformed responses and cancellation."""
import base64
import io
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest.mock import patch
import zlib

SOURCE=Path(__file__).resolve().parents[1]/'executor'
if __name__=='__main__' and len(sys.argv)>1 and not sys.argv[1].startswith('-'):
    SOURCE=Path(sys.argv.pop(1)).resolve()
    assert 'Applications' not in SOURCE.parts
sys.path.insert(0,str(SOURCE))
import style_analyze as adapter
import providers
import style_clone

BASES=('https://api.openai.com/v1','https://generativelanguage.googleapis.com/v1beta/openai',
       'https://openrouter.ai/api/v1','https://gateway.test/openai/v1')
KEY='demo-vision-unit-test'
SHEETS=[b'\xff\xd8\xffmacro\xff\xd9',b'\xff\xd8\xffmicro\xff\xd9']
CLIP=b'\x00\x00\x00\x14ftypisom'+bytes(16)
DIRECTOR=dict(visualMetaphorStyle='微距主体逐层展开',videoPromptPrefix='warm light',codeSceneHint='用光束标注关键运动')
ANSWER=dict(director=DIRECTOR,motion=dict(enterStyle='slide_in'),
            layout=dict(allowed9x16=['full_stage','top_bottom']),
            pacing=dict(trackMix=dict(code=.7,card=.3,video=0,avatar=0)))


def theme():
    return style_clone.clean_theme(dict(schemaVersion=2,id='style_private_id',name='private reference',
        baseWorld='apple_white_lab',metrics=dict(warmth=8,frames=140),
        palette=dict(base='#fefefe',surfaceDark='#121111',ink='#181718',accent='#aa3300',aux='#1289aa',
                     warn='#cc0110',mint='#05a588'),analysisMeta=dict(analyzedWindowSeconds=12.5),
        director=dict(codeSceneHint='private notes',videoPromptPrefix='private shots')))


def unpack_png(data):
    raw=base64.b64decode(data.split(',',1)[1])
    assert raw.startswith(b'\x89PNG') and struct.unpack('>II',raw[16:24])==(16,16)
    pixels=zlib.decompress(raw[41:])
    color=pixels[1:4]
    assert pixels==(b'\0'+color*16)*16
    return {b'\xff\0\0':'RED',b'\0\xff\0':'GREEN',b'\0\0\xff':'BLUE'}[color]


class Service:
    def __init__(self):
        self.calls=[]
        self.meta={}
        self.answer=ANSWER
        self.probe=None
        self.catalog_error=None
        self.chat_error=None

    def open(self,request,timeout):
        url=request.full_url
        assert request.get_header('Authorization')=='Bearer '+KEY
        body=json.loads(request.data) if request.data else {}
        self.calls.append((url,body))
        assert KEY not in json.dumps(body)
        if url.endswith('/models'):
            assert timeout==12 and not request.data
            status=self.catalog_error
            payload=dict(data=[dict(id='vision-preview',**self.meta)])
        else:
            assert url.endswith('/chat/completions') and timeout==180
            msg,=body['messages']
            assert msg['role']=='user' and not body['stream']
            first,*images=msg['content']
            assert first['type']=='text'
            data=[entry['image_url']['url'] for entry in images if entry['type']=='image_url']
            status=self.chat_error
            if len(data)==1:
                assert data[0].startswith('data:image/png;base64,')
                answer=self.probe or unpack_png(data[0])
            else:
                assert all(url.startswith('data:image/jpeg;base64,') for url in data)
                assert [base64.b64decode(url.split(',',1)[1]) for url in data]==SHEETS
                answer=json.dumps(self.answer)
            payload=dict(choices=[dict(message=dict(content=answer),finish_reason='stop')])
        if status:
            raise urllib.error.HTTPError(url,status,'rejected',{},io.BytesIO(b'invalid image'))
        return io.BytesIO(json.dumps(payload).encode())


class Adapter(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir='/private/tmp')
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.root=self.home/'private_workspace'
        self.cli=self.home/'agy'
        self.calls=self.home/'calls'
        self.api=Service()
        self.args=dict(engine='api',apiBase=BASES[0],model='vision-preview',_apiKey=KEY)
        self.base=theme()
        for probe in (patch.dict(os.environ,dict(PATH=str(self.home)+':/usr/bin:/bin',HOME=str(self.home),
                                                ORYN_WORKSPACE=str(self.root),OTHER_KEY='private_credential',
                                                HTTPS_PROXY='http://private_proxy_credentials'),clear=True),
                      patch('urllib.request.build_opener',return_value=self.api),
                      patch('socket.create_connection',side_effect=AssertionError('no live calls'))):
            probe.start()
            self.addCleanup(probe.stop)

    def cap(self,probe=False):
        return adapter.capability(self.root,self.args,probe)

    def request(self,**kwargs):
        return adapter.analyze(self.root,self.base,SHEETS,self.args,**kwargs)

    def check_base(self):
        self.assertEqual(self.base,theme())
        self.assertFalse(adapter._pending)
        self.assertFalse(providers._active_groups)

    def test_unknown_probe_cache_and_exact_images(self):
        for idx,base in enumerate(BASES):
            with self.subTest(base=base):
                self.args.update(apiBase=base)
                self.api.calls=[]
                with self.assertRaises(ValueError):self.request()
                self.assertFalse(self.api.calls)
                self.assertIsNone(self.cap()['vision'])
                with self.assertRaises(ValueError):self.request()
                self.assertTrue(self.cap(True)['vision'])
                self.assertTrue(self.cap(True)['vision'])
                enhanced=self.request()
                self.assertEqual(enhanced['analysisMeta']['provider'],'api')
                self.assertEqual(enhanced['metrics'],self.base['metrics'])
                self.assertEqual(enhanced['motion']['enterStyle'],'slide_in')
                self.assertEqual(enhanced['layout']['allowed9x16'],['full_stage','top_bottom'])
                self.assertEqual(enhanced['pacing']['trackMix']['code'],.7)
                self.assertEqual(enhanced['director']['codeSceneHint'],DIRECTOR['codeSceneHint'])
                self.assertEqual([u for u,_ in self.api.calls],[base+'/models']+[base+'/chat/completions']*2)
                self.assertNotIn('private',json.dumps(self.api.calls))
                self.check_base()
        file=self.root/'Catalogs/vision-probe.json'
        self.assertEqual(len(json.loads(file.read_bytes())),4)
        self.assertFalse(any(t in file.read_text() for t in [KEY,'private','model',*BASES]))
        self.args.update(model='other')
        with self.assertRaises(ValueError): self.request()

    def test_no_image_for_negative_metadata(self):
        for base in BASES:
            self.args.update(apiBase=base)
            for meta in [dict(vision=False),dict(architecture=dict(input_modalities=['text'])),
                         dict(vision=True,supports_image_input=False)]:
                self.api.meta=meta
                self.assertFalse(self.cap()['vision'])
                self.assertFalse(self.cap(True)['vision'])
                with self.assertRaises(ValueError):self.request()
        self.assertTrue(all(not data for _,data in self.api.calls))

    def test_catalog_positive_never_probes(self):
        for base in BASES:
            self.args.update(apiBase=base)
            self.api.calls=[]
            self.api.meta=dict(architecture=dict(input_modalities=['text','image']))
            self.assertTrue(self.cap()['vision'])
            self.assertTrue(self.cap(True)['vision'])
            self.request()
            self.assertEqual(len(self.api.calls),2)
            self.api.meta=dict(vision=False)
            self.assertFalse(self.cap()['vision'])
            with self.assertRaises(ValueError): self.request()
            self.assertEqual(len(self.api.calls),3)

    def test_probe_failure_not_retried(self):
        self.api.catalog_error=404
        self.assertIsNone(self.cap()['vision'])
        self.api.chat_error=400
        result=self.cap(True)
        self.assertFalse(result['vision'])
        self.assertIn('不支持',result['message'])
        self.assertFalse(self.cap(True)['vision'])
        with self.assertRaises(ValueError):self.request()
        self.assertEqual(len(self.api.calls),2)

    def test_response_and_cache_scope(self):
        self.api.probe='I cannot see images'
        with self.assertRaises(ValueError):self.cap(True)
        with self.assertRaises(ValueError):self.request()
        self.assertEqual(len(self.api.calls),2)
        self.api.probe=None
        self.cap(True)
        self.api.chat_error=400
        with self.assertRaisesRegex(ValueError,'拒收'): self.request()
        self.api.chat_error=None
        with self.assertRaises(ValueError):self.request()
        self.assertEqual(len(self.api.calls),4)

    def test_disallow_output_approval_and_paths(self):
        self.api.meta=dict(vision=True)
        self.cap()
        for answer in [{},dict(ANSWER,exemplars=[]),dict(ANSWER,id='new'),
                       dict(director=dict(DIRECTOR,codeSceneHint='../../outside')),
                       dict(director=dict(DIRECTOR,videoPromptPrefix='https://host.test/')),
                       dict(director=dict(DIRECTOR,visualMetaphorStyle=KEY)),
                       dict(ANSWER,layout=dict(allowed9x16=['rogue_layout','full_stage'])),
                       dict(ANSWER,pacing=dict(trackMix={'code':100}))]:
            self.api.answer=answer
            n=len(self.api.calls)
            with self.assertRaises(ValueError):self.request()
            self.assertEqual(len(self.api.calls),n+1)
            self.check_base()
        with self.assertRaises(ValueError): self.request(clip=CLIP)
        with self.assertRaises(ValueError): self.request(excerpt='somebody@private.test')
        self.assertEqual(len(self.api.calls),n+1)

    def test_cache_symlink(self):
        self.root.mkdir()
        (self.root/'Catalogs').mkdir()
        untouched=self.home/'not-cache'
        untouched.write_bytes(b'untouched')
        (self.root/'Catalogs/vision-probe.json').symlink_to(untouched)
        with self.assertRaises(ValueError):self.cap()
        self.assertEqual(untouched.read_bytes(),b'untouched')
        self.assertFalse(self.api.calls)

    def install(self,body):
        self.args.update(engine='agy',effort='medium')
        self.cli.write_text('#!/bin/sh\nset -eu\nprintf "%s\\n" "$PWD" >> "$HOME/calls"\n'+body+'\n')
        self.cli.chmod(0o700)

    def test_private_argv_and_single_request(self):
        result=json.dumps(dict(result=json.dumps(ANSWER)))
        self.install('''test "$(stat -f %Lp .)" = 700
test "$(stat -f %Lp sheet-01.jpg)" = 400
test "$(stat -f %Lp schema.json)" = 400
test ! -w sheet-01.jpg
test -z "$(/bin/cat)"
printf "%s\\n" "$@" > "$HOME/args"
env > "$HOME/env"
ls -A1 > "$HOME/names"
cat metrics.json > "$HOME/measure"
printf '%s\\n' '''+ "'"+result+"'")
        response=self.request(clip=CLIP,excerpt='中段开始转场')
        self.assertEqual(response['analysisMeta']['provider'],'agy')
        self.assertEqual(response['videoPromptPrefix'],'warm light')
        args=(self.home/'args').read_text().splitlines()
        for option,value in [('--mode','plan'),('--model','vision-preview'),('--effort','medium'),
                             ('--output-format','json'),('--print-timeout','240s')]:
            self.assertEqual(args[args.index(option)+1],value)
        self.assertEqual(set(i for i in args if i.startswith('-')),
                         {'-p','--mode','--sandbox','--no-server','--disable-slash-commands','--model',
                          '--add-dir','--json-schema','--output-format','--effort','--print-timeout'})
        tmp,=self.calls.read_text().splitlines()
        self.assertEqual(args[args.index('--add-dir')+1],tmp)
        self.assertEqual(args[args.index('--json-schema')+1],tmp+'/schema.json')
        self.assertFalse(Path(tmp).exists())
        self.assertEqual((self.home/'names').read_text().splitlines(),
                         ['clip.mp4','metrics.json','schema.json','sheet-01.jpg','sheet-02.jpg'])
        details=(self.home/'measure').read_text()
        self.assertEqual(json.loads(details)['excerpt'],'中段开始转场')
        env=(self.home/'env').read_text()
        for item in ['private',KEY,'api.openai.com','https://']:
            self.assertNotIn(item,details)
            self.assertNotIn(item,env.replace('/private/tmp',''))
        self.assertNotIn('中段开始转场',str(args))
        self.check_base()

    def test_single_failure_and_edited_input_rejected(self):
        good=json.dumps(ANSWER)
        for body in ['echo invalid', 'echo "{ bad"', 'exit 2',
                     "echo 'extra' > output.txt; echo '"+good+"'",
                     "chmod u+w sheet-01.jpg; echo changed > sheet-01.jpg; echo '"+good+"'"]:
            self.install(body)
            with self.assertRaises(ValueError):self.request()
            self.check_base()
        self.assertEqual(len(self.calls.read_text().splitlines()),5)
        self.assertTrue(all(not Path(v).exists() for v in self.calls.read_text().splitlines()))

    def test_unauthorized_material(self):
        self.install('exit 1')
        for bad in [b'not mp4',CLIP+bytes(6*1024*1024)]:
            with self.assertRaises(ValueError):self.request(clip=bad)
        for bad in ['../a','a/../b','--mode auto','evil\narg']:
            self.args['model']=bad
            with self.assertRaises(ValueError):self.request()
        self.assertFalse(self.calls.exists())
        self.check_base()

    def test_timeout_once(self):
        self.install('trap "" TERM; sleep 10')
        with patch.object(adapter,'_TIMEOUT',1.5):
            with self.assertRaisesRegex(ValueError,'超时'):self.request()
        name,=self.calls.read_text().splitlines()
        self.assertFalse(Path(name).exists())
        self.check_base()

    def test_cancel_process_group_and_clean(self):
        self.install('trap "" TERM; sleep 45 & echo "$$ $!" > "$HOME/pids"; wait')
        ready=self.home/'pids'
        fixture="""import sys,signal,json
sys.path.insert(0,sys.argv[1])
import production,style_analyze
signal.signal(signal.SIGTERM,production.terminate)
theme,sheets,settings=json.load(sys.stdin)
style_analyze.analyze(sys.argv[2],theme,[s.encode('latin1') for s in sheets],settings)
"""
        worker=subprocess.Popen([sys.executable,'-IB','-c',fixture,str(SOURCE),str(self.root)],
                                stdin=subprocess.PIPE,start_new_session=True,text=True)
        try:
            json.dump([self.base,[s.decode('latin1') for s in SHEETS],self.args],worker.stdin)
            worker.stdin.close()
            deadline=time.monotonic()+5
            while not ready.exists() or not ready.stat().st_size:
                self.assertLess(time.monotonic(),deadline)
                time.sleep(.01)
            pending=set(map(int,ready.read_text().split()))
            start=time.monotonic()
            os.killpg(worker.pid,signal.SIGTERM)
            worker.wait(timeout=2)
            while pending and time.monotonic()-start<.5:
                for pid in tuple(pending):
                    try:os.kill(pid,0)
                    except ProcessLookupError:pending.remove(pid)
                if pending:time.sleep(.005)
            elapsed=time.monotonic()-start
            self.assertFalse(pending,pending)
            self.assertLess(elapsed,.5)
            self.assertFalse(Path(self.calls.read_text().strip()).exists())
            print('PASS worker, agy and descendant terminated, sheets removed, %.3fs'%elapsed)
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=2)


if __name__=='__main__':unittest.main(verbosity=2)

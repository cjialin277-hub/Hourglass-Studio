"""Offline tests at the packaged Python/Swift boundary. No real service invocation."""
import io,json,os,shutil,subprocess as sp,sys,tempfile,time,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
app=Path(sys.argv.pop(1)).resolve()
assert app.name=='Oryn.app' and 'Applications' not in app.parts
res=app/'Contents/Resources'
sys.path.insert(0,str(res))
import conductor as c, production, providers as p, pipeline
class Integration(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name).resolve()/'jobs'

    def test_voice(self):
        cases=[(b'Meijia   zh_TW #\\nSinji zh_HK #','absent','Meijia'),
               (b'Sinji zh_HK #','absent','Sinji'),
               (b'Alex en_US #\\nLi (Premium)  zh_CN #','unknown','Li (Premium)'),
               (b'Samantha en_US #\\nTingting zh_CN #','Samantha','Samantha'),
               (b'Samantha en_US #','Tingting','Samantha'),(b'','invalid','')]
        localized="Eddy (中文（中国大陆）) zh_CN #\nTingting (中文（中国大陆）) zh_CN #\nMeijia (中文（台湾）) zh_TW #\nSamantha (英语（美国）) en_US #".encode()
        for name in ("Tingting","Samantha","Meijia"):
            cases.append((localized,name,name))
        for output,asked,expected in cases:
            with self.subTest(expected=expected),patch.object(sp,'run',return_value=sp.CompletedProcess([],0,output.replace(b'\\n',b'\n'))):
                result=production.readiness(self.root,{'voice':asked})
                self.assertEqual(result['sampleVoice'],expected)
                self.assertEqual(result['ready'],bool(expected))
                self.assertEqual(result['sampleChinese'],bool(expected) and expected!='Samantha')
        with patch.object(sp,'run',side_effect=FileNotFoundError),patch.dict(os.environ,{},clear=True):
            for present in (True,False):
                result=production.readiness(self.root,dict(tts='eleven',hasElevenKey=present))
                self.assertEqual(result['ready'],present)
                self.assertFalse(result['localReady'])

    def test_first_topic_stop(self):
        failures=[(None,x) for x in ['AUTH_DENIED','LOGIN_REQUIRED','LOGIN_DENIED','LOGIN_FAILED','LOGIN_INVALID',
          'unauthorized','unauthenticated','not logged in','{"httpStatus":401}','status_code: 403','not enough credits',
          'insufficient credits','billing_hard_limit_reached','payment_required','余额不足','积分不足','额度不足']]
        failures+=[(s,'quota_exceeded') for s in (400,422,429)]+[(429,'insufficient_quota'),(402,''),(401,''),(403,'')]
        for index,(status,body) in enumerate(failures):
            def fail(*args):
                if status:p._http_error(urllib.error.HTTPError('https://example.invalid',status,'',{},io.BytesIO(body.encode())))
                p._failure(body)
            root=self.root/str(index)
            with self.subTest(tag=body or status),patch.object(p,'_generate',side_effect=fail) as call:
                result=c.execute(root,dict(op='batch',topics=['第一题','绝不排第二题'],recipe=dict(engine='api')))
                self.assertEqual(call.call_count,1)
                self.assertEqual((result['complete'],result['skipped']),(0,[]))
                self.assertIn('账号',result['reason'])
                self.assertEqual([(r['title'],r['state']) for r in pipeline.list_jobs(root)],[('第一题','failed')])
        print('PASS terminal error formats',len(failures),'first topic only')

    def test_alias_and_cli(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as parent:
            root=Path('/tmp')/Path(parent).name/'custom'
            home=Path(parent).resolve()
            fixture=home/'mock-client'
            fixture.write_text('#!/bin/sh\necho \'{"id":"synthetic-profile"}\'\n')
            fixture.chmod(0o700)
            env=dict(PATH='/usr/bin:/bin',HOME=str(home),CFFIXED_USER_HOME=str(home),TMPDIR=str(home),
                     ORYN_WORKSPACE=str(root),ORYN_PROVIDER_FIXTURE=str(fixture),ORYN_ISOLATED_PATH='1')
            def run(op):
                res=sp.run([app/'Contents/MacOS/Oryn','--job',root],env=env,input=json.dumps(dict(op=op))+'\n',text=True,capture_output=True,check=True,timeout=10)
                return json.loads(res.stdout)['value']
            self.assertEqual(run('recover')['failed'],0)
            self.assertEqual(run('list'),[])
            self.assertEqual(run('vidmuseStatus')['state'],'ready')
            self.assertTrue((home/'custom'/pipeline.DATABASE).is_file())
            with pipeline.exclusive(root):
                begin=time.monotonic()
                second=sp.run([app/'Contents/MacOS/Oryn','--job',root],env=env,input='{"op":"batch","topics":[]}\n',text=True,capture_output=True,check=True,timeout=5)
                delay=time.monotonic()-begin
                response=json.loads(second.stdout)
                self.assertEqual(response['kind'],'Busy')
                self.assertEqual(response['error'],'已有批次正在制作')
                print('PASS /tmp job + VidMuse fixture + concurrent contender',round(1000*delay,1),'ms')
    def test_local_motifs(self):
        self.assertEqual(len({c.local_code(dict(board=k)) for k in range(3)}),3)
        self.assertIn('miniServer',c.local_code(dict(visual='芯片服务器',board=0)))
        self.assertEqual([s['board'] for s in c.make_shots(dict(shots=[dict(line='测试')]*9))],[0,1,2]*3)
if __name__=='__main__':unittest.main(verbosity=2)

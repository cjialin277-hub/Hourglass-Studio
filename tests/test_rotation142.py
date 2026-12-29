"""Exercise the real job transport using isolated workers and synthetic refresh grants."""
from pathlib import Path
import json, os, sys, subprocess as sp, tempfile, unittest

RES = Path(sys.argv.pop(1)).resolve() if len(sys.argv)>1 and not sys.argv[1].startswith('-') else Path(__file__).resolve().parents[1]/'executor'
PYTHON = RES/'Python/bin/python3.11'
WORKER = """
import sys,time,os
sys.path.insert(0,sys.argv[1])
import production,eleven_oauth as oauth
def grant(fields,old):
    if old != 'r0':raise ValueError('reused')
    return dict(access='rotated-credential', refresh='next-refresh', expiry=int(time.time())+3600)
oauth._grant=grant
def run(root,q,mode):
    token=oauth.access(dict(q.get('recipe',q)))
    if q.get('abort'):os._exit(17)
    if q.get('error'):raise ValueError('downstream error')
    if token!='rotated-credential':raise ValueError('unexpected access')
    return {'trace':'business'}
production.dispatch=run
production.serve(None,'--job')
"""

class Rotation(unittest.TestCase):
    def job(self,op,expiry=1,acks=None,**flags):
        token=dict(access='rotated-credential' if expiry>1 else 'a0',refresh='r0',expiry=expiry)
        req=dict(op=op,**flags)
        if op in ('elevenVoices','elevenAccount'):req['_elevenOAuth']=token
        else:req['recipe']=dict(_elevenOAuth=token)
        if acks is None:acks=[dict(ok=True)]*2 if flags.get('_streamOAuth') else []
        with tempfile.TemporaryDirectory(dir='/private/tmp') as home:
            result=sp.run([str(PYTHON if PYTHON.exists() else sys.executable),'-ISBu','-c',WORKER,str(RES)],
                input=''.join(json.dumps(frame)+'\n' for frame in [req,*acks]),text=True,capture_output=True,timeout=10,cwd=home,
                env=dict(HOME=home,TMPDIR=home,CFFIXED_USER_HOME=home,PATH='/usr/bin:/bin',ORYN_ISOLATED_PATH='1'))
            self.assertEqual(result.stderr,'')
            self.assertEqual(list(Path(home).iterdir()),[])
        self.assertEqual(result.returncode,17 if flags.get('abort') else 0)
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_jobs_top_level_only(self):
        for op in ('produce','batch','automate','redo','canvas','elevenVoices','elevenAccount'):
            with self.subTest(op=op):
                reply,=self.job(op)
                self.assertEqual(reply.pop('_elevenOAuth')['refresh'],'next-refresh')
                self.assertEqual(reply,dict(ok=True,value={'trace':'business'}))

    def test_business_exception_after_grant(self):
        reply,=self.job('canvas',error=True)
        self.assertEqual(reply.pop('_elevenOAuth')['access'],'rotated-credential')
        self.assertEqual(reply,dict(ok=False,error='downstream error',kind='ValueError'))

    def test_unchanged_never_echo(self):
        reply,=self.job('batch',expiry=4102444800)
        self.assertEqual(reply,dict(ok=True,value={'trace':'business'}))

    def test_immediate_delivery_before_abrupt_exit(self):
        updates=self.job('automate',abort=True,_streamOAuth=True)
        self.assertEqual(updates.pop(0),{'_renewOAuth':'begin'})
        self.assertEqual(len(updates),1)
        self.assertEqual(updates[0]['_elevenOAuth']['refresh'],'next-refresh')
        self.assertNotIn('ok',updates[0])

    def test_stream_then_error_keeps_secret_out_of_business_reply(self):
        begin,event,reply=self.job('redo',error=True,_streamOAuth=True)
        self.assertEqual(event['_elevenOAuth']['refresh'],'next-refresh')
        self.assertEqual(reply,dict(ok=False,error='downstream error',kind='ValueError'))

    def test_denied_or_missing_ack_is_terminal(self):
        for acks in ([dict(ok=False)], [dict(ok=True),dict(ok=False)], [dict(ok=True)]):
            frames=self.job('automate',acks=acks,_streamOAuth=True)
            reply=frames[-1]
            self.assertFalse(reply['ok'])
            self.assertIn(reply['kind'],('Fatal','RenewalDenied'))
            self.assertNotIn('_elevenOAuth',reply)
            self.assertNotIn('rotated-credential',str(reply))
            self.assertNotIn('next-refresh',str(reply))

    def test_already_renewed_by_parallel_worker(self):
        newer=dict(access='rotated-credential',refresh='renewed-already',expiry=4102444800)
        first,end,reply=self.job('canvas',acks=[dict(ok=True,_elevenOAuth=newer),dict(ok=True)],_streamOAuth=True)
        self.assertEqual(first,{'_renewOAuth':'begin'})
        self.assertEqual(end,{'_renewOAuth':'end'})
        self.assertEqual(reply,dict(ok=True,value={'trace':'business'}))

if __name__=='__main__': unittest.main(verbosity=2)

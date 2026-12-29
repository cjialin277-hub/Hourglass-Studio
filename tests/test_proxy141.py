from pathlib import Path
import sys,io,os,json,unittest
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'executor'),str(Path(__file__).resolve().parent)]
import providers as p, test_proxy140 as t, eleven_oauth as o

class Local(unittest.TestCase):
    def test_stream(self):
        bad= b'event: keepalive\n\ndata: {"jsonrpc":"2.0","id":3}\n\ndata: [DONE]\n\n'
        good=b'data: {"jsonrpc":"2.0",\ndata: "id":4}\n\n'
        source=io.BytesIO(bad+good+b'keepalive')
        self.assertEqual(json.loads(p._mcp_event(source,4,2048,1))['id'],4)
        self.assertEqual(source.read(),b'keepalive')
    def test_no_leak(self):
        for secret in ('secret-fake-refresh','secret-fake-access'):
            with self.assertRaisesRegex(RuntimeError,'移除'):
                p._generate(secret,{'_elevenOAuth':{'refresh':'secret-fake-refresh','access':'secret-fake-access'}})
        with patch.object(o,'_voices',return_value=[{'id':'safe','name':'secret-fake-refresh','category':'sample'}]):
            import tempfile
            sandbox=tempfile.TemporaryDirectory()
            self.addCleanup(sandbox.cleanup)
            root=Path(sandbox.name).resolve()
            with self.assertRaisesRegex(ValueError,'私密'):
                o.execute(root,{'op':'elevenVoices','_elevenOAuth':{'refresh':'secret-fake-refresh','access':'secret-fake-access'}})
            self.assertFalse((root/'Catalogs/elevenlabs-voices.json').exists())
    def test_audio_status(self):
        with patch.object(p,'_download') as dl,patch.object(p.time,'sleep'):
            steps = iter([{'all_completed':False,'generations':[]},{'all_completed':True,'generations':[{'id':'G','status':'ready'}]},
                {'generations':[{'generation_id':'other','full_res_url':'https://invalid.example'},{'generation_id':'G','full_res_url':'https://cdn.elevenlabs.io/test'}]}])
            p._creative_result(lambda *a,**kw:next(steps),'F',{'session_ids':['test']},None,20,'audio')
            self.assertEqual(dl.call_args.args[0],'https://cdn.elevenlabs.io/test')

class Proxy(t.ProxyTests):
    def test_provider_proxy(self):
        for name,val in [('HTTPS_PROXY',self.http),('HTTPS_PROXY',self.https),('HTTP_PROXY',self.http)]:
            with patch.dict(os.environ,{name:val},clear=True):
                result=p._http('https://gateway.test/response',b'{}',headers={'Authorization':'Bearer test-unauthenticated'})
                self.assertEqual(result[1],t.ATOM)
                self.assertNotIn(b'test-unauthenticated',self.connects[-1])
                self.assertIn(b'test-unauthenticated',self.received[-1][0])

if __name__=='__main__':
    unittest.main(verbosity=2,defaultTest=['Local','Proxy.test_provider_proxy'])

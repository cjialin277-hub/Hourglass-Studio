"""Exercise canonicalization, real local TLS, redirects, proxy isolation and DNS pinning."""
import json, os, sys, socket, unittest
from unittest.mock import patch
from pathlib import Path

DIR=Path(__file__).resolve().parent
sys.path.insert(0,str(DIR))
import test_proxy140 as t
import providers as p
import custom_api

class Address(unittest.TestCase):
    def test_canonical(self):
        for raw,canonical in [
            ('  https://API.SiliconFlow.cn:443/v1/// ','https://api.siliconflow.cn/v1'),
            ('https://example.com:4443/Generative-AI_v2','https://example.com:4443/Generative-AI_v2'),
            ('https://8.8.8.8','https://8.8.8.8'),('https://[2606:4700:4700::1111]/v1','https://[2606:4700:4700::1111]/v1')]:
            self.assertEqual(p._endpoint(dict(apiBase=raw)),canonical)
        for host in ('localhost','foo.local','meta.internal','meta.localhost','0.0.0.0','[::1]','127.1',
                     '0177.0.0.1','2130706433','127.0.0.1','192.168.1.1','10.23.4.5','169.254.169.254','224.0.0.1',
                     '172.16.1.2','100.64.3.2','198.18.0.1','198.19.0.1','203.0.113.20','[::ffff:127.0.0.1]',
                     '[fe80::1]','[fc00::1]','[2001:db8::123]','[2002:7f00:1::]','[3fff::1]','user:pass@ex.com',
                     'api.openai.com.evil','example.com:0','bad..com','example.com:66000','example.com:0400','evil.example.'):
            with self.assertRaises(p.Fatal,msg=host):
                p._endpoint(dict(apiBase='https://'+host+'/v1'))
        for raw in ['https://example.org/v1'+s for s in ['?query','#frag','\t','\n','/%2e','/../new','//new','a'*180]]+[
                'http://example.org/v1','https://api.us.elevenlabs.io/v1/oauth/token','https://api.tikhub.io/api/v1']:
            with self.assertRaises(p.Fatal,msg=raw):
                p._endpoint(dict(apiBase=raw))
        with patch.dict(os.environ,{},clear=True),self.assertRaises(p.Fatal):
            p._endpoint(dict(apiBase='http://127.0.0.1:9000/v1'))

class Transport(t.ProxyTests):
    def recipe(self,path='v1'):
        return dict(apiBase='https://gateway.test/'+path,_apiKey='fixture-exclusive-key',model='model.1')

    def test_proxy(self):
        for name,spec in [('HTTP_PROXY',self.http),('HTTPS_PROXY',self.https)]:
            with patch.dict(os.environ,{name:spec},clear=True),patch.object(t,'ATOM',b'{"choices":[{"message":{"content":"test"}}]}'):
                self.assertEqual(p._completion('example',self.recipe()),'test')
                self.assertNotIn(b'fixture-exclusive-key',self.connects[-1])
                self.assertIn(b'Bearer fixture-exclusive-key',self.received[-1][0])
                self.assertIn(b'POST /v1/chat/completions',self.received[-1][0])

    def test_reject_location(self):
        for prompt in [None,'hello']:
            with self.assertRaises(p._Rejected):
                p._api_json(self.recipe('redirect'),prompt)
        self.assertEqual(len(self.connects),2)
        self.assertEqual(len(self.received),2)
        self.assertTrue(all(b' /redirect/' in headers for headers,_ in self.received))

    def test_reject_mixed_answers(self):
        for ip in ('127.0.0.1','10.0.0.1','169.254.169.254','::1'):
            with patch.object(custom_api.monitor_transport,'proxy_for',return_value=None), \
                 patch.object(socket,'getaddrinfo',return_value=[t.answer('8.8.8.8'),t.answer(ip)]), \
                 patch.object(socket.socket,'connect',side_effect=AssertionError('no socket allowed')),self.assertRaises(RuntimeError):
                p._api_json(self.recipe())
        self.assertFalse(self.connects)

    def test_pinned(self):
        original=socket.socket.connect
        def local(sock,addr):
            self.assertEqual(addr,('198.18.1.2',443))
            return original(sock,self.origin.server_address)
        with patch.object(custom_api.monitor_transport,'proxy_for',return_value=None), \
             patch.object(socket,'getaddrinfo',return_value=[t.answer('198.18.1.2')]) as dns, \
             patch.object(socket.socket,'connect',local),patch.object(t,'ATOM',b'{"data":[]}'):
            self.assertEqual(p._api_json(self.recipe()),{'data':[]})
        self.assertEqual(dns.call_count,1)
        self.assertEqual(self.hostnames,['gateway.test'])
        self.assertFalse(self.connects)

if __name__=='__main__':
    unittest.main(verbosity=2,defaultTest=['Address','Transport.test_proxy','Transport.test_reject_location',
                                         'Transport.test_reject_mixed_answers','Transport.test_pinned'])

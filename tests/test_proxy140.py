"""Build 140 proxy regressions. All TLS traffic terminates in disposable loopback fixtures."""
import os
from pathlib import Path
import select
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request

RESOURCES = Path(sys.argv.pop(1)).resolve() if len(sys.argv)>1 and Path(sys.argv[1]).is_dir() else None
sys.path.insert(0, str(RESOURCES or Path(__file__).resolve().parents[1] / 'executor'))
import monitor as mon

TOKEN = 'only-a-local-test-value'
ATOM = b'<feed><entry><id>test1</id><title>Local feed item</title></entry></feed>'
SCHEMA = b'{"paths":{"/api/v1/test/feed":{"get":{"summary":"Feed","parameters":[]}}}}'


def read_headers(conn):
    data = bytearray()
    while not data.endswith(b'\r\n\r\n'):
        chunk = conn.recv(1)
        if not chunk or len(data)>65536:
            raise ValueError('missing end of headers')
        data.extend(chunk)
    return bytes(data)


class _Origin(socketserver.BaseRequestHandler):
    def handle(self):
        env = self.server.env
        try:
            with env.origin_tls.wrap_socket(self.request, server_side=True) as tls:
                tls.settimeout(5)
                headers = read_headers(tls)
                size = next((int(row.split(b':')[1]) for row in headers.lower().splitlines()
                             if row.startswith(b'content-length:')), 0)
                body = b''
                while len(body) < size:
                    block = tls.recv(size - len(body))
                    if not block:
                        raise ValueError('missing body')
                    body += block
                env.received.append((headers,body))
                path = headers.split(b' ')[1]
                if path in (b'/redirect', b'/internal', b'/redirect/chat/completions', b'/redirect/models'):
                    destination = b'https://feed.test/rss' if path == b'/redirect' else b'https://192.168.0.1/'
                    tls.sendall(b'HTTP/1.1 302 Found\r\nLocation: '+destination+b'\r\nContent-Length: 0\r\n\r\n')
                else:
                    payload = SCHEMA if path==b'/openapi.json' else ATOM
                    tls.sendall(b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n'%len(payload))
                    tls.sendall(payload)
        except (ssl.SSLError, ConnectionError):
            pass  # The intentionally wrong DNS name must be rejected during the handshake.


class _Proxy(socketserver.BaseRequestHandler):
    def handle(self):
        env = self.server.env
        self.request.settimeout(5)
        try:
            with (env.proxy_tls.wrap_socket(self.request, server_side=True)
                  if self.server.secure else self.request) as downstream:
                env.connects.append(read_headers(downstream))
                with socket.create_connection(env.origin.server_address, timeout=5) as upstream:
                    downstream.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                    while True:
                        ready,_,_ = select.select([downstream,upstream],[],[],5)
                        if not ready:
                            break
                        for sender in ready:
                            block = sender.recv(65536)
                            if not block:
                                return
                            (downstream if sender is upstream else upstream).sendall(block)
        except (ssl.SSLError, ConnectionError):
            pass


def answer(ip):
    return (socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip,443))


class ProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        home = Path(tmp.name)
        cert, key, conf = home/'cert.pem', home/'server.pem', home/'fixture.cnf'
        conf.write_text('[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n'
                        '[dn]\nCN=feed.test\n[ext]\nsubjectAltName=IP:127.0.0.1,DNS:feed.test,'
                        'DNS:youtube.test,DNS:gateway.test\n')
        subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                        '-out',cert,'-keyout',key,'-config',conf],cwd=home,check=True,capture_output=True,
                       env={'PATH':'/usr/bin:/bin','HOME':str(home)})
        cls.cert = cert
        cls.connects, cls.received, cls.hostnames = [], [], []
        cls.origin_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.origin_tls.load_cert_chain(cert,key)
        cls.origin_tls.set_servername_callback(lambda sock, name, context: cls.hostnames.append(name))
        cls.proxy_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.proxy_tls.load_cert_chain(cert,key)
        def server(handler, secure=False):
            s = socketserver.ThreadingTCPServer(('127.0.0.1',0),handler)
            s.daemon_threads = True
            s.env, s.secure = cls,secure
            cls.addClassCleanup(s.server_close)
            threading.Thread(target=s.serve_forever, args=(.05,),daemon=True).start()
            cls.addClassCleanup(s.shutdown)
            return s
        cls.origin = server(_Origin)
        cls.http = 'http://127.0.0.1:%d' % server(_Proxy).server_address[1]
        cls.https = 'https://127.0.0.1:%d' % server(_Proxy,True).server_address[1]

    def setUp(self):
        self.received.clear()
        self.hostnames.clear()
        self.connects.clear()
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        lookup = socket.getaddrinfo
        def only_local(host, *a, **kw):
            if host!='127.0.0.1':
                raise AssertionError('unexpected DNS request: '+str(host))
            return lookup(host,*a,**kw)
        for stub in (patch.dict(os.environ,{'HTTPS_PROXY':self.http},clear=True),
                     patch.object(mon,'_GATEWAY','https://gateway.test'),
                     patch.object(mon,'_YOUTUBE','https://youtube.test/feeds?id='),
                     patch.object(socket,'getaddrinfo',only_local),
                     patch.object(ssl,'_create_default_https_context',lambda **kw:ssl.create_default_context(cafile=self.cert))):
            stub.start()
            self.addCleanup(stub.stop)

    @unittest.skipUnless(RESOURCES, 'pass the extracted candidate Resources directory')
    def test_bundled_interpreter_connect_and_system_module(self):
        runner = RESOURCES/'Python/bin/python3.11'
        self.assertNotIn('Applications',runner.parts)
        code = """
import sys,socket,_scproxy
sys.path.insert(0,sys.argv[1])
import monitor, monitor_transport
lookup=socket.getaddrinfo
def local(host,*args,**kwargs):
    assert host=='127.0.0.1', host
    return lookup(host,*args,**kwargs)
socket.getaddrinfo=local
assert monitor._request('https://youtube.test/redirect',free=True).startswith(b'<feed>')
"""
        for proxy in [self.http,self.https]:
            proc=subprocess.run([runner,'-ISB','-c',code,RESOURCES],text=True,capture_output=True,
                timeout=30,cwd=self.root,env=dict(HOME=str(self.root),TMPDIR=str(self.root),
                PATH='/usr/bin:/bin',SSL_CERT_FILE=str(self.cert),HTTPS_PROXY=proxy))
            self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(self.hostnames,['youtube.test','feed.test']*2)
        self.assertEqual(len(self.connects),4)

    def test_http_connect_env_save_redirect_openapi_and_paid(self):
        url = 'https://youtube.test/redirect'
        self.assertEqual(mon._prepare(mon._FREE[1],dict(query=url),'ch_default')['query'],url)
        self.assertEqual(mon._request(url, free=True), ATOM)
        self.assertEqual(mon._sync(self.root, {})[0]['path'],'/api/v1/test/feed')
        self.assertEqual(mon._request(mon._GATEWAY+'/api/v1/test/feed', key=TOKEN, body=b'{}'),ATOM)
        self.assertEqual(self.hostnames,['youtube.test','feed.test','gateway.test','gateway.test'])
        for host,connect,(request,_) in zip(self.hostnames,self.connects,self.received):
            self.assertTrue(connect.startswith(('CONNECT '+host+':443 HTTP/').encode()))
            self.assertNotIn(TOKEN.encode(),connect)
            self.assertIn(('Host: '+host+'\r\n').encode(),request)
        self.assertEqual(len(self.received),4)
        self.assertTrue(all(TOKEN.encode() not in h for h,_ in self.received[:3]))
        self.assertIn(b'Authorization: Bearer '+TOKEN.encode(),self.received[-1][0])
        self.assertEqual(self.received[-1][1],b'{}')

    def test_https_proxy_nested_tls_and_origin_certificate(self):
        os.environ['HTTPS_PROXY']=self.https
        self.assertEqual(mon._request(mon._GATEWAY+'/api/v1/test/feed',key=TOKEN,body=b'{"title":"abc"}'),ATOM)
        self.assertEqual(self.received[-1][1],b'{"title":"abc"}')
        self.assertNotIn(TOKEN.encode(),self.connects[-1])
        with self.assertRaises(mon._Problem):
            mon._request('https://wrong-host.test/',free=True)
        self.assertEqual(len(self.received),1)
        self.assertEqual(self.hostnames,['gateway.test','wrong-host.test'])

    def test_proxy_auth_header_separate_from_origin_headers(self):
        os.environ['HTTPS_PROXY']=self.http.replace('://','://fixture:local@')
        self.assertEqual(mon._request(mon._GATEWAY+'/api/v1/test/detail',key=TOKEN),ATOM)
        self.assertIn(b'Proxy-Authorization: Basic ',self.connects[0])
        self.assertNotIn(TOKEN.encode(),self.connects[0])
        self.assertNotIn(b'Proxy-Authorization',self.received[0][0])
        self.assertIn(TOKEN.encode(),self.received[0][0])

    def test_system_proxy_and_http_only_variable(self):
        del os.environ['HTTPS_PROXY']
        with patch.object(urllib.request,'getproxies',return_value={'https':self.http}), \
             patch.object(urllib.request,'proxy_bypass',return_value=False):
            self.assertEqual(mon._request('https://feed.test/',free=True),ATOM)
        os.environ['HTTP_PROXY']=self.http
        self.assertEqual(mon._request('https://feed.test/',free=True),ATOM)
        self.assertEqual(len(self.connects),2)

    def test_no_proxy_only_does_not_mask_system_http_proxy(self):
        del os.environ['HTTPS_PROXY']
        os.environ['no_proxy']='elsewhere.test'
        with patch.object(urllib.request,'getproxies_macosx_sysconf',return_value={'https':self.http},create=True), \
             patch.object(urllib.request,'proxy_bypass_macosx_sysconf',return_value=False,create=True):
            self.assertEqual(mon._request('https://feed.test/',free=True),ATOM)
        self.assertEqual(len(self.connects),1)

    def test_no_proxy_and_fake_dns_are_pinned(self):
        for addr,exception in [('198.18.0.25','.test'),('198.19.255.254','feed.test:443')]:
            os.environ['no_proxy']=exception
            with patch.object(socket,'getaddrinfo',return_value=[answer(addr)]) as lookup, \
                 patch.object(socket.socket,'connect',side_effect=TimeoutError()) as dial:
                self.assertRaises(mon._Problem,mon._request,'https://feed.test/rss',free=True)
                self.assertEqual(lookup.call_count,1)
                dial.assert_called_once_with((addr,443))
        with patch.object(urllib.request,'getproxies',return_value={}), \
             patch.object(socket,'getaddrinfo',return_value=[answer('198.18.0.25')]):
            saved=mon._prepare(mon._FREE[1],dict(query='https://feed.test/rss'),'ch_default')
            self.assertEqual(saved['query'],'https://feed.test/rss')
        self.assertFalse(self.connects)

    def test_literal_and_redirect_guards_before_tunnel(self):
        for host in ('localhost','a.localhost','x.internal','y.local','127.0.0.1','127.1','[::1]',
                     '[fe80::1]','[fc00::2]','[::ffff:10.2.3.4]','172.16.0.1','192.168.23.1',
                     '169.254.169.254','100.64.0.1','198.18.0.25','198.19.255.254','10.0.0.1','feed.test:8443'):
            with self.assertRaises(mon._Problem,msg=host):
                mon._request('https://'+host+'/',free=True)
        self.assertRaises(mon._Problem,mon._request,'http://feed.test/',free=True)
        self.assertRaises(mon._Problem,mon._request,'https://feed.test/',key=TOKEN)
        self.assertRaises(mon._Problem,mon._request,'https://feed.test/',free=True,key=TOKEN)
        self.assertFalse(self.connects)
        self.assertRaises(mon._Problem,mon._request,'https://feed.test/internal',free=True)
        self.assertRaises(mon._Problem,mon._request,mon._GATEWAY+'/redirect',key=TOKEN)
        self.assertEqual(len(self.connects),2)
        with patch.object(urllib.request,'getproxies',return_value={}):
            for ip in ('10.0.0.1','127.0.0.1','169.254.169.254','100.64.0.1','::1','fd00::99'):
                with patch.object(socket,'getaddrinfo',return_value=[answer('198.18.0.2'),answer(ip)]):
                    self.assertRaises(mon._Problem,mon._resolve,'https://feed.test/rss')

    def test_free_only_does_not_lease_or_charge_paid_source(self):
        def call(action,**kw):
            return mon.execute(self.root,dict(action=action,**kw))
        call('save',source=dict(routeId='bilibili.search',query='abc',enabled=True))
        call('save',source=dict(routeId='youtube.rss',query='UC_x5XG1OV2P6uZZ5FSM9Ttw',enabled=True))
        status=call('poll',freeOnly=True,force=True)
        paid,free=status['sources']
        self.assertEqual((paid['lastCheckedAt'],paid['nextCheckAt'],status['dailyUsed']),(0,0,0))
        self.assertGreater(free['lastCheckedAt'],0)
        self.assertEqual(self.hostnames,['youtube.test'])
        self.assertEqual(status['today'],1)


if __name__=='__main__':
    unittest.main(verbosity=2)

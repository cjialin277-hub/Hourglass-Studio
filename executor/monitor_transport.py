"""HTTP CONNECT via a user-configured proxy. The request remains end-to-end HTTPS."""
import base64
import http.client
import io
import ssl
import urllib.request
from urllib.parse import unquote, urlsplit


class Proxy:
    def __init__(self, spec):
        if not isinstance(spec, str) or any(ord(c) < 33 for c in spec) or '\\' in spec:
            raise ValueError()
        url = urlsplit(spec if '://' in spec else 'http://' + spec)
        if (url.scheme not in ('http', 'https') or not url.hostname or url.path not in ('', '/')
                or url.query or url.fragment or url.port == 0):
            raise ValueError()
        self.secure = url.scheme == 'https'
        self.host = url.hostname.encode('idna').decode('ascii')
        self.port = url.port or (443 if self.secure else 80)
        self.headers = {}
        if url.username is not None:
            pair = unquote(url.username) + ':' + unquote(url.password or '')
            self.headers['Proxy-Authorization'] = 'Basic ' + base64.b64encode(pair.encode()).decode('ascii')

    def connection(self, host, port, timeout):
        cls = _SecureProxyConnection if self.secure else http.client.HTTPSConnection
        conn = cls(self.host, self.port, timeout=timeout)
        authority = ('[' + host + ']' if ':' in host else host) + ':' + str(port)
        # Do not include origin headers (especially the provider token) in CONNECT.
        conn.set_tunnel(host, port, headers={'Host': authority, **self.headers})
        return conn


def proxy_for(host, port):
    settings = urllib.request.getproxies()
    # On macOS, even just NO_PROXY can hide all SystemConfiguration proxies.
    bypass = urllib.request.proxy_bypass
    if settings and not (settings.get('https') or settings.get('http')):
        system = getattr(urllib.request, 'getproxies_macosx_sysconf', None)
        if system:
            settings = {**system(), **settings}
            bypass = urllib.request.proxy_bypass_macosx_sysconf
    spec = settings.get('https') or settings.get('http')
    if not spec:
        return None
    authority = ('[' + host + ']' if ':' in host else host) + ':' + str(port)
    if urllib.request.proxy_bypass_environment(authority, settings) or bypass(host):
        return None
    return Proxy(spec)


class _SecureProxyConnection(http.client.HTTPSConnection):
    """An https:// proxy needs TLS *before* CONNECT as well as inside the tunnel."""
    def connect(self):
        self.sock = self._create_connection((self.host, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)
        self._tunnel()
        self.sock = _TunnelTLS(self.sock, self._context, self._tunnel_host)

    def close(self):
        if isinstance(self.sock, _TunnelTLS):
            # For Connection: close, HTTPConnection gives ownership to the response
            # before the caller reads its body. The BufferedReader closes the stream.
            self.sock = None
        super().close()


class _TunnelTLS(io.RawIOBase):
    """Single-response blocking TLS stream over the proxy's SSL socket."""
    def __init__(self, transport, context, host):
        self.transport = transport
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context.wrap_bio(self.incoming, self.outgoing, server_hostname=host)
        self._run(self.tls.do_handshake)

    def _flush(self):
        while self.outgoing.pending:
            self.transport.sendall(self.outgoing.read())

    def _run(self, fn, *args):
        while True:
            try:
                result = fn(*args)
            except ssl.SSLWantReadError:
                self._flush()
                data = self.transport.recv(65536)
                if data:
                    self.incoming.write(data)
                else:
                    self.incoming.write_eof()
            else:
                self._flush()
                return result

    def sendall(self, data):
        data = memoryview(data)
        while data:
            data = data[self._run(self.tls.write, data):]

    def readable(self):
        return True

    def readinto(self, buffer):
        return self._run(self.tls.read, len(buffer), buffer)

    def makefile(self, mode):
        return io.BufferedReader(self)

    def close(self):
        if not self.closed:
            self.transport.close()
            super().close()

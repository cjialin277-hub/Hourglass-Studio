"""Public OpenAI-compatible endpoints. Authentication is scoped to one canonical base."""
import http.client
import ipaddress
import os
import re
import socket
import time
from urllib.parse import urlsplit
import urllib.request

import monitor_transport


def _public(ip, *, resolved=False):
    # Mirror monitor's narrowly scoped DNS-only TUN exception. No literal fake IPs.
    if resolved and ip in ipaddress.ip_network('198.18.0.0/15'):
        return True
    if not ip.is_global or ip.is_reserved or ip.is_multicast or ip.is_link_local or ip.is_loopback:
        return False
    if ip.version==6:
        return ip in ipaddress.ip_network('2000::/3') and not any(ip in ipaddress.ip_network(cidr)
            for cidr in ('2001::/23','2001:db8::/32','2002::/16','3fff::/16'))
    return not any(ip in ipaddress.ip_network(cidr) for cidr in ('192.0.0.0/24','192.88.99.0/24'))


def canonical(raw, builtins):
    if not isinstance(raw,str):
        raise ValueError()
    base=raw.strip(' ').rstrip('/')
    if len(base)>180 or not re.fullmatch(r'https?://[a-zA-Z0-9.\-:\[\]]+(?:/[a-zA-Z0-9._~:/+,=\-]*)?',base):
        raise ValueError()
    u=urlsplit(base)
    host=u.hostname or ''
    port=u.port
    name='['+host+']' if ':' in host else host
    if (not host or port==0 or u.netloc.lower()!=name+(':'+str(port) if port else '')
            or '//' in u.path or set(u.path.split('/')) & {'.','..'}):
        raise ValueError()
    if u.scheme=='http' and host=='127.0.0.1' and port and os.getenv('ORYN_TEST_LOOPBACK')=='1':
        return base
    if u.scheme!='https':
        raise ValueError()
    normalized='https://'+name+(':'+str(port) if port and port!=443 else '')+u.path
    if normalized in builtins:
        return normalized
    # Reserve native endpoints even if a hand-edited recipe changes the path or port.
    reserved={urlsplit(v).hostname for v in builtins}|{'api.elevenlabs.io','api.us.elevenlabs.io','api.tikhub.io'}
    if any(host==v or host.startswith(v+'.') for v in reserved):
        raise ValueError()
    try:
        ip=ipaddress.ip_address(host)
    except ValueError:
        labels=host.split('.')
        if (len(labels)<2 or not labels[-1][:1].isalpha()
                or labels[-1] in ('local','internal','localhost','invalid')
                or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in labels)):
            raise ValueError() from None
        try:
            socket.inet_aton(host)
        except OSError:
            pass
        else:
            raise ValueError()
    else:
        if not _public(ip):
            raise ValueError()
    return normalized


class PublicHTTPS(urllib.request.ProxyHandler):
    """Use CONNECT through the selected system proxy, or pin all validated DNS answers."""
    def __init__(self):
        self.proxies={}

    def https_open(self,request):
        url=urlsplit(request.full_url)
        host,port=url.hostname,url.port or 443
        proxy=monitor_transport.proxy_for(host,port)
        def connect(_authority,timeout,**kw):
            if proxy:
                return proxy.connection(host,port,timeout)
            answers=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
            if not answers or any(not _public(ipaddress.ip_address(row[4][0]),resolved=True) for row in answers):
                raise ValueError('自定义接口解析到本地或保留地址')
            deadline=time.monotonic()+timeout
            def pinned(address,timeout,source_address=None):
                for family,kind,proto,_,addr in answers:
                    sock=socket.socket(family,kind,proto)
                    try:
                        sock.settimeout(max(.1,deadline-time.monotonic()))
                        sock.connect(addr)
                        return sock
                    except OSError:
                        sock.close()
                raise TimeoutError()
            conn=http.client.HTTPSConnection(host,port,timeout=timeout)
            conn._create_connection=pinned
            return conn
        return urllib.request.HTTPSHandler().do_open(connect,request)

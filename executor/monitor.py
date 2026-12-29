"""Read-only source catalog and subscription polling. No platform-specific production paths."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import email.utils
import fcntl
import hashlib
from html import unescape
import http.client
import ipaddress
from itertools import islice
import json
import math
import os
from pathlib import Path
import re
import socket
import tempfile
import time
from urllib.parse import quote, urlencode, urljoin, urlsplit
import uuid
import xml.etree.ElementTree as ET

import pipeline
import monitor_transport
from conductor import atomic, topic_key

_GATEWAY = 'https://api.tikhub.io'
_CATALOG = Path(__file__).with_name('tikhub_catalog.json')
_LIMIT = 2 * 1024 * 1024
_TIMEOUT = 10
_YOUTUBE = 'https://www.youtube.com/feeds/videos.xml?channel_id='
_FREE = [
    dict(routeId='youtube.rss', provider='free_rss', group='免费', platform='youtube', platformLabel='YouTube',
         mode='account', modeLabel='频道订阅', placeholder='UC 开头的频道 ID 或 /channel/ 频道链接',
         queryParam='channel_id', method='GET', extra={}, mapping={}),
    dict(routeId='rss.atom', provider='free_rss', group='免费', platform='rss', platformLabel='RSS / Atom / JSON Feed',
         mode='account', modeLabel='订阅地址', placeholder='https://…', queryParam='url',
         method='GET', extra={}, mapping={})
]
_SENSITIVE = re.compile(r'(?i)^(?:_?api[_-]?key|authorization|cookie|set-cookie|access[_-]?token|'
                        r'password|secret|bearer|credentials|headers?|_?tikhubkey)$')
_ID = re.compile(r'[a-zA-Z0-9_-]{1,128}')
_PATH = re.compile(r'/api/v1/[a-zA-Z0-9_/-]{2,160}')
_PARAM = re.compile(r'[A-Za-z_][a-zA-Z0-9_.-]{0,90}')
_WRITE = re.compile(r'(?i)(?:^|/)(?:publish|upload|send|delete|modify|update|insert|create|login|'
                    r'follow|unfollow|like|repost|share|submit|write|register|payment|pay|order|bind|'
                    r'encrypt|decrypt|sign|generate|add|remove|download)(?:_|/|$)|'
                    r'(?:^|[/_-])(?:upload|send|increase|delete|revoke|publish_video|post_video|'
                    r'post_comment_message|login|register|authorize|unpublish|unfollow|reset|'
                    r'redirect_download)(?:[/_-]|$)')


class _Problem(ValueError):
    """Safe to show in UI. Network/decoder exception strings never reach a source or job."""
    def __init__(self, text, transient=False, wait=0):
        super().__init__(text)
        self.transient = transient
        self.wait = wait


def _line(value, size=512):
    return ' '.join(str(value or '').split())[:size]


def _integer(n, lo, hi):
    if type(n) is not int or not lo <= n <= hi:
        raise ValueError('请填写 %d 至 %d 的整数' % (lo, hi))
    return n


def _workspace(root, channel='ch_default'):
    if not isinstance(channel, str) or not _ID.fullmatch(channel):
        raise ValueError('频道编号无效')
    root = pipeline.workspace(root)
    folder = pipeline._safe(root / 'Monitor')
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


@contextmanager
def _locked(folder, name='.monitor.lock'):
    # Never keep a lock while resolving DNS, polling a server or parsing media.
    lock = pipeline._safe(folder / name)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _read(path, default):
    if not pipeline._safe(path).is_file():
        return default
    try:
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except (ValueError, RecursionError) as error:
        raise ValueError('监控配置损坏，请检查 ' + path.name) from error


def _state(folder):
    data = _read(folder / 'sources.json', dict(schema=1, sources=[]))
    today = time.strftime('%Y-%m-%d')
    if data.get('usageDay') != today:
        data.update(usageDay=today, dailyUsed=0, channelUsed={})
    data.setdefault('dailyCap', 50)
    data.setdefault('channelCaps', {})
    data.setdefault('dailyUsed', 0)
    data.setdefault('channelUsed', {})
    return data


def _items(folder):
    return _read(folder / 'items.json', {'items': []})['items']


def _store(folder, state):
    atomic(pipeline._safe(folder / 'sources.json'), state)


def _params(obj):
    if not isinstance(obj, dict) or len(json.dumps(obj, allow_nan=False)) > 16384:
        raise ValueError('额外参数须为小型 JSON 对象')
    def check(x, depth):
        if depth > 6:
            raise ValueError('额外参数嵌套过深')
        if isinstance(x, dict):
            for name, v in x.items():
                if not _PARAM.fullmatch(name) or _SENSITIVE.fullmatch(name):
                    raise ValueError('参数名无效，禁止在源配置中存储凭据')
                check(v, depth + 1)
        elif isinstance(x, list):
            for v in x:
                check(v, depth + 1)
    check(obj, 0)
    return obj


def _guard(path, method):
    if (not isinstance(path, str) or not _PATH.fullmatch(path) or '//' in path or _WRITE.search(path)
            or len(path.strip('/').split('/')) < 4 or method not in ('GET', 'POST')):
        raise ValueError('只允许 TikHub /api/v1/ 下的只读查询接口')


def _route(raw, builtin=False):
    if not isinstance(raw, dict):
        raise ValueError('接口格式无效')
    method = raw.get('method', 'GET').upper()
    path = raw.get('path')
    _guard(path, method)
    platform = raw.get('platform') or path.split('/')[3]
    rid = raw.get('routeId', '')
    param = raw.get('queryParam') or ''
    if (not _ID.fullmatch(platform) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', rid)
            or (param and (not _PARAM.fullmatch(param) or _SENSITIVE.fullmatch(param)))):
        raise ValueError('平台、路由编号或查询参数名无效')
    mode = raw.get('mode') or 'search'
    if mode not in ('account', 'search', 'trend', 'detail'):
        raise ValueError('接口模式无效')
    regex = raw.get('urlExtractRegex') or ''
    if regex:
        try:
            if len(regex) > 320 or not re.compile(regex).groups:
                raise ValueError('链接提取规则缺少捕获组')
        except re.error as e:
            raise ValueError('链接提取规则无效') from e
    mapping = raw.get('mapping') or {}
    if not isinstance(mapping, dict):
        raise ValueError('字段映射须为 JSON 对象')
    for k, values in mapping.items():
        if k == 'urlTemplate' and (values is None or isinstance(values, str)):
            continue
        if not isinstance(values, list) or len(values) > 64 or not all(
                isinstance(v, str) and len(v) <= 240 for v in values):
            raise ValueError('字段路径须为字符串数组')
    route = dict(raw) if builtin else {}
    route.update(routeId=rid, platform=platform, platformLabel=_line(raw.get('platformLabel') or platform, 80),
                 group=raw.get('group', '海外') if builtin else '自定义',
                 mode=mode, modeLabel=_line(raw.get('modeLabel') or mode, 80),
                 provider='tikhub', path=path, method=method, queryParam=param,
                 placeholder=_line(raw.get('placeholder') or param, 256), urlExtractRegex=regex or None,
                 extra=_params(raw.get('extra') or {}), mapping=mapping)
    if raw.get('queryTemplate'):
        route['queryTemplate'] = _line(raw['queryTemplate'], 512)
    return route


def routes(root):
    folder = _workspace(root)
    catalog = _read(_CATALOG, {'routes': []})
    result = list(_FREE) + [_route(x, True) for x in catalog['routes']]
    ids = {r['routeId'] for r in result}
    try:
        custom = _read(folder / 'custom_routes.json', {}).get('routes', [])
    except ValueError:
        custom = []  # Keep built-ins available, but never overwrite an unreadable custom file.
    for raw in custom if isinstance(custom, list) else []:
        try:
            item = _route(raw)
        except (ValueError, TypeError, AttributeError, RecursionError):
            continue  # A damaged hand-edited entry cannot take other channels offline.
        if item['routeId'] not in ids:
            result.append(item)
            ids.add(item['routeId'])
    return result


_TUN_RANGE = ipaddress.ip_network('198.18.0.0/15')


def _check_ip(ip, *, fake_dns=False, test=False):
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if (test and ip.is_loopback) or (fake_dns and ip in _TUN_RANGE):
        return
    if (test or not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
            or ip.is_loopback or ip.is_unspecified or ip.is_private
            or (ip.version == 6 and (ip.sixtofour or ip.teredo or ip.is_site_local))):
        raise _Problem('订阅地址须为公开网络，已拒绝本地或保留地址')


def _resolve(url):
    """Validate every hop. A proxy resolves the public hostname, direct DNS is pinned."""
    if not isinstance(url, str) or not url or len(url) > 4096 or any(ord(c) < 33 for c in url) or '\\' in url:
        raise _Problem('订阅链接格式不正确')
    try:
        u = urlsplit(url)
        host = (u.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
        port = u.port if u.port is not None else 443
    except (ValueError, UnicodeError) as e:
        raise _Problem('订阅主机或端口无效') from e
    test = os.getenv('ORYN_TEST_LOOPBACK') == '1' and host in ('127.0.0.1', '::1', 'localhost')
    if (not host or '%' in host or u.username is not None or u.password is not None
            or host in ('internal', 'local') or host.endswith(('.local', '.internal', '.localhost'))
            or (not test and (u.scheme != 'https' or port != 443))
            or (test and u.scheme not in ('https', 'http'))):
        raise _Problem('仅允许公开 HTTPS 443 订阅地址')
    # Check literals before selecting a proxy, including numeric IPv4 shorthand.
    literal = None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            literal = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            if not test and ('.' not in host or not re.fullmatch(r'[a-z0-9_-]+(?:[.][a-z0-9_-]+)+', host)):
                raise _Problem('仅允许公开 HTTPS 443 订阅地址')
    if literal is not None:
        _check_ip(literal, test=test)
    if not test:
        try:
            proxy = monitor_transport.proxy_for(host, port)
        except (OSError, ValueError, UnicodeError):
            raise _Problem('系统代理地址无效，请检查 HTTP 或 HTTPS 代理设置') from None
        if proxy:
            return u, host, port, proxy
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise _Problem('订阅主机解析失败', True) from error
    if not answers:
        raise _Problem('订阅主机无可用地址', True)
    for _, _, _, _, addr in answers:
        _check_ip(ipaddress.ip_address(addr[0]), fake_dns=not test and literal is None, test=test)
    return u, host, port, answers


def _timestamp(value):
    try:
        n = float(value)
        if math.isfinite(n):
            return int(n / 1000 if n > 10**11 else n)
    except (ValueError, TypeError, OverflowError):
        pass
    for parse in (datetime.fromisoformat, email.utils.parsedate_to_datetime):
        try:
            return int(parse(str(value).replace('Z', '+00:00')).timestamp())
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    return 0


def _retry(value):
    if not value:
        return 0
    try:
        n = math.ceil(float(value))
    except (ValueError, OverflowError):
        n = _timestamp(value) - int(time.time())
    return max(0, n)


def _request(url, *, free=False, key='', body=None, limit=_LIMIT):
    # http.client, unlike urlopen, cannot follow an authenticated redirect.
    for hop in range(3):
        if not free and not url.startswith(_GATEWAY + '/'):
            raise _Problem('禁止跨域认证请求')
        u, host, port, answers = _resolve(url)
        target = quote(u.path or '/', safe='/%!$&()*+,;=:@-._~')
        if u.query:
            target += '?' + quote(u.query, safe='/%!$&()*+,;=:@-._~?')
        deadline = time.monotonic() + _TIMEOUT
        if isinstance(answers, monitor_transport.Proxy):
            conn = answers.connection(host, port, _TIMEOUT)
        else:
            conn_type = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
            conn = conn_type(host, port, timeout=_TIMEOUT)
            def pinned(address, timeout, source_address=None):
                for family, typ, proto, _, sockaddr in answers:
                    sock = socket.socket(family, typ, proto)
                    try:
                        sock.settimeout(max(.1, deadline - time.monotonic()))
                        sock.connect(sockaddr)
                        return sock
                    except OSError:
                        sock.close()
                raise TimeoutError()
            conn._create_connection = pinned
        headers = {'User-Agent': 'Oryn-RSS/2.1', 'Accept-Encoding': 'identity'}
        if key:
            if free:
                raise _Problem('免费源禁止使用密钥')
            headers['Authorization'] = 'Bearer ' + key
        if body is not None:
            headers['Content-Type'] = 'application/json'
        try:
            conn.request('POST' if body is not None else 'GET', target, body=body, headers=headers)
            with conn.getresponse() as reply:
                if reply.status in (301, 302, 303, 307, 308):
                    if free and hop < 2 and reply.getheader('Location'):
                        url = urljoin(url, reply.getheader('Location'))
                        continue
                    raise _Problem('禁止认证重定向或订阅跳转过多')
                if not 200 <= reply.status < 300:
                    raise _Problem('来源返回 HTTP %d' % reply.status,
                                   reply.status in (408, 425, 429) or reply.status >= 500,
                                   _retry(reply.getheader('Retry-After')))
                data = bytearray()
                while len(data) <= limit:
                    if time.monotonic() > deadline:
                        raise TimeoutError()
                    chunk = reply.read1(min(65536, limit + 1 - len(data)))
                    if not chunk:
                        return bytes(data)
                    data.extend(chunk)
                raise _Problem('订阅响应超过大小限制')
        except (http.client.HTTPException, OSError) as e:
            raise _Problem('来源超时或网络异常', True) from e
        finally:
            conn.close()


def _youtube(query):
    if re.fullmatch(r'UC[a-zA-Z0-9_-]{22}', query):
        return query
    u = urlsplit(query if '://' in query else 'https://' + query)
    match = re.fullmatch(r'/channel/(UC[a-zA-Z0-9_-]{22})(?:/.*)?', u.path)
    if u.hostname in ('www.youtube.com', 'm.youtube.com', 'youtube.com') and match:
        return match[1]
    raise ValueError('请填写 UC 开头的频道 ID 或 /channel/ 频道网址')


def _plain(value, size=1600):
    return _line(unescape(re.sub(r'<[^<>]{1,1000}>', ' ', str(value or '')[:8192])), size)


def _public_link(value):
    # Reference links are display-only. Do not pass active URLs with user info to the UI.
    try:
        u = urlsplit(str(value))
        if u.scheme in ('http', 'https') and u.hostname and u.username is None:
            return _line(value, 2048)
    except ValueError:
        pass
    return ''


def _feed(data):
    if len(data) > _LIMIT:
        raise _Problem('订阅响应超过 2 MB')
    # Decode once and give ElementTree Unicode, so a UTF-16 payload cannot hide entity declarations.
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = data.decode('utf-16')
    else:
        text = data.decode('utf-8-sig')
    if text.lstrip().startswith('{'):
        obj = json.loads(text)
        for item in obj.get('items', []):
            if not isinstance(item, dict):
                continue
            author = next(iter(item.get('authors') or []), None) or item.get('author') or {}
            yield dict(id=item.get('id') or item.get('url'), title=item.get('title'),
                       summary=item.get('summary') or item.get('content_text') or item.get('content_html'),
                       author=author.get('name') if isinstance(author, dict) else author,
                       url=item.get('url'), publishedAt=item.get('date_published') or item.get('date_modified'))
        return
    if '\0' in text or re.search(r'<!\s*(?:DOCTYPE|ENTITY)', text, flags=re.I):
        raise _Problem('订阅 XML 中不允许 DTD 和实体')
    doc = ET.fromstring(text)
    def local(e):
        return e.tag.rsplit('}', 1)[-1]
    if local(doc) not in ('feed', 'rss', 'RDF'):
        raise _Problem('需要 RSS、Atom 或 JSON Feed')
    for node in doc.iter():
        if local(node) not in ('entry', 'item'):
            continue
        fields = {}
        href = ''
        for e in node.iter():
            tag = local(e)
            if tag in ('title', 'id', 'guid', 'videoId', 'published', 'updated', 'pubDate',
                       'author', 'creator', 'name', 'description', 'encoded', 'summary', 'content', 'link'):
                fields.setdefault(tag, ''.join(e.itertext())[:8192])
            if tag == 'link' and e.get('rel', 'alternate') == 'alternate':
                href = e.get('href') or href
        def pick(*keys):
            return next((fields[k] for k in keys if fields.get(k)), '')
        link = href or pick('link')
        yield dict(id=pick('videoId', 'guid', 'id') or link, title=pick('title'),
                   summary=pick('description', 'summary', 'encoded', 'content'),
                   author=pick('name', 'creator', 'author'), url=link,
                   publishedAt=pick('published', 'pubDate', 'updated'))


def _path(obj, path):
    nodes = [obj]
    for key in path.replace('[]', '').split('.'):
        if key in ('', '*', '$'):
            continue
        next_nodes = []
        for node in nodes:
            if isinstance(node, list) and key.isdigit():
                if int(key) < len(node):
                    next_nodes.append(node[int(key)])
                continue
            for row in node if isinstance(node, list) else (node,):
                if isinstance(row, dict) and key in row:
                    next_nodes.append(row[key])
        nodes = next_nodes
    return nodes


def _fields(obj, keys):
    for key in keys:
        for value in _path(obj, key):
            if isinstance(value, (str, float, int)) and not isinstance(value, bool) and str(value).strip():
                return value
    return ''


def _walk(root):
    todo = [root]
    while todo:
        node = todo.pop()
        if isinstance(node, dict):
            yield node
            todo.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            todo.extend(reversed(node))


class UniversalItemExtractor:
    """Try a route's explicit paths, then inspect newly named arrays in document order."""
    aliases = dict(
        idKeys='id video_id videoId aweme_id note_id bvid aid tweet_id shortcode post_id item_id thread_id '
               'postId itemId id_str mid content_id pk uri code',
        titleKeys='title display_title headline name word hot_word keyword query topic search_word trend_name',
        bodyKeys='desc description caption caption.text full_text text content raw_text summary body selftext '
                 'note_card.desc snippet.description legacy.full_text',
        authorKeys='author.name author.nickname author.unique_id author user.name user.nickname user.username '
                   'owner.name nickname author_name channelTitle',
        timeKeys='publishedAt published_at create_time created_at created_utc created time timestamp pubdate '
                 'taken_at date published',
        statsKeys='stats views play play_count view_count statistics.play_count stat.view likes like_count score',
        urlKeys='url link web_url share_url permalink')

    def __init__(self, route):
        self.mapping = route.get('mapping') or {}
        self.mode = route.get('mode')
        self.keys = {k: (self.mapping.get(k) or []) + aliases.split() for k, aliases in self.aliases.items()}

    def _item(self, row, mapped=False):
        def get(name):
            return _fields(row, self.keys[name + 'Keys'])
        uid = get('id')
        title = get('title')
        summary = get('body')
        if not title and not summary:
            return
        if not uid and not mapped and self.mode != 'trend':
            return
        if not summary and title == row.get('name') and 'title' not in row and (not mapped or self.mode != 'trend'):
            return  # Nested user profiles are not works.
        url = _line(get('url'), 2048)
        if uid and self.mapping.get('urlTemplate'):
            url = self.mapping['urlTemplate'].replace('{id}', quote(str(uid), safe=''))
        return dict(id=uid, title=title or _plain(summary, 60), summary=summary,
                    author=get('author'), publishedAt=get('time'), stats=get('stats'), url=url)

    def extract(self, doc):
        for path in self.mapping.get('listPaths', []):
            valid = []
            for part in _path(doc, path):
                for row in part if isinstance(part, list) else (part,):
                    if isinstance(row, dict):
                        item = self._item(row, isinstance(part, list) or '[]' in path)
                        if item:
                            valid.append(item)
                            if len(valid) == 500:
                                return valid
            if valid:
                return valid
        root = doc.get('data', doc) if isinstance(doc, dict) else doc
        found = (item for row in _walk(root) if (item := self._item(row)))
        return list(islice(found, 500))


def _sync(folder, q):
    cache = pipeline._safe(folder / 'openapi.json')
    if q.get('cached') is True:
        doc = _read(cache, {})
    else:
        doc = json.loads(_request(_GATEWAY + '/openapi.json', limit=12 * 1024 * 1024))
        if not isinstance(doc, dict) or not isinstance(doc.get('paths'), dict) or not doc['paths']:
            raise _Problem('无效的接口目录，原缓存已保留')
        atomic(cache, doc)
    result = []
    query = _line(q.get('query')).casefold()
    for path, verbs in doc.get('paths', {}).items():
        for verb, info in verbs.items():
            try:
                _guard(path, verb.upper())
                name = _line(info.get('summary') or path.rsplit('/', 1)[1], 120)
                if query and query not in (path + ' ' + name).casefold():
                    continue
                platform = path.split('/')[3]
                params = [p for p in info.get('parameters', []) if p.get('in') == 'query']
                schema = info.get('requestBody', {}).get('content', {}).get('application/json', {}).get('schema', {})
                if '$ref' in schema:
                    schema = doc.get('components', {}).get('schemas', {}).get(schema['$ref'].split('/')[-1], {})
                for k in schema.get('properties', {}):
                    params.append(dict(name=k, required=k in schema.get('required', [])))
                params = [p['name'] for p in sorted(params, key=lambda p: not p.get('required'))
                          if not _SENSITIVE.fullmatch(p['name'])]
                main = params[0] if params else ''
                mode = 'detail' if 'detail' in path else 'search' if main else 'trend'
                rid = 'sync.' + platform + '.' + hashlib.sha256((verb + path).encode()).hexdigest()[:12]
                result.append(_route(dict(routeId=rid, mode=mode, platform=platform, method=verb.upper(),
                                          path=path, queryParam=main, placeholder=', '.join(params),
                                          modeLabel=name, platformLabel=platform)))
            except (ValueError, KeyError, AttributeError, TypeError):
                continue
    return result


def _charge(folder, channel, rid):
    with _locked(folder):
        state = _state(folder)
        if state.get('cooldowns', {}).get(rid, 0) > time.time():
            raise _Problem('接口冷却中，请稍后重试')
        used = state['channelUsed'].get(channel, 0)
        if state['dailyUsed'] >= state['dailyCap'] or used >= state['channelCaps'].get(channel, 50):
            raise _Problem('今日 TikHub 预算已用尽')
        state['channelUsed'][channel] = used + 1
        state['dailyUsed'] += 1
        _store(folder, state)  # Persist before opening a socket, also across worker crashes.


def _fetch(folder, channel, key, route, raw, overrides=None):
    import route_adapter
    if not isinstance(key, str) or not re.fullmatch(r'[!-~]{1,4096}', key):
        raise _Problem('请在设置中保存 TikHub 密钥')
    def call(descriptor, value, more=None):
        path = descriptor['path']
        method = descriptor.get('method', 'GET')
        _guard(path, method)
        params = dict(descriptor.get('extra') or {})
        params.update(more or {})
        param = descriptor.get('queryParam')
        if param:
            if not value and param not in params:
                raise _Problem('请填写查询参数')
            if value:
                params[param] = value
        _params(params)
        url = _GATEWAY + path
        body = None
        if method == 'GET':
            if params:
                url += '?' + urlencode(params, doseq=True)
        else:
            body = json.dumps(params, ensure_ascii=False).encode()
        _charge(folder, channel, path)
        try:
            response = _request(url, key=key, body=body, limit=8 * 1024 * 1024)
            if len(key) >= 8 and key.encode() in response:
                raise _Problem('服务返回了敏感字段，响应已丢弃')
            doc = json.loads(response)
            if not isinstance(doc, (dict, list)):
                raise _Problem('接口未返回有效数据')
            code = str(doc.get('code', 200)) if isinstance(doc, dict) else '200'
            if code.isdigit() and int(code) >= 400:
                raise _Problem('接口返回错误 ' + code[:8], int(code) in (408, 429) or int(code) >= 500)
            return doc
        except _Problem as e:
            if e.wait:
                with _locked(folder):
                    state = _state(folder)
                    state.setdefault('cooldowns', {})[path] = int(time.time()) + e.wait
                    _store(folder, state)
            raise
    value = route_adapter.resolve(route, raw, call)
    return call(route, value, overrides)


def _number(value):
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*([kKmMbBwW万亿]?)\+?', str(value).replace(',', ''))
    if m:
        factor = {'k': 1000, 'w': 10000, '万': 10000, 'm': 1000000, 'b': 10**9, '亿': 10**8}
        n = float(m[1]) * factor.get(m[2].lower(), 1)
        if n < 10**16:
            return int(n)


def detail(root, channel_id, key, route_id, external_id):
    folder = _workspace(root, channel_id)
    route = next((r for r in routes(root) if r['routeId'] == route_id and r['mode'] == 'detail'), None)
    if not route or not _line(external_id):
        raise ValueError('请选择统计查询接口并提供作品 ID')
    doc = _fetch(folder, channel_id, key, route, _line(external_id, 2048))
    fields = dict(views='views play play_count view_count viewCount playCount read_count read_num view '
                        'video_view_count video_play_count views_count impression_count',
                  likes='likes like_count likeCount digg_count diggCount favorite_count liked_count '
                        'like_num attitude_count attitudes_count upvote_count ups score',
                  comments='comments comment_count commentCount comments_count reply_count comment_num num_comments',
                  shares='shares share_count shareCount retweet_count repost_count reposts_count share_num')
    result = {}
    root_data = doc.get('data', doc) if isinstance(doc, dict) else doc
    for row in _walk(root_data):
        for name, aliases in fields.items():
            if name not in result:
                value = _number(_fields(row, aliases.split()))
                if value is not None:
                    result[name] = value
        if len(result) == len(fields):
            break
    if not result:
        raise ValueError('该接口没有提供可用的公开指标')
    if result.get('views') and set(result) - {'views'}:
        result['engagementRate'] = min(1., sum(result.get(k, 0) for k in ('likes', 'comments', 'shares')) /
                                       result['views'])
    return result


def _prepare(route, raw, channel):
    if not route or route['mode'] == 'detail':
        raise ValueError('请先选择监控源接口')
    query = _line(raw.get('query'), 2048)
    if route.get('queryParam') and not query and route['queryParam'] not in route.get('extra', {}):
        raise ValueError('请填写监控关键词、ID 或地址')
    if route['routeId'] == 'youtube.rss':
        query = _youtube(query)
    elif route['routeId'] == 'rss.atom':
        _resolve(query)
    else:
        import route_adapter
        route_adapter.normalize(route, query)
    def keywords(k):
        words = raw.get(k, [])
        if not isinstance(words, list) or len(words) > 100 or not all(isinstance(w, str) for w in words):
            raise ValueError('关键词须为最多 100 项的列表')
        return list(dict.fromkeys(_line(w, 128) for w in words if _line(w)))
    return dict(id=raw.get('id') or 'src_' + uuid.uuid4().hex, channelId=channel,
                provider=route['provider'], routeId=route['routeId'], platform=route['platform'], query=query,
                label=_line(raw.get('label') or route['platformLabel'], 100),
                enabled=raw.get('enabled', True) is True, autoEnqueue=raw.get('autoEnqueue', True) is True,
                intervalMinutes=_integer(raw.get('intervalMinutes', 30), 1, 10080),
                includeKeywords=keywords('includeKeywords'), excludeKeywords=keywords('excludeKeywords'),
                extraOverrides=_params(raw.get('extraOverrides') or {}))


def _pool_path(folder, channel):
    return pipeline._safe(folder.parent / ('Topics.txt' if channel == 'ch_default' else 'Topics-' + channel + '.txt'))


def _topic_lines(text):
    for line in text.splitlines():
        title, _, summary = line.partition('|')
        yield topic_key(title), title.strip(), summary.strip()


def queued_topics(root, channel_id):
    folder = _workspace(root, channel_id)
    with _locked(folder):
        path = _pool_path(folder, channel_id)
        if not path.is_file():
            return []
        known = {x['topicKey']: x for x in _items(folder) if x['channelId'] == channel_id and x['enqueued']}
        return [dict(title=title, summary=summary, sourceId=known[k]['sourceId'])
                for k, title, summary in _topic_lines(path.read_text(encoding='utf-8')) if k in known]


def _enqueue(folder, channel, additions):
    if not additions:
        return
    with _locked(folder, '.pool.lock'):
        _append(folder, channel, additions)


def _append(folder, channel, additions):
    path = _pool_path(folder, channel)
    for attempt in range(3):
        existing = path.read_bytes() if path.exists() else b''
        text = existing.decode('utf-8')
        seen = {k for k, _, _ in _topic_lines(text)}
        lines = []
        for row in additions:
            if row['topicKey'] not in seen:
                lines.append(row['title'] + ' | ' + row['summary'])
                seen.add(row['topicKey'])
        if lines:
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                tmp.write(existing)
                if existing and not existing.endswith((b'\n', b'\r')):
                    tmp.write(b'\n')
                tmp.write(('\n'.join(lines) + '\n').encode())
            try:
                if (path.read_bytes() if path.exists() else b'') != existing:
                    continue  # A simultaneous UI edit landed while formatting the additions.
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        for item in additions:
            item.update(enqueued=True, enqueuedAt=int(time.time()))
        return
    raise _Problem('选题正在编辑，请稍后重试')


def _finished(folder, channel):
    return {x.get('topicKey') or topic_key(x.get('title')) for x in pipeline.list_jobs(folder.parent)
            if (x.get('channelId') or 'ch_default') == channel and x['state'] in ('awaiting_human', 'approved')}


def _ingest(folder, source, records):
    channel, platform = source['channelId'], source['platform']
    items = _items(folder)
    known = [x for x in items if x['channelId'] == channel]
    keys = {x['topicKey'] for x in known} | _finished(folder, channel)
    ids = {x['id'] for x in known}
    new = []
    for rec in records:
        summary = _plain(rec.get('summary'))
        title = _line((_plain(rec.get('title'), 200) or summary[:60]).replace('|', ' '), 200)
        key = topic_key(title)
        if not key:
            continue
        uid = platform + ':' + (_line(rec.get('id'), 256) or key)
        haystack = (title + ' ' + summary).casefold()
        if (uid in ids or key in keys or any(w.casefold() in haystack for w in source['excludeKeywords'])
                or (source['includeKeywords'] and not any(w.casefold() in haystack for w in source['includeKeywords']))):
            continue
        ids.add(uid)
        keys.add(key)
        new.append(dict(id=uid, topicKey=key, sourceId=source['id'], channelId=channel,
                        platform=platform, title=title, summary=summary, author=_plain(rec.get('author'), 100),
                        url=_public_link(rec.get('url')), stats=_line(rec.get('stats'), 100),
                        publishedAt=_timestamp(rec.get('publishedAt')), enqueued=False))
    if source['autoEnqueue']:
        _enqueue(folder, channel, new)
    if new:
        atomic(pipeline._safe(folder / 'items.json'), dict(schema=1, items=items + new))
    return len(new)


def _lookup(state, channel, ident):
    return next((s for s in state['sources'] if s['channelId'] == channel and s['id'] == ident), None)


def _poll_one(folder, channel, ident, catalog, key, force):
    now = int(time.time())
    lease = uuid.uuid4().hex
    with _locked(folder):
        state = _state(folder)
        src = _lookup(state, channel, ident)
        if not src or not src['enabled'] or src.get('leaseUntil', 0) > now or src['cooldownUntil'] > now:
            return
        if not force and src['nextCheckAt'] > now:
            return
        src.update(lease=lease, leaseUntil=now + 120, lastCheckedAt=now, status='巡检中')
        _store(folder, state)
    try:
        route = catalog.get(src['routeId'])
        if not route:
            raise _Problem('接口已移除，请重新选择')
        if route['provider'] == 'free_rss':
            url = _YOUTUBE + _youtube(src['query']) if route['routeId'] == 'youtube.rss' else src['query']
            rows = list(islice(_feed(_request(url, free=True)), 500))
        else:
            doc = _fetch(folder, channel, key, route, src['query'], src['extraOverrides'])
            rows = UniversalItemExtractor(route).extract(doc)
            if route['mode'] == 'trend':
                import route_adapter
                rows = route_adapter.rank(rows)
        error = None
    except _Problem as e:
        error = e
    except Exception:
        error = _Problem('来源数据格式或配置异常', True)
    with _locked(folder):
        state = _state(folder)
        src = _lookup(state, channel, ident)
        if not src or src.get('lease') != lease:
            return  # User removed or changed this source while it was in flight.
        src.pop('lease')
        src.pop('leaseUntil')
        now = int(time.time())
        src.update(nextCheckAt=now + 60 * src['intervalMinutes'], cooldownUntil=0)
        if not error:
            try:
                count = _ingest(folder, src, rows)
                src.update(status='上次新增 %d 题' % count, failures=0)
            except Exception:
                error = _Problem('本机选题池或资料库异常，请检查后重试')
        if error:
            failures = src['failures'] + 1 if error.transient else 0
            src.update(status=str(error), failures=failures)
            if error.wait:
                src['cooldownUntil'] = now + error.wait
                src['nextCheckAt'] = max(src['nextCheckAt'], src['cooldownUntil'])
                src['status'] += '，冷却 %d 秒' % error.wait
            if failures >= 3:
                src['enabled'] = False
                src['status'] += '，连续失败已暂停'
        _store(folder, state)


def _summary(folder, channel, catalog):
    with _locked(folder):
        state = _state(folder)
        sources = [{k: v for k, v in s.items() if k not in ('lease', 'leaseUntil')}
                   for s in state['sources'] if s['channelId'] == channel]
        items = [row for row in _items(folder) if row['channelId'] == channel]
    today = sum(1 for row in items if row.get('enqueuedAt') and
                time.strftime('%Y-%m-%d', time.localtime(row['enqueuedAt'])) == state['usageDay'])
    return dict(routes=catalog, sources=sources, items=items, today=today,
                dailyCap=state['dailyCap'], channelCap=state['channelCaps'].get(channel, 50),
                dailyUsed=state['dailyUsed'], channelUsed=state['channelUsed'].get(channel, 0),
                usageDay=state['usageDay'])


def execute(root, q):
    channel = q.get('channelId') or 'ch_default'
    folder = _workspace(root, channel)
    catalog = routes(root)
    index = {r['routeId']: r for r in catalog}
    action = q.get('action', 'status')
    ident = q.get('id')
    if action == 'status':
        return _summary(folder, channel, catalog)
    if action == 'sync':
        return dict(_summary(folder, channel, catalog), synced=_sync(folder, q))
    if action == 'poll':
        with _locked(folder):
            ids = [s['id'] for s in _state(folder)['sources']
                   if s['channelId'] == channel and (not ident or s['id'] == ident)
                   and not (q.get('freeOnly') is True and s.get('provider') == 'tikhub')]
        def worker(sid):
            _poll_one(folder, channel, sid, index, q.get('_tikhubKey'), q.get('force') is True)
        if ids:
            with ThreadPoolExecutor(max_workers=min(6, len(ids))) as pool:
                list(pool.map(worker, ids))
        return _summary(folder, channel, catalog)
    if action == 'save':
        raw = q['source']
        source = _prepare(index.get(raw.get('routeId')), raw, channel)
    with _locked(folder):
        state = _state(folder)
        if action == 'save':
            old = _lookup(state, channel, source['id'])
            if not old:
                if not _ID.fullmatch(source['id']) or any(s['id'] == source['id'] for s in state['sources']):
                    raise ValueError('监控源编号冲突')
                old = dict(lastCheckedAt=0, nextCheckAt=0, failures=0, cooldownUntil=0)
                state['sources'].append(old)
            if not old.get('enabled') and source['enabled']:
                old.update(failures=0, nextCheckAt=0)
            old.pop('lease', None)
            old.pop('leaseUntil', None)
            old.update(source, status='等待巡检' if source['enabled'] else '已暂停')
            _store(folder, state)
        elif action == 'remove':
            state['sources'] = [s for s in state['sources'] if s['id'] != ident or s['channelId'] != channel]
            _store(folder, state)
        elif action == 'caps':
            state['dailyCap'] = _integer(q.get('dailyCap'), 0, 100000)
            state['channelCaps'][channel] = _integer(q.get('channelCap'), 0, 100000)
            _store(folder, state)
        elif action == 'enqueue':
            items = _items(folder)
            row = next((x for x in items if x['id'] == ident and x['channelId'] == channel), None)
            if not row or row['topicKey'] in _finished(folder, channel):
                raise ValueError('未找到选题或该题已制作')
            _enqueue(folder, channel, [row])
            atomic(pipeline._safe(folder / 'items.json'), dict(schema=1, items=items))
        elif action == 'route':
            route = _route(q['route'])
            if route['routeId'] in index and index[route['routeId']]['group'] != '自定义':
                raise ValueError('请勿覆盖内置接口')
            path = folder / 'custom_routes.json'
            custom = _read(path, {}).get('routes', [])
            custom = [r for r in custom if r.get('routeId') != route['routeId']] + [route]
            atomic(path, dict(schema=1, routes=custom))
            catalog = routes(root)
        else:
            raise ValueError('未知的监控操作')
    return _summary(folder, channel, catalog)

"""ElevenLabs public client. OAuth credentials live in the job dictionary and the Swift vault only."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
import secrets
import subprocess
import threading
import time
from urllib.parse import urlencode, quote, parse_qs, urlsplit

import providers

CLIENT_ID = 'https://cjialin277-hub.github.io/Hourglass-Studio/elevenlabs-client.json'
REDIRECT_URI = 'http://127.0.0.1:49328/oauth/callback'
ISSUER = 'https://api.us.elevenlabs.io'
AUTH_URL = 'https://elevenlabs.io/app/oauth/authorize'
TOKEN_URL = ISSUER + '/v1/oauth/token'
RESOURCE = 'https://api.elevenlabs.io/v1/mcp-creative'
SCOPES = 'flows image_video_generation text_to_speech user_read'
_REFRESH = threading.Lock()


def _json(url, data=None, headers=None):
    raw = providers._http(url, data, headers or {}, seconds=20, limit=4_000_000)[1]
    try:
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get('error'):
            raise ValueError()
        return result
    except (ValueError, RecursionError):
        raise ValueError('ElevenLabs 未返回有效数据') from None


def metadata():
    client = _json(CLIENT_ID)
    auth = _json(ISSUER+'/.well-known/oauth-authorization-server')
    resource = _json('https://api.elevenlabs.io/.well-known/oauth-protected-resource/v1/mcp-creative')
    methods = auth.get('code_challenge_methods_supported')
    servers = resource.get('authorization_servers')
    if not (client.get('client_id') == CLIENT_ID and client.get('redirect_uris') == [REDIRECT_URI]
            and client.get('token_endpoint_auth_method') == 'none'
            and auth.get('issuer') == ISSUER and auth.get('authorization_endpoint') == AUTH_URL
            and auth.get('token_endpoint') == TOKEN_URL and auth.get('client_id_metadata_document_supported') is True
            and isinstance(methods, list) and 'S256' in methods and resource.get('resource') == RESOURCE
            and isinstance(servers, list) and ISSUER in servers):
        raise ValueError('ElevenLabs 授权地址或客户端声明已变更，已取消登录')


def auth_url(state, verifier):
    digest = hashlib.sha256(verifier.encode('ascii')).digest()
    challenge = base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')
    return AUTH_URL+'?'+urlencode(dict(client_id=CLIENT_ID, redirect_uri=REDIRECT_URI, response_type='code',
                                        resource=RESOURCE, scope=SCOPES, state=state,
                                        code_challenge_method='S256', code_challenge=challenge), quote_via=quote)


def callback(host, path, state):
    if host != '127.0.0.1:49328' or not path.startswith('/oauth/callback?') or len(path)>8192:
        return None
    try:
        url = urlsplit(path)
        if url.scheme or url.netloc or url.path != '/oauth/callback' or '#' in path:
            return None
        query = parse_qs(url.query, keep_blank_values=True, max_num_fields=20)
        values = query.get('state', [])
        if len(values)!=1 or not secrets.compare_digest(values[0].encode(), state.encode()):
            return None
        # RFC 9207 issuers, when present, must match the pinned authorization server.
        if query.get('iss', [ISSUER]) != [ISSUER]:
            return None
        if 'error' in query:
            return ''
        codes = query.get('code', [])
        if len(codes)==1 and re.fullmatch(r'[\x21-\x7e]{1,4096}', codes[0]):
            return codes[0]
    except ValueError:
        pass
    return None


def open_browser(url):
    if not url.startswith('https://elevenlabs.io/app/oauth/authorize?'):
        raise ValueError('登录地址无效')
    try:
        subprocess.run(['/usr/bin/open', url], check=True, timeout=10,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('无法打开默认浏览器，请重试') from None


def _secret(value):
    return isinstance(value, str) and re.fullmatch(r'[\x21-\x7e]{1,8192}', value)


def _grant(fields, previous=''):
    body = urlencode(dict(fields, client_id=CLIENT_ID, resource=RESOURCE)).encode('ascii')
    try:
        reply = _json(TOKEN_URL, body, {'Content-Type':'application/x-www-form-urlencoded'})
        access = reply.get('access_token')
        refresh = reply.get('refresh_token') or previous
        seconds = int(reply.get('expires_in', 3600))
        if (str(reply.get('token_type','Bearer')).lower()!='bearer' or not _secret(access)
                or refresh and not _secret(refresh) or not 0<seconds<=2**31):
            raise ValueError()
        return dict(access=access, refresh=refresh, expiry=int(time.time())+seconds)
    except Exception:
        message = 'ElevenLabs 自动续期失败，请检查网络或重新登录' if previous else 'ElevenLabs 授权失败，请重新登录'
        raise providers.Fatal(message) from None


class RenewalDenied(providers.Fatal):
    """The parent did not confirm persistence. Never retry this as a media error."""


class JobCredential(dict):
    """One shared credential per app job. The exchange itself is never serialized."""
    def __init__(self, value, exchange):
        super().__init__(value)
        self._exchange = exchange

    def exchange(self, event):
        try:
            return self._exchange(event)
        except Exception:
            raise RenewalDenied("无法静默更新 ElevenLabs 授权，请检查钥匙串并重新登录") from None

    def renew(self):
        # Serialize just the refresh grant across workers, never whole productions.
        # Another canvas may already have consumed our single-use refresh token.
        latest = self.exchange({"_renewOAuth":"begin"})
        try:
            if latest:
                self.update(latest)
            if self["expiry"] > time.time()+120:
                fresh = None
            else:
                fresh = _renew(self)
        except Exception:
            self.exchange({"_renewOAuth":"end"})
            raise
        if fresh:
            self.exchange({"_renewOAuth":"end","_elevenOAuth":fresh})
            self.update(fresh)
        else:
            self.exchange({"_renewOAuth":"end"})


def _renew(record):
    refresh = record.get('refresh')
    if not _secret(refresh):
        raise providers.Fatal('ElevenLabs 授权即将到期，请重新登录')
    return _grant(dict(grant_type='refresh_token', refresh_token=refresh), refresh)


def access(recipe):
    """A batch shares the same mutable OAuth record across concurrent shot workers."""
    with _REFRESH:
        record = recipe.get('_elevenOAuth')
        if record is None:
            return providers._token(recipe, '_creativeToken', 'ELEVENLABS_CREATIVE_TOKEN')
        expiry = record.get('expiry') if isinstance(record, dict) else None
        if type(expiry) not in (int,float) or not 0<=expiry<2**53 or not _secret(record.get('access')):
            raise providers.Fatal('ElevenLabs 登录信息无效，请重新登录')
        if expiry <= time.time() + 120:
            if isinstance(record, JobCredential):
                record.renew()
            else:
                record.update(_renew(record))
        return record['access']


def login():
    state, verifier = secrets.token_urlsafe(36), secrets.token_urlsafe(56)
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # A standard HTTP access log would include the authorization code.

        def setup(self):
            super().setup()
            self.connection.settimeout(max(.01,min(2, deadline-time.monotonic())))

        def do_GET(self):
            hosts = self.headers.get_all('Host', [])
            code = callback(hosts[0], self.requestline.split()[1], state) if len(hosts)==1 else None
            if code is not None and time.monotonic() < deadline:
                received.append(code)
            msg = '已收到授权，请返回 Oryn 查看连接状态。' if code else '未完成授权，请返回 Oryn。'
            html = ('<!doctype html><meta charset="utf-8"><title>Oryn</title><p>'+msg+'</p>').encode()
            self.send_response(200 if code is not None else 400)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'")
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    try:
        server = HTTPServer(('127.0.0.1',49328), Handler)
    except OSError:
        raise ValueError('登录回调端口占用，请先完成或取消上一次登录') from None
    with server:
        deadline = time.monotonic()+300
        metadata()
        open_browser(auth_url(state, verifier))
        while not received and time.monotonic() < deadline:
            server.timeout = max(.01, min(1, deadline-time.monotonic()))
            server.handle_request()
    if not received:
        raise ValueError('登录等待已超时，请重新登录')
    if not received[0]:
        raise ValueError('已取消授权，原账号不变')
    return _grant(dict(grant_type='authorization_code',code=received[0],
                       code_verifier=verifier,redirect_uri=REDIRECT_URI))


def _headers(q):
    if q.get('_elevenOAuth') or not q.get('_elevenKey'):
        return {'Authorization':'Bearer '+access(q)}
    return {'xi-api-key':providers._token(q,'_elevenKey','ELEVENLABS_API_KEY')}


def _profile(q):
    raw = _json('https://api.elevenlabs.io/v1/user', headers=_headers(q))
    sub = raw.get('subscription')
    if not isinstance(raw.get('workspace_id'),str) or not raw['workspace_id'] or not isinstance(sub,dict):
        raise ValueError('ElevenLabs 未返回有效工作区和订阅信息')
    used, limit = sub.get('character_count'), sub.get('character_limit')
    if any(type(n)!=int or not 0<=n<2**62 for n in (used,limit)):
        raise ValueError('ElevenLabs 订阅额度不可用')
    models = []
    if q.get('_elevenOAuth') or q.get('_creativeToken'):
        try:
            nodes = providers._creative(q)('get_flow_node_types', _timeout=10).get('node_types', [])
            for node in nodes:
                if node.get('type')=='video-generation':
                    for row in node.get('available_models', []):
                        name = row.get('id')
                        if (isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{1,120}', name)
                                and re.search(r'avatar|lipsync|lip[-_]sync|talking[-_]head',name,re.I)):
                            models.append(name)
        except Exception:
            pass  # Optional discovery must not invalidate a verified login.
    tier = sub.get('tier')
    return dict(connected=True,tier=tier[:48] if isinstance(tier,str) else '',used=used,limit=limit,
                checkedAt=int(time.time()),avatarModels=sorted(set(models))[:128])


def _voices(q):
    raw = None
    if q.get('_elevenKey') or q.get('_elevenOAuth'):
        try:
            # Refresh is preferred, but voice discovery may use an independent API key.
            # Never use this fallback to attribute a balance to another OAuth account.
            try:
                headers=_headers(q)
            except RenewalDenied:
                raise
            except providers.Fatal:
                if not q.get('_elevenKey'):
                    raise
                headers=_headers({'_elevenKey':q['_elevenKey']})
            raw = _json('https://api.elevenlabs.io/v1/voices', headers=headers)
        except RuntimeError as error:
            if not (q.get('_elevenOAuth') or q.get('_creativeToken')):
                raise
            if getattr(error,'http_status',None) not in (401,403) and not getattr(error,'scope_rejected',False):
                raise
    if raw is None:
        raw = providers._creative(q)('voices_list_mine',limit=100)
    rows = raw.get('voices')
    if not isinstance(rows, list):
        raise ValueError('ElevenLabs 声线目录格式无效')
    voices = {}
    for row in rows:
        key = row.get('voice_id') if isinstance(row,dict) else None
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',key):
            continue
        name, category = row.get('name'), row.get('category')
        voices[key] = dict(id=key,name=(name[:80] if isinstance(name,str) and name else key),
                           category=category[:48] if isinstance(category,str) else '')
    return list(voices.values())


def execute(root,q):
    import pipeline
    from conductor import atomic
    folder = pipeline._safe(pipeline.workspace(root)/'Catalogs')
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    if q['op']=='elevenOAuthLogin':
        q = {'op':q['op'],'_elevenOAuth':login()}
    if q['op'] not in ('elevenOAuthLogin','elevenAccount','elevenVoices'):
        raise ValueError('不支持的 ElevenLabs 请求')
    key = 'voices' if q['op']=='elevenVoices' else 'account'
    oauth = q.get('_elevenOAuth')
    prior = dict(oauth) if isinstance(oauth,dict) else {}
    result = {}
    try:
        value = _voices(q) if key=='voices' else _profile(q)
        content = json.dumps(value,ensure_ascii=False)
        sensitive = providers._sensitive(q) + providers._sensitive({'_elevenOAuth':prior})
        if any(json.dumps(secret)[1:-1] in content for secret in sensitive):
            raise ValueError('响应含私密字段，已拒绝保存')
        atomic(pipeline._safe(folder/('elevenlabs-'+key+'.json')),value)
        result[key] = value
    except RenewalDenied:
        raise
    except Exception:
        if q['op']=='elevenOAuthLogin' or not oauth or prior==oauth:
            raise
        # Persist a rotated refresh token even if the subsequent read fails.
        result['error'] = 'ElevenLabs 已续期，数据同步失败，请重试'
    if oauth and (q['op']=='elevenOAuthLogin' or prior!=oauth):
        result['_elevenOAuth'] = {name:oauth[name] for name in ('access','refresh','expiry')}
    return result

"""Canonical public work links and platform identities. This module performs no I/O on URLs."""
import ipaddress
import re
import unicodedata
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

import route_adapter


def normal(value):
    return unicodedata.normalize('NFKC', str(value)).casefold().strip()


# Preserve existing display names, but accept all catalog labels and the old raw slugs.
DISPLAY = {'bilibili':'B站', 'wechat_channels':'视频号', 'twitter':'X', 'toutiao':'今日头条'}
SLUGS = {'yt':'youtube', 'xhs':'xiaohongshu', 'wechat':'wechat_channels', '公众号':'wechat_mp',
         '头条':'toutiao', '西瓜':'xigua', '领英':'linkedin'}
DETAIL = {}
for row in route_adapter.catalog().values():
    slug = row['platform']
    DISPLAY.setdefault(slug, row['platformLabel'])
    for label in (slug, row['platformLabel'], DISPLAY[slug]):
        SLUGS[normal(label)] = slug
    if row['mode'] == 'detail':
        DETAIL[slug] = row['queryParam']
PLATFORMS = {label:DISPLAY[slug] for label,slug in SLUGS.items() if slug in DISPLAY}

_HOSTS = {
    'wechat_mp': ('mp.weixin.qq.com',), 'wechat_channels': ('weixin.qq.com',),
    'linkedin': ('linkedin.com',), 'instagram': ('instagram.com','instagr.am'),
    'reddit': ('reddit.com','redd.it'), 'bilibili': ('bilibili.com',),
    'twitter': ('x.com','twitter.com'), 'youtube': ('youtube.com','youtu.be','youtube-nocookie.com'),
    'weibo': ('weibo.cn','weibo.com'), 'zhihu': ('zhihu.com',),
    'xiaohongshu': ('xiaohongshu.com',), 'douyin': ('douyin.com',), 'kuaishou': ('kuaishou.com',),
    'tiktok': ('tiktok.com',), 'toutiao': ('toutiao.com',), 'xigua': ('ixigua.com',),
    'lemon8': ('lemon8-app.com',), 'threads': ('threads.net','threads.com')
}
_LOCATORS = ('v','aweme_id','video_id','modal_id','photoId','bvid','bv_id','note_id','item_id',
             'itemId','group_id','post_id','tweet_id','photo_id','object_id','answer_id','id')
_CODE = re.compile(r'[\w@-][\w.@-]{0,199}')
_URL_FIELDS = ('url','code_or_url')


def _id(value):
    if not _CODE.fullmatch(value):
        raise ValueError('请填写作品 ID 或不带说明文字的公开作品链接')
    return value


def _public_url(value):
    if re.search(r'[\s\x00-\x1f\\]',value):
        raise ValueError('公开作品链接格式无效')
    try:
        url = urlsplit(value)
        host = (url.hostname or '').lower().rstrip('.')
        port = url.port
    except ValueError:
        raise ValueError('公开作品链接格式无效') from None
    if (url.scheme not in ('http','https') or url.username is not None or url.password is not None
            or port not in (None,443) or '.' not in host or host.endswith(('.local','.localhost','.internal'))
            or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part) for part in host.split('.'))):
        raise ValueError('请填写公开作品链接，勿附加账号或密码')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if host.rsplit('.',1)[1].isdigit():
            raise ValueError('请填写公开作品链接')
    else:
        if not address.is_global:
            raise ValueError('请填写公开作品链接')
    return url,host


def _article(path,params):
    base = 'https://mp.weixin.qq.com/s'
    match = re.fullmatch(r'/s/([\w-]+)/?',path)
    if match:
        return base+'/'+match[1]
    names = ('__biz','mid','idx','sn')
    if (path.rstrip('/')!='/s' or
            any(len(params.get(k,()))!=1 or not re.fullmatch(r'[\w.+/=-]+',params[k][0]) for k in names)):
        raise ValueError('请填写完整的微信公众号文章链接，保留 __biz、mid、idx 和 sn')
    return base+'?'+urlencode([(k,params[k][0]) for k in names],safe='=')


def external(value, platform='', query_param=''):
    """Take a bare ID or link. Never forward the original query or fragment."""
    slug = SLUGS.get(normal(platform),'')
    if not value:
        return ''
    if '://' not in value:
        if slug=='reddit' and value.startswith('t3_'):
            value=value[3:]
        return _id(value)
    url,host = _public_url(value)
    recognized = next((p for p,domains in _HOSTS.items() if any(
        host==domain or host.endswith('.'+domain) for domain in domains)), '')
    if slug in _HOSTS and not any(host==d or host.endswith('.'+d) for d in _HOSTS[slug]):
        raise ValueError('作品链接与所选平台不符，请填写该平台公开链接或作品 ID')
    slug = slug or recognized
    param = query_param or DETAIL.get(slug,'')
    path = url.path
    params = parse_qs(url.query,keep_blank_values=True)
    if slug=='wechat_mp':
        out = _article(path,params)
    elif param in _URL_FIELDS:
        if not path.strip('/') and not any(k in params for k in _LOCATORS):
            raise ValueError('请填写具体作品的公开链接')
        path = quote(path,safe="/:@-._~%")
        # User-added URL routes may locate works by an ID in the query.
        query = '' if slug in ('linkedin','instagram') else urlencode([
            (k,_id(params[k][0])) for k in _LOCATORS if params.get(k)])
        out = 'https://'+host+path+('?' + query if query else '')
    else:
        if slug=='reddit':
            match = re.search(r'/comments/([a-zA-Z0-9]+)(?:/|$)',path)
            if match:
                return match[1]
        if slug=='twitter':
            match = re.search(r'/status/(\d+)(?:/|$)',path)
            if match:
                return match[1]
        for name in (param,*_LOCATORS):
            if name and name in params:
                return _id(params[name][0])
        if slug=='reddit' and not (host=='redd.it' or host.endswith('.redd.it')):
            raise ValueError('请填写包含 /comments/ 的帖子链接或 Reddit 帖子 ID')
        token = unquote(path.rstrip('/').rsplit('/',1)[-1])
        if token.lower() in ('watch','player.html','index.html','video','post','status','comments'):
            raise ValueError('未从公开链接中找到作品 ID')
        return _id(token)
    if len(out)>2048:
        raise ValueError('作品链接过长')
    return out


def identity(platform, value):
    """Canonical comparison key for public links and already-bound work codes."""
    slug = SLUGS.get(normal(platform))
    if value.startswith('https://'):
        url = urlsplit(value)
        if slug=='instagram':
            match = re.search(r'/(?:p|reel|reels|tv)/([\w-]+)',url.path)
            if match:
                return match[1]
        if slug=='wechat_mp' and url.path.startswith('/s/'):
            return url.path.split('/')[-1]
        if slug=='linkedin':
            return url.path.rstrip('/').split('/')[-1]
        return value.rstrip('/')
    return value

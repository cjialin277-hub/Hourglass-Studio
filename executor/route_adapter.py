"""Declarative account aliases and optional one-hop public identifier lookup."""
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

@lru_cache(maxsize=1)
def catalog():
    data=json.loads(Path(__file__).with_name('tikhub_catalog.json').read_bytes())
    return {r['routeId']:r for r in data['routes']}

def normalize(route, query):
    query=str(query or '').strip()
    if not route.get('queryParam'):
        return ''
    limit=2048 if route.get('mode')=='detail' else 1024
    if not query or len(query)>limit or len(query.splitlines())>1:
        raise ValueError('请填写单行账号、作品 ID 或关键词')
    if route.get('mode')!='account':
        return query
    trusted=catalog().get(route.get('routeId'),{})
    pattern=route.get('urlExtractRegex')
    template=route.get('queryTemplate')
    if pattern and ('/' in query or '=' in query):
        # The bundled patterns are reviewed. Runtime patterns may be a short
        # literal prefix followed by one ID capture, without nested quantifiers.
        if pattern!=trusted.get('urlExtractRegex') and not re.fullmatch(
                r'[a-zA-Z0-9_./:=\\-]{1,100}\(\[a-zA-Z0-9_-\]\+\)',pattern):
            raise ValueError('自定义账号请填写原始 ID 或使用简单的前缀加 ([a-zA-Z0-9_-]+)')
        match=re.search(pattern, query, re.I)
        if not match:
            raise ValueError('无法识别主页，请按提示填写原始 ID')
        query=unquote(match.group(1))
    if template:
        if not isinstance(template,str) or template.count('{query}')!=1 or len(template)>512:
            raise ValueError('参数模板必须恰好包含一个 {query}')
        # A value in the request body or query string, never the request URL.
        query=template.replace('{query}',query)
    if not query.lstrip('@'):
        raise ValueError('请填写账号')
    return query.lstrip('@')

def _identifier(obj, keys, depth=0):
    if depth>7:return
    if isinstance(obj,str) and depth==0 and len(obj)<256:return obj
    if isinstance(obj,int) and depth==0:return str(obj)
    if isinstance(obj,dict):
        for k in keys:
            value=obj.get(k)
            if type(value) in (str,int) and 0<len(str(value))<=256:
                return str(value)
        for k in ('data','user','profile','result','userInfo','user_info','channel','data_dict'):
            found=_identifier(obj.get(k),keys,depth+1)
            if found:return found

def resolve(route, raw_query, call):
    normalized=normalize(route,raw_query)
    original=catalog().get(route.get('routeId'),{})
    rule=original.get('resolver')
    if not rule or route.get('path')!=original.get('path'):
        return normalized
    value=str(raw_query).strip()
    url=urlsplit(value if '://' in value else 'https://'+value)
    how=rule['when']
    if how=='sph' and not normalized.startswith('sph'):return normalized
    if how=='youtube' and re.fullmatch(r'UC[\w-]{22}',normalized):return normalized
    if how=='name' and normalized.isdigit():return normalized
    if how in ('url','toutiao'):
        if normalized.isdigit():return normalized
        if how=='toutiao' and not (url.hostname or '').endswith('toutiao.com'):
            raise ValueError('请提供头条主页或西瓜数字用户 ID')
        normalized=url.geturl() if '/' in value else 'https://www.lemon8-app.com/@'+normalized
    lookup=dict(rule,extra={},mode='resolve',routeId=route['routeId']+'.resolve',
                platform=route['platform'],platformLabel=route['platformLabel'])
    result=call(lookup,normalized)
    if isinstance(result,dict):result=result.get('data',result)
    found=_identifier(result,rule['keys'])
    if not found:raise ValueError('未能解析账号，请输入原始 ID')
    return found

def rank(items):
    """When a route returns a search sample instead of a chart, rank comparable counts."""
    def count(item):
        value=str(item.get('stats','')).replace(',','')
        m=re.search(r'([0-9]+(?:\.[0-9]+)?)\s*([kKmMbB万亿]?)',value)
        return float(m[1])*{'k':1000,'m':1e6,'b':1e9,'万':1e4,'亿':1e8}.get(m[2].lower(),1) if m else 0
    return sorted(items,key=count,reverse=True)

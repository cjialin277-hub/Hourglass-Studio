"""Foreground-only VidMuse account and model discovery. No network lookup during rendering."""
import json
import math
import os
from pathlib import Path
from functools import lru_cache
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pipeline
import providers


_VERIFY_BASE = 'https://vidmuse.ai/api/v1/cli/auth/verify'
_VERIFY = re.compile(re.escape(_VERIFY_BASE)+r'\?user_code=[A-Za-z0-9-]{4,36}')
_MODEL = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,159}')
_CATALOG = 'vidmuse-models.json'


def _reply(args, seconds):
    raw = providers._vidmuse(args,seconds)
    try:
        result = json.loads(raw)
    except (ValueError,RecursionError):
        providers._check_access(raw)
        raise ValueError('VidMuse 未返回有效数据，请检查客户端与网络') from None
    if isinstance(result,dict) and (result.get('error') or result.get('success') is False):
        providers._failure(raw)
    return result


def _detail(field):
    try:
        value = _reply([field,'get'],4)
        return value.get('data',value) if isinstance(value,dict) else value
    except Exception:
        return None  # Optional details must not change an authenticated user's status.


def _plan(value):
    if isinstance(value,dict):
        name = value.get('planName') or value.get('memberShipName')
        if isinstance(name,str) and re.fullmatch(r'[\w \-+().]{1,45}',name):
            period = {'MONTHLY':' 月订阅','YEARLY':' 年订阅'}.get(value.get('intervalType'),'')
            return name+period
    return ''


def status():
    try:
        profile = _reply(['profile','get'],10)
        if isinstance(profile,dict):
            profile = profile.get('data',profile)
        if not isinstance(profile,dict) or not profile.get('id'):
            providers._check_access(json.dumps(profile))
            raise ValueError()
    except providers.Fatal:
        return dict(state='login',message='请先登录 VidMuse 海外站并确认账号可用')
    except Exception:
        return dict(state='unavailable',message='无法确认 VidMuse 登录状态，请检查客户端与网络')
    result = dict(state='ready',message='VidMuse 海外站已登录')
    with ThreadPoolExecutor(max_workers=2) as pool:
        plan,credits = pool.map(_detail,('plan','credits'))
    try:
        balance = credits.get('availableCredits') if isinstance(credits,dict) else None
        if type(balance) not in (int,float,str) or not 0 <= float(balance) < 10**15:
            return result
        names = [_plan(v) for v in (plan if isinstance(plan,list) else [plan])]
        label = ' / '.join(dict.fromkeys(n for n in names if n))[:70]
        result['message'] = ' · '.join(filter(None,['VidMuse 已登录',label,'可用积分 '+format(float(balance),'.15g')]))
    except (TypeError,ValueError,OverflowError):
        pass
    return result


def _verification(raw):
    try:
        value = json.loads(raw)
    except (ValueError,RecursionError):
        value = raw
    if isinstance(value,dict) and (value.get('error') or value.get('success') is False):
        raise ValueError('无法开始设备登录，请重试')
    pending,links = [value],set()
    while pending:
        entry = pending.pop()
        if isinstance(entry,dict):
            for field,item in entry.items():
                # Device flows may provide the manual entry page alongside the coded URL.
                # Only this exact metadata field may carry the bare page. Never open it.
                if field=='verification_uri' and item==_VERIFY_BASE:
                    continue
                if field in ('verification_uri','verification_uri_complete'):
                    if not isinstance(item,str) or not _VERIFY.fullmatch(item):
                        raise ValueError('VidMuse 授权链接无效')
                    links.add(item)
                else:
                    pending.append(item)
        elif isinstance(entry,list):
            pending.extend(entry)
        elif isinstance(entry,str):
            # Handle both a standalone JSON value and the old CLI's sentence.
            # A URL embedded in another origin, query or fragment is never a candidate.
            for match in re.finditer(r"""(?:^|[\s'"（(])(https?://[^\s'"）)]+)(?=$|[\s'"）)])""",entry):
                target = match[1]
                if _VERIFY.fullmatch(target):
                    links.add(target)
                elif '/cli/auth/verify' in target:
                    raise ValueError('VidMuse 授权链接无效')
    if len(links)!=1:
        raise ValueError('未取得唯一有效的 VidMuse 海外站授权链接')
    return links.pop()


def _open(link):
    if not _VERIFY.fullmatch(link):
        raise ValueError('VidMuse 授权链接无效')
    try:
        subprocess.run(['/usr/bin/open',link],check=True,timeout=10,stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except (OSError,subprocess.SubprocessError):
        raise ValueError('无法打开浏览器，请检查系统默认浏览器') from None


def login():
    try:
        start = providers._vidmuse(['login','--device','--start'],12)
        providers._check_access(start)
        _open(_verification(start))
        raw = providers._vidmuse(['login','--device','--complete'],120)
        providers._check_access(raw)
        try:
            reply = json.loads(raw)
        except ValueError:
            reply = None  # Some CLI versions only return a process exit status.
        if isinstance(reply,dict) and (reply.get('error') or reply.get('success') is False):
            raise ValueError('VidMuse 设备授权未完成，请重试')
    except TimeoutError:
        raise ValueError('VidMuse 设备授权超时，请重新登录') from None
    except (RuntimeError,OSError):
        raise ValueError('未完成 VidMuse 设备登录，请检查客户端与网络') from None
    return status()


def _catalog_path(root,create=False):
    folder = pipeline._safe(pipeline.workspace(root)/'Catalogs')
    if create:
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    return pipeline._safe(folder/_CATALOG)


def _rows(value):
    # Accept the CLI's bare array and its versioned envelopes.
    for _ in range(3):
        if isinstance(value,dict):
            value = value.get('models',value.get('items',value.get('data')))
    return value if isinstance(value,list) else []


def _display(text, default=''):
    if isinstance(text,str) and len(text)<=180 and all(c.isprintable() for c in text) and '://' not in text:
        return text.strip() or default
    return default


def _field(value, depth=0):
    if depth>4:
        return None
    if isinstance(value,dict):
        return {k:_field(v,depth+1) for k,v in value.items() if re.fullmatch(r'[a-zA-Z0-9_.:-]{1,100}',k)
                and not re.search(r'token|secret|password|api_?key|account|session|user_?id|authorization',k,re.I)}
    if isinstance(value,list):
        return [_field(item,depth+1) for item in value[:512]]
    if isinstance(value,str):
        return _display(value)
    if type(value) in (int,bool,float) and math.isfinite(value):
        return value
    return None


def parse(value):
    models = {}
    for item in _rows(value):
        if not isinstance(item,dict) or item.get('type') not in ('video','image'):
            continue
        name = item.get('name')
        if not isinstance(name,str) or not _MODEL.fullmatch(name):
            continue
        options = item.get('options')
        if not isinstance(options,dict):
            options = {}
        safe = {k:_field(options[k]) for k in ('resolution','resolution_options','duration_options',
                'supported_params','required_params','required_one_of_params') if k in options}
        models[name] = dict(type=item['type'],name=name,displayName=_display(item.get('displayName'),name),
                            subType=_display(item.get('subType')),capabilities=_field(item.get('capabilities',[])),
                            options=safe)
    if not models:
        raise ValueError('VidMuse 暂未返回有效的生图或视频模型，保留已有目录')
    return list(models.values())


def refresh(root):
    from conductor import atomic
    data = parse(_reply(['model','list'],25))
    atomic(_catalog_path(root,True),data)
    return data


def cached(root):
    if root:
        try:
            file = _catalog_path(root)
            if file.is_file() and file.stat().st_size<=8_000_000:
                return parse(json.loads(file.read_bytes()))
        except (OSError,ValueError,TypeError,RecursionError,OverflowError):
            pass
    return []


def execute(root,q):
    root = pipeline.workspace(root)
    if q['op']=='vidmuseStatus':
        return status()
    if q['op']=='vidmuseLogin':
        result = login()
        if result['state']!='ready':
            return result
        try:
            result['models'] = refresh(root)
            result['message'] += ' · 已同步 %d 个模型'%len(result['models'])
        except Exception:
            result['message'] += ' · 暂未同步模型，可稍后刷新'
        return result
    if q['op']=='vidmuseCatalog':
        try:
            models = refresh(root)
        except providers.Fatal:
            raise ValueError('请先登录 VidMuse 再同步模型目录') from None
        except (OSError,RuntimeError):
            raise ValueError('暂时无法同步模型，请检查 VidMuse 客户端与网络') from None
        return dict(state='ready',message='已同步 %d 个 VidMuse 模型'%len(models),models=models)
    raise ValueError('未知的 VidMuse 操作')


# The bundled subset retains only names, kinds and public request constraints.
# A refreshed catalog takes precedence, including when a new route replaces an old one.
@lru_cache(maxsize=1)
def _presets():
    return {r['name']:r for r in json.loads(Path(__file__).with_name('vidmuse_presets.json').read_bytes())}


def _index(catalog):
    if isinstance(catalog,dict) and not _rows(catalog):
        return {k:v for k,v in catalog.items() if isinstance(v,dict)}
    return {r['name']:r for r in _rows(catalog) if isinstance(r,dict) and isinstance(r.get('name'),str)}


def _modes(row):
    required = row.get('options',{}).get('required_params')
    if isinstance(required,dict) and required:
        return set(required)
    flags = row.get('capabilities')
    if not isinstance(flags,dict):
        return set()
    modes = {key.replace('2','_to_') for key in ('image2video','text2video','image2image',
             'images2image','text2image') if flags.get(key)}
    if flags.get('ref2video'):
        modes.add('reference_to_video')
    # Some reference-only models advertise images2video. Ordered endpoints require
    # the explicit CLI mode above or a positive keyframe capability.
    if flags.get('keyframe2video') is True:
        modes.add('images_to_video')
    return modes


def _alternates(name,mode):
    if mode.endswith('_to_image'):
        base = re.sub(r'/(?:text-to-image|edit)$','',name)
        if mode=='text_to_image':
            yield base+'/text-to-image'
            yield base
        else:
            if '/text-to-image/' in name:
                yield name.replace('/text-to-image/','/edit/')
            yield base+'/edit'
        return
    base = re.sub(r'/(?:text-to-video|frame_to_video|frame-to-video|image-to-video|reference-to-video)$','',name)
    if mode=='text_to_video':
        yield base
        yield base+'/text-to-video'
    elif mode=='reference_to_video':
        yield base+'/reference-to-video'
        yield base
    else:
        for suffix in ('frame_to_video','frame-to-video','image-to-video'):
            yield base+'/'+suffix
        yield base


def _fields(options, key, mode):
    values = options.get(key)
    if isinstance(values,dict):
        values = values.get(mode)
    return values if isinstance(values,list) else []


def _route(name,mode,models,online):
    # Never infer support for first + last frames from single-frame support alone.
    choices = [(name,mode)]
    choices.extend((key,mode) for key in _alternates(name,mode) if key!=name)
    if mode=='image_to_video':
        choices.extend((key,'reference_to_video') for key in (name,*_alternates(name,'reference_to_video')))
    kind = 'image' if mode.endswith('_to_image') else 'video'
    # Stable priority within a catalog preserves explicit models and mode preference.
    # A refreshed family can replace a bundled spelling even if both are recognized.
    for key,using in sorted(choices,key=lambda choice:choice[0] not in online):
        row = models.get(key)
        if not row or row.get('type',kind)!=kind:
            continue
        modes = _modes(row)
        if (modes or mode=='images_to_video') and using not in modes:
            continue
        if mode!=using:
            supported = _fields(row.get('options',{}),'supported_params',using)
            if 'image_urls' not in supported:
                continue
        return key,using
    if name in models or mode=='images_to_video':
        raise ValueError('该 VidMuse 模型不支持所选生成方式，请更换模型或调整参考图')
    return name,mode


def _reference(params, supported, required):
    # A reference must survive optional-field filtering. Only convert the two
    # image-only shapes emitted by the canvas, retaining their original order.
    if 'image_urls' in params and ('elements' in required or supported and 'image_urls' not in supported):
        if 'elements' not in supported and 'elements' not in required:
            raise ValueError('模型不支持图片参考，请更换图生模型')
        params['elements'] = [{'reference_image_urls':[path]} for path in params.pop('image_urls')]
    elif 'elements' in params and ('image_urls' in required or supported and 'elements' not in supported):
        if 'image_urls' not in supported and 'image_urls' not in required:
            raise ValueError('模型不支持角色参考，请更换参考模式')
        params['image_urls'] = [path for entry in params.pop('elements') for path in entry['reference_image_urls']]


def adapt(params,catalog):
    """Project a provider request onto the chosen model's declared CLI schema."""
    result = dict(params)
    name,mode = result['model_name'],result['generation_type']
    online = _index(catalog)
    if os.getenv('ORYN_PROVIDER_FIXTURE') and name not in online:
        return result
    models = {**_presets(),**online}
    name,mode = _route(name,mode,models,online)
    if name not in models:
        return result  # An unknown future model remains directly usable.
    result.update(model_name=name,generation_type=mode)
    options = models[name].get('options',{})
    required = set(_fields(options,'required_params',mode))
    supported = set(_fields(options,'supported_params',mode))
    if supported:
        supported.update(required)
    _reference(result,supported,required)
    resolutions = [v for v in _fields(options,'resolution_options',mode) if isinstance(v,str) and v]
    if resolutions and result.get('resolution') not in resolutions:
        preferred = options.get('resolution')
        result['resolution'] = '1080p' if '1080p' in resolutions else preferred if preferred in resolutions else resolutions[0]
    # -1 is a service-side auto-duration flag, never the nearest positive integer.
    durations = [int(v) for v in _fields(options,'duration_options',mode) if re.fullmatch('[1-9][0-9]{0,3}',str(v))]
    if durations and 'duration' in result:
        result['duration'] = min(durations,key=lambda d:(abs(d-result['duration']),d))
    if supported:
        result = {k:v for k,v in result.items() if k in supported or k in ('generation_type','model_name')}
    groups = _fields(options,'required_one_of_params',mode)
    if any(k not in result for k in required) or any(not any(result.get(k) for k in group) for group in groups):
        raise ValueError('当前 VidMuse 模型还需要其他输入，请更换模型或补充参考素材')
    return result

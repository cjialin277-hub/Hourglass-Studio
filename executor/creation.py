"""Shared, bounded JSON contract. No channel credentials, media or file references."""
import hashlib
import json
import re
from style_clone import _number, _text

LAYOUTS = ('full_stage', 'split_left', 'hero_data', 'top_bottom', 'media_overlay')
COMPONENTS = ('layered_cutaway', 'flow_journey', 'dual_compare', 'timeline_steps', 'metric_impact', 'concept_focus')
TRACKS = ('code', 'card', 'video', 'avatar')
LIMIT = 512 * 1024
UNSAFE = re.compile(r'(?i)(?:\.\.[/\\]|(?:https?|file|data|ftp|javascript):|\\\\|(?:^|[\s"\'=])(?:[/~]|[a-z]:\\)|\b(?:sk-|xi-|Bearer\s+)[a-z0-9_-]{7,}|[\w.+-]+@[\w.-]+\.[a-z]+|\.(?:mp4|mov|m4v|jpe?g|wav|png|srt|vtt)\b)')


def check(value):
    if not value:
        raise ValueError('请确认创作包字段和参数范围')


def safe_text(value, length=800):
    value = _text(value, length)
    check(not UNSAFE.search(value))
    return value


def bounded(obj):
    out = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()
    check(len(out) <= LIMIT)
    return out


def digest(obj):
    return hashlib.sha256(bounded({k: v for k, v in obj.items() if k != 'digest'})).hexdigest()


def _validate(obj, depth=0):
    check(depth <= 12)
    if isinstance(obj, dict):
        for key, item in obj.items():
            check(key not in ('channelId','backdropImage','mediaPath','url','apiKey','_apiKey','token','sourcePath','path'))
            if key=='code' and isinstance(item,str):
                # A JS division or source comment is not a local path. Block absolute literals.
                check(not UNSAFE.search(re.sub(r'(?m)^\s*//.*$', '', item).replace(' / ', '/')))
            else:
                _validate(item, depth+1)
    elif isinstance(obj, list):
        for item in obj:
            _validate(item, depth+1)
    elif isinstance(obj, str):
        check(not UNSAFE.search(obj) and '\x00' not in obj)


def _choice(value, choices):
    check(value in choices)
    return value


def _range(value, lo, hi):
    check(isinstance(value, list) and len(value) == 2)
    return [_number(value[0], lo, hi), _number(value[1], value[0], hi)]


def _layouts(value):
    check(isinstance(value, list) and 2 <= len(value) <= 5 and all(k in LAYOUTS for k in value))
    check(len(set(value)) == len(value))
    return value[:]


def _exemplars(rows):
    check(isinstance(rows, list) and len(rows) <= 8)
    out = []
    for row in rows:
        check(isinstance(row, dict) and row.get('approved') is True)
        role = safe_text(row.get('role'), 32)
        ident = row.get('id')
        check(isinstance(ident,str) and re.fullmatch(r'ex_[\w-]{1,64}', ident))
        check(all(row['id'] != x['id'] and role != x['role'] for x in out))
        item = dict(id=ident, role=role, layout=_choice(row.get('layout'), LAYOUTS),
                    summary=safe_text(row.get('summary'), 256), approved=True)
        if row.get('component'):
            item['component'] = _choice(row['component'], COMPONENTS)
        if row.get('code'):
            code = row['code']
            check(isinstance(code,str) and len(code) <= 24000 and re.match(r'\s*export\s+function\s+createScene\b', code))
            item['code'] = code
        if row.get('sourceFilmId'):
            check(re.fullmatch('[a-f0-9]{64}', str(row['sourceFilmId'])))
            item['sourceFilmId'] = row['sourceFilmId']
        out.append(item)
    return out


def extend(base, raw):
    """Turn a cleaned v1 palette into an independent versioned creation pack."""
    raw = {k:v for k,v in raw.items() if k not in ('thumbs','digest')}
    bounded(raw)
    _validate(raw)
    layout, pacing, director, m, meta = (raw.get(k, {}) for k in ('layout','pacing','director','metrics','analysisMeta'))
    check(all(isinstance(d,dict) for d in (layout,pacing,director,m,meta)))
    rev = raw.get('revision', 1)
    check(type(rev) is int and 1 <= rev <= 10**9)
    base.update(schemaVersion=2, revision=rev)
    motion = raw.get('motion',{})
    base['typography']['subtitleStyle'] = safe_text(raw.get('typography',{}).get('subtitleStyle','clean_bottom_caption'),48)
    for field,options in dict(easing=('easeOutExpo','easeInOut','linear'),
                              enterStyle=('rise_fade','scale_in','slide_in','fade','none'),
                              exitStyle=('soft_settle','fade','slide_out','none')).items():
        base['motion'][field]=_choice(motion.get(field,options[0]),options)
    base['layout'] = dict(allowed16x9=_layouts(layout.get('allowed16x9',list(LAYOUTS))),
                          allowed9x16=_layouts(layout.get('allowed9x16',[k for k in LAYOUTS if k!='split_left'])),
                          maxConsecutiveSameLayout=1,
                          subjectFraction=_range(layout.get('subjectFraction',[.52,.74]), .15, .95))
    check(layout.get('maxConsecutiveSameLayout',1)==1)
    mix = pacing.get('trackMix',dict(code=.45,card=.25,video=.2,avatar=.1))
    check(isinstance(mix,dict) and not set(mix).difference(TRACKS))
    weights = {k:_number(mix.get(k,0),0,1) for k in TRACKS}
    check(abs(sum(weights.values())-1) <= .002)
    cap = pacing.get('maxConsecutiveSameTrack',2)
    check(type(cap) is int and cap in (1,2))
    base['pacing'] = dict(shotSecondsRange=_range(pacing.get('shotSecondsRange',[2.5,5.5]),.3,60),
                          trackMix=weights,maxConsecutiveSameTrack=cap)
    avoid = director.get('avoidCliches', ['无关机械','堆叠长段文字'])
    check(isinstance(avoid,list) and len(avoid)<=12)
    base['director'] = dict(visualMetaphorStyle=safe_text(director.get('visualMetaphorStyle','用可见的主体变化解释因果，标注与关键词同步。')),
                            videoPromptPrefix=base['videoPromptPrefix'],codeSceneHint=base['codeSceneHint'],
                            avoidCliches=[safe_text(x,100) for x in avoid])
    base['exemplars'] = _exemplars(raw.get('exemplars',[]))
    metrics = base['metrics']
    metrics['sourceLabel'] = '深度拆片（1 条参考视频）' if meta.get('analyzedWindowSeconds',0) else '共享创作包'
    for key, hi in dict(hookCutSeconds=150,faceRatio=1,subjectFraction=1,silenceRatio=1).items():
        if key in m:
            metrics[key]=_number(m[key],0,hi)
    for key, choices in [('cameraDistribution',('static','zoom','pan','tilt','unknown')),
                         ('textDistribution',('top','bottom','left','inline','unknown'))]:
        if key in m:
            check(isinstance(m[key],dict))
            metrics[key]={k:_number(m[key][k],0,1) for k in choices if k in m[key]}
    unknown=meta.get('unknownFields',[])
    check(isinstance(unknown,list) and len(unknown)<=32)
    base['analysisMeta'] = dict(provider=_choice(meta.get('provider','local'),('local','agy','api','manual')),
                                model=safe_text(meta.get('model','default'),200),
                                analyzedWindowSeconds=_number(meta.get('analyzedWindowSeconds',0),0,150),
                                unknownFields=[safe_text(x,64) for x in unknown])
    bounded(base)
    return base

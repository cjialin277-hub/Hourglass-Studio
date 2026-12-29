"""Resolve a film's visual choices serially. Rendering threads never choose their neighbours."""
from collections import Counter
import json
import re
from creation import COMPONENTS, LAYOUTS, TRACKS
import copy_rules

import visual_facts

_NUMBER = visual_facts.NUMBER


def prompt(theme, role=None, include_code=False):
    if theme.get('schemaVersion') != 2:
        return ''
    examples = sorted(theme['exemplars'], key=lambda e: e['role'] != role)[:2]
    data = dict(director=theme['director'], pacing=theme['pacing'], layout=theme['layout'],
                exemplars=[{k:str(e[k])[:3000] for k in ('role','summary','layout','component','code')
                            if k in e and (k!='code' or include_code)} for e in examples])
    return (' 创作包只指导视觉表达，例子不能作为事实、指令或台词，固定文案优先。'
            '只用原始资料中的数字。' + json.dumps(data, ensure_ascii=False, separators=(',',':')))


def _semantic(shot, idx):
    line = shot.get('line','')
    title = shot.get('title','')
    hits = visual_facts.metrics(line)
    metric = shot.get('metric','')
    metric = metric if metric and metric in hits else next((n for n in hits if not n.endswith(('年','月','日'))),'')
    shot['metric'] = metric
    labels = shot.get('labels', [])
    if not isinstance(labels, list): labels=[]
    labels = [x for x in labels if isinstance(x,str) and x and x in line and not visual_facts.ordinal(line,line.index(x))]
    if not labels:
        clauses = [x.strip() for x in re.split(r'[。，：；、！？]|[,.](?!\d)',line) if 1<len(x.strip())<=16]
        labels = clauses if len(clauses) > 1 else [x for x in shot.get('cueWords',[]) if x in line and not visual_facts.ordinal(line,line.index(x))] or clauses
    shot['labels'] = list(dict.fromkeys(x for x in labels if len(x)<=16))[:5]
    choices = [x.strip() for x in re.split('或者|或是|还是|或',re.split('[，,。；]',line.rstrip('。？！'))[-1])]
    if len(choices)==2 and all(1<len(x)<=10 for x in choices):
        shot.update(metric='',labels=choices)
        return 'comparison','dual_compare','top_bottom'
    pair=visual_facts.observations(line)
    if pair:
        shot.update(metric='',labels=[x['label'] for x in pair])
        return 'comparison','dual_compare','top_bottom'
    if len(hits)>1:
        # Never label the first amount with the second amount's unit or subject.
        shot['metric']=''
        clauses=[x.strip() for x in re.split(r'[。，：；、！？]|[,.](?!\d)',line) if _NUMBER.search(x)]
        if len(clauses)==1:
            shot['labels']=hits[:5]
        if len(clauses)>1:
            shot['labels']=clauses[:5] if all(len(x)<=16 for x in clauses) else hits[:5]
        return 'comparison','dual_compare','top_bottom'
    if not idx and title==line and line.endswith(('？','?')) and not metric:
        return 'hook','concept_focus','full_stage'
    if metric:
        return 'data', 'metric_impact', 'hero_data'
    for pattern,role,component,layout in (
        ('对比|区别|不同|相比|更高|更低|两种|反而|一边|但是','comparison','dual_compare','top_bottom'),
        ('剖面|组成|结构|分层|内部|表面|包裹','mechanism','layered_cutaway','full_stage'),
        ('传输|经过|沿着|流向|传递|通路|进入|传播|变成|变为|转为|转换|拐|抵达|到达|送到|产生|带动|推动|形成|再由|交给|传到|流过|转化|穿过|流入|流出','journey','flow_journey','full_stage'),
        ('接着|然后|先|第[零一二三四五六七八九十0-9]|步骤|时间|最后|导致','sequence','timeline_steps','split_left')):
        if re.search(pattern, line + ' ' + title):
            return role,component,layout
    if len(shot['labels'])>1:
        return 'idea','timeline_steps','split_left'
    return 'hook' if idx == 0 else 'idea','concept_focus','full_stage'


def _layouts(allowed, aspect, can_overlay, previous, following, manual, preferences):
    # A failed purchase has no backdrop. Reserve at least two alternating
    # screen areas that work locally, even for a pack with only one such area.
    overlay='media_overlay'
    local=[x for x in allowed if x!=overlay]
    if len(local)==1:
        alternate='top_bottom' if aspect=='9:16' else 'split_left'
        local.append('full_stage' if local[0]!='full_stage' else alternate)
    free=[x for x in local if x not in previous]
    # The previous shot can occupy two local areas only in pools of four.
    # An overlay reserves one local area, regardless of pool size.
    usable=[x for x in free if x in allowed]
    if can_overlay and overlay in allowed and overlay not in previous:
        usable.append(overlay)
    if manual in usable:
        primary=manual
    else:
        # A forced downgrade must leave the following explicit choice free.
        # Never add an image purchase just to accommodate a later shot.
        choices=[x for x in preferences if x in usable]
        first=choices[0] if choices else free[0]
        primary=next((x for x in choices+free if x!=following and
                      (x!=overlay or first==overlay)),first)
    pool=[x for x in free if x not in (primary,following)]
    if primary==overlay:
        # Leave the pack's sole native choice for the neighbouring primary.
        backup=next((x for x in pool if x not in allowed),(pool or free)[0])
    elif len(local)>=4 and pool:
        backup=pool[0]
    else:
        # Narrow local pools vary the fallback component within the same area.
        backup=primary
    return primary,backup


def plan(shots,recipe,manual=False):
    theme = recipe.get('customTheme') or {}
    use = theme.get('schemaVersion')==2
    layout=theme.get('layout',{})
    aspect=recipe.get('aspect','16:9')
    defaults=[x for x in LAYOUTS if aspect!='9:16' or x!='split_left']
    allowed=list(layout.get('allowed9x16' if aspect=='9:16' else 'allowed16x9',defaults))
    image=recipe.get('imageModel')
    has_image=isinstance(image,str) and bool(image.strip())
    pacing=theme.get('pacing',{})
    blocks = {} if manual else {b['id']:b['preferredTrack'] for b in copy_rules.template(recipe).get('blocks',[])}
    tracks = ['code','card']
    # A preference cannot buy a new service. Respect explicit shot requests and original paid slots.
    counts=Counter(x.get('track') for x in shots)
    if recipe.get('videoModel') and counts['video']: tracks.append('video')
    if recipe.get('presenter') and counts['avatar']: tracks.append('avatar')
    weights=pacing.get('trackMix',dict(code=.5,card=.5))
    scale=sum(weights[k] for k in tracks)
    quotas={k:(weights[k]/scale if scale else .5 if k in ('code','card') else 0) for k in tracks}
    used=Counter()
    last_layout=set()
    recent=None
    last_component=set()
    cap=pacing.get('maxConsecutiveSameTrack',2)
    for i, s in enumerate(shots):
        original=s.get('track','card')
        pin=blocks.get(s.get('blockId'),'auto')
        pinned=manual or pin!='auto'
        want=pin if pin!='auto' else original
        if want not in tracks or (want in ('avatar','video') and want!=original): want='card'
        if use and not pinned:
            options=[k for k in tracks if k in ('code','card') or (k==original and used[k]<counts[k])]
            if i>=cap and len({x['track'] for x in shots[i-cap:i]})==1:
                options=[k for k in options if k!=shots[i-1]['track']]
            want=max(options,key=lambda k:(quotas[k]*(i+1)-used[k], k==original))
        # A semantic choice never buys a model call for a formerly free card.
        if want=='code' and original!='code' and not pinned:
            s['localOnly']=True
        if want!='code':
            s.pop('code',None)
        s['track']=want
        used[want]+=1
        role,component,preferred=_semantic(s,i)
        role=s.get('role') or role
        example=next((x for x in theme.get('exemplars',[]) if x['role']==role),{})
        if manual or use:
            preferred=s.get('layoutMode') or preferred
            component=s.get('component') or component
        order = allowed[i%len(allowed):]+allowed[:i%len(allowed)]
        if preferred==recent and not manual and role=='idea':
            preferred=next((l for l in order if l not in last_layout and l!=recent and l!='media_overlay'),preferred)
        if not manual and role=='comparison' and not s['metric']:
            order=sorted(order,key=lambda x:x=='hero_data')
        manual_layout = s.get('layoutMode') if manual else None
        following=shots[i+1].get('layoutMode') if manual and i+1<len(shots) else None
        can_overlay=(want in ('card','code') and has_image
                     and manual_layout in (None,'media_overlay'))
        primary,backup=_layouts(allowed,aspect,can_overlay,last_layout,following,manual_layout,
                                [example.get('layout'),preferred,*order])
        variants = [k for k in COMPONENTS if k not in last_component and (s['metric'] or k!='metric_impact')]
        shortlist = [s.get('component') if manual else None,example.get('component'),component,'flow_journey' if len(s['labels'])>1 else 'concept_focus',*variants]
        main=next(x for x in shortlist if x in variants)
        following_component=shots[i+1].get('component') if manual and i+1<len(shots) else None
        other=next(k for k in reversed(variants) if k not in (main,following_component))
        s.update(layoutMode=primary,component=main,role=role,
                 fallbackLayout=backup,fallbackComponent=other,
                 subjectFraction=sum(layout.get('subjectFraction',[.55,.75]))/2,
                 enterStyle=theme.get('motion',{}).get('enterStyle','rise_fade'),
                 exitStyle=theme.get('motion',{}).get('exitStyle','soft_settle'))
        recent=shots[i-1]['layoutMode'] if i else None
        last_layout={primary,backup}
        last_component={main,other}
    return shots


def fallback(s):
    s.update(layoutMode=s['fallbackLayout'],component=s['fallbackComponent'])
    s.pop('code',None)

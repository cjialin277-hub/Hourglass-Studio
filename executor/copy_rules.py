"""Writer-independent copy constraints. Only editorial fields go into the prompt."""
import json
import re

TRACKS = ('card', 'code', 'video', 'avatar')


def template(recipe):
    raw = recipe.get('copyTemplate')
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('文案模板格式无效')
    result = {k:v.strip() for k in ('persona','rhythm','outline','fixedOpening','fixedClosing')
              if isinstance((v:=raw.get(k)), str) and v.strip()}
    words = raw.get('forbiddenWords', [])
    if not isinstance(words, list):
        raise ValueError('请检查禁词表')
    result['locked'] = raw.get('locked') is True
    result['forbiddenWords'] = list(dict.fromkeys(w.strip() for w in words if isinstance(w, str) and w.strip()))
    if any(re.search(re.escape(w), result.get(k, ''), re.I) for w in result['forbiddenWords']
           for k in ('fixedOpening','fixedClosing')):
        raise ValueError('固定开场或收尾句含禁用词，请调整文案模板')
    blocks = result['blocks'] = []
    for i, b in enumerate(raw.get('blocks') or []):
        if not isinstance(b, dict) or b.get('enabled') is False:
            continue
        weight = b.get('shots', 1)
        if type(weight) is not int or not 1 <= weight <= 240:
            raise ValueError('请检查文案积木镜数')
        track = b.get('preferredTrack')
        blocks.append(dict(id=str(b.get('id') or 'b%d'%i), name=str(b.get('name') or ''),
                           pattern=str(b.get('pattern') or ''), mustHave=str(b.get('mustHave') or ''),
                           preferredTrack=track if track in TRACKS else 'auto', shots=weight))
    if len({b['id'] for b in blocks}) != len(blocks) or sum(b['shots'] for b in blocks)>240:
        raise ValueError('文案积木编号重复或镜数超过 240')
    return result


def instructions(t):
    if not t:
        return ''
    return ('。固定文案规则优先。只按启用积木的排列顺序写稿，每个积木满足必含要素，'
            'shots 是建议镜数。每镜以 blockId 标注对应积木编号，auto 轨按内容选择。'
            '首尾原句逐字保留，全稿不得出现禁用词。规则 ' +
            json.dumps(t,ensure_ascii=False,separators=(',',':')))


def hits(script, t):
    return [word for word in t.get('forbiddenWords', []) if any(
        re.search(re.escape(word), s['line'], re.I) for s in script['shots'])]


def _align(blocks, shots):
    """Honour a complete block map. Otherwise fit cumulative weights to actual shot count."""
    order = {b['id']:i for i,b in enumerate(blocks)}
    if {s.get('blockId') for s in shots} == set(order):
        shots.sort(key=lambda s:order[s['blockId']])
        return [blocks[order[s['blockId']]] for s in shots]
    total = sum(b['shots'] for b in blocks)
    count = len(shots)
    assigned = []
    cumulative = 0
    for i,block in enumerate(blocks):
        cumulative += block['shots']
        end = (count*cumulative + total//2)//total
        if count >= len(blocks):
            # Every enabled block receives a shot if enough original lines exist.
            end = min(count - (len(blocks)-i-1), max(end, len(assigned)+1))
        assigned.extend([block]*(end-len(assigned)))
    return assigned


def apply(script, t, manual=False):
    if not t:
        return script
    words = sorted(t['forbiddenWords'],key=len,reverse=True)
    forbidden = re.compile('|'.join(map(re.escape, words)), re.I) if words else None

    def clean(text):
        # Removal can itself join a previously split term. Each pass shortens the string.
        while forbidden and forbidden.search(text):
            text = forbidden.sub('',text).strip()
        return text.strip()

    script['title'] = clean(script['title'])
    shots = []
    for row in script['shots']:
        row['line'] = clean(row['line'])
        if not row['line'] or (words and not any(c.isalnum() for c in row['line'])):
            continue
        row['title'] = clean(row['title']) or row['line'][:16]
        row['visual'] = clean(row['visual']) or row['line'][:1600]
        shots.append(row)
    opening,closing = t.get('fixedOpening',''),t.get('fixedClosing','')
    if not shots:
        line = script['title'] or opening or closing
        if not line:
            raise ValueError('清除禁用词后没有可读内容')
        shots = [dict(line=line, title=line[:16], visual=line, track='card')]
    blocks = [] if manual else t['blocks']
    if blocks:
        # Short originals may use separate opening/closing shots to fill the structure.
        if len(shots)<len(blocks) and opening and not shots[0]['line'].startswith(opening):
            shots.insert(0,dict(line=opening,title=opening[:16],visual=opening,track='card'))
        if len(shots)<len(blocks) and closing and not shots[-1]['line'].endswith(closing):
            shots.append(dict(line=closing,title=closing[:16],visual=closing,track='card'))
        for row,b in zip(shots,_align(blocks,shots)):
            row.update(blockId=b['id'],blockName=b['name'])
            if b['preferredTrack']!='auto':
                row['track']=b['preferredTrack']
            if row['track']!='code':
                row.pop('code',None)
    if opening and not shots[0]['line'].startswith(opening):
        shots[0]['line'] = opening + ' ' + shots[0]['line']
    if closing and not shots[-1]['line'].endswith(closing):
        shots[-1]['line'] += ' ' + closing
    script['shots'] = shots
    if hits(script,t):
        raise ValueError('固定首尾与正文组合命中禁词，请调整文案模板')
    return script

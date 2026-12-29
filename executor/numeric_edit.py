"""Detect copy-dependent annotations on revoice. Never evaluate or rewrite scene source."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import re
import unicodedata


_DIGITS = {c: str(i) for i, c in enumerate('零一二三四五六七八九')}
_DIGITS.update({'〇':'0', '两':'2'})
_SCALE = dict(十=10, 百=100, 千=1000, 万=10_000, 亿=100_000_000)
_NUMERAL = r'[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二两三四五六七八九]+)?'
_UNIT = (r'(?:元|块钱?|圆|%|折|倍|小时|分钟|毫秒|秒|角|毛|分|公斤|千克|克|公里|千米|毫米|厘米|米|升|毫升|吨|'
         r'(?:m[Ll]|[Ll]|kg|g|km|cm|mm|m)(?![a-zA-Z])|'
         r'人|件|张|个|台|次|年|月|日|度|°C|°|GB|TB|MHz|Hz)')
_QUANTITY = re.compile(
    r'(百分之)?([负+−-]?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|' + _NUMERAL + r')'
    r'\s*(亿|万)?(' + _UNIT + r')?')
# A comma between JS array elements always separates values, never thousands.
_JS = re.compile(
    r"""//[^\n\r]*|/\*.*?\*/|(?P<quoted>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"""
    r'|[a-zA-Z_$][\w$]*|[\[\](){},]|(?P<number>(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?)', re.S)
_ESCAPE = re.compile(r'\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2}))')


def decimal_value(raw):
    """Parse a single Arabic or Chinese numeral, without its unit."""
    raw = unicodedata.normalize('NFKC', raw).strip().replace('−', '-').replace('负', '-')
    if raw.startswith(('+','-')):
        negative = raw.startswith('-')
        raw = raw[1:]
    else:
        negative = False
    if not raw or len(raw) > 64:
        raise ValueError('无效数值')
    value = _unsigned(raw)
    return value.copy_negate() if negative else value


def _unsigned(raw):
    if raw[0].isdigit() or raw.startswith('.'):
        return Decimal(raw.replace(',', ''))
    if not re.fullmatch(_NUMERAL, raw):
        raise ValueError('无效数词')
    whole, _, fraction = raw.partition('点')
    total = section = 0
    digits = ''
    for ch in whole:
        if ch in _DIGITS:
            digits += _DIGITS[ch]
        elif ch in '十百千':
            section += int(digits or '1') * _SCALE[ch]
            digits = ''
        else:
            section += int(digits or '0')
            if ch == '亿':
                total = (total + section) * _SCALE[ch]
            else:
                total += section * _SCALE[ch]
            section = 0
            digits = ''
    return Decimal(str(total + section + int(digits or '0')) + '.' +
                   ''.join(_DIGITS[c] for c in fraction))


_ONE = r'[\d零〇一二两三四五六七八九]'
# The last digit is tenths in "3块8", but belongs to the count in "3块一包".
SHORT_TENTH = _ONE + r'(?!\s*[\d零〇一二两三四五六七八九十百千万元件个张台次人年分秒米升克折%包瓶盒份袋本斤箱杯套条只支串块罐颗卷枚天周月小时])'
_MONEY = re.compile(r'(\d{1,3}(?:,\d{3})+|\d+|' + _NUMERAL + r')\s*(元|块钱?|圆)\s*'
                    rf'(?:(?P<j>{_ONE})\s*[角毛](?:\s*(?P<f>{_ONE})\s*分(?!钟))?'
                    rf'|[零〇0]?(?P<c>{_ONE})\s*分(?!钟)|(?P<half>半)'
                    rf'|(?P<short>{SHORT_TENTH}))')
_RANGE = re.compile(r'(?<=[\d零〇一二两三四五六七八九十百千万亿)])(\s*' + _UNIT +
                    r'?)\s*[-−]\s*(?=[负−+\d零〇一二两三四五六七八九十百千万亿-])')
# Integer base units keep equivalence exact even for minutes and hours.
_GROUPS = (
    {'元':100, '角':10, '毛':10, '分':1},
    {'折':10, '%':1},
    {'毫升':1, '升':1000, 'ml':1, 'mL':1, 'L':1000, 'l':1000},
    {'毫米':1, '厘米':10, '米':1000, '公里':1000000, '千米':1000000,
     'mm':1, 'cm':10, 'm':1000, 'km':1000000},
    {'克':1, '千克':1000, '公斤':1000, '吨':1000000, 'kg':1000, 'g':1},
    {'毫秒':1, '秒':1000, '分钟':60000, '小时':3600000},
)
_UNITS = {u: group for group in _GROUPS for u in group}


def compact_money(text):
    def collapse(m):
        if len(m[1])>24:
            return m[0]
        tenths = '5' if m['half'] else m['j'] or m['short'] or '0'
        amount = decimal_value(m[1]) + decimal_value(tenths)/10 + decimal_value(m['f'] or m['c'] or '0')/100
        return format(amount,'f')+'元'
    return _MONEY.sub(collapse,text)


def _quantities(text):
    # NFKC folds a Chinese clause boundary to an ASCII thousands separator.
    # Preserve 套餐1，200元 as two tokens while still supporting 1,200元.
    line=unicodedata.normalize('NFKC', (text or '').replace('，','；'))
    for match in _QUANTITY.finditer(compact_money(_RANGE.sub(r"\1至",line))):
        percent, sign, raw, scale, unit = match.groups()
        if len(raw) > 64:
            continue
        if not (percent or unit or scale) and raw in ('一','两','万','亿'):
            continue  # 一起、两者、万一 etc. are not reliable amounts
        if unit in ('块','块钱','圆'):
            unit = '元'
        if len(raw)>1 and raw[-1] in '万亿' and not scale:
            raw, scale = raw[:-1], raw[-1]
        value = _unsigned(raw)
        if unit == '折' and re.fullmatch('[一二三四五六七八九][零〇一二三四五六七八九]', raw):
            value /= 10
        if sign in ('负','−','-'):
            value = value.copy_negate()
        yield value, (scale or '') + ('%' if percent else unit or '')


def _canonical(pair):
    value, unit = pair
    if unit and unit[0] in '万亿':
        value, unit = value * _SCALE[unit[0]], unit[1:]
    if unit in _UNITS:
        group = _UNITS[unit]
        return value * group[unit], next(iter(group))
    return value, unit


def _changed(old, new):
    # Preserve duplicates and order. A swap leaves the set of amounts untouched.
    original = list(_quantities(old))
    old = list(map(_canonical, original))
    new = list(map(_canonical, _quantities(new)))
    if old == new:
        return set()
    removed = set(Counter(old) - Counter(new))
    shared = Counter(old) & Counter(new)

    def retained(items, counts):
        for item in items:
            if counts[item]:
                counts[item] -= 1
                yield item

    a = retained(old, shared.copy())
    b = retained(new, shared)
    removed.update(x for x, y in zip(a, b) if x != y)
    return {pair for pair in original if _canonical(pair) in removed}


def _aliases(quantities):
    """Bare numbers in drawings may use any compatible display scale."""
    values = set()
    for pair in quantities:
        values.add(pair[0])
        value, unit = _canonical(pair)
        values.add(value)
        if unit in _UNITS:
            values.update(value / factor for factor in _UNITS[unit].values())
        if abs(value) >= 10000 and unit in ('', '元'):
            values.update(value / (scale * _UNITS.get(unit, {}).get(unit, 1))
                          for scale in (10000, 100000000))
    return values


def _matches(text, stale):
    # Don't replace a year, volume or caption merely because the same digits
    # also occur in a price. Only unlabelled amounts need the bare aliases.
    exact = set(map(_canonical, stale))
    bare = _aliases(stale)
    untyped = {value for value, unit in exact if not unit}
    for pair in _quantities(text):
        value, unit = _canonical(pair)
        if (value, unit) in exact or (not unit and value in bare):
            return True
        if untyped and untyped.intersection(_aliases([pair])):
            return True
    return False


_GEOMETRY = {'gear','roundBox','circle','line','arcStroke','halo','ticks',
             'camera','svgPath','translate','rotate','scale','rect','arc','moveTo','lineTo'}
_TEXT_ARG = {'drawEtchedLabel':2, 'callout':4}


def _obsolete_scene(code, stale):
    # Only tokenize the saved scene. Never run user code to infer a value.
    stale = {v if isinstance(v, tuple) else (v, '') for v in stale}
    magnitudes = {abs(v) for v in _aliases(stale)}
    stack = []
    previous = ''
    for token in _JS.finditer(code):
        part = token[0]
        if part.startswith('/'):
            continue
        if part in ('(', '[', '{'):
            name = previous if part == '(' and re.fullmatch(r'[a-zA-Z_$][\w$]*',previous) else ''
            stack.append([part, name, 0])
        elif part in (')', ']', '}') and stack:
            stack.pop()
        elif part == ',' and stack:
            stack[-1][2] += 1
        elif token['quoted']:
            text = _ESCAPE.sub(lambda m: chr(int(m[1] or m[2], 16)), part[1:-1])
            if not re.match(r'^\s*[Mm]\s*[-+.\d]', text) and _matches(text, stale):
                return True
        elif token['number']:
            try:
                candidate = Decimal(part.replace('_',''))
            except InvalidOperation:
                continue
            if candidate in magnitudes:
                call = next(((name, i) for _,name,i in reversed(stack) if name), ('',0))
                name, index = call
                prefix = code[max(0,token.start()-100):token.start()].rstrip()
                suffix = code[token.end():token.end()+30].lstrip()
                if name in _TEXT_ARG:
                    if index == _TEXT_ARG[name]:
                        return True
                elif name not in _GEOMETRY:
                    if (name and name not in ('if','for','while','switch')
                            or any(bracket == '[' for bracket,_,_ in stack)
                            or re.search(r'(?:[?:+*/%-]|(?<![=!<>])=|\breturn)\s*[+-]?$',prefix)
                            or re.match(r'[+*/%-]',suffix)):
                        return True
        previous = part
    return False


def refresh(shot, before, explicit_visual):
    """Invalidate only copy-dependent fields; retain the frozen look and layout."""
    stale = _changed(before['line'], shot['line'])
    if not stale:
        return
    for key, limit in (('title',16), ('visual',1600)):
        if key == 'visual' and explicit_visual:
            continue
        if _matches(shot.get(key), stale):
            shot[key] = shot['line'][:limit]
    if _obsolete_scene(shot.get('code') or '', stale):
        shot.pop('code', None)

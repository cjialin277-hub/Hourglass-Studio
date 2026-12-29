"""Extract comparable observations from the current line only, never from model metadata."""
from decimal import InvalidOperation
import re
import unicodedata
from numeric_edit import decimal_value, SHORT_TENTH

CN='零〇一两二三四五六七八九十百千万亿'
DIGITS=r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:[.．]\d+)?'
CHINESE='['+CN+']+(?:点[零〇一两二三四五六七八九]+)?'
UNIT=r'(?:%|％|℃|°C|°|元|块钱?|圆|折|公斤|千克|克|公里|毫米|厘米|千米|毫升|升|小时|分钟|毫秒|秒|倍|年|月|日|天|次|人|件|个|吨|米|度|GB|TB|MHz|Hz)'
QUAL=r'不超过|不少于|低于|至少|大约|约|超过|至多|近|不到|上升|下降|多花|多付|少付|少花|节省|省下|省|相差|多出|差额为|增加|减少|增长|降低|提高'
# Do not start midway through 第十二件 / 第 12 件 after rejecting its prefix.
BOUND=rf'(?<![第每.．\d{CN}点])(?<!第 )(?<!每 )'
NUMBER=re.compile(BOUND+rf'(?:(?:{QUAL})\s*)?(?:[负+−-]?{DIGITS}(?:\s*(?:[万亿]?{UNIT}|[万亿]))?|百分之{CHINESE}|[负+−-]?{CHINESE}\s*{UNIT})')
BREAK=r'[。，：；、！？]|[,.](?!\d)'
OBS=re.compile(rf'(?P<num>{DIGITS}|{CHINESE})\s*(?P<unit>万元|亿元|{UNIT})')
GROUPS=('元','块钱','万元','亿元','秒','分钟','小时','公斤','吨','千克','公里','厘米','米','克','毫米','千米','升','毫升','人','件','个','次','%','GB','TB','天')


def ordinal(text, start):
    return text[:start].rstrip().endswith(('第','每'))


# A fragment is not a measurement. Keep the full spoken clause for compound units.
COMPOUND=re.compile(
    rf'(?:{DIGITS}|{CHINESE})\s*(?:元|块钱?|圆)\s*'
    rf'(?:[{CN}\d]+\s*[角毛](?:\s*[{CN}\d]+\s*分)?|[{CN}\d]+\s*分|半|{SHORT_TENTH})'
    rf'|(?:{DIGITS}|{CHINESE})\s*(?:小时|分(?:钟)?)\s*[{CN}\d.]+\s*(?:分|秒)')

# The renderer only depicts a ray entering a denser medium. Bind both media
# to a direction verb so a later comparison cannot supply the destination.
_RAY=r'\s*(?:斜着|斜)?(?:射入|射进|射向|射到|射进入|进入|入射到|传入|穿入|射至)\s*'
_DENSE=r'(?:水(?:中|里|面|体|滴)?|玻璃(?:中|里)?)'
_FORWARD=re.compile(r'空气(?:中|里)?'+_RAY+_DENSE)
_REVERSE=re.compile(_DENSE+_RAY+r'空气')


def metrics(line):
    if COMPOUND.search(line):
        return []
    return [m[0] for m in NUMBER.finditer(line) if not ordinal(line,m.start())
            and not (m[0].endswith('次') and line[m.end():].startswith(('弯','反射','折射')))]


def observations(line):
    """Two like units with explicit magnitudes. No axis for a discount, a delta or a range."""
    if COMPOUND.search(line):
        return []
    if re.search(rf'{QUAL}|[+−~～负-]|至多|至少|优惠|返还|便宜|贵了|立减|打折|折扣|加价|涨了|降了',line):
        return []
    parts=[x.strip() for x in re.split(BREAK,line) if x.strip()]
    if len(parts)!=2 or any(len(x)>16 for x in parts):
        return []
    items=[]
    for label in parts:
        matches=[m for m in OBS.finditer(label) if not ordinal(label,m.start())]
        if not matches:
            return []
        # A package size preceding the price is context, not the price. Two
        # prices in one clause are ambiguous; keep text rather than infer axes.
        token=matches[-1]
        unit=unicodedata.normalize('NFKC',token['unit'])
        if unit not in GROUPS or (len(matches)>1 and (unit not in ('元','万元','亿元') or
                any(m['unit'].endswith('元') for m in matches[:-1]))):
            return []
        if re.search(r'总共|合计|一共|差价|还差|节约|折合|省了|减少了|多了|少了',label):
            return []
        try:
            value=decimal_value(token['num'])
        except (ValueError,InvalidOperation,OverflowError):
            return []
        if not 0 <= value < 10**14:
            return []
        items.append(dict(label=label,value=float(value),word=token[0],unit=unit))
    if items[0]['unit']!=items[1]['unit'] or not any(x['value'] for x in items):
        return []
    def rate(s):
        # Different billing periods, packages and per-use prices do not
        # share a denominator. Unknown rate phrases fail closed to text.
        before,_,after=s['label'].partition(s['word'])
        axes=r'(?:小时|分钟|公斤|千克|公里|毫升|季度|个月|人|件|个|瓶|包|份|张|页|本|盒|袋|段|年|季|月|周|天|日|次|晚|秒|升|斤|克|米|杯|箱|套|台)'
        tags=re.findall(r'(?:每|按)'+axes+r'|单价|均价|单件|单次|(?:年|季|月|周|日)(?:付|费|租|卡)|包(?:年|月|季|周|天)',before)
        suffix=re.findall(r'(?:/|／|每|一)'+axes,after)
        if any(ch in before+after for ch in '每按/／') and not (tags or suffix):
            return None
        return tags,suffix
    rate0=rate(items[0])
    return items if rate0 is not None and rate0==rate(items[1]) else []


def diagram(line):
    """Only use a physical diagram when the line supplies the relation."""
    if re.search('并非|不再|不会|无法|没有|并不|不能|不传播|不传递|不振动|不反射|不折射|真空|市值|股市|资产|蒸发了.*元|智慧|心血',line):
        return ''
    if re.search('潜望镜|平行.*镜.*(?:光|反射)|光.*(?:两次反射|两次弯)',line):
        return 'periscope'
    if re.search('光线?|光束',line):
        if _REVERSE.search(line):
            return ''
        if _FORWARD.search(line) and not re.search('垂直|直射',line):
            return 'refract'
        if re.search('镜面反射|平面镜|入射角.*反射角',line):
            return 'reflect'
    if re.search('声波|声源|振膜|声音.*(?:振动|传播|空气)|振动.*(?:声音|空气)',line):
        return 'sound'
    if re.search('冰|固态|固体|干冰',line) and re.search('升华|直接.*(?:水蒸气|气态|气体)',line):
        return 'sublime'
    if re.search('水蒸气|水汽|液面|水分|水滴|水珠|雾气|水.*蒸发|蒸发.*水',line):
        if re.search('凝结|液化|水滴|冷凝',line) and '蒸发' not in line:
            return 'condense'
        if '蒸发' in line and not re.search('凝结|液化|水滴|冷凝',line):
            return 'evaporate'
    if re.search('并联',line) and re.search('分流|电流|电路|支路',line) and not re.search('断开|断路|短路',line):
        return 'parallel'
    return ''

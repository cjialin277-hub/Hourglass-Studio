"""Channel-local publication metrics. Nothing in this module uploads media."""
from collections import Counter, defaultdict
from contextlib import contextmanager
import csv
import fcntl
import io
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import time
import uuid

import pipeline
from external_work import DISPLAY, PLATFORMS, SLUGS, external as parse_work, identity, normal as _normal

METRICS = ('views','completionRate','hookRetention','ctr','engagementRate')
COUNTS = ('views','likes','comments','shares')
HEADERS = {
    'title': '视频标题|作品标题|标题|作品名称|视频名称|作品描述|视频描述|video title|content title',
    'externalId': '外部作品ID|视频ID|作品ID|作品链接|视频链接|作品编号|视频编号|内容|video id|video url|video|content|aweme_id|photo_id',
    'platform': '平台|来源平台',
    'windowHours': '观察窗口|观察时长|window',
    'views': '观看次数|观看量|播放量|播放次数|视频播放量|播放|总播放量|观看次数（次）|播放量（次）|视频观看次数|view count|play_count',
    'completionRate': '完播率|播放完成率|视频完播率|播放完播率|completion rate|video completion rate',
    'hookRetention': '开头留存|开头留存率|5秒完播率|5s完播率|3秒留存率|前3秒留存率|3秒完播率|hook retention rate',
    'ctr': '点击率|封面点击率|展示次数点击率|展示点击率|impressions click-through rate|click-through rate',
    'engagementRate': '互动率|视频互动率|engagement rate',
    'likes': '点赞量|点赞次数|点赞数|点赞|点赞数量|喜欢次数|likes',
    'comments': '评论数|评论量|评论|comments added',
    'shares': '分享量|转发量|转发数|分享数|分享|shares',
    'topicKey': '', 'filmId': '', 'channelId': '', 'copyId': '', 'styleId': '', 'sourceId': ''
}


def _header(value):
    return re.sub(r'[\W_]+','',_normal(value))


ALIASES = {_header(name):field for field, names in HEADERS.items() for name in [field,*names.split('|')] if name}


def _text(value,limit=200):
    if value is None:
        return ''
    if not isinstance(value,(str,int)) or isinstance(value,bool):
        raise ValueError('请检查报表的文字与编号格式')
    value=' '.join(str(value).split())
    if len(value)>limit:
        raise ValueError('报表字段过长')
    return value


def _platform(value,routes=()):
    name=_text(value,128)
    normalized=_normal(name)
    return PLATFORMS.get(normalized) or next(
        (r['label'] for r in routes if normalized in r['aliases']),name)


def _external(value,platform='',query_param=''):
    return parse_work(_text(value,2048),platform,query_param)


def _legacy_missing(platform,value):
    if value.startswith('https://'):
        return False
    return (platform==DISPLAY['wechat_mp'] and value=='s' or
            platform==DISPLAY['bilibili'] and value=='player.html' or
            platform==DISPLAY['reddit'] and not re.fullmatch('[a-zA-Z0-9]+',value))


def _number(field,value):
    token=_normal(value).replace(' ','')
    if token in ('','-','—','--','n/a','null','none'):
        return None
    multiplier=1
    if field in COUNTS:
        token=token.removesuffix('次')
        suffix=token[-1:]
        if suffix in ('万','亿','k','m'):
            multiplier={'万':10**4,'亿':10**8,'k':10**3,'m':10**6}[suffix]
            token=token[:-1]
    else:
        token=token.removesuffix('%')
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?',token):
        token=token.replace(',','')
    if not re.fullmatch(r'\d+(\.\d+)?',token):
        raise ValueError(f'{field} 请填写非负数字')
    n=float(token)*multiplier
    if field in COUNTS:
        if n>9007199254740991 or not n.is_integer():
            raise ValueError('次数请填写有效的非负整数')
        return int(n)
    if n>100:
        raise ValueError('百分比应在 0 至 100 之间')
    return round(n,4)


def _window(value):
    token=_normal(value or 24).replace(' ','').replace('小时','h')
    if token in ('7d','7天','7日','168h','168'):
        return 168
    if token in ('24','24h','72','72h'):
        return int(token.rstrip('h'))
    raise ValueError('观察窗口请选 24h、72h 或 7d')


def _report(q):
    raw=q.get('text')
    if not isinstance(raw,str) or len(raw.encode())>2*1024*1024:
        raise ValueError('请导入不超过 2 MB 的 UTF-8 报表')
    raw=raw.lstrip('\ufeff').strip()
    if q.get('format')=='json':
        items=json.loads(raw)
        if isinstance(items,dict):
            items=next((items[k] for k in ('records','rows','items','data') if k in items),[items])
        if not isinstance(items,list):
            raise ValueError('JSON 需要作品数组')
    elif q.get('format')=='csv':
        first=raw.split('\n',1)[0]
        items=csv.DictReader(io.StringIO(raw,newline=''),delimiter=max(',\t;',key=first.count),strict=True)
    else:
        raise ValueError('请选择 CSV 或 JSON')
    rows=[]
    for line,row in enumerate(items,1):
        if line>5000 or not isinstance(row,dict) or None in row:
            raise ValueError('请检查报表列数，每次最多 5000 行')
        data={ALIASES[_header(k)]:v for k,v in row.items() if _header(k) in ALIASES and v not in ('',None)}
        if (_normal(data.get('title','')) in ('总计','合计','total','totals') or
                _normal(data.get('externalId','')) in ('总计','合计','total','totals')):
            continue
        if not data.get('platform'):
            youtube=any(_header(k) in ('impressionsclickthroughrate','展示次数点击率','videopublishtime','视频发布时间') for k in row)
            data['platform']=q.get('platform') or ('YouTube' if youtube else '')
        data.setdefault('windowHours',q.get('windowHours') or 24)
        rows.append(data)
    if not rows:
        raise ValueError('未找到可导入的作品')
    return rows


@contextmanager
def _writer(root):
    folder=pipeline._safe(root/'Feedback')
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    path=pipeline._safe(folder/'.lock')
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _load(root):
    path=pipeline._safe(root/'Feedback'/'records.json')
    if not path.exists():
        return []
    rows=json.loads(path.read_text(encoding='utf-8'))
    def valid(row):
        return (isinstance(row,dict) and row.get('channelId') and row.get('id') and
                all(isinstance(row.get(k),str) for k in ('id','channelId','filmId','topicKey','title','platform','externalId')) and
                row.get('windowHours') in (24,72,168) and isinstance(row.get('updatedAt'),(float,int)) and
                all(k in row and (row[k] is None or type(row[k]) in (int,float) and math.isfinite(row[k])) for k in METRICS))
    if not isinstance(rows,list) or not all(valid(r) for r in rows):
        raise ValueError('回流记录格式有误，已保留原文件')
    return rows


def _films(root,channel):
    return [f for f in pipeline.list_jobs(root) if f.get('channelId','ch_default')==channel
            and f.get('state') in ('approved','awaiting_human')]


class _Index:
    """Keep bulk imports linear. One observation per work, platform and window."""
    def __init__(self,channel,films,records,routes=()):
        from conductor import topic_key
        self.channel=channel
        self.routes=routes
        self.films={f['id']:f for f in films}
        self.titles=defaultdict(set)
        for film in films:
            for key in (film.get('topicKey'),topic_key(film['title'])):
                if key:self.titles[key].add(film['id'])
        self.records=records
        self.bindings={}
        self.platforms=defaultdict(set)
        self.observations={}
        for record in records:
            if record['channelId']==channel:
                self.add(record)

    def add(self,row):
        platform=_normal(_platform(row['platform'],self.routes))
        external=identity(platform,row['externalId'])
        if external:
            self.platforms[external].add(platform)
            self.bindings[platform,external]=row
            self.observations[platform,row['windowHours'],'external',external]=row
        if row['filmId'] or not external:
            self.observations[platform,row['windowHours'],'local',row['filmId'] or row['topicKey']]=row

    def save(self,data):
        from conductor import topic_key
        if not isinstance(data,dict) or data.get('channelId',self.channel)!=self.channel:
            raise ValueError('请检查记录所属频道')
        platform=_platform(data.get('platform'),self.routes)
        pkey=_normal(platform)
        param=next((r['queryParam'] for r in self.routes if pkey in r['aliases']
                    and r['queryParam'] in ('url','code_or_url')),'')
        value=_external(data.get('externalId'),platform,param)
        external=identity(platform,value)
        # Some exports drop their platform column. A known identifier is only
        # unambiguous if exactly one platform in this channel has bound it.
        if not platform and external and self.platforms[external]:
            if len(self.platforms[external])>1:
                raise ValueError('该作品 ID 在多个平台出现，请指定平台')
            pkey=next(iter(self.platforms[external]))
            platform=_platform(self.bindings[pkey,external]['platform'],self.routes)
        hours=_window(data.get('windowHours'))
        bound=self.bindings.get((pkey,external),{})
        title=_text(data.get('title'),500)
        key=_text(data.get('topicKey')) or topic_key(title)
        if key and not re.fullmatch('[a-f0-9]{64}',key):
            key=topic_key(key)
        film_id=_text(data.get('filmId'))
        if film_id and bound.get('filmId') and film_id!=bound['filmId']:
            raise ValueError('该平台作品 ID 已绑定其他成片')
        film_id=film_id or bound.get('filmId','')
        matches=self.titles.get(key,set())
        if not film_id and len(matches)==1:
            film_id=next(iter(matches))
        if film_id and film_id not in self.films:
            raise ValueError('只能记录本频道已确认或待审成片')
        film=self.films.get(film_id,{})
        title=film.get('title') or bound.get('title') or title
        if not title and not external:
            raise ValueError('请指定成片、作品标题或外部作品 ID')
        key=film.get('topicKey') or bound.get('topicKey') or topic_key(title)
        old=self.observations.get((pkey,hours,'external',external))
        local=self.observations.get((pkey,hours,'local',film_id or key))
        if not old and local and (film_id or not external or not local['externalId']):
            if external and local['externalId'] and identity(platform,local['externalId'])!=external:
                # A malformed 139 ID cannot be reconstructed. Only a direct edit of
                # the selected record may correct it, never a CSV title match.
                if local['id']!=data.get('recordId') or not _legacy_missing(platform,local['externalId']):
                    raise ValueError('同一成片在该平台和窗口已绑定其他作品 ID')
            old=local
        if old and not value.startswith('https://') and old['externalId'].startswith('https://'):
            value=old['externalId']
        record=dict(old or {})
        record.update(filmId=film_id,channelId=self.channel,title=title,topicKey=key,platform=platform,
                      externalId=value or record.get('externalId',''),windowHours=hours)
        for field in ('copyId','styleId','sourceId'):
            record[field]=(film.get(field,'') if film else bound.get(field) or _text(data.get(field)) or record.get(field,''))
        for field in (*METRICS,*COUNTS[1:]):
            value=_number(field,data.get(field))
            if value is not None or field not in record:
                record[field]=value
        if not any(record.get(k) is not None for k in METRICS) and not record['externalId']:
            raise ValueError('请至少填写一个指标或绑定外部作品 ID')
        if not old:
            record.update(id=uuid.uuid4().hex,createdAt=time.time_ns()//1000)
            self.records.append(record)
        else:
            old.update(record)
            record=old
        record['updatedAt']=time.time_ns()//1000
        self.add(record)
        return record


def _terms(title):
    tokens=set()
    for token in re.findall(r'[a-z][a-z0-9]{1,30}|[\u3400-\u9fff]+',_normal(title)):
        if token.isascii():
            if token not in ('the','and','of','for','in','is','how','what','why','to','you'):
                tokens.add(token)
        else:
            for part in re.split('为什么|如何|怎么|为何|到底|什么|一个|哪些|怎样|[的了是与和有在会吗你我]',token):
                for size in (2,3):
                    tokens.update(part[i:i+size] for i in range(len(part)-size+1))
    return tokens


def _signal(samples):
    ranked=sorted((r for r in samples if r['views'] is not None),key=lambda r:-r['views'])
    if len(ranked)<2 or ranked[0]['views']==ranked[-1]['views']:
        return [],[]
    center=median(r['views'] for r in ranked)
    cutoff=ranked[math.ceil(len(ranked)*.3)-1]['views']
    leaders=[r for r in ranked if r['views']>center and (r['views']>=cutoff or r['views']>center*1.25)]
    terms=Counter(t for r in leaders for t in _terms(r['title']))
    frequent=[t for t,n in terms.items() if n>=min(len(leaders),2)]
    popular=sorted(frequent or terms,key=lambda t:(-terms[t],len(t),t))[:32]
    sources=sorted({r['sourceId'] for r in leaders if r.get('sourceId')})
    return popular,sources


def _shot_length(root,films):
    lengths=[]
    for film in [f for f in films if f['state']=='approved'][:12]:
        try:
            home=root/'Films'/film['id']
            folder=Path(film['folder'])
            if home.parent!=root/'Films' or (folder!=home and not
                    (folder.parent==home and re.fullmatch(r'rev-[a-f0-9]{32}',folder.name))):
                continue
            path=pipeline._safe(folder/'clock.json')
            if path.stat().st_size>4_000_000:
                continue
            shots=json.loads(path.read_text())['shots']
            counts=[len(re.sub(r'\s+','',s['line'])) for s in shots if isinstance(s,dict) and s.get('line')]
            if counts:
                lengths.append(sum(counts)/len(counts))
        except (ValueError,KeyError,TypeError,OSError):
            continue
    return max(1,round(median(lengths))) if lengths else None


def _mentor(root,channel,samples):
    try:
        path=pipeline._safe(root/pipeline.RECIPE)
        if path.stat().st_size>4_000_000:
            return ''
        channels=json.loads(path.read_text())['channels']
        profile=next(c for c in channels if c['id']==channel)
        templates={t['id']:t for t in profile['templates'] if t.get('locked') is False}
    except (OSError,ValueError,StopIteration,KeyError,TypeError,AttributeError):
        return ''
    for field in ('views','completionRate'):
        groups=defaultdict(list)
        for row in samples:
            if row.get('copyId') and row[field] is not None:
                groups[row['copyId']].append(row[field])
        order=sorted(groups,key=lambda key:(-median(groups[key]),key))
        if len(order)<2 or order[0] not in templates:
            continue
        best,other=[median(groups[k]) for k in order[:2]]
        if best>0 and best>=other*1.2:
            template=templates[order[0]]
            name=str(template.get('name') or order[0])[:36]
            rhythm=str(template.get('rhythm') or '')[:72]
            return '可借鉴未锁定模板「'+name+'」的叙事节奏'+('（'+rhythm+'）' if rhythm else '')+'。'
    return ''


def _derive(root,channel,records,films):
    # One independent film counts once. Prefer the longest observed window
    # for each metric, retaining earlier measurements where the new one is blank.
    unique={}
    for row in sorted(records,key=lambda r:(r['windowHours'],r['updatedAt'])):
        if any(row.get(k) is not None for k in METRICS):
            work=row['filmId'] or (_normal(_platform(row['platform'])),identity(row['platform'],row['externalId']) or row['topicKey'])
            prior=unique.get(work,{})
            unique[work]={**row,**{k:prior[k] for k in METRICS if row[k] is None and k in prior}}
    samples=sorted(unique.values(),key=lambda r:r['updatedAt'])
    medians={}
    for field in METRICS:
        values=[r[field] for r in samples if r.get(field) is not None]
        if values:medians[field]=median(values)
    result=dict(count=len(samples),medians=medians,writingGuidance='',hotTerms=[],hotSources=[],
                hookLow=False,averageShotChars=None)
    if len(samples)<3:
        return result
    result['hotTerms'],result['hotSources']=_signal(samples)
    hooks=[r['hookRetention'] for r in samples if r.get('hookRetention') is not None]
    notes=[]
    if hooks:
        recent=median(hooks[len(hooks)//2:])
        previous=hooks[:len(hooks)//2]
        result['hookLow']=recent<50 or (bool(previous) and median(previous)-recent>=5)
        if result['hookLow']:
            notes.append('近期实盘开头留存偏低：首镜第一句必须在 18 字内直奔反常识结论或具体利益冲突，删掉一切背景寒暄。')
    mentor=_mentor(root,channel,samples)
    if mentor:notes.append(mentor)
    length=_shot_length(root,films)
    result['averageShotChars']=length
    if length:
        target=max(1,round(length*.85)) if medians.get('completionRate',100)<50 else length
        notes.append(f'已确认成片每镜约 {length} 字。每镜控制在 {target} 字左右，一句一意，转折处切镜。')
    if notes:
        result['writingGuidance']=('以锁定文案规则为先。已锁定时仅精简措辞，不改段落积木与固定金句。严禁把旧片统计数字写入台词。'+''.join(notes))[:500]
    return result


def derive_channel_feedback(root,channel_id):
    root=pipeline.workspace(root)
    records=[r for r in _load(root) if r['channelId']==channel_id]
    return _derive(root,channel_id,records,_films(root,channel_id))


def score_topics(topics,insights):
    """Stable ties preserve the incoming order and never mutate the topic pool."""
    hot=set(insights.get('hotTerms',[]))
    sources=set(insights.get('hotSources',[]))
    def rank(topic):
        row=topic if isinstance(topic,dict) else {'title':topic}
        return int(row.get('sourceId') in sources)+len(hot & _terms(row.get('title','')))
    return sorted(topics,key=rank,reverse=True) if hot or sources else list(topics)


def _routes(root):
    import monitor
    result=[]
    for r in monitor.routes(root):
        if r.get('mode')!='detail':
            continue
        slug=r['platform']
        label=PLATFORMS.get(_normal(slug)) or r.get('platformLabel') or slug
        aliases={_normal(slug),_normal(label)}
        if slug in DISPLAY:
            aliases.update(k for k,v in SLUGS.items() if v==slug)
        result.append(dict(id=r['routeId'],platform=label,label=label,slug=slug,
                           aliases=sorted(aliases),queryParam=r['queryParam']))
    return result


def _sync(root,channel,q,routes):
    import monitor
    record=next((r for r in _load(root) if r['channelId']==channel and r['id']==q.get('recordId')),None)
    if not record or not record['externalId']:
        raise ValueError('请先绑定并保存外部作品 ID')
    platform=_platform(record['platform'],routes)
    route=next((r for r in routes if r['id']==q.get('routeId') and
                _normal(platform) in r['aliases']),None)
    if not route:
        raise ValueError('请配置本平台的公开统计路由')
    param=route['queryParam']
    external=_external(record['externalId'],platform,param)
    if _legacy_missing(platform,external):
        raise ValueError('原作品 ID 不完整，请重新粘贴公开作品链接并保存')
    if param=='url' and not external.startswith('https://'):
        if platform==DISPLAY['wechat_mp']:
            external=_external('https://mp.weixin.qq.com/s/'+external,platform,param)
        elif platform==DISPLAY['linkedin'] and '-activity-' in external:
            external=_external('https://www.linkedin.com/posts/'+external+'/',platform,param)
        else:
            raise ValueError('此平台同步需要完整的公开作品链接，请先重新保存')
    key=q.get('_monitorKey') or q.get('_tikhubKey')
    if not isinstance(key,str) or not key.strip():
        raise ValueError('请先配置 TikHub 密钥')
    metrics=monitor.detail(root,channel,key,q['routeId'],external)
    data={k:metrics.get(k) for k in COUNTS}
    if metrics.get('engagementRate') is not None:
        data['engagementRate']=round(float(metrics['engagementRate'])*100,4)
    # A platform can have both a URL and an ID detail route. The wire
    # parameter need not be identical to the saved work's canonical key.
    stored=record['externalId'] if record['externalId'].startswith('https://') else external
    return dict(data,externalId=stored,**{k:record[k] for k in ('filmId','platform','windowHours')})


def execute(root,q):
    from conductor import atomic
    root=pipeline.workspace(root)
    channel=_text(q.get('channelId'),128)
    if not re.fullmatch(r'[A-Za-z0-9_-]+',channel):
        raise ValueError('请指定有效频道')
    action=q.get('action','list')
    films=_films(root,channel)
    try:
        routes=_routes(root)
    except (ImportError,ValueError,KeyError,OSError):
        routes=[]
    if action=='sync':
        # Never hold a file lock while the user-requested read-only query runs.
        items=[_sync(root,channel,q,routes)]
    elif action=='save':
        items=[q.get('record')]
    elif action=='import':
        items=_report(q)
    elif action=='list':
        items=[]
    else:
        raise ValueError('未知回流操作')
    saved=''
    if items:
        with _writer(root):
            rows=_load(root)
            index=_Index(channel,films,rows,routes)
            for i,item in enumerate(items,1):
                try:
                    saved=index.save(item)['id']
                except ValueError as exc:
                    raise ValueError(f'第 {i} 条记录：{exc}') from exc
            atomic(pipeline._safe(root/'Feedback'/'records.json'),rows)
    else:
        rows=_load(root)
    records=sorted((r for r in rows if r['channelId']==channel),key=lambda r:-r['updatedAt'])
    records=[dict(row,platform=_platform(row['platform'],routes)) for row in records]
    return dict(records=records,insights=_derive(root,channel,records,films),detailRoutes=routes,
                platformLabels=list(dict.fromkeys(DISPLAY.values())),
                imported=len(items),savedId=saved)

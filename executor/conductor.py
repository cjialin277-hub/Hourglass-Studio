"""One draft, one audio master, parallel pictures, a physical check and a human queue."""
import hashlib, time, re, unicodedata, uuid, os, json, concurrent.futures, tempfile, shutil
from pathlib import Path
import providers, stage_webkit, media, pipeline

def atomic(path,data):
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False,indent=2)
    os.replace(f.name,path)

def text(value):
    return ' '.join(value.split()) if isinstance(value,str) else ''

def topic_key(title):
    normalized=''.join(c for c in unicodedata.normalize('NFKC',text(title)[:200]).casefold() if c.isalnum())
    return hashlib.sha256(normalized.encode()).hexdigest() if normalized else ''

def topic_pool(topics):
    seen=set()
    for item in topics:
        if isinstance(item,str):item={'title':item}
        if not isinstance(item,dict) or item.get('deleted'):continue
        def invalid(x):
            return not any(c.isalnum() for c in x) or '�' in x
        title=text(item.get('title'))
        if re.fullmatch(r'(?i)\[?(已删除|内容已删除|已删帖|deleted|removed|private video|deleted video)\]?',title):continue
        if invalid(title):
            title=next((text(item.get(k)) for k in ('description','summary','intro','spokenText','originalBody','text','body') if not invalid(text(item.get(k)))), '')
        if re.fullmatch(r'(?i)\[?(已删除|内容已删除|已删帖|deleted|removed|private video|deleted video)\]?',title):continue
        if invalid(title) and isinstance(item.get('shots'),list):
            title=next((text(row.get('line'))[:24] for row in item['shots'] if isinstance(row,dict) and not invalid(text(row.get('line')))), '')
        key=topic_key(title)
        if not key or '\ufffd' in title or key in seen:continue
        source=text(item.get('id'))
        if source and 'id:'+source in seen:continue
        seen.add(key)
        if source:seen.add('id:'+source)
        yield dict(item,title=title[:200])

def make_shots(draft):
    shots=[]
    for row in draft.get('shots') or []:
        if not isinstance(row,dict) or not text(row.get('line')):continue
        s={k:text(row.get(k)) for k in ('title','visual','line','track')}
        if len(s['line'])>4096:raise ValueError('单镜口播超过 4096 字，请拆分')
        if s['track'] not in ('code','card','video','avatar'):s['track']='card'
        if not s['title']:s['title']=s['line'][:16]
        if s['track']=='code' and isinstance(row.get('code'),str):s['code']=row['code'][:50000]
        s['board']=len(shots)%3
        shots.append(s)
    if not shots or len(shots)>240:raise ValueError('没有可用的分镜台词或分镜过多')
    return shots

def local_code(s):
    # Explicitly offline code shots can use a small set of deterministic motifs.
    cue=(s.get("visual") or s.get("line") or "").casefold()
    board=int(s.get("board",0))%3
    patterns=(r"齿轮|机械|gear",r"转动|循环|轨道|orbit|loop",r"芯片|服务器|数据|server|chip")
    choice=next((i for i,words in enumerate(patterns) if re.search(words,cue)),board)
    body=('kit.gear(0,0,.38,18,p*4);kit.orbitRing(0,0,.67,kit.aux,p)',
          'kit.dashedFrame(0,0,1.6,1.25,kit.aux,p);kit.loopTrack(0,0,.61,.4,p*2)',
          'kit.miniServer(0,0,.94,.84,p);kit.orbitRing(0,0,.75,kit.accent,p)')[choice]
    return 'export function createScene(kit,spec){return (frame,t,p)=>{'+body+'}}'

def shot_clip(folder,idx,s,recipe,name):
    started=time.monotonic()
    out=folder/name
    frames=s['frames']
    aspect=recipe.get('aspect','16:9')
    track=s['track']
    errors=[];mode=track;tries=0
    def local(code=''):
        stage_webkit.render(out,dict(s,code=code),frames,recipe.get('world','apple_white_lab'),aspect=aspect)
        media.visual(out,frames,aspect=aspect)
    def board():
        nonlocal mode
        mode='quick22'
        local()
    if track in ('video','avatar'):
        asset=folder/('source-%03d.mp4'%idx)
        def attempt(n):
            nonlocal tries
            tries=n
            providers.cloud(s,recipe,asset,folder/('voice-%03d.wav'%idx),frames)
            return True
        def fallback(exc):
            nonlocal mode
            errors.append(type(exc).__name__)
            poster=folder/('source-%03d.jpg'%idx)
            if poster.is_file():
                try:
                    media.normalize(poster,out,frames,True,aspect=aspect)
                    media.visual(out,frames,aspect=aspect)
                    mode='push'
                    return
                except Exception as exc:errors.append(type(exc).__name__)
            board()
        # Once a result exists, local conversion or validation must never submit another cloud task.
        if providers.submit_poll_retry_or_fallback(attempt,fallback):
            try:
                media.normalize(asset,out,frames,aspect=aspect)
                media.visual(out,frames,aspect=aspect)
            except Exception as exc:
                fallback(exc)
    elif track=='code':
        motion=recipe.get('motionEngine') or recipe.get('engine','local')
        try:
            code=s.get('code')
            if recipe.get('motionEngine')=='local' or (not code and motion=='local'):
                code=local_code(s)
                s['code']=code
            tries=1
            if not code and motion!='local':
                code=providers.make_code(s,recipe if recipe.get('motionEngine') else dict(recipe,motionEngine=motion,motionModel=recipe.get('model','')))
                s['code']=code
            if not code:raise ValueError('缺少动画函数')
            local(code)
        except providers.Fatal:raise
        except Exception as err:
            errors.append(type(err).__name__)
            try:
                if motion=='local':raise ValueError('本地板型')
                code=providers.fix_code(s,recipe,str(err)[:400])
                if not code:raise ValueError('未得到修正代码')
                tries=2;local(code);s['code']=code
            except providers.Fatal:raise
            except Exception as exc:
                errors.append(type(exc).__name__);board()
    else:local()
    s.update(clip=name,mode=mode,attempts=tries,errors=errors,substituted=mode in ('push','quick22'),
             renderSeconds=round(time.monotonic()-started,3))
    return s

def produce(root,topic,recipe,batch):
    start=time.monotonic()
    aspect=recipe.get('aspect','16:9')
    if aspect not in ('16:9','9:16'):raise ValueError('画幅无效')
    ident=uuid.uuid4().hex
    folder=root/'Films'/ident
    if folder.resolve()!=folder:raise ValueError('成片目录不能为链接')
    folder.mkdir(parents=True)
    row=dict(id=ident,topicKey=topic_key(topic['title']),title=topic['title'],state='drafting',path='',folder=str(folder),duration=0,
             fallback=0,total=0,batch=batch)
    pipeline.save(root,row)
    try:
        draft=providers.draft(topic,recipe)
        shots=make_shots(draft)
        row.update(total=len(shots),state='producing')
        pipeline.save(root,row)
        def voice(n):providers.speak([s['line'] for s in shots],recipe,folder/'master.wav')
        def unavailable(err):raise ValueError('配音失败，请检查音色、订阅或余额') from err
        providers.submit_poll_retry_or_fallback(voice,unavailable)
        plan=media.clock(folder,shots)
        plan.update(aspect=aspect,title=row['title'],world=recipe.get('world','apple_white_lab'),voice=recipe.get('voice','Tingting'))
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            it=iter(enumerate(shots))
            work=set()
            def feed():
                for i,s in it:
                    work.add(pool.submit(shot_clip,folder,i,s,recipe,'clip-%03d.mp4'%i))
                    if len(work)==3:break
            feed()
            while work:
                done,work=concurrent.futures.wait(work,return_when=concurrent.futures.FIRST_COMPLETED)
                if any(f.exception() for f in done):
                    if work:concurrent.futures.wait(work)
                    for task in sorted(done|work,key=lambda f:not isinstance(f.exception(),providers.Fatal)):task.result()
                feed()
        path=folder/'film.mp4'
        plan['physical']=media.merge(folder,plan,path)
        plan['fallback']=sum(s['substituted'] for s in shots)
        plan['seconds']=round(time.monotonic()-start,3)
        atomic(folder/'clock.json',plan)
        row.update(path=str(path),state='awaiting_human',duration=plan['frames']/60,fallback=plan['fallback'])
        pipeline.save(root,row)
        return row
    except Exception as e:
        row.update(state='failed')
        pipeline.save(root,row)
        raise

def execute(root,q):
    if q['op']=='list':return pipeline.list_jobs(root)
    if q['op']=='vidmuseStatus':return providers.vidmuse_status()
    if q['op']=='capabilities':
        return providers.capabilities(q.get('recipe',{}),probe=q.get('probe') is True)
    if q['op'] in ('jianying','relink'):
        import jianying
        if q['op']=='relink':return jianying.relink(q['directory'],root=root)
        return jianying.export(root,q)
    if q['op']=='batch':return batch(root,q)
    if q['op'] in ('produce','redo','recover'):
        with pipeline.exclusive(root) as root:
            recovery=pipeline.recover(root)
            if q['op']=='recover':return recovery
            if q['op']=='redo':
                import edit
                return edit.execute(root,q)
            topic=next(topic_pool(q['topics']),None)
            if not topic:raise ValueError('没有可用标题或简介')
            return produce(root,topic,q.get('recipe',{}),uuid.uuid4().hex)
    if q['op']=='approve':
        import edit
        return edit.execute(root,q)
    raise ValueError('未知请求')

def batch(root,q):
    with pipeline.exclusive(root) as root:
        pipeline.recover(root)
        return _batch(root,q)

def _batch(root,q):
    """A completed file, never a submitted topic, consumes one batch slot."""
    target=q.get('count',4)
    if type(target) is not int or target not in range(1,5):raise ValueError('一次可制作 1 至 4 条')
    root.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    report=dict(batch=uuid.uuid4().hex,target=target,films=[],complete=0,skipped=[],reason='选题用尽')
    streak=0
    path=root/('batch-'+report['batch']+'.json')
    finished=set()
    if q.get('allowRepeat') is not True:
        for entry in pipeline.list_jobs(root):
            if entry.get('state') in ('awaiting_human','approved'):
                finished.add(entry.get('topicKey') or topic_key(entry.get('title')))
    report['alreadyMade']=0
    for item in topic_pool(q['topics']):
        if topic_key(item['title']) in finished:
            report['alreadyMade']+=1
            continue
        if shutil.disk_usage(root).free<1024**3:
            report['reason']='磁盘剩余不足 1 GB'
            break
        try:
            film=produce(root,item,q.get('recipe',{}),report['batch'])
            if film['state']!='awaiting_human' or film['total']<1:raise ValueError('未取得待审成片')
        except providers.Fatal as e:
            report['reason']=str(e)[:180];break
        except Exception as e:
            report['skipped'].append(dict(title=item['title'],kind=type(e).__name__))
            continue
        report['films'].append(film)
        report['complete']+=1
        streak=streak+1 if film['fallback']*5>film['total']*3 else 0
        if report['complete']==target:
            report['reason']='已达上限';break
        if streak>=2:
            report['reason']='连续两条替补镜头超过 60%，请核对素材服务';break
        atomic(path,dict(report,reason='制作中',seconds=round(time.monotonic()-start,3)))
    report['seconds']=round(time.monotonic()-start,3)
    report['summary']='本批完成 %d/%d 条 · %.1f 秒 · %s'%(report['complete'],target,report['seconds'],report['reason'])
    if report['alreadyMade']:report['summary']+=' · 跳过已完成 %d 题'%report['alreadyMade']
    atomic(path,report)
    return report

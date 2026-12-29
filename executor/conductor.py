"""One draft, one audio master, parallel pictures, a physical check and a human queue."""
import hashlib, time, re, unicodedata, uuid, os, json, concurrent.futures, tempfile, shutil
from pathlib import Path
import providers, stage_webkit, media, pipeline, copy_rules, director_plan, creation

def atomic(path,data):
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        try:
            json.dump(data,f,ensure_ascii=False,allow_nan=False,indent=2)
            f.close()
            os.replace(f.name,path)
        finally:
            Path(f.name).unlink(missing_ok=True)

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

def make_shots(draft,modern=False):
    shots=[]
    for row in draft.get('shots') or []:
        if not isinstance(row,dict) or not text(row.get('line')):continue
        s={k:text(row.get(k)) for k in ('title','visual','line','track')}
        s['line']=row['line'].strip()
        for k in ('blockId','blockName'):
            if row.get(k):s[k]=text(row[k])[:100]
        if len(s['line'])>4096:raise ValueError('单镜口播超过 4096 字，请拆分')
        if s['track'] not in ('code','card','video','avatar'):s['track']='card'
        if not s['title']:s['title']=s['line'][:16]
        s['cueWords']=media.cue_words(s,row.get('cueWords'))
        if isinstance(row.get('labels'),list):
            s['labels']=[text(v)[:24] for v in row['labels'][:6] if text(v)]
        for k,limit in (('metric',24),('role',32)):
            if text(row.get(k)):s[k]=text(row[k])[:limit]
        if s['track']=='code' and isinstance(row.get('code'),str):s['code']=row['code'][:50000]
        if modern and row.get('layoutMode') in creation.LAYOUTS:s['layoutMode']=row['layoutMode']
        if modern and row.get('component') in creation.COMPONENTS:s['component']=row['component']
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

def _pin_presenter(root,shot,recipe):
    # Bind the exact bytes sent to the cloud to the original channel, even for
    # legacy recipes with an external PNG. Never store the external path.
    portrait=providers.presenter_bytes(recipe['presenter'])
    sha=hashlib.sha256(portrait).hexdigest()
    directory=pipeline._safe(root/'Presenters')
    directory.mkdir(mode=0o700,exist_ok=True)
    channel=recipe.get('channelId') or 'ch_default'
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',channel):
        channel='ch_default'
    name=channel+'-'+sha[:20]+'.jpg'
    dest=pipeline._safe(directory/name)
    if dest.exists():
        if not dest.is_file() or dest.stat().st_size!=len(portrait) or dest.read_bytes()!=portrait:
            raise ValueError('工作区中的主持人照片已损坏')
    else:
        with tempfile.NamedTemporaryFile(dir=directory,delete=False) as f:
            try:
                f.write(portrait)
                f.close()
                os.replace(f.name,dest)
            finally:
                Path(f.name).unlink(missing_ok=True)
    shot.update(presenterRef=name,portraitSHA=sha)
    return dict(recipe,_presenterJPEG=portrait)


def shot_clip(folder,idx,s,recipe,name):
    started=time.monotonic()
    out=folder/name
    frames=s['frames']
    aspect=recipe.get('aspect','16:9')
    track=s['track']
    errors=[];mode=track;tries=0
    modern=(recipe.get('customTheme') or {}).get('schemaVersion')==2
    backdrop=None
    if modern and track in ('code','card') and s.get('layoutMode')=='media_overlay':
        plate=pipeline._safe(folder/('overlay-%03d.jpg'%idx))
        if recipe.get('imageModel') or plate.exists():
            try:
                if not plate.exists():
                    providers.overlay(s,recipe,plate)
                if not 100<plate.stat().st_size<=8*1024*1024:
                    raise ValueError('无效底图')
                backdrop=plate.read_bytes()
                if not backdrop.startswith(b'\xff\xd8\xff'):
                    raise ValueError('底图需要转换')
            except providers.Fatal:raise
            except Exception as exc:
                backdrop=None
                errors.append(type(exc).__name__)
                s['overlayFallback']=True
            else:s.pop('overlayFallback',None)
        else:s.pop('overlayFallback',None)
    else:s.pop('overlayFallback',None)
    def local(code=''):
        theme = recipe.get('customTheme')
        stage_webkit.render(out,dict(s,code=code),frames,recipe.get('world','apple_white_lab'),
                            aspect=aspect, **({'customTheme':theme} if theme else {}),
                            **({'backdropImage':backdrop} if backdrop is not None else {}))
        media.visual(out,frames,aspect=aspect)
    def board():
        nonlocal mode,backdrop
        mode='semantic30' if modern else 'quick22'
        if modern:
            backdrop=None
            s.setdefault('fallbackLayout',s.get('layoutMode','full_stage'))
            s.setdefault('fallbackComponent',s.get('component','concept_focus'))
            director_plan.fallback(s)
        local()
    if track=='avatar':
        s['avatarModel']=recipe.get('avatarModel') or 'heygen-avatar6'
    if track in ('video','avatar'):
        asset=folder/('source-%03d.mp4'%idx)
        options=recipe
        def attempt(n):
            nonlocal tries,options
            tries=n
            if track=='avatar' and recipe.get('presenter') and not (s.get('avatarAsset') or s.get('presenterRef')):
                options=_pin_presenter(pipeline.workspace(recipe['_workspace']),s,recipe)
            providers.cloud(s,options,asset,folder/('voice-%03d.wav'%idx),frames)
            return True
        def fallback(exc):
            nonlocal mode
            errors.append(type(exc).__name__)
            poster=folder/('source-%03d.jpg'%idx)
            if not modern and poster.is_file():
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
    elif s.get('overlayFallback'):
        # Optional backdrop failed. Never submit another job or ask for a paid repair.
        board()
    elif track=='code':
        motion=recipe.get('motionEngine') or recipe.get('engine','local')
        if modern and s.get('localOnly'):motion='local'
        try:
            code=s.get('code')
            if modern and not code and motion=='local':
                # Run the same guarded parser and rendering path as a model scene.
                code='export function createScene(kit,spec){return (frame,t,p)=>kit.semantic(frame,t,p)}'
                s['code']=code
            elif not modern and (recipe.get('motionEngine')=='local' or (not code and motion=='local')):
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
                tries=2
                code=providers.fix_code(s,recipe,str(err)[:400])
                if not code:raise ValueError('未得到修正代码')
                local(code);s['code']=code
            except providers.Fatal:raise
            except Exception as exc:
                errors.append(type(exc).__name__);board()
    else:
        try:local()
        except Exception as err:
            if backdrop is None:raise
            errors.append(type(err).__name__)
            board()
    s.update(clip=name,mode=mode,attempts=tries,errors=errors,substituted=mode in ('push','quick22','semantic30'),
             renderSeconds=round(time.monotonic()-started,3))
    return s

def freeze(root, recipe):
    """Resolve the library once while holding the batch lock, never from a shot thread."""
    import style_clone
    selected = recipe.get('styleId')
    raw = recipe.get('customTheme')
    if str(selected).startswith('style_'):
        if not re.fullmatch(r'style_[a-zA-Z0-9_-]{1,80}',selected):
            raise ValueError('画风编号无效')
        path = pipeline._safe(pipeline.workspace(root)/'Styles'/(selected+'.json'))
        if path.exists():
            if not path.is_file() or path.stat().st_size>creation.LIMIT:
                raise ValueError('画风文件过大或损坏')
            raw = json.loads(path.read_bytes())
        elif not raw:
            raise ValueError('找不到频道画风，请重新选择')
    if raw is None:
        return dict(recipe)
    style = style_clone.clean_theme(raw)
    if selected and style['id']!=selected:
        raise ValueError('画风编号与所选文件不一致')
    if style.get('schemaVersion')==2:
        style['digest']=creation.digest(style)
    return dict(recipe, customTheme=style, world=style['baseWorld'], styleId=style['id'])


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
    origin=dict(channelId=recipe.get("channelId") or "ch_default",copyId=recipe.get("copyId") or "tech",
                styleId=recipe.get("styleId") or "builtin:"+recipe.get("world","apple_white_lab"),
                sourceId=text(topic.get("sourceId"))[:100])
    row.update(origin)
    pipeline.save(root,row)
    try:
        draft=providers.draft(topic,recipe)
        modern=(recipe.get('customTheme') or {}).get('schemaVersion')==2
        shots=make_shots(draft,modern=modern)
        if modern:
            director_plan.plan(shots,recipe,manual=bool(topic.get('shots')))
        recipe=dict(recipe,_workspace=str(root))
        row.update(total=len(shots),state='producing')
        pipeline.save(root,row)
        def voice(n):return providers.speak([s['line'] for s in shots],recipe,folder/'master.wav')
        def unavailable(err):raise ValueError('配音失败，请检查音色、订阅或余额') from err
        alignment=providers.submit_poll_retry_or_fallback(voice,unavailable)
        plan=media.clock(folder,shots,alignment)
        plan.update(origin)
        if recipe.get('customTheme'):
            plan['customTheme']=recipe['customTheme']
        # Revoice uses the immutable channel choices. Keep the 48 kHz sample rate distinct.
        template=copy_rules.template(recipe)
        rules={k:template[k] for k in ('locked','forbiddenWords','fixedOpening','fixedClosing') if k in template}
        plan.update(aspect=aspect,title=row['title'],world=recipe.get('world','apple_white_lab'),
                    voice=recipe.get('voice') or 'Tingting',tts=recipe.get('tts','local'),
                    voiceModel=providers.voice_model(recipe) if recipe.get('tts') in ('eleven','elevenlabs') else 'eleven_multilingual_v2',
                    voiceRate=recipe.get('rate',210),copyRules=rules)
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
    if q['op'] in ('produce','batch','automate','redo','canvas'):
        # The cache is owned by this workspace, never selected by model or request fields.
        q=dict(q,recipe=dict(q.get('recipe') or {},_workspace=str(pipeline.workspace(root))))
    if q['op']=='list':return pipeline.list_jobs(root)
    if q['op']=='canvas':
        import canvas
        return canvas.execute(root,q)
    if q['op']=='monitor':
        if q.get('action')=='import132':
            return pipeline.import_subscriptions(root,q['channelId'],q['path'])
        import monitor
        return monitor.execute(root,q)
    if q['op']=='feedback':
        import feedback
        return feedback.execute(root,q)
    if q['op']=='styleAnalyze':
        import style_session
        return style_session.execute(root,q)
    if q['op']=='styleClone':
        import style_clone
        return style_clone.execute(root,q)
    if q['op'] in ('elevenOAuthLogin','elevenAccount','elevenVoices'):
        import eleven_oauth
        return eleven_oauth.execute(root,q)
    if q['op'] in ('vidmuseLogin','vidmuseCatalog','vidmuseStatus'):
        import vidmuse_catalog
        return vidmuse_catalog.execute(root,q)
    if q['op']=='capabilities':
        return providers.capabilities(q.get('recipe',{}),probe=q.get('probe') is True)
    if q['op'] in ('jianying','relink'):
        import jianying
        if q['op']=='relink':return jianying.relink(q['directory'],root=root)
        return jianying.export(root,q)
    if q['op'] in ('batch','automate'):return batch(root,q)
    if q['op'] in ('produce','redo','recover'):
        with pipeline.exclusive(root) as root:
            recovery=pipeline.recover(root)
            _finish_interrupted(root)
            if q['op']=='recover':return recovery
            if q['op']=='redo':
                import edit
                return edit.execute(root,q)
            topic=next(topic_pool(q['topics']),None)
            if not topic:raise ValueError('没有可用标题或简介')
            return produce(root,topic,freeze(root,q.get('recipe',{})),uuid.uuid4().hex)
    if q['op']=='approve':
        import edit
        return edit.execute(root,q)
    raise ValueError('未知请求')

def prepare_topics(root,recipe,topics):
    """Optional metrics must never prevent production or change the locked structure."""
    channel=recipe.get('channelId') or 'ch_default'
    items=list(topic_pool(topics))
    if (root/'Monitor/items.json').is_file():
        try:
            import monitor
            origins={topic_key(x['title']):x.get('sourceId','') for x in monitor.queued_topics(root,channel)}
            for item in items:
                source=origins.get(topic_key(item['title']))
                if source:item['sourceId']=source
        except (OSError,ValueError,KeyError,TypeError):pass
    if recipe.get('feedbackMode','auto')=='auto' and (root/'Feedback/records.json').is_file():
        try:
            import feedback
            insight=feedback.derive_channel_feedback(root,channel)
            if insight.get('count',0)>=3:
                recipe=dict(recipe,writingGuidance=insight.get('writingGuidance','')[:500])
                if recipe.get('topicOrder','feedback_first')=='feedback_first':
                    items=feedback.score_topics(items,insight)
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError):pass
    return recipe,items

def _finish_interrupted(root):
    """Only called after acquiring the batch lock. Never restart a stopped cruise."""
    path=root/'automation.json'
    if not path.is_file():
        return
    try:
        if pipeline._safe(path).stat().st_size>16384:
            return
        previous=json.loads(path.read_bytes())
        if not isinstance(previous,dict) or previous.get('phase') not in ('waiting','producing','polling'):
            return
        batch_id=previous.get('batch')
        target=previous.get('target')
        if (not isinstance(batch_id,str) or not re.fullmatch(r'[a-f0-9]{32}',batch_id)
                or type(target) is not int or not 1<=target<=20):
            return
        done=sum(1 for row in pipeline.list_jobs(root)
                 if row.get('batch')==batch_id and row.get('state') in ('awaiting_human','approved'))
        previous.update(phase='done',complete=done,nextPollAt=0,
                        summary='自动化已停止 · 已完成 %d/%d 条，已完成成片保留'%(done,target))
        atomic(path,previous)
    except (ValueError,RecursionError,OSError):
        # A damaged UI progress file cannot prevent recovery of actual film rows.
        pass


def _cruise_delay(minutes):
    if (minutes and os.getenv('ORYN_TEST_LOOPBACK')=='1' and os.getenv('ORYN_ISOLATED_PATH')=='1'):
        value=os.getenv('ORYN_TEST_CRUISE_SECONDS','')
        if re.fullmatch(r'[1-9][0-9]{0,3}',value):
            return min(int(value),minutes*60)
    return minutes*60


def _no_supply(result,key):
    """Avoid a countdown that cannot yield a new item, e.g. after all sources pause."""
    active=[s for s in result.get('sources',[]) if s.get('enabled') and s.get('autoEnqueue')]
    if not active:
        return '选题用尽，没有启用自动入池的监控源'
    paid_limit=(result.get('dailyUsed',0)>=result.get('dailyCap',50)
                or result.get('channelUsed',0)>=result.get('channelCap',50))
    for src in active:
        if src.get('provider')=='tikhub' and (not key or paid_limit):
            continue
        if re.search(r'(?:HTTP |接口返回错误 )(?:401|402|403)\b',src.get('status','')):
            continue
        return ''
    return '选题用尽，监控源授权不可用或今日预算已用尽'


def _poll_supply(root,channel,key):
    import monitor
    try:
        result=monitor.execute(root,dict(action='poll',force=False,channelId=channel,_tikhubKey=key,freeOnly=not key))
        reason=_no_supply(result,key)
    except providers.Fatal:
        raise
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        reason='本次巡检未完成，请检查监控源配置'
    try:
        return monitor.queued_topics(root,channel),reason
    except providers.Fatal:
        raise
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        return [],'监控选题池暂时不可读'


def batch(root,q):
    with pipeline.exclusive(root) as root:
        pipeline.recover(root)
        _finish_interrupted(root)
        return _batch(root,q)


def _batch(root,q):
    """One lock, one batch id and a single success counter across all monitor polls."""
    automated=q.get('op')=='automate'
    target=q.get('autoTarget' if automated else 'count',4)
    if type(target) is not int or not 1<=target<=(20 if automated else 4):
        raise ValueError('自动化目标须为 1 至 20 条' if automated else '一次可制作 1 至 4 条')
    pull=q.get('autoPullMonitor',True) if automated else False
    minutes=q.get('cruiseMode',0) if automated else 0
    if type(pull) is not bool or type(minutes) is not int or minutes not in (0,30,60):
        raise ValueError('请选择定量生产或每 30 / 60 分钟巡检')
    session=q.get('sessionId',uuid.uuid4().hex) if automated else ''
    if automated and (not isinstance(session,str) or not re.fullmatch(
            r'(?:[0-9A-Fa-f]{32}|[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12})',session)):
        raise ValueError('自动化会话编号无效')
    recipe0=q.get('recipe',{})
    topics=q.get('topics',[])
    if not isinstance(recipe0,dict) or not isinstance(topics,list):
        raise ValueError('请检查频道配方及选题列表')
    recipe0=freeze(root,{k:v for k,v in recipe0.items() if k!='_tikhubKey'})
    channel=recipe0.get('channelId') or 'ch_default'
    root.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    report=dict(batch=uuid.uuid4().hex,target=target,films=[],complete=0,skipped=[],reason='选题用尽',alreadyMade=0)
    path=root/('batch-'+report['batch']+'.json')
    status=pipeline._safe(root/'automation.json') if automated else None
    title=''
    polls=0

    def progress(phase,summary,next_poll=0):
        if status:
            atomic(status,dict(sessionId=session,batch=report['batch'],phase=phase,title=title,polls=polls,
                               complete=report['complete'],target=target,nextPollAt=next_poll,summary=summary))

    finished=set()
    if q.get('allowRepeat') is not True:
        for entry in pipeline.list_jobs(root):
            if (entry.get('channelId') or 'ch_default')!=channel:continue
            if entry.get('state') in ('awaiting_human','approved'):
                finished.add(entry.get('topicKey') or topic_key(entry.get('title')))

    def run():
        nonlocal title,polls
        streak=0
        seen=set()
        pending=list(topics)
        low_space='磁盘剩余不足 1 GB'
        while True:
            end='选题用尽，自动巡检补题未开启'
            if pull:
                if shutil.disk_usage(root).free<1024**3:
                    return low_space
                progress('polling','正在巡检监控源 · 已完成 %d/%d 条'%(report['complete'],target))
                queued,end=_poll_supply(root,channel,q.get('_tikhubKey'))
                # Count completed supply passes even if no source was due. The view
                # may never observe the short polling phase between two snapshots.
                polls+=1
                pending.extend(queued)
            recipe,items=prepare_topics(root,recipe0,pending)
            pending=[]
            for item in items:
                key=topic_key(item['title'])
                if key in seen:continue
                seen.add(key)
                if key in finished:
                    report['alreadyMade']+=1
                    continue
                if shutil.disk_usage(root).free<1024**3:
                    return low_space
                title=item['title']
                progress('producing','制作中 · 已完成 %d/%d 条 · %s'%(report['complete'],target,title[:48]))
                try:
                    film=produce(root,item,recipe,report['batch'])
                    if film['state']!='awaiting_human' or film['total']<1:
                        raise ValueError('未取得待审成片')
                except providers.Fatal:
                    raise
                except Exception as e:
                    report['skipped'].append(dict(title=title,kind=type(e).__name__))
                    continue
                report['films'].append(film)
                report['complete']+=1
                streak=streak+1 if film['fallback']*5>film['total']*3 else 0
                if report['complete']==target:
                    return '已达上限'
                if streak>=2:
                    return '连续两条替补镜头超过 60%，请核对素材服务'
                progress('producing','自动化生产中 · 已完成 %d/%d 条'%(report['complete'],target))
                atomic(path,dict(report,reason='制作中',seconds=round(time.monotonic()-start,3)))
            if not minutes:
                return '选题用尽'
            if end:
                return end
            if shutil.disk_usage(root).free<1024**3:
                return low_space
            delay=_cruise_delay(minutes)
            progress('waiting','自动化待命 · %d 分钟后巡检监控新题 · 已完成 %d/%d 条'%(
                minutes,report['complete'],target),int(time.time())+delay)
            time.sleep(delay)  # Worker SIGTERM ends the wait immediately. No spin or background daemon.

    try:
        report['reason']=run()
    except providers.Fatal as e:
        message=str(e) or '服务授权或额度不可用'
        oauth=recipe0.get('_elevenOAuth')
        for secret in (q.get('_tikhubKey'),recipe0.get('_apiKey'),recipe0.get('_creativeToken'),recipe0.get('_elevenKey'),
                       *(oauth.values() if isinstance(oauth,dict) else [])):
            if isinstance(secret,str) and secret:
                message=message.replace(secret,'***')
        report['reason']=message[:180]
    except OSError:
        report['reason']='本机存储不可用，请检查磁盘空间与写入权限'
    report['seconds']=round(time.monotonic()-start,3)
    report['summary']='本批完成 %d/%d 条 · %.1f 秒 · %s'%(report['complete'],target,report['seconds'],report['reason'])
    if report['alreadyMade']:report['summary']+=' · 跳过已完成 %d 题'%report['alreadyMade']
    if automated and report['skipped']:report['summary']+=' · 跳过异常 %d 题'%len(report['skipped'])
    try:
        atomic(path,report)
    except OSError:
        report['summary']+=' · 批次摘要写入失败'
    try:
        progress('done',report['summary'])
    except OSError:
        report['summary']+=' · 状态文件写入失败'
    return report

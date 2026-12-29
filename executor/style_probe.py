"""Bounded local MOV demux, Vision sampling and anonymous contact sheets.

Only the compiled helper sees individual frame files. There is no network or
model invocation in this module. Coordinates use normalized top-left boxes.
"""
from collections import Counter
import concurrent.futures
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tempfile
import time

import pipeline
import stage_webkit
import style_clone


def _tool(name):
    path = stage_webkit.HELPERS / name
    if not path.is_file() and stage_webkit.ROOT.name != 'Resources' and name in ('ffmpeg','ffprobe'):
        path = shutil.which(name)
    if not path or not Path(path).is_file():
        raise ValueError('缺少本机测片组件，请检查安装包')
    return path


def _run(tool, cwd, *args, payload=None, timeout=30):
    try:
        return subprocess.run([str(_tool(tool)), *map(str,args)], cwd=cwd, check=True,
                              input=b'' if payload is None else json.dumps(payload).encode(),
                              capture_output=True, timeout=timeout)
    except (OSError,subprocess.SubprocessError) as exc:
        raise ValueError('本机测片未完成，请缩短区间或检查文件格式') from exc


def _input(video, start, length):
    return ['-protocol_whitelist','file','-threads','2','-f','mov','-ss',str(start),
            '-t',str(length),'-i',str(video)]


def _ff(temp, *args, info=False, timeout=30):
    return _run('ffmpeg', temp, '-hide_banner','-nostats','-nostdin','-loglevel',
                'info' if info else 'error', *args, timeout=timeout)


def windows(duration, start=None, end=None):
    def number(value):
        if type(value) not in (int,float) or not math.isfinite(value) or value < 0:
            raise ValueError('请选择有效的起止秒数')
        return float(value)
    a = number(start) if start is not None else 0.
    b = number(end) if end is not None else duration
    if b > duration+.05 or min(b,duration)-a<.25:
        raise ValueError('请在素材时长内选择至少 0.25 秒的区间')
    b=min(b,duration)
    size=b-a
    if size<=150:
        return [(a,b)]
    # The four gaps are never counted as cuts or included in any denominator.
    gap = (size-150)/4
    return [(a,a+30)] + [(a+30+i*35+(i+1)*gap,a+65+i*35+(i+1)*gap) for i in range(3)] + [(b-15,b)]


def _metadata(video,temp):
    data = json.loads(_run('ffprobe',temp,'-v','error','-protocol_whitelist','file','-f','mov',
                           '-show_entries','stream=codec_type,duration,width,height:format=duration',
                           '-of','json',video).stdout)
    streams=data.get('streams',[])
    v=next((x for x in streams if x.get('codec_type')=='video' and x.get('width')),None)
    if not v or v['width']*v['height']>36000000 or min(v['width'],v['height']) < 16:
        raise ValueError('未识别可用的视频画面')
    try:
        duration=float(v.get('duration') or data.get('format',{}).get('duration'))
        if not math.isfinite(duration) or not 0 < duration < 172800:raise ValueError()
    except (ValueError,KeyError,TypeError) as exc:
        raise ValueError('未识别有效时长') from exc
    return duration,any(x.get('codec_type')=='audio' for x in streams)


def _scan(video,temp,interval,audio):
    a,b=interval
    args=_input(video,a,b-a)
    cmd = [*args,'-map','0:V:0','-vf','setpts=PTS-STARTPTS,scale=320:180:flags=area,scdet=t=8']
    if audio:
        cmd += ['-map','0:a:0','-af','asetpts=PTS-STARTPTS,aresample=16000,silencedetect=noise=-38dB:d=0.22']
    def scan(args):
        return _ff(temp,*args,'-f','null','-',info=True,timeout=50).stderr.decode(errors='replace')
    try:
        # Only parse exact fields from the designated filters, never user metadata.
        log=scan(cmd)
    except ValueError:
        if not audio:raise
        audio=False
        log=scan(cmd[:-4])
    cuts=[]
    for value in re.findall(r'(?m)^\[\w*scdet[^\]]*\].*?lavfi\.scd\.time: ([\d.]+)',log):
        stamp=round(a+float(value),4)
        if a+.06<stamp<b-.06 and (not cuts or stamp-cuts[-1]>.12):
            cuts.append(stamp)
    silence=[]
    began=a
    for action,value in re.findall(r'(?m)^\[\w*silencedetect[^\]]*\] silence_(start|end): ([\d.]+)',log):
        stamp=round(min(b,a+float(value)),4)
        if action=='start':
            began=stamp
        elif stamp>began:
            silence.append([began,stamp])
    return cuts,silence,audio


def _representatives(shots):
    """Stratify across cuts. Subdivide long takes for observation, never invent cuts."""
    pool=list(shots)
    if len(pool)>9:
        return [pool[round((len(pool)-1)*i/8)] for i in range(9)]
    while len(pool)<9:
        i=max(range(len(pool)),key=lambda k:pool[k][1]-pool[k][0])
        a,b=pool[i]
        c=(a+b)/2
        pool[i:i+1]=[(a,c),(c,b)]
    return pool


def _frames(video,temp,index,interval):
    a,b=interval
    times=[a+(b-a)*t for t in (0,.33,.66,.95)]
    fmt='scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=area,setsar=1'
    targets=[temp/f'f{4*index+i:03d}.jpg' for i in range(4)]
    options=['-map','0:V:0','-an','-sn','-map_metadata','-1','-threads','1','-q:v','3']
    if b-a<=7:
        filt='+'.join('eq(selected_n\\,%d)*gte(t\\,%.7f)'%(i,t-a) for i,t in enumerate(times))
        _ff(temp,*_input(video,a,b-a),*options,'-vf','setpts=PTS-STARTPTS,select='+filt+','+fmt,
            '-fps_mode','passthrough','-frames:v','4','-start_number',index*4,'f%03d.jpg')
    else:
        for i,t in enumerate(times):
            _ff(temp,*_input(video,t,b-t),*options,'-vf',fmt,'-frames:v','1',targets[i])
    for i,target in enumerate(targets):
        if target.is_file(): continue
        if not i:
            _ff(temp,*_input(video,max(0,a-.15),.35),*options,'-vf',fmt,'-frames:v','1',target)
            if not target.is_file():
                raise ValueError('素材末尾没有可读取的画面')
        else:
            shutil.copyfile(targets[i-1],target)
            times[i]=times[i-1]
    return times


def _subtitles(subtitle, windows):
    p=pipeline.workspace(subtitle)
    if not p.is_file() or p.stat().st_size>2000000 or p.suffix.lower() not in ('.srt','.vtt','.txt'):
        raise ValueError('请提供不超过 2 MB 的 SRT、VTT 或 TXT 字幕')
    raw=p.read_text(encoding='utf-8-sig')
    if p.suffix.lower()=='.txt':
        lines=[line.strip() for line in raw.splitlines() if line.strip()]
        if not lines or len(lines)>20000:return [],'unknown'
        length=sum(len(s) for s in lines)
        rows=[]
        a,b=windows[0][0],windows[-1][1]
        pos=a
        for s in lines:
            t=pos+(b-a)*len(s)/length
            rows.append((pos,t,s))
            pos=t
        return rows,'text-estimate'
    def seconds(token):
        return sum(float(n)*60**i for i,n in enumerate(reversed(token.replace(',','.').split(':'))))
    rows=[]
    for block in re.split(r'\n\s*\n',raw):
        match=re.search(r'(?m)^((?:\d{1,4}:)?\d\d:\d\d[.,]\d{1,3})\s*-->\s*((?:\d{1,4}:)?\d\d:\d\d[.,]\d{1,3})[^\n]*\n',block)
        if not match:continue
        a,b=map(seconds,match.groups())
        text=re.sub('<[^>]{1,256}>','',block[match.end():]).strip()
        if text and b>a:rows.append((a,b,text))
        if len(rows)>20000:return [],'unknown'
    return rows,'subtitles' if rows else 'unknown'


def _transcript(video,temp,intervals):
    # Split at window boundaries. Never send audio to a service.
    rows=[]
    for start,end in intervals:
        a=start
        while a<end:
            b=min(a+50,end)
            wave=temp/'speech.wav'
            try:
                _ff(temp,*_input(video,a,b-a),'-map','0:a:0','-ar','16000','-ac','1','-map_metadata','-1',
                    '-c:a','pcm_s16le',wave)
                reply=json.loads(_run('oryn-media-probe',temp,payload=dict(transcribe=True),timeout=23).stdout)
            finally:
                wave.unlink(missing_ok=True)
            words=reply.get('words')
            if words is None:return [],'unknown'
            for item in words:
                t=a+item['start']
                rows.append((t,t+item['length'],item['word']))
            a=b
    return rows,'on-device' if rows else 'unknown'


def _preview_text(rows,shots):
    # No raw subtitles in stats, theme, labels or exported JSON.
    # Walk sorted cues once. Keep only a bounded prefix for preview even if a
    # file contains thousands of simultaneous or very long caption lines.
    rows=iter(sorted(rows,key=lambda row:row[0]))
    upcoming=next(rows,None)
    active=[]
    speech=[]
    excerpt=[]
    for n,(a,b) in enumerate(shots):
        active=[item for item in active if item[1]>a]
        while upcoming and upcoming[0]<b:
            if upcoming[1]>a:
                active.append(upcoming)
                if len(active)>2048:return [],''
            upcoming=next(rows,None)
        if not active:continue
        speech.append(dict(shot=n,start=round(max(a,active[0][0]),3),
                           end=round(min(b,max(item[1] for item in active)),3),
                           chars=sum(len(item[2]) for item in active)))
        if len(excerpt)<12:
            body=' '.join(t[:512] for _,_,t in active[:40])[:1024]
            text=' '.join(body.split())
            text=re.sub(r'(?i)(?:\b(?:sk-|xi-|Bearer\s+)\S+|\b[\w.+-]+@[\w.-]+|https?://\S+|(?:/|~|[a-z]:\\)\S+|\b[0-9+ -]{7,}\b)','[已省略]',text)
            excerpt.append(f'{a:.1f}–{b:.1f}s  {text[:85]}')
    return speech,'\n'.join(excerpt)[:900]


def _motion(samples):
    recognized=[s for s in samples if s['camera']!='unknown']
    if not recognized:return 'unknown',0,None
    label,votes=Counter(item['camera'] for item in recognized).most_common(1)[0]
    if votes <= len(recognized)/2:return 'unknown',0,None
    selected=[x for x in recognized if x['camera']==label]
    score=round(sum(x['confidence'] for x in selected)/max(1,len(samples)),3)
    zoom=statistics.median(x.get('scale',1) for x in selected)
    return label,score,('in' if zoom>1 else 'out') if label=='zoom' else None


def _dist(values):
    return {k:round(n/len(values),4) for k,n in Counter(values).items()}


def _observe(temp,selected,times):
    unknown=set()
    try:
        native=json.loads(_run('oryn-media-probe',temp,payload=dict(groups=len(selected)),timeout=110).stdout)['shots']
        if len(native)!=len(selected):raise ValueError()
    except (ValueError,KeyError,TypeError):
        native=[dict(observations=[{}]*4,motion=[]) for _ in selected]
        unknown.add('vision')
    details=[]
    for i,((a,b),ticks,shot) in enumerate(zip(selected,times,native)):
        obs=shot['observations']
        cam,confidence,zoom=_motion(shot['motion'])
        rows=[]
        for k,(frame,t) in enumerate(zip(obs,ticks)):
            row=dict(time=round(t,4),until=round(ticks[k+1] if k<3 else b,4))
            if frame.get('partialText') is True:
                unknown.add('text')
                row['partialText']=True
            for feature in ('text','faces'):
                if feature in frame:row[feature]=frame[feature]
                else:unknown.add(feature)
            rows.append(row)
        entry=dict(start=round(a,4),end=round(b,4),camera=cam,
                   confidence=confidence,observations=rows)
        if zoom:entry['zoom']=zoom
        focus=obs[2].get('subject')
        if focus:
            x,y,w,h=focus['box']
            entry.update(subject=focus,subjectFraction=round(min(1,w*h),4),
                         centroid=[round(x+w/2,4),round(y+h/2,4)])
        else:
            unknown.add('subject')
        if any('faces' in x for x in obs):
            heights=[f['box'][3] for x in obs for f in x.get('faces',[])]
            entry['framing']='close' if heights and max(heights)>.30 else 'medium' if heights else 'absent'
        if cam=='unknown':unknown.add('camera')
        details.append(entry)
    return details,unknown


def _sheet(temp,items,columns,dest):
    # One macroscopic overview and two animated sequences, rendered with a
    # fixed anonymous type strip outside the original image's safe rectangle.
    dims=(640,360,34,21) if columns==3 else (960,540,44,27)
    w,h,bar,fs=dims
    graph=[]
    args=[]
    for i,(frame,label) in enumerate(items):
        args+=['-threads','1','-i',f'f{frame:03d}.jpg']
        text=("drawtext=fontfile=/System/Library/Fonts/Supplemental/Arial Bold.ttf"
              f":text='{label}':fontcolor=white:fontsize={fs}:x=14:y={int((bar-fs)*.5)}")
        graph.append(f'[{i}:v]scale={w-4}:{h-bar-4}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                     f'pad={w}:{h}:(ow-iw)/2:{bar}+(oh-{bar}-ih)/2:color=0x101823,setsar=1,'
                     f'drawbox=x=2:y=1:w=iw-4:h={bar}:color=0x1b3449:t=fill,{text}[c{i}]')
    layout='|'.join(f'{(i%columns)*w}_{(i//columns)*h}' for i in range(len(items)))
    graph.append(''.join(f'[c{i}]' for i in range(len(items)))+f'xstack=inputs={len(items)}:layout={layout}[out]')
    _ff(temp,*args,'-filter_complex_threads','2','-filter_complex',';'.join(graph),'-map','[out]',
        '-map_metadata','-1','-frames:v','1','-q:v','3',dest)


def _sheets(temp,details):
    def info(i):
        s=details[i]
        z=s.get('zoom','')
        camera=s['camera'].upper()+(' '+z.upper() if z else '')
        percent=f"{s['subjectFraction']*100:.0f}%" if 'subjectFraction' in s else 'N/A'
        return f"S{i+1:02d}  |  {s['start']:.1f} - {s['end']:.1f} s  |  {camera}  |  ROI {percent}"
    _sheet(temp,[(4*i+2,info(i)) for i in range(9)],3,'sheet-01.jpg')
    def score(i):
        shot=details[i]
        text=[sum(x['chars'] for x in obs.get('text',[])) for obs in shot['observations']]
        return (shot['camera'] not in ('static','unknown'),min(30,max(text)-min(text)),shot['confidence'])
    for j,segment in enumerate((range(4),range(4,9)),2):
        i=max(segment,key=score)
        _sheet(temp,[(4*i+k,f"{info(i)}  |  {p}%") for k,p in enumerate([0,33,66,95])],2,f'sheet-{j:02d}.jpg')


def _appearance(temp,average):
    pixels=_ff(temp,'-threads','1','-framerate','1','-i','f%03d.jpg','-frames:v','36',
               '-vf','scale=160:90:flags=area','-f','rawvideo','-pix_fmt','rgb24','-').stdout
    unit=style_clone._SIZE
    if len(pixels)!=unit*36:raise ValueError('未能解码所有测量帧')
    frames=[(pixels[i:i+unit],None) for i in range(0,len(pixels),unit)]
    metrics,palette,deltas=style_clone._measure(frames,True)
    # Do not treat jumps between distant sample windows as camera motion.
    metrics['strength']=round(statistics.mean(v for i,v in enumerate(deltas) if i%4),5)
    metrics['motion']='变化活跃' if metrics['strength']>=.05 else '变化舒缓'
    # _theme builds v1 prompts before the exact v2 window is applied. Its
    # 2-fps approximation would contradict the actual scdet cut interval.
    metrics['averageShotSeconds']=min(120,round(average,4))
    return style_clone._theme(metrics,palette)


def _package(theme,stats,unknown):
    shots=stats['shots']
    camera=_dist([x['camera'] for x in shots])
    raw=theme['metrics']
    raw.update(cuts=len(stats['cuts']),cameraDistribution=camera,hookCutSeconds=stats['hookCutSeconds'],
               averageShotSeconds=stats['averageShotSeconds'])
    if 'silenceRatio' in stats:raw['silenceRatio']=stats['silenceRatio']
    people={}
    for shot in shots:
        if 'framing' in shot:
            i=shot['sourceShot']
            people[i]=people.get(i,False) or shot['framing']!='absent'
    if people:raw['faceRatio']=round(sum(people.values())/len(people),4)
    area=[x['subjectFraction'] for x in shots if 'subjectFraction' in x]
    if area:raw['subjectFraction']=round(statistics.median(area),4)
    text=[r['region'] for s in shots for obs in s['observations'] for r in obs.get('text',[])]
    if text:raw['textDistribution']=_dist(text)
    pace=stats['averageShotSeconds']
    theme['motion']['cutPace']='fast' if pace<2 else 'medium' if pace<6 else 'slow'
    theme['motion']['enterStyle']='scale_in' if camera.get('zoom',0)>.35 else 'slide_in' if camera.get('pan',0)>.35 else 'rise_fade'
    theme['motion']['exitStyle']='fade' if pace>4 else 'soft_settle'
    shape=min(.84,max(.30,math.sqrt(raw.get('subjectFraction',.42))))
    horizontal=['full_stage','split_left','top_bottom','hero_data','media_overlay']
    vert=['full_stage','top_bottom','hero_data','media_overlay']
    centers=[s['centroid'] for s in shots if 'centroid' in s]
    right=bool(centers) and statistics.median(x for x,_ in centers)>.61
    lower=bool(centers) and statistics.median(y for _,y in centers)>.61
    region=Counter(text).most_common(1)[0][0] if text else None
    if region=='left' or right:horizontal[0:2]=['split_left','full_stage']
    if region=='top' or lower:vert[0:2]=['top_bottom','full_stage']
    face=min(.65,raw.get('faceRatio',0))
    video=round((1-face)*(.12+.4*sum(camera.get(k,0) for k in ('zoom','tilt','pan'))),4)
    card=round((1-face-video)*(.3 if text else .16),4)
    mix=dict(code=round(1-video-face-card,4),card=card,video=video,avatar=face)
    focus='主体右置，为左侧标注留白' if horizontal[0]=='split_left' else '以主体为中心，避免说明文字遮挡细节'
    cam=max(camera,key=camera.get)
    action=dict(pan='横移跟随主体',tilt='纵移揭示层次',static='稳定机位，重点变化在画内完成',
                zoom='缓慢推拉至关键细节',unknown='在关键词出现时切换视觉焦点')[cam]
    language=f'{focus}。{action}。前段平均每 {stats["hookCutSeconds"]:.1f} 秒一镜，后续按叙述节奏衔接。'
    meta=dict(provider='local',model='Vision',analyzedWindowSeconds=stats['analyzedWindowSeconds'],
              unknownFields=sorted(unknown))
    theme.update(schemaVersion=2,analysisMeta=meta,
                 layout=dict(allowed16x9=horizontal,allowed9x16=vert,
                             subjectFraction=[round(shape-.09,3),round(shape+.09,3)]),
                 pacing=dict(shotSecondsRange=[round(max(.3,min(55,pace*.72)),2),
                                               round(max(.6,min(60,pace*1.3)),2)],trackMix=mix),
                 director=dict(visualMetaphorStyle=language,videoPromptPrefix=theme['videoPromptPrefix']+action+'。',
                               codeSceneHint=theme['codeSceneHint']+focus+'。'))
    return style_clone.clean_theme(theme)


def measure(video, folder, start=None, end=None, subtitle=None, transcribe=False):
    """Create exactly three sheets. Persistence, cache and model consent belong to the caller."""
    began=time.monotonic()
    video=pipeline.workspace(video)
    folder=pipeline.workspace(folder)
    if not folder.is_dir() or not video.is_file() or video.suffix.lower() not in style_clone._VIDEO:
        raise ValueError('请选择一条本机 MP4、MOV 或 M4V 视频')
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        temp=Path(scratch)
        duration,audio=_metadata(video,temp)
        spans=windows(duration,start,end)
        total=min(150,round(sum(b-a for a,b in spans),4))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            scans=list(pool.map(lambda slot:_scan(video,temp,slot,audio),spans))
            cuts=[t for scan in scans for t in scan[0]]
            silence=[p for scan in scans for p in scan[1]]
            shots=[]
            for (a,b),scan in zip(spans,scans):
                ends=[a,*scan[0],b]
                shots.extend(zip(ends,ends[1:]))
            chosen=_representatives(shots)
            ticks=list(pool.map(lambda z:_frames(video,temp,*z),enumerate(chosen)))
            obs=pool.submit(_observe,temp,chosen,ticks)
            theme=_appearance(temp,total/len(shots))
            details,unknown=obs.result()
            for detail,(a,b) in zip(details,chosen):
                detail['sourceShot']=next(i for i,(l,r) in enumerate(shots) if l<=a and b<=r)
            _sheets(temp,details)
        rows,source=[],'unknown'
        try:
            if subtitle:
                rows,source=_subtitles(subtitle,spans)
            elif audio and transcribe is True:
                rows,source=_transcript(video,temp,spans)
        except (ValueError,OSError,UnicodeError,KeyError):
            unknown.add('speech')
        hook=min(15,spans[0][1]-spans[0][0])
        speech,excerpt=_preview_text(rows,shots)
        if not speech:
            unknown.add('speech')
            source='unknown'
        stats=dict(windows=[[round(a,4),round(b,4)] for a,b in spans],analyzedWindowSeconds=total,
                   cuts=cuts,silence=silence[:360],shots=details,speech=speech[:360],speechSource=source,
                   hookCutSeconds=round(hook/(1+sum(t<spans[0][0]+hook for t in cuts)),4),
                   averageShotSeconds=round(total/len(shots),4))
        if all(scan[2] for scan in scans):
            stats['silenceRatio']=round(min(1,sum(b-a for a,b in silence)/total),4)
        else:unknown.add('silence')
        package=_package(theme,stats,unknown)
        for image in sorted(temp.glob('sheet-*.jpg')):
            dest=pipeline._safe(folder/image.name)
            image.replace(dest)
    stats['elapsed']=round(time.monotonic()-began,3)
    return dict(theme=package,stats=stats,excerpt=excerpt)

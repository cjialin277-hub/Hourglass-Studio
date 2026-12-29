"""Offline board assembly. The only optional paid step is explicitly selected narration."""
import audioop
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile
import time
import uuid
import wave

import conductor
import copy_rules
import media
import pipeline
import providers
import style_clone

FRAME_BYTES = 2 * media.TICK
BUSY = '频道正在自动生产，请结束后重试合片。原素材与已生成的配音均保留。'


def _asset(board, name, suffix):
    if not isinstance(name,str) or not name or '\0' in name:
        raise ValueError('请先生成所有已连线素材')
    rel=Path(name)
    if rel.is_absolute() or '..' in rel.parts or rel.suffix.casefold()!=suffix:
        raise ValueError('画布仅接受本板内的 MP4 与 WAV 素材')
    path=pipeline._safe(board/rel)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError('上游素材缺失，请先生成对应节点')
    return path


def _probe(path):
    # Only open board-generated MP4. Do not auto-detect playlists.
    raw=media.run(['ffprobe','-v','error','-protocol_whitelist','file','-f','mov',
                   '-show_entries','stream=codec_type,duration:format=duration','-of','json',path])
    data=json.loads(raw)
    video=next((s for s in data['streams'] if s['codec_type']=='video'),None)
    if not video:
        raise ValueError('上游素材缺少视频画面')
    seconds=video.get('duration') or data.get('format',{}).get('duration')
    return seconds, any(s['codec_type']=='audio' for s in data['streams'])


def _shot(board, item, index):
    path=_asset(board,item.get('assetPath'),'.mp4')
    seconds,embedded=_probe(path)
    try:
        length=float(item.get('duration') or seconds)
        if not math.isfinite(length) or length<=0:
            raise ValueError
    except (ValueError,TypeError) as exc:
        raise ValueError('请检查第 %d 镜的视频时长'%(index+1)) from exc
    line=conductor.text(item.get('line'))
    title=conductor.text(item.get('name')) or '镜头 %d'%(index+1)
    if len(line)>4096:
        raise ValueError('单镜口播超过 4096 字，请拆分')
    track='video' if item.get('kind')=='vidmuse_video' else 'code' if item.get('code') else 'card'
    shot=dict(title=title[:80],line=line,visual=conductor.text(item.get('prompt'))[:1600] or title,
              track=track,mode=track,clip='clip-%03d.mp4'%index,board=index%3,substituted=False,
              attempts=0,errors=[],frames=max(12,round(length*media.FPS)),
              nodeId=conductor.text(item.get('id'))[:128])
    return shot,path,embedded


def _pcm(path):
    try:
        with wave.open(str(path),'rb') as wav:
            if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())!=(1,2,media.RATE):
                raise ValueError('画布配音须为 48 kHz 单声道 PCM')
            n=wav.getnframes()
            pcm=wav.readframes(n)
            if not n or len(pcm)!=n*2:
                raise ValueError('配音文件不完整')
            return pcm
    except (EOFError,wave.Error) as exc:
        raise ValueError('配音文件不可读取，请检查上游素材') from exc


def _wav(path,pcm):
    with wave.open(str(path),'wb') as wav:
        wav.setparams((1,2,media.RATE,0,'NONE','not compressed'))
        wav.writeframes(pcm)


def _voice(recipe,explicit):
    provider=recipe.get('tts','local')
    paid=provider in ('eleven','elevenlabs')
    local=recipe.get('localVoice') if paid else recipe.get('voice')
    if not paid or not explicit:
        return dict(tts='local',voice=local or 'Tingting',rate=recipe.get('rate',210))
    return dict(tts='eleven',voice=recipe.get('voice'),voiceModel=recipe.get('voiceModel') or
                'eleven_multilingual_v2',rate=recipe.get('rate',210))


def _narrate(root,board,tmp,lines,voice,recipe):
    if not all(lines):
        raise ValueError('按台词配音需要每个视频节点都有台词')
    path=tmp/'take.wav'
    if voice['tts']=='local':
        providers.speak(lines,voice,path)
        return _pcm(path)
    # Cache the audio material, not a request status. A later failed edit,
    # export or busy index must not discard a successfully purchased take.
    raw=json.dumps([voice,lines],ensure_ascii=False,sort_keys=True).encode()
    library=pipeline._safe(board/'assets')
    library.mkdir(mode=0o700,exist_ok=True)
    saved=pipeline._safe(library/('narration-'+hashlib.sha256(raw).hexdigest()+'.wav'))
    if saved.is_file():
        return _pcm(saved)
    try:
        with pipeline.exclusive(root):
            pass  # Non-blocking check only. Do not hold it across synthesis.
    except pipeline.Busy as exc:
        raise pipeline.Busy(BUSY) from exc
    if not recipe.get('_elevenKey'):
        raise ValueError('请在设置中配置 ElevenLabs 配音密钥')
    providers.speak(lines,dict(voice,_elevenKey=recipe['_elevenKey']),path)
    pcm=_pcm(path)
    if audioop.rms(pcm,2)<20:
        raise ValueError('返回的配音缺少有效声音')
    path.replace(saved)
    return pcm


def _speech_parts(tmp,shots,pcm):
    """Use the same inter-line breath detection as channel narration."""
    if len(shots)==1:
        return [pcm]
    _wav(tmp/'master.wav',pcm)
    clock=media.clock(tmp,[{'line':s['line']} for s in shots])
    edges=[s['start']*FRAME_BYTES for s in clock['shots']]+[len(pcm)]
    return [pcm[a:b] for a,b in zip(edges,edges[1:])]


def _connected_voice(tracks,recipe,default):
    # Retain a single explicitly selected voice for later shot re-edits.
    # Mixed voices or an embedded MP4 have no unique speech provider.
    choices=[]
    for source in tracks:
        if not source.get('tts'):
            return default
        settings=dict(recipe,tts=source['tts'],rate=source.get('rate',210))
        if source.get('voice'):
            settings['voice']=source['voice']
        elif source['tts']=='local' and recipe.get('tts') in ('eleven','elevenlabs'):
            settings['voice']=recipe.get('localVoice') or 'Tingting'
        choices.append(_voice(settings,True))
    return choices[0] if choices and all(v==choices[0] for v in choices) else default


def _automatic(tmp,board,inputs,videos,voice):
    parts=[]
    for i,((shot,path,embedded),video) in enumerate(zip(inputs,videos)):
        take=tmp/('take-%03d.wav'%i)
        pcm=b''
        if video.get('audioPath'):
            pcm=_pcm(_asset(board,video['audioPath'],'.wav'))
        elif embedded:
            media.ff('-xerror','-protocol_whitelist','file','-f','mov','-i',path,'-map','0:a:0',
                     '-vn','-ac','1','-ar',media.RATE,'-c:a','pcm_s16le',take)
            pcm=_pcm(take)
        if not pcm or audioop.rms(pcm,2)<20:
            if not shot['line']:
                raise ValueError('第 %d 镜没有声音，请连接配音节点或补充台词'%(i+1))
            providers.speak([shot['line']],voice,take)
            pcm=_pcm(take)
        parts.append(pcm)
    return parts


def _labels(shots,tracks):
    # Captions follow the connected narration, which may replace the script.
    # Equal-length lists are paired in wire order. Prefer nearby phrase breaks.
    if len(tracks)==len(shots):
        for shot,track in zip(shots,tracks):
            shot['line']=conductor.text(track.get('line')) or shot['line']
    elif tracks and all(conductor.text(track.get('line')) for track in tracks):
        text=''.join(conductor.text(track.get('line')) for track in tracks)
        if len(text)>=len(shots):
            total=sum(s['frames'] for s in shots)
            breaks=[m.end() for m in re.finditer(r'[。！？，、；,.!?;]\s*',text)]
            start=cursor=0
            for i,shot in enumerate(shots):
                cursor+=shot['frames']
                limit=len(text)-(len(shots)-i-1)
                end=min(limit,max(start+1,round(len(text)*cursor/total)))
                if i<len(shots)-1:
                    nearby=[k for k in breaks if start<k<=limit and abs(k-end)<=max(2,(end-start)//2)]
                    end=min(nearby,key=lambda k:abs(k-end),default=end)
                shot['line']=text[start:end].strip()
                start=end
    for shot in shots:
        if not shot['line']:
            shot['line']=shot['title']
            shot['captionSource']='nodeName'


def _timeline(tmp,shots,parts):
    if not parts or any(not p or audioop.rms(p,2)<20 for p in parts):
        raise ValueError('配音无声，请检查连接的配音素材')
    if len(parts)==len(shots):
        for shot,pcm in zip(shots,parts):
            shot['frames']=max(shot['frames'],math.ceil(len(pcm)/FRAME_BYTES))
        master=b''.join(p.ljust(s['frames']*FRAME_BYTES,b'\0') for s,p in zip(shots,parts))
    else:
        master=b''.join(parts)
        total=sum(s['frames'] for s in shots)
        target=max(total,math.ceil(len(master)/FRAME_BYTES))
        # Stretch pictures, never speed up or cut off the connected voices.
        cursor=previous=0
        for shot in shots:
            cursor+=shot['frames']
            boundary=round(cursor*target/total)
            shot['frames']=boundary-previous
            previous=boundary
        master=master.ljust(target*FRAME_BYTES,b'\0')
    _wav(tmp/'master.wav',master)
    start=0
    for i,shot in enumerate(shots):
        shot['start']=start
        start+=shot['frames']
        _wav(tmp/('voice-%03d.wav'%i),master[shot['start']*FRAME_BYTES:start*FRAME_BYTES])
    return dict(fps=media.FPS,rate=media.RATE,frames=start,samples=start*media.TICK,shots=shots)


def _register(root,tmp,row):
    dest=Path(row['folder'])
    try:
        with pipeline.exclusive(root):
            # A new workspace may have no database. Do not reap other jobs.
            with pipeline._connection_scope:
                pipeline._initialize(pipeline._database(root))
            if pipeline._safe(dest).exists() or pipeline.get(root,row['id']):
                raise ValueError('成片编号冲突，请重新合片')
            tmp.rename(dest)
            try:
                return pipeline.save(root,row)
            except Exception:
                dest.rename(tmp)
                raise
    except pipeline.Busy as exc:
        raise pipeline.Busy(BUSY) from exc


def copy_snapshot(template, shots):
    """Canvas text is free-form. Only protect phrases actually present in the final narration."""
    if not template:
        return {}
    rules=dict(forbiddenWords=template.get('forbiddenWords', []))
    opening,closing=template.get('fixedOpening'),template.get('fixedClosing')
    if template.get('locked') and shots:
        if opening and shots[0]['line'].startswith(opening):
            rules['fixedOpening']=opening
        if closing and shots[-1]['line'].endswith(closing):
            rules['fixedClosing']=closing
    rules['locked']='fixedOpening' in rules or 'fixedClosing' in rules
    return rules


def compose(root,folder,node,videos,audio,recipe):
    """Called while the board has exclusive ownership of its own assets."""
    started=time.monotonic()
    root=pipeline.workspace(root)
    board=pipeline._safe(Path(folder))
    if board.parent!=root/'Canvas' or not board.is_dir():
        raise ValueError('请使用工作区内的独立画布')
    tracks=audio if isinstance(audio,list) else [] if audio is None else [audio]
    if not isinstance(videos,list) or not videos or not all(isinstance(x,dict) for x in videos+tracks):
        raise ValueError('请按顺序接入视频节点')
    mode=node.get('mode') or 'auto'
    if mode not in ('auto','voice'):
        raise ValueError('请选择原声合成或按台词配音')
    aspect=node.get('aspect') or recipe.get('aspect') or '16:9'
    media.dimensions(aspect)
    title=conductor.text(node.get('name'))[:200] or '画布成片'
    world=recipe.get('world') or 'apple_white_lab'
    theme=style_clone.clean_theme(recipe['customTheme']) if recipe.get('customTheme') else None
    if theme:
        world=theme['baseWorld']
    elif str(recipe.get('styleId','')).startswith('style_'):
        raise ValueError('找不到原画风，请重新选择')
    origin=dict(channelId=recipe.get('channelId') or 'ch_default',copyId=recipe.get('copyId') or 'tech',
                styleId=theme['id'] if theme else 'builtin:'+world,sourceId='',canvasBoardId=board.name,
                canvasNodeId=conductor.text(node.get('id'))[:128])
    template=copy_rules.template(recipe)
    voice=_voice(recipe,mode=='voice')
    inputs=[_shot(board,item,i) for i,item in enumerate(videos)]
    shots=[s for s,_,_ in inputs]
    films=pipeline._safe(root/'Films')
    films.mkdir(mode=0o700,exist_ok=True)
    ident=uuid.uuid4().hex
    final=films/ident
    with tempfile.TemporaryDirectory(dir=films,prefix='.canvas-') as name:
        tmp=Path(name)
        if mode=='voice':
            pcm=_narrate(root,board,tmp,[s['line'] for s in shots],voice,recipe)
            parts=_speech_parts(tmp,shots,pcm)
            tracks=[]
        elif tracks:
            parts=[_pcm(_asset(board,item.get('audioPath'),'.wav')) for item in tracks]
            voice=_connected_voice(tracks,recipe,voice)
        else:
            parts=_automatic(tmp,board,inputs,videos,voice)
            if all(v.get('audioPath') for v in videos):
                voice=_connected_voice(videos,recipe,voice)
        _labels(shots,tracks)
        plan=_timeline(tmp,shots,parts)
        for p in tmp.glob('take*.wav'):
            p.unlink()
        plan.update(origin)
        plan.update(title=title,world=world,aspect=aspect,fallback=0,tts=voice['tts'],voice=voice['voice'],
                    voiceRate=voice['rate'],voiceModel=voice.get('voiceModel','eleven_multilingual_v2'),
                    copyRules=copy_snapshot(template, shots))
        if theme:
            plan['customTheme']=theme
        for shot,path,_ in inputs:
            t=time.monotonic()
            media.normalize(path,tmp/shot['clip'],shot['frames'],aspect=aspect)
            media.visual(tmp/shot['clip'],shot['frames'],aspect=aspect)
            shot['renderSeconds']=round(time.monotonic()-t,3)
        plan['physical']=media.merge(tmp,plan,tmp/'film.mp4')
        plan['seconds']=round(time.monotonic()-started,3)
        conductor.atomic(tmp/'clock.json',plan)
        row=dict(origin,id=ident,topicKey=conductor.topic_key(title),title=title,state='awaiting_human',
                 path=str(final/'film.mp4'),folder=str(final),duration=plan['frames']/media.FPS,
                 total=len(shots),fallback=0,batch='canvas-'+ident)
        return _register(root,tmp,row)

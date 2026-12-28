"""60 fps is the only edit clock. One frame equals exactly 800 mono samples."""
import json, subprocess, wave, unicodedata, audioop, statistics, os
from pathlib import Path
FPS=60
RATE=48000
TICK=RATE//FPS

def dimensions(aspect='16:9'):
    if aspect=='16:9':return 1920,1080
    if aspect=='9:16':return 1080,1920
    raise ValueError('画幅请选择 16:9 或 9:16')

def run(cmd,timeout=240):
    proc=subprocess.run([str(s) for s in cmd],stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout)
    if proc.returncode: raise ValueError('媒体处理失败 '+proc.stderr.decode(errors='replace')[-300:])
    return proc.stdout

def ff(*args):
    return run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y',*args])

def probe(f):
    return json.loads(run(['ffprobe','-v','error','-show_entries','stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,duration,nb_frames,pix_fmt:format=duration','-of','json',f]))

def clock(folder,shots):
    """Locate inter-line breath gaps in one take. Fall back to weighted phonetic length."""
    master=folder/'master.wav'
    with wave.open(str(master),'rb') as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,RATE):raise ValueError('配音需单声道 48kHz')
        pcm=w.readframes(w.getnframes())
    frames=round(len(pcm)/(2*TICK))
    if frames<len(shots)*12 or not pcm or audioop.rms(pcm,2)<20:raise ValueError('配音过短或静音')
    signal=[audioop.rms(pcm[i:i+TICK*2],2) for i in range(0,len(pcm),TICK*2)]
    weights=[max(1,sum(c.isalnum() for c in unicodedata.normalize('NFKC',s['line']))) for s in shots]
    boundaries=[0]
    for i in range(1,len(shots)):
        lo=boundaries[-1]+12
        hi=frames-12*(len(shots)-i)
        target=min(hi,max(lo,round(frames*sum(weights[:i])/sum(weights))))
        radius=min(65,max(4,round(.32*frames*min(weights[i-1:i+1])/sum(weights))))
        def cost(k):
            return sum(signal[k-3:k+3])/6+abs(k-target)/radius*max(35,statistics.median(signal[max(0,target-radius):target+radius])*.28)
        boundaries.append(min(range(max(lo,target-radius),min(hi,target+radius)+1),key=cost))
    boundaries.append(frames)
    for i,s in enumerate(shots):
        s.update(start=boundaries[i],frames=boundaries[i+1]-boundaries[i])
        with wave.open(str(folder/('voice-%03d.wav'%i)),'wb') as w:
            w.setparams((1,2,RATE,0,'NONE','not compressed'))
            w.writeframes(pcm[boundaries[i]*1600:boundaries[i+1]*1600])
    return dict(fps=FPS,rate=RATE,samples=len(pcm)//2,frames=frames,shots=shots)

def visual(f,frames,audio=False,aspect='16:9'):
    width,height=dimensions(aspect)
    meta=probe(f)
    vid=next((s for s in meta['streams'] if s['codec_type']=='video'),{})
    sound=next((s for s in meta['streams'] if s['codec_type']=='audio'),{})
    length=frames/FPS
    if (vid.get('width'),vid.get('height'),vid.get('r_frame_rate'),vid.get('codec_name'),int(vid.get('nb_frames',0)))!=(width,height,'60/1','h264',frames):
        raise ValueError('画面尺寸、帧率或帧数不正确 '+str(vid)[:240])
    if abs(float(vid['duration'])-length)>.15:raise ValueError('画面时长异常')
    if audio:
        if not sound or abs(float(sound['duration'])-length)>.15:raise ValueError('声画时长不符')
        pcm=ff('-xerror','-i',f,'-vn','-ac','1','-ar','8000','-f','s16le','-')
        if not pcm or audioop.rms(pcm,2)<20:raise ValueError('音轨无声')
    # Decode the entire clip. Sample at 10 Hz in its native orientation.
    # A transition and a speaking pause can be intentional. Reject 1.5 s of
    # blank frames or no visible motion across the clip as a whole.
    sw,sh=width//20,height//20
    pix=ff('-xerror','-threads','3','-i',f,'-an','-vf','select=not(mod(n\\,6)),scale=%d:%d:flags=area,format=gray'%(sw,sh),'-vsync','0','-f','rawvideo','-')
    size=sw*sh
    if len(pix)!=size*((frames+5)//6):raise ValueError('画面解码不完整')
    prev=None;blank=motion=0
    for i in range(0,len(pix),size):
        sample=pix[i:i+size]
        if max(sample)-min(sample)<6:
            blank+=1
            if blank>=15:raise ValueError('画面持续空白')
            continue
        blank=0
        if prev and sum(abs(a-b)>3 for a,b in zip(sample,prev))>=2:
            motion+=1
        prev=sample
    if not motion:raise ValueError('画面没有动态变化')
    return dict(frames=frames,duration=length,samples=len(pix)//size,moving=motion,
                audioSeconds=float(sound.get('duration',0)),resolution='%dx%d'%(width,height),fps=60)

def normalize(source,out,frames,still=False,aspect='16:9'):
    w,h=dimensions(aspect)
    fit=f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1'
    vf=(fit+",zoompan=z='min(1.12,1+on*0.11/"+str(frames)+")':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d="+str(frames)+f":s={w}x{h}:fps=60" if still else fit+',fps=60')
    ff(*([] if still else ['-stream_loop','-1']),'-protocol_whitelist','file','-i',source,'-an','-vf',vf,'-frames:v',frames,
       '-pix_fmt','yuv420p','-c:v','libx264','-threads','2','-preset','veryfast','-crf','17','-video_track_timescale','60000',out)

def merge(folder,plan,dest):
    clips=[s['clip'] for s in plan['shots']]
    if any(Path(n).name!=n or "'" in n or '\n' in n for n in clips):raise ValueError('无效片段')
    playlist=folder/'timeline.ffconcat'
    playlist.write_text(''.join("file '"+n+"'\n" for n in clips))
    ff('-f','concat','-safe','1','-i',playlist,'-i',folder/'master.wav','-map','0:v','-map','1:a',
       '-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart',dest)
    return visual(dest,plan['frames'],True,aspect=plan.get('aspect','16:9'))

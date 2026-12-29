"""60 fps is the only edit clock. One frame equals exactly 800 mono samples."""
import json, subprocess, wave, unicodedata, audioop, statistics, os, re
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

def _spoken(text):
    # Providers may omit line breaks and punctuation. Never interpolate
    # timestamp positions over text substitutions (e.g. normalized numbers).
    return ''.join(c for c in unicodedata.normalize('NFKC',text) if c.isalnum())


def cue_words(shot, proposed=None):
    """No invented labels. Revalidate after copy locks or single-shot edits."""
    line=shot['line']
    from visual_facts import COMPOUND
    compounds=[m.span() for m in COMPOUND.finditer(line)]
    def ordinal_word(word):
        start=line.index(word)
        end=start+len(word)
        # Reject clipped amounts even when metadata includes the subject
        # ("每包只要3块") or just the last digit of a colloquial price.
        if any(a<start<b or a<end<b for a,b in compounds):
            return True
        return re.match(r'[0-9０-９一二两三四五六七八九十百零人件]',word) and line[:start].rstrip().endswith(('第','每'))
    words=[]
    if isinstance(proposed,list):
        for value in proposed[:24]:
            if isinstance(value,str):
                word=value.strip()
                if 0<len(word)<=24 and word in line and word not in words and _spoken(word) and not ordinal_word(word):
                    words.append(word)
                    if len(words)==3:break
    if not words:
        title=shot.get('title')
        if isinstance(title,str) and 0<len(title)<=10 and title in line and _spoken(title) and not ordinal_word(title):
            words.append(title)
        number=re.search(r'[+−-]?\d+(?:[.,]\d+)*(?:[%％]|[万亿]?[元次度秒年台人]|[a-zA-Z]{1,5})?',line)
        if number and not ordinal_word(number[0]) and len(number[0])<=24 and not any(number[0] in w for w in words):
            words.append(number[0])
        if not words:
            parts=re.findall(r'[^\W_]+',line)
            # Do not cut off a subject, monetary unit or the last word of a question.
            whole=[x for x in parts if len(x)<=24 and not ordinal_word(x)]
            if whole:words.append(min(whole,key=lambda x:abs(len(x)-5)))
    return sorted(words,key=line.index)


def _aligned(shots,frames,data):
    """Return a timing slice per line, or nothing if the envelope is unreliable."""
    if not isinstance(data,dict):return None
    chars,starts,ends=(data.get(k) for k in ('characters','character_start_times_seconds',
                                             'character_end_times_seconds'))
    if not (isinstance(chars,list) and isinstance(starts,list) and isinstance(ends,list)
            and 0<len(chars)==len(starts)==len(ends)<=65536):return None
    letters=[]
    times=[]
    last=0
    for ch,a,b in zip(chars,starts,ends):
        if (not isinstance(ch,str) or len(ch)>16 or type(a) not in (int,float)
                or type(b) not in (int,float) or not last<=a<=b<=frames/FPS+.1):
            return None
        last=a
        for char in _spoken(ch):
            letters.append(char)
            times.append((round(a*FPS),round(b*FPS)))
    lines=[_spoken(s['line']) for s in shots]
    if (not all(lines) or ''.join(letters)!=''.join(lines)
            or times[-1][1]<=times[0][0] or times[-1][0]>=frames):return None
    slices=[]
    pos=0
    for line in lines:
        row=times[pos:pos+len(line)]
        if slices and slices[-1][-1][1]>row[0][0]+1:return None
        slices.append(row)
        pos+=len(line)
    return slices


def _cues(shot,times,origin):
    words=cue_words(shot,shot.get('cueWords'))
    shot.update(cueWords=words,cues=[])
    line=shot['line']
    size=len(_spoken(line))
    start,length=shot['start'],shot['frames']
    for word in words:
        pos=len(_spoken(line[:line.index(word)]))
        if pos>=size:continue
        onset=origin+times[pos][0] if times else start+round(length*pos/size)
        frame=max(start,min(start+length-1,onset-4))
        shot['cues'].append(dict(word=word,frame=frame,progress=(frame-start)/length,kind='callout'))


def cue_shot(shot,alignment=None):
    """Align a newly recorded standalone take on the existing film clock."""
    rows=_aligned([shot],shot['frames'],alignment)
    _cues(shot,rows[0] if rows else None,shot['start'])


def clock(folder,shots,alignment=None):
    """Locate inter-line breath gaps in one take. Fall back to weighted phonetic length."""
    master=folder/'master.wav'
    with wave.open(str(master),'rb') as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,RATE):raise ValueError('配音需单声道 48kHz')
        pcm=w.readframes(w.getnframes())
    frames=round(len(pcm)/(2*TICK))
    if frames<len(shots)*12 or not pcm or audioop.rms(pcm,2)<20:raise ValueError('配音过短或静音')
    signal=[audioop.rms(pcm[i:i+TICK*2],2) for i in range(0,len(pcm),TICK*2)]
    weights=[max(1,sum(c.isalnum() for c in unicodedata.normalize('NFKC',s['line']))) for s in shots]
    rows=_aligned(shots,frames,alignment)
    boundaries=[0]
    for i in range(1,len(shots)):
        lo=boundaries[-1]+12
        hi=frames-12*(len(shots)-i)
        if rows:
            # Cut in the pause BETWEEN spoken words, never on the last vowel.
            target=(rows[i-1][-1][1]+rows[i][0][0])//2
            boundaries.append(min(hi,max(lo,target)))
            continue
        target=min(hi,max(lo,round(frames*sum(weights[:i])/sum(weights))))
        radius=min(65,max(4,round(.32*frames*min(weights[i-1:i+1])/sum(weights))))
        def cost(k):
            return sum(signal[k-3:k+3])/6+abs(k-target)/radius*max(35,statistics.median(signal[max(0,target-radius):target+radius])*.28)
        boundaries.append(min(range(max(lo,target-radius),min(hi,target+radius)+1),key=cost))
    boundaries.append(frames)
    for i,s in enumerate(shots):
        s.update(start=boundaries[i],frames=boundaries[i+1]-boundaries[i])
        _cues(s,rows[i] if rows else None,0)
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

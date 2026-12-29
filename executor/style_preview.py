"""No cloud work, no jobs, one real 60 fps workprint. Three shots and one voice track."""
import concurrent.futures
import os
from pathlib import Path
import re
import tempfile
import wave
import director_plan
import media
import pipeline
import providers
import stage_webkit

EXERCISES = (
    (('信号传递', '光纤里的光，沿着纤芯传播。', ['光','纤芯','传播']),
     ('光的方向', '当光线发生反射，方向就会改变。',['反射','方向']),
     ('从发射到接收', '接收端，把光信号转换成电信号。',['接收端','光信号','电信号'])),
    (('同一把尺', '两瓶水，分别装了一升和两升。',['一升','两升']),
     ('总价与容量', '计算单价，要把总价除以容量。',['总价','容量','单价']),
     ('公平比较', '比较每升价格，再判断哪个划算。',['每升价格','划算'])),
    (('窗边的一杯水', '杯里的水，从液态变为水蒸气。',['水','水蒸气']),
     ('蒸发和凝结', '遇到冷玻璃，水蒸气能凝结成水滴。',['冷玻璃','水蒸气','水滴']),
     ('看见过程', '小水滴聚在一起，顺着窗面滑下。',['小水滴','窗面'])),
)


# Revision comparisons use the same nine prompts, with one slot for every collectible role.
PROOF_ROLES=(('hook','journey','conclusion'),('comparison','data','idea'),('mechanism','sequence','conclusion'))


def trial(theme,aspect,topic='',slot=0,proof=False):
    rows=EXERCISES[slot]
    if topic:
        lines=[x.strip() for x in re.split('[。；\n!?！？]',str(topic)[:300]) if x.strip()]
        if lines:
            head=lines[0][:14]
            rows=[(head,lines[0][:32],[head]),('过程',lines[1][:32] if len(lines)>1 else '从起点出发，观察中间发生的变化。',['起点','变化']),
                  ('结论',lines[2][:32] if len(lines)>2 else '回到问题，区分看到的现象和原因。',['现象','原因'])]
    if proof and slot==1:
        rows=(rows[0],('总价与容量','两升的水卖六元，每升三元。',['两升','六元','三元']),rows[2])
    shots=[]
    for i,(title,line,labels) in enumerate(rows):
        row=dict(title=title,line=line,labels=labels,cueWords=labels,frames=210,start=i*210,
                 role=['hook','mechanism','conclusion'][i],board=i,track=['card','code','card'][i],
                 layoutMode=['full_stage','hero_data','split_left' if aspect=='16:9' else 'top_bottom'][i],
                 component=['flow_journey','metric_impact','timeline_steps'][i],clip='part-%d.mp4'%i)
        if proof:
            row['role']=PROOF_ROLES[slot][i]
            row.pop('layoutMode')
            row.pop('component')
        media.cue_shot(row)
        shots.append(row)
    return director_plan.plan(shots,{'aspect':aspect,'customTheme':theme},manual=True)


def _narrate(folder,shots):
    # Use a local voice if installed. A missing voice must not block silent previews.
    try:
        from production import voice_options
        voices=voice_options(media.run(['/usr/bin/say','-v','?'],timeout=4))
        voice=next((k for k in voices if voices[k].startswith('zh_CN')),None)
        if not voice:return False
        with wave.open(str(folder/'master.wav'),'wb') as out:
            out.setparams((1,2,48000,0,'NONE','not compressed'))
            for i,s in enumerate(shots):
                temp=folder/f'{i}.wav'
                providers.speak([s['line']],{'voice':voice,'rate':240,'tts':'local'},temp)
                with wave.open(str(temp),'rb') as w:
                    factor=w.getnframes()/48000/3.42
                filt=f'atempo={max(.8,factor)},apad,atrim=duration=3.5'
                raw=media.ff('-i',temp,'-af',filt,'-ar','48000','-ac','1','-f','s16le','-')
                if len(raw)!=210*1600:return False
                out.writeframes(raw)
        return True
    except Exception:
        return False


def render(styles,theme,aspect,topic=''):
    media.dimensions(aspect)
    root=pipeline._safe(styles/theme['id'])
    root.mkdir(mode=0o700,exist_ok=True)
    path=pipeline._safe(root/'preview.mp4')
    with tempfile.TemporaryDirectory(dir=root) as name:
        folder=Path(name)
        shots=trial(theme,aspect,topic)
        def draw(s):
            stage_webkit.render(folder/s['clip'],s,s['frames'],theme['baseWorld'],aspect,theme)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(pool.map(draw,shots))
        f=folder/'test.mp4'
        audio=_narrate(folder,shots)
        if audio:
            media.merge(folder,dict(shots=shots,frames=630,aspect=aspect),f)
        else:
            playlist=folder/'concat.txt'
            playlist.write_text(''.join("file '%s'\n"%s['clip'] for s in shots))
            media.ff('-f','concat','-safe','1','-i',playlist,'-c:v','copy','-an',f)
            media.visual(f,630,aspect=aspect)
        os.replace(f,path)
    return dict(path=str(path),frames=630,audio=audio,layouts=[s['layoutMode'] for s in shots])

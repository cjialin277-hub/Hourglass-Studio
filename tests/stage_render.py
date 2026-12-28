"""Usage: /usr/bin/python3 -IBu tests/stage_render.py <empty output folder> [Resources|helper folder]"""
import json, subprocess as sp, sys, time
from pathlib import Path

root=Path(sys.argv[1]).resolve()
root.mkdir(parents=True,exist_ok=True)
assets=Path(sys.argv[2]).resolve() if len(sys.argv)>2 else None
packaged=assets and (assets/'stage_webkit.py').is_file()
sys.path.insert(0,str(assets if packaged else Path(__file__).resolve().parents[1]/'executor'))
import stage_webkit as stage
if assets and not packaged: stage.HELPERS=assets
item=dict(title='功耗从哪里来',line='采用新架构后，芯片的功耗变化可以从这三个环节看出来。')
code="""export function createScene(kit,spec){
 const {gear, blocks, glassPlate}=kit
 return (frame,t,p)=>{
  kit.dashedFrame(0,0,1.45,1.18,kit.aux,p)
  kit.chassis(0,0,1,.45,{r:Math.sin(t*6)-0.6})
  kit.roundBox(0,0,.42,.5,-p,'metal',kit.aux)
  kit.loopTrack(0,0,0,NaN,p)
  glassPlate(0,-.55,.45,.17,{r:0/0})
  kit.checkSlot(0,0,0,0,'')
  kit.lockClamp(0,0,0,0,'')
  kit.scopeWindow(0,0,0,0,'',x=>x)
  kit.balanceScale(0,0,NaN)
  kit.miniServer(0,0,0,0)
  kit.thresholdGate(0,0,0,0)
  kit.gear(0,0,-p,11,p)
  gear(p*.42-.21,0,.22,18,p*4)
  blocks.gear(0,.42,.12,18,-p*4)
 }
}"""
def check(name,shot,n,world=stage.WORLDS[0],should_reject=False,aspect='16:9'):
    output=root/(name+'.mp4')
    assert not output.exists(), name
    t=time.monotonic()
    try: stage.render(output,shot,n,world,aspect=aspect)
    except ValueError as e:
        if not should_reject:raise
        assert not output.exists()
        print('REJECT',name,str(e).splitlines()[0])
        return
    elapsed=time.monotonic()-t
    assert not should_reject
    probe=sp.check_output(['ffprobe','-v','error','-show_streams','-of','json',output])
    streams=json.loads(probe)['streams']
    assert len(streams)==1
    s=streams[0]
    width,height=(1080,1920) if aspect=='9:16' else (1920,1080)
    assert (s['width'],s['height'],s['codec_name'],s['pix_fmt'],s['r_frame_rate'],s['time_base'],int(s['nb_frames']))==(width,height,'h264','yuv420p','60/1','1/60000',n)
    raw=sp.check_output(['ffmpeg','-v','error','-i',output,'-vf','scale=81:144,format=gray' if aspect=='9:16' else 'scale=144:81,format=gray','-f','rawvideo','pipe:1'])
    size=144*81
    assert len(raw)==size*n
    assert all(max(raw[i:i+size])-min(raw[i:i+size])>28 for i in range(0,len(raw),size))
    changes=sum(abs(a-b)>6 for a,b in zip(raw[:size],raw[-size:]))
    assert changes>10,changes
    print('PASS',name,f'{width}x{height} H264 60 fps, frames',n,'elapsed',round(elapsed,3),'seconds, pixels changed',changes)
    return raw[size*(n//2):size*(n//2+1)]
check('code',dict(item,code=code),60)
for i,w in enumerate(stage.WORLDS):check(w,dict(item,title='科技观察'+str(i)),90 if i==0 else 12,w)
check('metric',dict(title='迭代后的变化',line='性能提升约 31.2%，实际耗电仍需分场景测量。'),36)
check('quotation',dict(title='值得留意',line='他在演讲时说「真正的机会在效率，而非单纯的增长」。'),36)
check('blank',dict(item,code="export function createScene(kit,spec){return ()=>{}}"),6,should_reject=True)
check('broken',dict(item,code="export function createScene(kit,spec){"),6,should_reject=True)
check('disallowed',dict(item,code="export function createScene(kit,spec){return ()=>{window.close()}}"),6,should_reject=True)
check('portrait-code',dict(item,code=code),18,aspect='9:16')
check('bad-aspect',item,12,should_reject=True,aspect='1:1')
for label,topic in [('chip',item),('angle',dict(title='光线折射',line='光的传播方向偏离法线。'))]:
    for shape in ('16:9','9:16'):
        panels = [check(label+shape.replace(':','-')+'-'+str(i),dict(topic,board=i),12,aspect=shape) for i in range(3)]
        changes=[sum(abs(a-b)>9 for a,b in zip(panels[j-1],panels[j])) for j in range(3)]
        assert min(changes)>20,changes
        print('PASS distinct compositions',label,shape,changes)

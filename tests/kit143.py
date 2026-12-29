"""StageKit 3 integration: isolate the signed native renderer, then decode its actual H.264 output.

Usage: python3 -IBu tests/kit143.py /path/to/preview/Oryn.app /private/tmp/NEW_OUTPUT
"""
from pathlib import Path
import hashlib
import json
import os
import statistics
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
import stage_webkit as stage
import media

OUT=box.base/'checks'
OUT.mkdir()
LAND='16:9'
TALL='9:16'
ITEM=dict(title='点亮一座灯塔',line='先聚光，再转向，光线抵达远方。',labels=['聚光','转向','远方'])
LAYOUTS=('full_stage','split_left','top_bottom','hero_data','media_overlay')
COMPONENTS=('layered_cutaway','flow_journey','dual_compare','timeline_steps','metric_impact','concept_focus')
CODE='''export function createScene(kit,spec){
  return (frame,t,p)=>{
    const d="M-.71 -.33 Q-.18 -.6 .11 -.3 C.29 -.1 .44 -.16 .61 -.18 L.54 .18 H-.6 V-.17 Z"
    kit.camera({x:.04*p,y:-.03*p,zoom:1+.05*p,rot:.06*p})
    kit.mediaLayer({zoom:1+.1*p,pan:.08*p,vignette:.45,dim:.36})
    kit.svgPath(d,{fill:'glass',col:kit.aux,width:.008,gradient:true,trimEnd:p,shadow:true})
    kit.flowParticles(d,11,p,{col:kit.accent})
    kit.flowParticles([[-.21,.52],[.12,.2],[.33,.52]],5,p)
    kit.chart('line',[1,2,3],p,{x:-.35,y:0,w:.45,h:.33})
    kit.chart('bar',[1,2],p,{x:.26,y:0,w:.42,h:.4})
    kit.chart('ring',[1,2],p,{x:.65,y:.34,w:.29,h:.29})
    kit.chart('compare',[1,3],p,{x:-.52,y:.44,w:.38,h:.28})
    kit.callout(-.62,-.68,-.33,-.16,'聚光',p)
    kit.callout(-.62,-.68,.31,-.14,'转向',p)
  }
}'''
HARD={'base':'#777777','surfaceDark':'#777777','ink':'#777777','accent':'#777777','aux':'#777777'}
results={}
def check(name,shot,aspect=LAND,world=0,frames=14,backdrop=None,theme=None):
    path=OUT/(name+'.mp4')
    stage.render(path,shot,frames,world=stage.WORLDS[world],aspect=aspect,backdropImage=backdrop,customTheme=theme)
    check=media.visual(path,frames,aspect=aspect)
    w,h=(192,108) if aspect==LAND else (108,192)
    raw=media.ff('-xerror','-i',path,'-vf',f'scale={w}:{h}:flags=area,format=gray','-f','rawvideo','-')
    sz=w*h
    assert len(raw)==sz*frames
    data=[raw[i:i+sz] for i in range(0,len(raw),sz)]
    area=[pixel for y in range(h*3//10,h*8//10) for pixel in data[-1][w*y+w//5:w*y+4*w//5]]
    assert statistics.pstdev(area)>5, name
    check['fileDigest']=hashlib.sha256(path.read_bytes()).hexdigest()
    check['subjectStdDev']=round(statistics.pstdev(area),2)
    results[name]=check
    print('PASS',name,check['moving'],'decoded motion, subject stddev',check['subjectStdDev'],flush=True)
    return data

def layouts():
    for aspect in [LAND,TALL]:
        images=[]
        for i,component in enumerate(COMPONENTS):
            mode=LAYOUTS[i%len(LAYOUTS)]
            shot=dict(ITEM,layoutMode=mode,component=component)
            if component=='metric_impact':
                shot.update(metric='50%',line='首轮完成度达到50%。')
            if component=='dual_compare':
                shot['layoutMode']='split_left'
            if component=='flow_journey':
                shot['layoutMode']='media_overlay'
            if component=='metric_impact':
                shot['layoutMode']='hero_data'
            sample=check(component+aspect[0],shot,aspect,i%4)
            images.append(sample[-1])
        assert all(sum(abs(a-b)>10 for a,b in zip(x,y))>250 for i,x in enumerate(images) for y in images[:i])
    check('contrast',dict(ITEM,layoutMode='split_left'),theme={'palette':HARD})
    texture=dict(palette=dict(base='#f5efd4',surfaceDark='#ab9768',ink='#180e0b',accent='#e0842c',aux='#126d66'))
    light=check('reflection',dict(ITEM,layoutMode='full_stage'),world=0,theme=texture)
    paper=check('fiber',dict(ITEM,layoutMode='full_stage'),world=1,theme=texture)
    # Different worlds must not be flattened into the same opaque tint.
    assert sum(abs(a-b)>5 for a,b in zip(light[-1],paper[-1]))>600

def layer():
    # Same scene with and without a synthetic still. A successful helper exit
    # includes the native CSP, network, navigation and non-persistent storage checks.
    still=media.ff('-f','lavfi','-i','testsrc2=size=720x560','-frames:v','1','-c:v','mjpeg','-f','image2pipe','-')
    shot=dict(ITEM,line='一组有1个，二组有2个，第三组有3个。',layoutMode='media_overlay',code=CODE)
    for aspect in (LAND,TALL):
        base=check('code'+aspect[0],shot,aspect)
        photo=check('layer'+aspect[0],shot,aspect,backdrop=still)
        assert sum(abs(a-b)>14 for a,b in zip(photo[-1],base[-1]))>2400
    print('PASS all six vector APIs, native JPEG data: layer, offline CSP gate')

def keyword():
    # A real pixel step in the caption safe area at an absolute clock offset.
    for aspect in (LAND,TALL):
        shot=dict(ITEM,start=120,layoutMode='full_stage',component='flow_journey',
                  cues=[dict(frame=133,word='转向',progress=0,kind='callout')])
        data=check('keyword'+aspect[0],shot,aspect,frames=25)
        w,h=(192,108) if aspect==LAND else (108,192)
        stripe=[sum(v<105 for y in range(int(h*.84),int(h*.89)) for v in row[y*w+w//3:y*w+w*2//3]) for row in data]
        first=next(i for i,v in enumerate(stripe) if v>20)
        assert abs(first-13)<=1,(first,stripe)
        print('PASS cue absolute frame 133, first caption frame',first+120,aspect)

def transitions():
    shot=dict(ITEM,layoutMode='full_stage',component='dual_compare')
    snapshots=[]
    for enter,leave,easing in [('rise_fade','soft_settle','easeOutExpo'),('scale_in','slide_out','linear'),
                               ('slide_in','fade','easeInOut'),('fade','none','linear'),('none','none','linear')]:
        motion=dict(enterStyle=enter,exitStyle=leave,easing=easing)
        sample=check(enter,shot,theme=dict(motion=motion),frames=32)
        snapshots.append(sample)
    assert all(sum(abs(a-b)>5 for a,b in zip(x[0],y[0]))>40 for i,x in enumerate(snapshots) for y in snapshots[:i])
    assert all(sum(abs(a-b)>5 for a,b in zip(x[-1],y[-1]))>40 for i,x in enumerate(snapshots[:4]) for y in snapshots[:i])
    print('PASS distinct first and last frames for 5 entrance / 4 exit settings')

def guard():
    def reject(name,body='',args=None,image=None):
        shot=dict(ITEM,layoutMode='media_overlay',code='export function createScene(kit,spec){return (frame,t,p)=>{'+body+'}}')
        shot.update(args or {})
        path=OUT/f'reject-{name}.mp4'
        try:
            stage.render(path,shot,13,backdropImage=image)
        except ValueError as exc:
            assert not path.exists()
            print('PASS rejected',name,str(exc).splitlines()[0][:115],flush=True)
            return
        raise AssertionError(name)
    reject('over-limit',"kit.svgPath('M0 0"+' L.1 .2'*256+"')")
    reject('invalid-number',"kit.svgPath('M0 0 LNaN .1')")
    reject('too-far',"kit.svgPath('M0 0 L999 .1')")
    reject('dynamic-value',"kit.svgPath('M0 0 L'+(frame+10)+' .1')")
    reject('no-foreground','kit.circle(3,3,.1,"glass",kit.aux)')
    reject('frozen','kit.svgPath("M-.7 -.6 L.7 .1")')
    reject('bad-series',"kit.chart('line',[NaN,1],p)")
    reject('invented-series',"kit.chart('bar',[842,47],p)")
    reject('path-field',args=dict(backdropImage='../../source.jpg'))
    reject('remote',image='https://example.invalid/image.jpg')
    reject('truncated',image=b'\xff\xd8\xff'+bytes(31))
    reject('wrong-layout',args=dict(layoutMode='full_stage'),image=b'\xff\xd8\xff')
    reject('unsafe',body='kit.ctx.save()')
    reject('loop',body='while(true){}')
    reject('literal',body="kit.line(0,0,p,.1,'#ff0000')")
    reject('layout',args=dict(layoutMode='../../bad'))

if __name__=='__main__':
    layouts()
    layer()
    keyword()
    transitions()
    guard()
    (OUT/'checks.json').write_text(json.dumps(results,indent=2))
    print('PASS StageKit 3.0',len(results),'renders, 16 negative controls')

from pathlib import Path
import sys,json,hashlib,subprocess
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
t=box.base
(t/'renders').mkdir()
import media,stage_webkit as st
shot={'title':'计算账单','line':'这个芯片的成本可以从三个条件看出来。'}
code="""export function createScene(kit,spec){return(frame,t,p)=>{kit.gear(0,0,.38,14,p*4);kit.orbitRing(0,0,.7,kit.aux,p)}}"""
runs=[]
def test(name,palette=None,font=False,scale=1.25,aspect='16:9',codeShot=False,motion=None):
 opts=dict(palette=palette,typography={'serifTitle':font,'titleScale':scale},motion=motion or dict(drift=[24,12],pulse=.1)) if palette is not None else None
 dest=t/'renders'/(name+'.mp4')
 st.render(dest,dict(shot,code=code if codeShot else ''),18,'apple_white_lab',aspect=aspect,customTheme=opts)
 v=media.visual(dest,18,aspect=aspect)
 digest=hashlib.sha256(dest.read_bytes()).hexdigest()
 rec=dict(name=name,sha256=digest,**v)
 print('PASS',name,v['moving'],digest[:15],flush=True)
 runs.append(rec)
 return digest
dark=dict(base='#051431',surfaceDark='#040a15',ink='#fcfdfc',accent='#ff5500',aux='#33cddd')
a=test('base')
b=test('bad',dict(base='red',ink='url(about:blank)'))
assert a==b
d=test('dark',dark)
for var in (test('serif',dark,True),test('small',dark,scale=.8),test('drift',dark,motion={'drift':[-14,-30],'pulse':.1}),test('scale',dark,motion={'drift':[24,12],'pulse':.005})):
 assert d!=var
for i,color in enumerate(['#000000','#ffffff','#777777','#767676','#808080']):
 pal={k:color for k in ('base','surfaceDark','ink','accent','aux','warn','mint')}
 test(str(i)+'card',pal,True,codeShot=False)
 test(str(i)+'code',pal,True,aspect='9:16',codeShot=True)
(t/'results.json').write_text(json.dumps(runs,indent=2))

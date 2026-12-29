"""Real app, isolated project, macOS voice + WebKit + FFmpeg. Only the remote endpoint is a fault fixture."""
import json, os, time, sys, subprocess as sp, shutil, statistics, hashlib
from pathlib import Path
stage=int(sys.argv[1])
app=Path(sys.argv[2]).resolve()
root=Path(sys.argv[3]).resolve()
evidence=Path(sys.argv[4]).resolve()
tools=evidence/'private'
tools.mkdir(mode=0o700,parents=True,exist_ok=True)
home=tools/'home';home.mkdir(exist_ok=True)
fixture=tools/'vidmuse'
fixture.write_text('''#!/usr/bin/python3 -I
import sys,json,pathlib
p=pathlib.Path(__file__).with_name('calls.txt')
if sys.argv[2]=='run':
 n=1+(p.read_text().count('submit') if p.exists() else 0)
 print(json.dumps(dict(task_id='demo-'+str(n))))
 word='submit-'+str(n)
else:
 word=sys.argv[3]
 print(json.dumps(dict(state='pending' if word in ['demo-1','demo-2'] else 'failed')))
with p.open("a") as f:f.write(word+'\\n')
''')
fixture.chmod(0o700)
calls=tools/'calls.txt'
calls.write_text('')
env=dict(ORYN_ISOLATED_PATH='1',PATH='/usr/bin:/bin:/usr/sbin:/sbin',HOME=str(home),CFFIXED_USER_HOME=str(home),ORYN_PROVIDER_FIXTURE=str(fixture),
         LANG='en_US.UTF-8',TMPDIR=str(tools))
def run(q):
    start=time.monotonic()
    p=sp.run([app/'Contents/MacOS/Oryn','--job',root],env=env,input=json.dumps(q,ensure_ascii=False)+'\n',text=True,capture_output=True,timeout=500)
    assert p.returncode==0,p.stderr[-900:]
    result=json.loads(p.stdout)
    if not result['ok']:raise RuntimeError((result,p.stderr[-1600:]))
    print(q['op'],round(time.monotonic()-start,3),flush=True)
    return result['value']
code="""export function createScene(kit,spec){
 return (frame,t,p)=>{
 kit.dashedFrame(0,0,1.25,1.06,kit.aux,p)
 kit.chassis(0,0,1,.45,{r:Math.sin(t*6)-0.6})
 kit.gear(p*.28-.14,0,.20,18,p*4)
 kit.blocks.gear(.28,0,.15,12,-p*4)
 }
}"""
one=dict(title='芯片的热量从哪里来？',script='信号，为什么会变热？',shots=[
    dict(title='电流与热',line='电流经过导线时，',track='card'),
    dict(title='开关损耗',line='开关不断切换。',track='code',code=code),
    dict(title='热量传递',line='部分电能变成热量。',track='video',visual='thermal plate'),
    dict(title='散热片',line='散热片让热量散开。',track='card'),
    dict(title='温度变化',line='风再把热量带走。',track='card')])
recipe=dict(rate=240,engine='local',voice='Tingting',cloudTimeout=1,videoModel='fixture')
bad=[{},'  ','�',dict(title='已删除'),dict(title='',deleted=True)]
topics=bad+[one,one,'一秒钟到底有多长？','光为什么能穿过玻璃？','芯片的内部是什么样？','这里不该启动第五条。']
start=time.monotonic()
if stage==1:
    original=run(dict(op='list'))
    assert len([r for r in original if r['state']=='history'])==14
    a=run(dict(op='produce',recipe=recipe,topics=topics))
    b=run(dict(op='produce',recipe=recipe,topics=bad+['只有标题，也能出片吗？']))
    items=[a,b]
else:
    summary=run(dict(op='batch',count=4,recipe=recipe,topics=topics))
    print('batch',summary.get('complete'),summary.get('reason'),flush=True)
    items=summary['films']
    assert len(items)==4 and len({r['title'] for r in items})==4 and items[-1]['title']==topics[-2],summary
    assert len([r for r in run(dict(op='list')) if r['batch']==summary['batch']])==4
elapsed=time.monotonic()-start
receipts=[]
for k,row in enumerate(items):
    f=Path(row['path'])
    d=json.loads((f.parent/'clock.json').read_bytes())
    assert row['state']=='awaiting_human' and f.is_file()
    if k==0:
        print([(x['mode'],x['attempts'],x['errors']) for x in d['shots']])
        assert d['shots'][1]['mode']=='code' and d['shots'][1]['attempts']==1
        assert d['shots'][2]['mode']=='quick22' and d['shots'][2]['attempts']==1
        assert d['shots'][2]['errors']==['DeliveryError'] and d['shots'][2]['substituted']
    report=d['physical']
    assert report['audioSeconds']>0 and report['moving']>0
    receipts.append(dict(name=f.name,title=row['title'],shots=len(d['shots']),fallback=row['fallback'],seconds=d['seconds'],**report,
                         clip_renders=[(s['mode'],s['renderSeconds'],s['attempts']) for s in d['shots']],sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
    shutil.copyfile(f,evidence/('film-%02d.mp4'%(k+1)))
    (tools/('path-%d'%k)).write_text(str(f))
assert calls.read_text().splitlines()==['submit-1','demo-1'],calls.read_text()
result=dict(stage=stage,elapsed=elapsed,meanSeconds=statistics.mean(x['seconds'] for x in receipts),films=receipts,cloud=calls.read_text().splitlines())
(evidence/'real.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
print('PASS real output',len(items),round(elapsed,2),flush=True)

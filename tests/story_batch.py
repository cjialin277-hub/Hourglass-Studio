import sys,json,subprocess as sp,os,time
from pathlib import Path
app=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve();out.mkdir(exist_ok=True,parents=True)
home=out/'home';home.mkdir(exist_ok=True)
root=out/'root'
assert not (root/'Films').exists()
env=dict(ORYN_ISOLATED_PATH='1',HOME=str(home),CFFIXED_USER_HOME=str(home),TMPDIR=str(home),PATH='/usr/bin:/bin:/usr/sbin:/sbin',LANG='en_US.UTF-8')
topics=[dict(title='光为什么会转弯？',summary='从空气进入水中，光会改变传播方向。这种现象叫折射。'),
        dict(title='芯片为什么发热？',summary='芯片里有大量晶体管。每次开关切换，都要充放电。部分电能变成热。散热片扩大接触面积。风扇带走热量。'),
        dict(title='光速有多快？',summary='在真空里，光速每秒接近三十万公里。'),
        dict(title='四季怎样形成？',summary='地轴相对公转轨道面有倾斜。不同季节，日照角度与时长都不同。')]
q=dict(op='batch',count=4,topics=topics,recipe=dict(rate=255))
p=sp.run([app/'Contents/MacOS/Oryn','--job',root],env=env,input=json.dumps(q)+'\n',capture_output=True,text=True,timeout=360)
assert p.returncode==0,p.stderr[:400]
r=json.loads(p.stdout)
assert r['ok'] and r['value']['complete']==4,r
print(r['value']['summary'])

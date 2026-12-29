"""Isolate the bundled worker from all shell tools except its own FFmpeg; exercise the UI request wire format."""
from pathlib import Path
import json,os,sys,subprocess as sp,time,hashlib
app=Path(sys.argv[1]).resolve()
content=app/'Contents'
resources=content/'Resources'
helpers=content/'Helpers'
check=Path(__file__).resolve().parents[2]/'recheck140/render'
check.mkdir(parents=True,exist_ok=True)
work=check/sys.argv[2]
assert work.parent==check and not work.exists()
work.mkdir()
root=work/'project'
env=dict(PATH=str(helpers),HOME=str(work),CFFIXED_USER_HOME=str(work),TMPDIR=str(work),LANG='en_US.UTF-8')
os.environ.clear();os.environ.update(env)
sys.path[:0]=[str(Path('tests').resolve()),str(resources)]
from test_jianying import inspect,digest
import media
for name in ('jianying.py','media.py','edit.py','stage_webkit.py','looks/orynStageKit22.mjs'):
 assert digest(resources/name)==digest(Path('executor')/name),name
print('PASS package modules match source')
def request(**q):
    t=time.monotonic()
    p=sp.run([resources/'Python/bin/python3.11','-ISBu',resources/'production.py',root,'--job'],
             env=env,cwd=work,capture_output=True,text=True,input=json.dumps(q)+'\n',timeout=120,check=True)
    response=json.loads(p.stdout)
    assert response.get('ok'), response
    print('PASS',q['op'],round(time.monotonic()-t,3))
    return response['value']
base='光为何偏折'
shots=[dict(title=base,track='card',line='光线从空气进入水。'),
       dict(title=base,track='card',line='传播方向改变。'),
       dict(title=base,track='card',line='这就是折射。')]
topic=dict(title=base,shots=shots)
recipe=dict(engine='local',tts='local',voice='Tingting',aspect='9:16')
row=request(op='produce',topics=[topic],recipe=recipe)
folder=Path(row['folder'])
clock=json.loads((folder/'clock.json').read_bytes())
assert clock['aspect']=='9:16' and [s['board'] for s in clock['shots']]==[0,1,2]
print('media',clock['physical'])
media.visual(Path(row['path']),clock['frames'],audio=True,aspect='9:16')
row=request(op='redo',id=row['id'],expectedPath=row['path'],index=1,track='code',visual='观察水面',recipe=dict(recipe,aspect='16:9'))
new=Path(row['folder'])
revised=json.loads((new/'clock.json').read_bytes())
assert revised['shots'][1]['visual']=='观察水面' and revised['shots'][1]['mode']=='code'
for f in ['master.wav','clip-000.mp4','clip-001.mp4','clip-002.mp4']:
    assert (digest(new/f)==digest(folder/f)) == (f!='clip-001.mp4')
assert revised['aspect']=='9:16' and revised['frames']==clock['frames']
media.visual(Path(row['path']),clock['frames'],audio=True,aspect='9:16')
approved=request(op='approve',ids=[row['id']],expectedPaths={row['id']:row['path']})
row=approved['films'][0]
draft=Path(request(op='jianying',id=row['id'],expectedPath=row['path'],directory=str(work))['path'])
report=inspect(draft,row)
print(json.dumps(report,ensure_ascii=False))
moved=draft.rename(work/'Moved')
request(op='relink',directory=str(moved))
print(json.dumps(inspect(moved,row),ensure_ascii=False))

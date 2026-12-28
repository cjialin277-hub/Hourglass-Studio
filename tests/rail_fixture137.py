"""Build a 60-row AppKit exercise from two isolated, existing sample projects."""
from pathlib import Path
import json,shutil,sys
w,a,b=map(lambda s:Path(s).resolve(),sys.argv[1:4])
assert all('hourglass studio' not in str(f).lower() for f in [w,a,b])
w.mkdir(parents=True)
for root,label,count,aspect in [(a,'A',3,'9:16'),(b,'B',5,'16:9')]:
    source=next(p.parent for p in (root/'Films').glob('*/clock.json') if len(json.loads(p.read_bytes())['shots'])==count)
    target=w/label
    target.mkdir()
    clock=json.loads((source/'clock.json').read_bytes())
    assert clock['aspect']==aspect
    shots=clock['shots']
    clock['shots']=[]
    frames=0
    for k in range(60):
        s=dict(shots[k%len(shots)],aspect=aspect,start=frames,track='code' if k==1 else 'card')
        frames+=s['frames']
        clock['shots'].append(s)
    for f in [source/'master.wav',*source.glob('clip-*.mp4')]:
        shutil.copyfile(f,target/f.name)
    (target/'clock.json').write_text(json.dumps(clock))

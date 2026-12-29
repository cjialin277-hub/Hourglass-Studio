"""Interactive workflow exercised only with synthetic data in the isolated candidate."""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).absolute().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
from test_pack143 import fixture
import media
def run(action,**q):
    return box.job(op='styleClone',action=action,styleId='style_independent',**q)
first=run('save',theme=fixture())
first.pop('thumbs',None)
alt=dict(first,baseWorld='cinema_set',palette=dict(first['palette'],base='#071827',accent='#ffaa33'))
start=time.monotonic()
proof=run('compare',theme=alt,aspect='16:9')
seconds=time.monotonic()-start
assert len(proof['pairs'])==3
for row in proof['pairs']:
    for field in ['current','candidate']:
        media.visual(row[field],270)
    assert Path(row['current']).read_bytes()!=Path(row['candidate']).read_bytes()
assert run('libraryInfo')['theme']==first
published=run('publish',confirmed=True,previewDigest=proof['previewDigest'])
assert published['theme']['revision']==2 and published['theme']['baseWorld']=='cinema_set'
assert published['revisions']==[1]
doc=Path(run('export')['path'])
assert 'Oryn' in doc.read_text() and str(box.root) not in doc.read_text()
start=time.monotonic()
back=run('rollback',confirmed=True,revision=1)
latency=time.monotonic()-start
assert back['theme']==dict(first,revision=3) and back['revisions']==[2,1] and latency<1
(box.base/'measure.json').write_text(json.dumps(dict(seconds=seconds,rollback=latency,proof=proof,history=back['revisions']),ensure_ascii=False,indent=2))
print('PASS 3 paired local trials in %.3fs, 6 movies × 270 frames, one-way export and rollback %.3fs'%(seconds,latency))

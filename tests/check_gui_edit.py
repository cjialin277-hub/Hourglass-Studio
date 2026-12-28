"""Read-only verification of the editor workflow after the four GUI actions."""
import sys,sqlite3,json,hashlib,subprocess as sp
from pathlib import Path
root=Path(sys.argv[1]).resolve()
db=sqlite3.connect((root/'VidMuse/Production/control/jobs.sqlite3').as_uri()+'?mode=ro',uri=True)
rows=[json.loads(r[0]) for r in db.execute('select summary from films')]
assert len(rows)==4 and all(r['state']=='approved' for r in rows)
info=json.loads(next(root.glob('batch-*.json')).read_bytes())
assert info['complete']==4
original=info['films'][1]
current=next(r for r in rows if r['id']==original['id'])
assert Path(current['folder']).name.startswith('rev-')
def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()
def sound(f):
    return hashlib.sha256(sp.check_output(['ffmpeg','-v','error','-i',f,'-vn','-c:a','copy','-f','adts','-'])).hexdigest()
new=root/current['folder']
old=new.parent
before,after=(json.loads((f/'clock.json').read_bytes()) for f in (old,new))
changed=[i+1 for i,s in enumerate(before['shots']) if sha(old/s['clip'])!=sha(new/s['clip'])]
assert after["shots"][4]["visual"]=="散热片特写，展示热量传导"
assert changed==[5] and sound(old/'film.mp4')==sound(new/'film.mp4')
assert sha(old/'master.wav')==sha(new/'master.wav')
assert [(s['start'],s['frames'],s['line']) for s in before['shots']]==[(s['start'],s['frames'],s['line']) for s in after['shots']]
for f in rows:
    sp.run(['ffmpeg','-v','error','-xerror','-i',root/f['path'],'-f','null','-'],check=True)
assert len(list((root/'Films').glob('*/rev-*')))==1
assert after['edit']['seconds']<8
print(json.dumps(dict(approved=4,minutes=round(sum(r['duration'] for r in rows)/60,3),film=2,shots=len(after['shots']),edited=changed,
          renderSeconds=after['edit']['seconds'],visualUpdated=True,masterUnchanged=True,clockUnchanged=True,aacPacketsUnchanged=True,
          unchangedOtherClips=True,fullDecode=4),indent=2))

"""Stage 3. Run with /usr/bin/python3 -IBu tests/test_edit.py RESOURCES ISOLATED_FOUR_FILM_ROOT [REPEATS]."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def snapshot(row):
    folder = Path(row['folder'])
    plan = json.loads((folder/'clock.json').read_text())
    tracks = {p.name:digest(p) for p in folder.iterdir() if p.suffix=='.wav' or p.name.startswith('clip-')}
    audio = subprocess.check_output(['ffmpeg','-v','error','-i',row['path'],'-map','0:a',
                                     '-c','copy','-f','hash','-hash','sha256','-'])
    return plan, tracks, audio, digest(Path(row['path']))

def expect_error(action):
    try:
        action()
    except (ValueError, OSError, sqlite3.Error):
        return
    raise AssertionError('invalid input accepted')

def run(source, root, repeats):
    from conductor import execute
    import pipeline
    def dispatch(**q):
        return execute(root, q)
    def listing():
        return dispatch(op='list')
    rows = [r for r in listing() if r['state']=='awaiting_human']
    assert len(rows)==4
    row = next(r for r in rows if r['total']==5)
    key = row['id']
    primary = Path(row['folder'])
    ids = [r['id'] for r in rows]
    paths = {r['id']:r['path'] for r in rows}
    original = snapshot(row)
    def redo(**changes):
        return dispatch(**dict(dict(op='redo', id=key, index=4, recipe={'engine':'local'},
                                    expectedPath=row['path'], track='card'), **changes))
    original_folders = set(primary.iterdir())
    for bad in [dict(index=True),dict(index=-1),dict(index=5),dict(index='0'),dict(track='oops'),
                dict(id='history-only'),dict(expectedPath='/tmp/obsolete-version.mp4')]:
        expect_error(lambda:redo(**bad))
    for bad in [[],[key,key],['history-123'],[ids[0],'missing']]:
        expect_error(lambda:dispatch(op='approve', ids=bad))
    # Deleting an unchanged source may not replace the original or leave an indexed draft.
    other = primary/'clip-001.mp4'
    other.rename(primary/'offline.mp4')
    expect_error(redo)
    (primary/'offline.mp4').rename(other)
    assert original_folders == set(primary.iterdir()) and original == snapshot(row)
    original_clock = (primary/'clock.json').read_bytes()
    tampered = json.loads(original_clock)
    tampered['shots'][1]['clip'] = '../escape.mp4'
    (primary/'clock.json').write_text(json.dumps(tampered))
    expect_error(redo)
    (primary/'clock.json').write_bytes(original_clock)
    assert original_folders == set(primary.iterdir())
    print('PASS rejects invalid indexes, tracks, stale paths, history, missing clips and path traversal')
    previous = original
    times = []
    for i in range(repeats):
        start = time.monotonic()
        requested=['full_stage','top_bottom'][i%2]
        row = redo(layoutMode=requested)
        elapsed = time.monotonic()-start
        times.append(elapsed)
        assert row == pipeline.get(root,key)
        assert row['state']=='awaiting_human' and row['path']!=paths[key]
        current = snapshot(row)
        plan, tracks, audio, film = current
        assert plan['shots'][:4]==original[0]['shots'][:4]
        assert plan['shots'][4]['layoutMode']==requested
        assert plan['shots'][4]['board']==original[0]['shots'][4]['board']
        assert all((s['line'],s['frames'],s['start'])==(old['line'],old['frames'],old['start'])
                   for s, old in zip(plan['shots'],original[0]['shots']))
        assert plan['world']==original[0]['world'] and plan['voice']==original[0]['voice']
        assert plan['physical']['frames']==original[0]['physical']['frames']
        assert audio == original[2] and film != previous[3]
        assert [name for name in tracks if tracks[name]!=previous[1][name]] == ['clip-004.mp4']
        print('PASS swap',i+1,'only clip-004 changed, exact AAC packets, original world and clock, %.3f s'%elapsed)
        previous = current
    print('PASSES',len(times),'mean %.3f max %.3f'%(statistics.mean(times), max(times)))
    assert max(times)<8, times
    assert snapshot(next(x for x in rows if x['id']==key))==original
    expect_error(lambda:dispatch(op='approve',ids=ids,expectedPaths=paths))
    row = redo(track='code',visual='齿轮与时间')
    plan = snapshot(row)[0]
    assert plan['shots'][4]['mode']=='code' and plan['shots'][4]['visual']=='齿轮与时间'
    assert plan['shots'][4]['start']==original[0]['shots'][4]['start']
    assert plan['shots'][:4]==original[0]['shots'][:4]
    print('PASS code track replacement; stale approval rejected, old film preserved')
    ids.remove(key)
    ids.insert(1,key)
    paths[key] = row['path']
    def approve():
        return dispatch(op='approve',ids=ids,expectedPaths=paths)
    broken = Path(paths[ids[-1]])
    keep = broken.read_bytes()
    broken.write_bytes(keep[:88])
    expect_error(approve)
    broken.write_bytes(keep)
    assert all(pipeline.get(root,k)['state']=='awaiting_human' for k in ids)
    # Fail midway through the transaction. All four must remain unapproved.
    with sqlite3.connect(root / pipeline.DATABASE) as db:
        db.execute("CREATE TRIGGER reject_update BEFORE UPDATE ON films WHEN OLD.id='%s' BEGIN SELECT RAISE(ABORT,'simulated failure'); END"%key)
    expect_error(approve)
    saved = set(primary.iterdir())
    expect_error(redo)
    assert saved==set(primary.iterdir()) and pipeline.get(root,key)==row
    with sqlite3.connect(root / pipeline.DATABASE) as db:
        db.execute('DROP TRIGGER reject_update')
    assert all(pipeline.get(root,k)['state']=='awaiting_human' for k in ids)
    print('PASS truncated MP4, SQLite rollback of all approvals and failed revision; no intermediate files exposed')
    result = approve()
    assert result['approved']==4 and result['ids']==ids
    assert all(pipeline.get(root,k)['state']=='approved' for k in ids)
    expect_error(redo)
    expect_error(approve)
    print('PASS one atomic approval of four, guard against repeated approval and edits')

if __name__=='__main__':
    resources, src = map(lambda x:Path(x).resolve(),sys.argv[1:3])
    assert 'hourglass studio' not in str(src).casefold()
    sys.path.insert(0,str(resources))
    scratch=Path(__file__).resolve().parents[2]/'recheck145/editor'
    scratch.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        folder=Path(folder)
        root=folder/'review'
        subprocess.run(['/bin/cp','-cR',src,root],check=True)
        os.environ.clear()
        os.environ.update(HOME=str(folder),CFFIXED_USER_HOME=str(folder),TMPDIR=str(folder),
                          PATH=str(resources.parent/'Helpers')+':/usr/bin:/bin', LANG='en_US.UTF-8')
        run(src,root,int(sys.argv[3]) if len(sys.argv)>3 else 10)

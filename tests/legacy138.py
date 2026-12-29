"""Use a clone of a real Build 138 test space or create a portable old-format fixture."""
import os,subprocess as sp,sqlite3,hashlib,json,sys
from pathlib import Path
app,h=[Path(i).resolve() for i in sys.argv[1:3]]
assert 'Applications' not in app.parts and not h.exists() and 'hourglass studio' not in str(h).lower()
h.mkdir(parents=True)
if len(sys.argv)>3:
    old=Path(sys.argv[3]).resolve()
    assert 'recheck138' in old.parts and 'hourglass studio' not in str(old).lower()
else:
    old=h/'legacy'
    old.mkdir()
    settings=dict(engine='local',motionEngine='',motionModel='',imageModel='',videoModel='',voice='Tingting',world='apple_white_lab',tts='local',rate=210,elevenVoice='',presenter='',model='')
    (old/'ChannelRecipes.json').write_text(json.dumps(dict(channel='兼容频道',active='tech',settings=settings,copies={'tech':dict(referenceSeconds=120,outline='先给结论')})))
    (old/'Topics.txt').write_text('读盘验证 | 图像的形成。')
    req=dict(op='produce',topics=['成片兼容测试。'],recipe=settings)
    v=sp.run([app/'Contents/MacOS/Oryn','--job',old],input=json.dumps(req)+'\n',env=dict(HOME=str(h),TMPDIR=str(h),CFFIXED_USER_HOME=str(h),PATH='/usr/bin:/bin',LANG='en_US.UTF-8',ORYN_ISOLATED_PATH='1'),capture_output=True,text=True,check=True)
    assert json.loads(v.stdout)['ok']
    print('generated old-format recipe on compatible films schema')
def snap(root):
    return {str(f.relative_to(root)):hashlib.sha256(f.read_bytes()).hexdigest() for f in root.rglob('*') if f.is_file() and (f.name in ['jobs.sqlite3','Topics.txt'] or 'Films' in f.parts)}
new=h/'probe/root'
before=snap(old)
sp.run(['/bin/bash','tests/swift21.sh',app,h/'probe','Legacy138',old],check=True)
assert snap(new)==before and snap(old)==before
with sqlite3.connect((new/'VidMuse/Production/control/jobs.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
    assert db.execute("select name from sqlite_master where type='table'").fetchall()==[('films',)]
    assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
print('PASS films-only index, unmodified topics, database and media',len(before))

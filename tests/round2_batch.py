"""Send the actual Swift test pools to the packaged job runner, using offline voice and pictures only."""
from pathlib import Path
import json,sys,plistlib,hashlib,subprocess as sp,sqlite3
app,results,out=[Path(x).resolve() for x in sys.argv[1:]]
assert 'Applications' not in app.parts and 'hourglass studio' not in str((results,out)).lower()
assert plistlib.loads((app/'Contents/Info.plist').read_bytes())['CFBundleIdentifier']=='studio.oryn.channel.preview.b138'
out.mkdir(parents=True)
home=out/'home'
home.mkdir()
env=dict(HOME=str(home),CFFIXED_USER_HOME=str(home),TMPDIR=str(home),LANG='en_US.UTF-8',
         ORYN_ISOLATED_PATH='1',PATH='/usr/bin:/bin:/usr/sbin:/sbin')
summary=[]
for name,expected in [('pool',1),('five',4)]:
    data=json.loads((results/(name+'.json')).read_bytes())
    assert len(data)==(1 if expected==1 else 5) and all(set(x)=={'title','summary'} for x in data)
    root=out/name
    def request(**task):
        p=sp.run([app/'Contents/MacOS/Oryn','--job',root],env=env,cwd=home,input=json.dumps(task)+'\n',
                 capture_output=True,text=True,timeout=240,check=True)
        reply=json.loads(p.stdout)
        assert reply['ok'],reply
        return reply['value']
    report=request(op='batch',count=4,topics=data,recipe=dict(engine='local',tts='local',voice='Tingting',rate=225))
    jobs=request(op='list')
    assert report['complete']==len(jobs)==expected and not report['skipped']
    assert report['reason']==('选题用尽' if expected==1 else '已达上限')
    assert [f['title'] for f in report['films']]==[x['title'] for x in data[:expected]]
    assert {f['id'] for f in jobs}=={f['id'] for f in report['films']}
    with sqlite3.connect((root/'VidMuse/Production/control/jobs.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
        assert db.execute('select count(*) from films').fetchone()==(expected,)
    films=[]
    for i,row in enumerate(report['films']):
        movie=Path(row['path'])
        assert row['state']=='awaiting_human' and row['fallback']==0 and root in movie.resolve().parents
        plan=json.loads((movie.parent/'clock.json').read_bytes())
        timing=plan['physical']
        assert timing['fps']==60 and timing['resolution']=='1920x1080' and timing['audioSeconds']>0 and timing['moving']>0
        spoken=''.join(x['line'] for x in plan['shots']).replace(' ','')
        assert spoken==(data[i]['title']+data[i]['summary']).replace(' ','')
        sp.run([app/'Contents/Helpers/ffmpeg','-nostdin','-v','error','-xerror','-i',movie,'-f','null','-'],env=env,cwd=home,check=True,timeout=90)
        films.append(dict(title=row['title'],state=row['state'],sha256=hashlib.sha256(movie.read_bytes()).hexdigest(),
                          path=str(movie),shots=row['total'],fullDecode=True,allTextRetained=True,**timing))
    summary.append(dict(case=name,topics=len(data),target=4,complete=expected,sqliteRows=len(jobs),seconds=report['seconds'],
                        reason=report['reason'],films=films))
    print('PASS',name,report['summary'],'SQLite',len(jobs),'fullDecode',len(films),flush=True)
(out/'results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')

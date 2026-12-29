"""Full candidate run, empty pool, two releases of a local RSS feed and an exact cap."""
from pathlib import Path
import sys,json,os,time,threading,uuid,subprocess as sp,sqlite3,hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
box.env.update(ORYN_TEST_LOOPBACK='1',ORYN_TEST_CRUISE_SECONDS='2')
titles=['芯片如何散热','光纤怎样传递信号','齿轮如何改变转速','电池为什么发热','冰为何浮在水面','风扇怎样加速散热','第七题不得启动']
durations=[]
class Feed(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        assert self.path=='/topics.xml' and not self.headers.get('Authorization')
        n=2 if not durations else 7
        body=('<rss version="2.0"><channel><title>实验室</title>'+''.join(
             f'<item><guid>sample-{i}</guid><title>{title}</title><description>{title}？</description></item>'
             for i,title in enumerate(titles[:n]))+'</channel></rss>').encode()
        durations.append((n,round(time.monotonic()-start,2)))
        self.send_response(200);self.send_header('Content-Type','application/rss+xml')
        self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
with ThreadingHTTPServer(('127.0.0.1',0),Feed) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    src=dict(id='src_fixture',label='微观实验室',enabled=True,autoEnqueue=True,intervalMinutes=1,
             routeId='rss.atom',query=f'http://127.0.0.1:{server.server_port}/topics.xml')
    inbox=box.job(op='monitor',action='save',source=src)
    assert inbox['sources'][0]['enabled'] and not inbox['items']
    session=str(uuid.uuid4())
    q=dict(op='automate',sessionId=session,autoTarget=6,autoPullMonitor=True,cruiseMode=30,
           recipe=dict(channelId='ch_default',engine='local',voice='Tingting',world='apple_white_lab',rate=225),topics=[])
    start=time.monotonic()
    p=sp.Popen([box.app/'Contents/MacOS/Oryn','--job',box.root],env=box.env,cwd=box.home,
               text=True,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE)
    p.stdin.write(json.dumps(q)+'\n');p.stdin.close()
    log=[];status=box.root/'automation.json'
    try:
        while p.poll() is None:
            if time.monotonic()-start>300: raise TimeoutError('local automation')
            if status.exists():
                state=json.loads(status.read_bytes())
                if not log or (log[-1]['phase'],log[-1]['complete'])!=(state['phase'],state['complete']):
                    log.append(state)
                    print('PHASE',state['phase'],state['complete'],state['summary'],flush=True)
            time.sleep(.1)
    finally:
        if p.poll() is None:p.terminate();p.wait(timeout=10)
    assert p.returncode==0,p.stderr.read()
    reply=json.loads(p.stdout.read())
    assert reply['ok'],reply
    report=reply['value']
    assert report['complete']==report['target']==6 and not report['skipped'],report
    assert [x[0] for x in durations]==[2,7],durations
    assert any(x['phase']=='waiting' and x['complete']==2 for x in log),log
    final=json.loads(status.read_bytes())
    assert final['phase']=='done' and final['complete']==6
    # Only sleep is shortened. The source keeps a real one-minute due time.
    assert durations[1][1]-durations[0][1]>=59, durations
    assert final['polls']>=2 and all(a['polls']<=b['polls'] for a,b in zip(log,log[1:]))
    print('PASS one real minute, two HTTP fetches, completed poll cycles',final['polls'])
    server.shutdown()
rows=box.job(op='list')
assert len(rows)==6 and {x['title'] for x in rows}==set(titles[:6]),rows
assert all(x['state']=='awaiting_human' and x['sourceId']=='src_fixture' for x in rows)
assert len(list((box.root/'Films').iterdir()))==6
assert len((box.root/'Topics.txt').read_text().splitlines())==7
out=[]
for row in rows:
    movie=Path(row['path'])
    clock=json.loads((movie.parent/'clock.json').read_bytes())
    assert clock['sourceId']==row['sourceId'] and clock['physical']['moving']>0
    sp.run([box.helpers/'ffmpeg','-loglevel','error','-xerror','-i',movie,'-f','null','-'],env=box.env,check=True)
    out.append(dict(title=row['title'],frames=clock['frames'],sha256=hashlib.sha256(movie.read_bytes()).hexdigest()))
db=box.root/'VidMuse/Production/control/jobs.sqlite3'
with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as conn:
    assert conn.execute('pragma integrity_check').fetchone()==('ok',)
    assert conn.execute('select count(*) from films').fetchone()==(6,)
(box.base/'run.json').write_text(json.dumps(dict(feed=durations,phases=log,films=out,final=final),ensure_ascii=False,indent=2))
print('PASS',report['summary'],durations,'6/6 awaiting_human, A/V decoded; #7 remains in pool only')

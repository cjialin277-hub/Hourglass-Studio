import subprocess as sp,sys,os,json,time
from pathlib import Path
app=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
h=out/'home';h.mkdir(parents=True,exist_ok=True)
env=dict(ORYN_ISOLATED_PATH='1',HOME=str(h),CFFIXED_USER_HOME=str(h),TMPDIR=str(h),PATH='/usr/bin:/bin:/usr/sbin:/sbin',ORYN_WORKSPACE=str(h/'project'))
def workers(pid):
    s=sp.run(['/usr/bin/pgrep','-P',str(pid)],text=True,capture_output=True)
    if not s.stdout.strip():return 0.
    result=0.
    for child in s.stdout.split():
        row=sp.check_output(['/bin/ps','-p',child,'-o','time='],text=True).strip().split(':')
        result+=float(row[-1])+int(row[-2])*60
    return result
with (out/'idle-error.log').open('w') as err:
    p=sp.Popen([app/'Contents/MacOS/Oryn','--measure-idle'],text=True,stdout=sp.PIPE,stderr=err,env=env)
    try:
        line=p.stdout.readline();print(line,flush=True)
        assert 'IDLE_START' in line
        before=workers(p.pid)
        time.sleep(59.4)
        after=workers(p.pid)
        data=p.communicate(timeout=15)[0]
        print(data)
        line=next(l for l in data.splitlines() if l.startswith('IDLE_RESULT'))
        elapsed,cpu,percent=map(float,line.split()[1:])
        result=dict(interval=elapsed,selfSeconds=cpu,appPercent=percent,childSeconds=max(0,after-before),aggregatePercent=percent+max(0,after-before)*100/59.4)
        (out/'idle.json').write_text(json.dumps(result,indent=2))
        print(result)
        assert elapsed>=60 and result['aggregatePercent']<.5
    finally:
        if p.poll() is None:p.terminate()

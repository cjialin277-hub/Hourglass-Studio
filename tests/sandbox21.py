"""Independent packaged job runner. No inherited credentials, user HOME or system CLIs."""
from pathlib import Path
import subprocess as sp
import sys,json,os,plistlib
class Sandbox:
    def __init__(self, app, directory):
        self.app=app=Path(app).resolve()
        self.base=base=Path(directory).resolve()
        assert "Applications" not in app.parts and not base.exists()
        assert 'hourglass studio' not in str(base).lower()
        assert plistlib.loads((app/'Contents/Info.plist').read_bytes())['CFBundleIdentifier']=='studio.oryn.channel.preview.b140'
        self.root=base/'root'
        self.helpers=app/'Contents/Helpers'
        self.resources=app/'Contents/Resources'
        self.home=base/'home'
        for folder in (self.home,self.root,base/'bin'):folder.mkdir(parents=True)
        self.env=dict(ORYN_ISOLATED_PATH='1',PATH=f"{base}/bin:{self.helpers}:/usr/bin:/bin:/usr/sbin:/sbin",
                      LANG='en_US.UTF-8',HOME=str(self.home),TMPDIR=str(self.home)+'/',CFFIXED_USER_HOME=str(self.home))
        os.environ.clear()
        os.environ.update(self.env)
        sys.path.insert(0,str(self.resources))
    def job(self,**q):
        result=sp.run([self.app/'Contents/MacOS/Oryn','--job',self.root],input=json.dumps(q)+'\n',
                      cwd=self.home,env=self.env,text=True,capture_output=True,timeout=600,check=True)
        reply=json.loads(result.stdout)
        assert reply['ok'],reply
        return reply['value']
    def asset(self, name, color, video=False):
        path=self.base/(name+('.mp4' if video else '.png'))
        source='color=c='+color+':s=640x360:r=12:d=3'
        sp.run([self.helpers/'ffmpeg','-v','error','-f','lavfi','-i',source,
                *(['-pix_fmt','yuv420p'] if video else ['-frames:v','1']),path],env=self.env,check=True)
        return str(path)

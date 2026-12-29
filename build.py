import hashlib,plistlib,subprocess as sp,os,sys,shutil,uuid,json,time
from pathlib import Path
src=Path(__file__).resolve().parent
os.chdir(src)
stage=int(sys.argv[1])
if stage!=145:raise ValueError("此副本只允许构建 145 候选版")
dest=Path(sys.argv[2]).resolve()
if 'applications' in dest.as_posix().lower().split('/') or 'hourglass studio' in dest.as_posix().lower().split('/'):
    raise ValueError("只允许在独立目录构建候选版")
dest.mkdir(exist_ok=True,parents=True)
staging=dest/('.pack-'+uuid.uuid4().hex[:8])
c=staging/'Oryn.app/Contents';h=c/'Helpers';r=c/'Resources';m=c/'MacOS'
for folder in (h,r,m):folder.mkdir(exist_ok=True,parents=True)
cache=src.parent/'recheck145/build'
cache.mkdir(parents=True,exist_ok=True)
info=plistlib.loads(Path('Info.plist').read_bytes())
info.update(CFBundleIdentifier='studio.oryn.channel.preview.b'+str(stage),CFBundleShortVersionString='2.2.0',CFBundleVersion=str(stage),
            OrynCandidateRevision='Evolution-'+str(stage),NSHumanReadableCopyright='Oryn · 频道工作台',
            NSDocumentsFolderUsageDescription='在你选择的工作区保存视频和剪辑素材。',NSDesktopFolderUsageDescription='读取你选择的本地素材。')
info.pop('OrynLocalRevision',None)
(c/'Info.plist').write_bytes(plistlib.dumps(info))
def run(*cmd):sp.run(list(map(str,cmd)),check=True)
def sign(f):run('codesign','--force','--sign','-','--timestamp=none',f)
def build(files,output,options=()):
    args=["swiftc","-module-cache-path",str(cache/"modules"),'-target','arm64-apple-macos14','-swift-version','5','-parse-as-library','-O','-whole-module-optimization',*options]
    key=hashlib.sha256(str(args).encode()+b''.join(f.read_bytes() for f in files)).hexdigest()
    old=cache/key
    if not old.exists():
        run(*args,*files,'-o',old)
        sign(old)
    shutil.copy2(old,output)
build([Path('src/StageWebKitHelper.swift')],h/'oryn-stage-webkit',['-D','ORYN_STAGE_WEBKIT'])
build([Path('src/MediaProbeHelper.swift')],h/'oryn-media-probe',['-D','ORYN_MEDIA_PROBE'])
build(sorted(f for f in Path('src').glob('*.swift') if f.stem not in ('StageWebKitHelper','MediaProbeHelper')),m/'Oryn')
for f in [*Path('executor').glob('*.py'),Path('executor/tikhub_catalog.json'),Path('executor/vidmuse_presets.json')]:shutil.copy2(f,r)
shutil.copytree('executor/looks',r/'looks')
shutil.copy2('vendor/Mark.icns',r)
shutil.copy2('vendor/vidmuse-arm64',h)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
tools={}
notices=["Oryn 2.2.0 Build 145 · FFmpeg tools\nProject and source releases: https://ffmpeg.org/download.html\nGNU GPL v2 or later: https://www.gnu.org/licenses/old-licenses/gpl-2.0.html\nFull tool build options and fingerprints: MediaTools.json\n"]
for name in ['ffmpeg','ffprobe']:
    origin=shutil.which(name)
    if not origin:raise RuntimeError("缺少 "+name)
    srcfile=Path(origin).resolve(strict=True)
    binary=h/name
    shutil.copy2(srcfile,binary)
    os.chmod(binary,0o755)
    arch=sp.check_output(['lipo','-archs',binary],text=True).strip()
    libs=[x.strip() for x in sp.check_output(['otool','-L',binary],text=True).splitlines()[1:]]
    if arch!='arm64' or not libs or any(not line.startswith(('/usr/lib/','/System/Library/')) for line in libs):
        raise RuntimeError(name+" 需要独立 arm64 版本且只能链接系统库")
    sign(binary)
    run('codesign','--verify','--strict',binary)
    version=sp.check_output([binary,'-version'],text=True).strip()
    license=sp.check_output([binary,'-hide_banner','-L'],text=True,stderr=sp.STDOUT).strip()
    if not version.startswith(name+' version ') or 'General Public License' not in license or '--enable-nonfree' in version:
        raise RuntimeError(name+" 版本或授权信息异常")
    notices.append(version.splitlines()[0]+'\n'+license)
    tools[name]=dict(arch=arch,dependencies=libs,sourceSHA256=sha(srcfile),bundledSHA256=sha(binary),version=version)
(r/'MediaTools.json').write_text(json.dumps(tools,indent=2)+'\n')
(r/'FFmpeg-LICENSE.txt').write_text('\n\n'.join(notices)+'\n')
sign(h/'vidmuse-arm64')
run(sys.executable,'package_runtime.py',c)
sign(staging/'Oryn.app')
run('codesign','--verify','--strict','--deep',staging/'Oryn.app')
app=dest/'Oryn.app'
if app.exists():
    assert (app/'Contents/Info.plist').is_file() and plistlib.loads((app/'Contents/Info.plist').read_bytes())['CFBundleIdentifier']==info['CFBundleIdentifier']
    app.rename(cache/('previous-'+uuid.uuid4().hex[:10]))
(staging/'Oryn.app').rename(app)
staging.rmdir()
print('PASS',app,info['CFBundleVersion'],sum(f.stat().st_size for f in app.rglob('*') if f.is_file()))

"""Read-only release verification. Pass the extracted, independent preview bundle."""
import hashlib,json,subprocess as sp,sys,plistlib
from pathlib import Path
def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()
def check(app):
    if "Applications" in app.parts or app.name!="Oryn.app":raise ValueError("只核查独立候选")
    source=Path(__file__).resolve().parents[1]
    contents=app/"Contents"
    res=contents/"Resources"
    info=plistlib.loads((contents/"Info.plist").read_bytes())
    assert info==plistlib.loads((source/"Info.plist").read_bytes())
    assert (info['CFBundleVersion'],info['CFBundleIdentifier'],info['CFBundleShortVersionString'])==('140','studio.oryn.channel.preview.b140','2.1.0')
    sp.run(['codesign','--verify','--deep','--strict',app],check=True)
    files=[f for f in (source/'executor').rglob('*') if f.is_file()]
    assert set(p.name for p in res.glob('*.py'))==set(p.name for p in files if p.suffix=='.py')
    for f in files:
        assert digest(f)==digest(res/f.relative_to(source/'executor')),f
    tools=json.loads((res/'MediaTools.json').read_bytes())
    for name in ('ffprobe','ffmpeg'):
        binary=contents/'Helpers'/name
        assert tools[name]['arch']==sp.check_output(['lipo','-archs',binary],text=True).strip()=='arm64'
        assert tools[name]['bundledSHA256']==digest(binary)
        libs=[x.strip() for x in sp.check_output(['otool','-L',binary],text=True).splitlines()[1:]]
        assert libs==tools[name]['dependencies'] and libs and all(x.startswith(('/usr/lib/','/System/Library/')) for x in libs)
        assert sp.check_output([binary,'-version'],text=True).strip()==tools[name]['version']
        assert name in (res/'FFmpeg-LICENSE.txt').read_text()
    assert not [p for p in app.rglob('*') if p.is_symlink() or p.suffix in ('.keychain','.sqlite3','.pyc')]
    return dict(version=info['CFBundleShortVersionString'],build=info['CFBundleVersion'],bundle=info['CFBundleIdentifier'],
                signatureVerified=True,embeddedExecutorFiles=len(files),sourceMatch=True,mediaToolsVerified=True,
                mainSHA256=digest(contents/'MacOS/Oryn'),totalBytes=sum(p.stat().st_size for p in app.rglob('*') if p.is_file()))
if __name__=='__main__':print(json.dumps(check(Path(sys.argv[1]).resolve()),indent=2))

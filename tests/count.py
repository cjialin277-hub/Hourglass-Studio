"""A stable denominator for handwritten product code, separate from assets/third-party code."""
import json,os,sys,hashlib
from pathlib import Path as P
def size(p):
 files=[f for f in p.rglob('*') if f.is_file() and not f.is_symlink()]
 return {'bytes':sum(x.stat().st_size for x in files),'files':len(files),'mainSHA':hashlib.sha256((p/'Contents/MacOS/Oryn').read_bytes()).hexdigest()}
def code(p):
 return {k:sum(len(f.read_bytes().splitlines()) for f in (p/k).rglob('*') if f.is_file() and f.suffix in ('.swift','.py','.mjs','.ts','.vue') and 'node_modules' not in f.parts and 'dist' not in f.parts) for k in ('src','executor','FilmKit','TeamUI/src','CanvasUI/src','runtime-overrides')}
def stats(p,a):
 c=code(p)
 return dict(source=c,lines=sum(c.values()),package=size(a))
old=stats(P(os.environ['X']),P(os.environ['Z']))
new=stats(P.cwd(),P(sys.argv[1]))
print(json.dumps(dict(old=old,new=new,delta=new['lines']-old['lines']),indent=2))

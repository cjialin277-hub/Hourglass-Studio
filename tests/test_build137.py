"""Inject an unwanted link into each otool result. Build must fail before a candidate is committed."""
from pathlib import Path
from unittest.mock import patch
import tempfile,runpy,subprocess as sp,sys
root=Path(__file__).resolve().parents[1]
original=sp.check_output
for tool in ('ffmpeg','ffprobe'):
    injected=[]
    def output(args,*a,**k):
        result=original(args,*a,**k)
        if args[:2]==['otool','-L'] and Path(args[-1]).name==tool:
            injected.append(tool)
            result+='\t/opt/homebrew/lib/fake-test.dylib (compatibility version 0.0.0)\n'
        return result
    with tempfile.TemporaryDirectory() as tmp,patch.object(sp,'check_output',side_effect=output),patch.object(sys,'argv',['build.py','138',tmp]):
        try:runpy.run_path(str(root/'build.py'),run_name='__main__')
        except RuntimeError as exc:assert tool in str(exc) and '系统库' in str(exc)
        else:raise AssertionError('non-system dylib accepted')
        assert injected==[tool] and not (Path(tmp)/'Oryn.app').exists()
        print('PASS rejected synthetic non-system library for',tool)

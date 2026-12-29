"""Local standalone runtime and relocation test. Arguments: Candidate/Oryn.app, optional --movie."""
import contextlib
import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import subprocess as sp
import sys
import tempfile
import zipfile

PROBE = """
import os, sys, shutil, ssl, sqlite3, json, pathlib, audioop, ctypes, wave, zlib, zipfile
from urllib.request import Request, HTTPSHandler
from pathlib import Path
home,resources = map(Path, sys.argv[1:3])
base = resources / 'Python'
assert Path(sys.prefix) == base == Path(sys.exec_prefix)
assert all(base in Path(p).parents for p in sys.path)
assert sys.flags.isolated and sys.flags.no_user_site and sys.flags.no_site and sys.flags.dont_write_bytecode
assert 'site' not in sys.modules and 'sitecustomize' not in sys.modules
assert not any(shutil.which(x) for x in ('python3','pip','node','codex','gemini','opencode','mcode','claude','agy'))
ctx = ssl.create_default_context()
assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
assert ctx.cert_store_stats()['x509_ca'] > 0
HTTPSHandler(context=ctx)
request = Request('https://example.invalid/', data=b'{}')
assert request.type == 'https'
sys.path.insert(0,str(resources))
import conductor, pipeline, media, edit, production, providers, stage_webkit
dbroot = home / 'work'
pipeline.init(dbroot)
pipeline.save(dbroot, dict(id='one', title='本地样片',state='drafting'))
assert pipeline.get(dbroot,'one')['title']=='本地样片'
with sqlite3.connect((dbroot / pipeline.DATABASE).as_uri()+'?mode=ro',uri=True) as db:
    assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
print(json.dumps(dict(python=sys.version.split()[0],openssl=ssl.OPENSSL_VERSION,
      roots=ctx.cert_store_stats()['x509_ca'],sqlite=sqlite3.sqlite_version,sqliteIntegrity=True,
      onlyBundledModules=True,noExternalCli=True,verifyTLS=True,httpsRequestSent=False)))
"""


def verify(app, movie=False):
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if not info["CFBundleIdentifier"].startswith("studio.oryn.channel.preview"):
        raise ValueError("仅可测试隔离候选应用")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        target = base / "离线 测试.app"
        shutil.copytree(app, target)
        home = base / "模拟空白用户"
        home.mkdir()
        (home / "sitecustomize.py").write_text("raise SystemExit('unexpected personal module')")
        contents = target / "Contents"
        res = contents / "Resources"
        runtime = res / "Python"
        python = runtime / "bin/python3.11"
        assert (runtime / 'LICENSE.txt').is_file()
        with zipfile.ZipFile(runtime / "lib/python311.zip") as library:
            files = library.namelist()
            assert not any(n.split("/")[0] in {"site-packages","ensurepip","tkinter","idlelib","site.py"} for n in files)
            assert all(n.endswith(".py") and "__pycache__" not in n for n in files)
        programs = [contents/"MacOS/Oryn", python] + sorted((contents/"Helpers").glob("*"))
        for file in programs:
            sp.run(["codesign","--verify","--strict","--all-architectures",file],check=True)
            libraries = sp.check_output(["otool","-L",file],text=True).splitlines()[1:]
            assert all(x.strip().startswith(("/usr/lib/","/System/Library/")) for x in libraries),file.name
        env = dict(ORYN_ISOLATED_PATH='1',HOME=str(home), TMPDIR=str(home), CFFIXED_USER_HOME=str(home),
                   PATH=str(contents/"Helpers"), LANG="en_US.UTF-8",
                   PYTHONPATH=str(home), PYTHONHOME=str(home), SSL_CERT_FILE="/etc/ssl/cert.pem")
        def run(args, request=None):
            payload = json.dumps(request)+"\n" if request else ""
            result = sp.run(args, input=payload, env=env, cwd=home, text=True, timeout=90,
                            capture_output=True,check=True)
            return json.loads(result.stdout)
        report = run([python,"-ISBu","-c",PROBE,home,res])
        pycmd = [python,"-ISBu",res/"production.py",home/"work"]
        assert run(pycmd+["--read"],dict(op="get",id="one"))["value"]["title"] == "本地样片"
        assert run(pycmd+["--write"],dict(op="save",id="one",title="已保存"))["ok"]
        assert info["OrynCandidateRevision"] == "Evolution-140"
        assert run([contents/"MacOS/Oryn","--job",home/"work"],dict(op="list"))["value"][0]["title"]=="已保存"
        report["packagedAppJob"] = True
        if movie:
            topic = dict(title="光线", shots=[dict(title="反射",line="光线遇到镜子，就会改变方向。",track="card")])
            result = run(pycmd+["--job"],dict(op="produce",topics=[topic],recipe=dict(engine="local",voice="Tingting")))
            assert result["ok"],result.get("error")
            film = Path(result["value"]["path"])
            assert home in film.parents and result["value"]["state"]=="awaiting_human"
            streams = run([contents/"Helpers/ffprobe","-loglevel","error","-show_entries",
                           "stream=codec_type,width,height,r_frame_rate","-of","json",film])["streams"]
            assert any(x["codec_type"]=="video" and x["width"]==1920 and x["height"]==1080
                       and x["r_frame_rate"]=="60/1" for x in streams)
            assert any(x["codec_type"]=="audio" for x in streams)
            report.update(localMovie=True,streams=streams,bytes=film.stat().st_size)
        sp.run(["codesign","--verify","--strict","--deep",target],check=True)
        assert not list(runtime.rglob("*.pyc"))
        report.update(revision=info["OrynCandidateRevision"],verifiedBinaries=len(programs),
                      systemOnlyDylibs=True,pythonBytes=sum(f.stat().st_size for f in runtime.rglob("*") if f.is_file()),
                      modules=len(files),relocated=True,pythonSHA256=hashlib.sha256(python.read_bytes()).hexdigest())
        return report


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1]).resolve(), "--movie" in sys.argv[2:]), indent=2))

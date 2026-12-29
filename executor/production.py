"""NDJSON workers. Readers never initialize storage; each render has a private process group."""
import json
import os
from pathlib import Path
import signal
import time
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline

LIMIT = 8 * 1024 * 1024


def storage(path):
    return pipeline.workspace(Path(path).expanduser())


def terminate(signum, _frame):
    # Only the group we created. Other batches and the parent share no signals.
    signal.signal(signum, signal.SIG_IGN)
    try:
        if os.getpgrp() == os.getpid():
            os.killpg(os.getpid(), signal.SIGTERM)
        stop = getattr(sys.modules.get("providers"), "stop_children", None)
        if stop:
            stop()
        for module in ('style_analyze','style_session'):
            cleanup = getattr(sys.modules.get(module), 'cleanup', None)
            if cleanup:
                cleanup()
    finally:
        os._exit(128 + signum)


def voice_options(data):
    import re
    voices={}
    for line in data.decode('utf-8','replace').splitlines():
        pair=re.match(r'^(.+?)\s+([a-z]{2,3}[_-][A-Z]{2,3})\s',line.strip()+' ')
        if pair:
            name,locale=pair.group(1).strip(),pair.group(2)
            voices[name]=locale
            # Recent macOS versions append localized languages to the name,
            # e.g. "Tingting (中文（中国大陆）)". Preserve the stable recipe ID.
            short=name.split(' (',1)[0]
            if short in ('Tingting','Meijia','Sinji','Samantha'):
                voices.setdefault(short,locale)
    return voices


def match_voice(data,requested):
    voices=voice_options(data)
    for name in (requested,'Tingting','Meijia','Sinji'):
        if name in voices:return name
    return next((v for v,c in voices.items() if c.startswith(('zh','yue','cmn'))),next(iter(voices),''))


def readiness(root,q=None):
    q=q or {}
    import shutil, subprocess
    helpers = Path(__file__).resolve().parent.parent / "Helpers"
    for name in ("ffmpeg","ffprobe","oryn-stage-webkit"):
        if not os.access(helpers / name,os.X_OK):
            raise ValueError("安装包缺少本机音画组件")
    parent = next(p for p in (root,*root.parents) if p.is_dir())
    if shutil.disk_usage(parent).free < 1024**3:
        raise ValueError("需要至少 1 GB 可用空间")
    try:
        data=subprocess.run(["/usr/bin/say","-v","?"],capture_output=True,timeout=4,check=True).stdout
    except (OSError,subprocess.SubprocessError):
        data=b''
    voice=match_voice(data,q.get('voice',''))
    chinese=voice_options(data).get(voice,'').startswith(('zh','yue','cmn'))
    cloud=q.get('tts') in ('eleven','elevenlabs')
    credentials = (any(q.get(k) is True for k in ('hasElevenKey','hasElevenOAuth','hasCreativeToken'))
                   or any(q.get(k) for k in ('_elevenKey','_creativeToken'))
                   or (isinstance(q.get('_elevenOAuth'),dict) and q['_elevenOAuth'].get('access'))
                   or os.getenv('ELEVENLABS_API_KEY') or os.getenv('ELEVENLABS_CREATIVE_TOKEN'))
    ready=bool(credentials) if cloud else bool(voice)
    return dict(ready=ready,sampleVoice=voice,sampleChinese=chinese,cloud=cloud,localReady=bool(voice),
                message=('ElevenLabs 已配置，未联网验证' if ready else '请登录 ElevenLabs 或在设置中保存配音凭据')
                        if cloud else ('本机配音与白棚动画已就绪 · '+voice if voice else '请先安装系统音色'))


def dispatch(root, q, mode):
    if not isinstance(q, dict) or not isinstance(q.get("op"), str):
        raise ValueError("请求缺少操作名称")
    op = q["op"]
    if op == "readiness":
        return readiness(root,q)
    if mode == "--read" or (mode == "--job" and op in ("list", "get")):
        if op == "list":
            return pipeline.list_jobs(root)
        if op == "get" and isinstance(q.get("id"), str):
            return pipeline.get(root, q["id"])
        raise ValueError("只读通道仅接受工单查询")
    if op in ("list", "get", "save"):
        if mode != "--write" or op != "save":
            raise ValueError("请使用对应的读写通道")
        row = q.get("row") if set(q) == {"op", "row"} else {k:v for k,v in q.items() if k != "op"}
        if (not isinstance(row, dict) or set(row) != {"id", "title"} or
                not isinstance(row["id"], str) or not isinstance(row["title"], str) or
                not 1 <= len(row["title"].strip()) <= 240):
            raise ValueError("保存只允许修改已有工单的标题")
        # No state on an absent id. The same transaction in pipeline.save
        # rejects it instead of accidentally inserting a new work item.
        return pipeline.save(root, dict(id=row["id"], title=row["title"].strip()))
    if mode == "--write":
        raise ValueError("请使用独立生产进程")
    import conductor
    return conductor.execute(root, q)


def error(exc):
    return dict(ok=False, error=str(exc)[:350], kind=type(exc).__name__)


def _exchange(event):
    # Reserved NDJSON frames on the private app pipes. Never log a grant, or put
    # it into a film/board/batch result. Wait for persistence before resuming.
    print(json.dumps(event, separators=(",", ":")), flush=True)
    reply = json.loads(sys.stdin.buffer.readline(65537))
    if not isinstance(reply,dict) or reply.get("ok") is not True:
        raise ValueError("OAuth persistence not acknowledged")
    return reply.get("_elevenOAuth")


def request(root, q, mode="--job", exchange=None):
    owner = q if mode=="--job" and isinstance(q,dict) else {}
    if isinstance(owner.get("recipe"),dict):
        owner = owner["recipe"]
    record = owner.get("_elevenOAuth")
    prior = dict(record) if isinstance(record,dict) else None
    if prior and exchange:
        from eleven_oauth import JobCredential
        record = owner["_elevenOAuth"] = JobCredential(record, exchange)
    try:
        reply = dict(ok=True, value=dispatch(root, q, mode))
    except Exception as exc:
        reply = error(exc)
    if prior and record != prior:
        if not exchange:
            # One-shot CLI clients get one reply, including on downstream failure.
            reply["_elevenOAuth"] = {key:record[key] for key in ("access","refresh","expiry")}
        elif isinstance(reply.get("value"),dict):
            # Account/voice helpers also support direct calls. Suppress their
            # second copy so a late UI callback cannot undo a newer login.
            reply["value"].pop("_elevenOAuth",None)
    return reply


def serve(root, mode):
    source = sys.stdin.buffer
    while True:
        line = source.readline(LIMIT + 1)
        if not line:
            break
        reply = None
        try:
            if len(line) > LIMIT:
                while line and not line.endswith(b"\n"):
                    line = source.readline(LIMIT + 1)
                raise ValueError("单次请求超过 8 MB")
            q = json.loads(line.decode("utf-8"))
            stream = mode=="--job" and isinstance(q,dict) and q.pop("_streamOAuth",False) is True
            reply = request(root, q, mode, _exchange if stream else None)
            encoded = json.dumps(reply, allow_nan=False, separators=(",", ":"))
        except Exception as exc:
            encoded = json.dumps(error(exc))
        try:
            print(encoded, flush=True)
        except BrokenPipeError:
            return
        if mode == "--job":
            break
        if mode == "--write" and reply and reply["ok"]:
            # After replying, leave readers a chance to acquire the SQLite
            # shared lock before a burst of back-to-back edits. No job delay.
            time.sleep(0.003)


if __name__ == "__main__":
    os.umask(0o077)
    if os.getpgrp() != os.getpid():
        os.setpgid(0, 0)
    signal.signal(signal.SIGTERM, terminate)
    mode = sys.argv[2] if len(sys.argv) == 3 else "--job"
    if len(sys.argv) not in (2, 3) or mode not in ("--read", "--write", "--job"):
        raise SystemExit("production.py ROOT [--read|--write|--job]")
    serve(storage(sys.argv[1]), mode)

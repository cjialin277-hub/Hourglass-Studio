"""Compact local film index. Run this file on a stopped, isolated 132 clone to migrate."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import threading
import tempfile
import time

# Darwin SQLite may reuse an in-process file descriptor across read-only and
# read-write connections. Serialize only the short connection scope. Different
# processes coordinate in SQLite, and no transaction spans a render or RPC.
_connection_scope = threading.Lock()
CONTROL = Path("VidMuse/Production/control")
DATABASE = CONTROL / "jobs.sqlite3"
COLD = "OrynArchive-132"
PENDING = ".oryn-migrating"
RECIPE = "ChannelRecipes.json"
CATALOG = "ChannelRecipes-132.json"
STATES = {"drafting", "producing", "awaiting_human", "approved", "failed"}
DEFAULTS = dict(title="", path="", folder="", duration=0., total=0, fallback=0, batch="")
SCHEMA = """CREATE TABLE IF NOT EXISTS films (
    id TEXT PRIMARY KEY, changed INTEGER NOT NULL, summary TEXT NOT NULL,
    writes INTEGER NOT NULL DEFAULT 0, payload_bytes INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID"""


def _safe(path):
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("请使用独立的绝对路径，禁止链接")
    _leaf(path)
    return path


def _leaf(path):
    try:
        attrs = path.lstat()
    except FileNotFoundError:
        return
    if attrs.st_nlink == 0:  # a journal concurrently unlinked by SQLite
        return
    if not (stat.S_ISDIR(attrs.st_mode) or (stat.S_ISREG(attrs.st_mode) and attrs.st_nlink == 1)):
        raise ValueError("禁止链接或特殊文件")


def workspace(root):
    p = Path(root)
    if not p.is_absolute() or p.anchor != "/" or ".." in p.parts or p == Path("/"):
        raise ValueError("请使用独立的绝对路径，禁止链接")
    # Only the two system-owned aliases are accepted. Never canonicalize a
    # user-controlled symlink into an apparently trusted directory.
    if p.parts[1] in ("tmp", "var"):
        base = Path("/") / p.parts[1]
        canonical = Path("/private") / p.parts[1]
        if base.resolve() == canonical:
            p = canonical.joinpath(*p.parts[2:])
    if "/library/application support/hourglass studio/" in (str(p) + "/").casefold():
        raise PermissionError("候选版不能访问正式生产库")
    return _safe(p)


_root = workspace  # Also used by the editor and the project exporter.


class Busy(RuntimeError):
    pass


_owner = threading.local()


@contextlib.contextmanager
def exclusive(root):
    """The kernel drops ownership on crash. Never unlink a live lock inode."""
    root = workspace(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _safe(root / ".batch.lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not os.path.samestat(info, path.lstat()):
            raise ValueError("批次锁文件异常")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Busy("已有批次正在制作") from error
        previous = getattr(_owner, "active", None)
        _owner.active = (os.getpid(), root)
        try:
            yield root
        finally:
            _owner.active = previous
    finally:
        os.close(fd)


def _database(root):
    if (root / COLD / PENDING).exists():
        raise RuntimeError("离线迁移未完成，请重新运行迁移工具")
    path = _safe(root / DATABASE)
    for suffix in ("-wal", "-shm", "-journal"):
        _leaf(Path(str(path) + suffix))
    return path


def _open(path, mode):
    conn = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=2)
    conn.execute("PRAGMA busy_timeout=2000")
    if mode == "ro":
        conn.execute("PRAGMA query_only=ON")
    return conn


def _initialize(path):
    path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    with contextlib.closing(_open(path, "rwc")) as db, db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name!='films'").fetchone():
            raise RuntimeError("旧库需要离线迁移")
        # Keep cold reads strictly read-only: even mode=ro WAL readers may
        # create shared-memory sidecars. Transactions touch only one small row.
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute(SCHEMA)


def init(root):
    try:
        with exclusive(root) as home:
            return recover(home)
    except Busy:
        return {"busy": True}


def recover(root):
    """Run at startup or just before production. Only the batch owner may reap."""
    root = workspace(root)
    if getattr(_owner, "active", None) != (os.getpid(), root):
        raise RuntimeError("请先取得批次锁")
    with _connection_scope:
        _initialize(_database(root))
    result = dict(failed=0, cleaned=0, retained=0)
    films = _safe(root / "Films")
    indexed = set()
    for item in list_jobs(root):
        indexed.add(item["id"])
        if item["state"] not in ("producing", "drafting"):
            continue
        key = item["id"]
        update = dict(id=key, state="failed")
        folder = films / key
        if (key not in (".", "..") and key == folder.name and not item.get("path")
                and item.get("folder") == str(folder)):
            try:
                if _safe(folder).is_dir():
                    if os.path.lexists(folder / "film.mp4") or any(folder.glob("rev-*")):
                        result["retained"] += 1
                    else:
                        # Only the exact job directory, never a path supplied by
                        # its summary. rmtree does not follow child symlinks.
                        shutil.rmtree(folder)
                        result["cleaned"] += 1
                        update["folder"] = ""
            except (ValueError, OSError):
                update["folder"] = ""
                result["retained"] += 1
        save(root, update)
        result["failed"] += 1
    # A kill between mkdir and the first insert can leave an empty UUID dir.
    # rmdir is intentionally non-recursive for unindexed directories.
    if films.is_dir():
        for folder in films.iterdir():
            if folder.name not in indexed and re.fullmatch(r"[0-9a-f]{32}", folder.name):
                with contextlib.suppress(OSError):
                    folder.rmdir()
                    result["cleaned"] += 1
    return result


def _external(root, payload):
    row = json.loads(payload)
    for field in ("folder", "path"):
        if row.get(field):
            rel = Path(row[field])
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError("工单路径越界")
            row[field] = str(root / rel)
    return row


def _compact(root, row):
    obj = dict(row)
    for field in ("folder", "path"):
        if obj.get(field):
            obj[field] = str(workspace(obj[field]).relative_to(root))
    if any(not isinstance(v, (str, int, float, bool, type(None))) for v in obj.values()):
        raise ValueError("素材和分镜请写入工单目录")
    text = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(text.encode()) > 4096:
        raise ValueError("工单摘要超过 4 KB")
    return text


def save(root, row):
    """Insert a summary or change selected fields atomically. Never resume archived work."""
    root = _root(root)
    key = row["id"]
    if not isinstance(key, str) or not key or len(key) > 160:
        raise ValueError("缺少工单编号")
    if key.startswith("history-"):
        raise PermissionError("历史成片只读")
    with _connection_scope, contextlib.closing(_open(_database(root), "rw")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT summary FROM films WHERE id=?", (key,)).fetchone()
        result = _external(root, current[0]) if current else dict(DEFAULTS)
        result.update(row)
        if result.get("state") not in STATES:
            raise ValueError("工单阶段无效")
        payload = _compact(root, result)
        db.execute("""INSERT INTO films VALUES(?,?,?,1,?)
                    ON CONFLICT(id) DO UPDATE SET changed=excluded.changed,
                    summary=excluded.summary, writes=writes+1,
                    payload_bytes=payload_bytes+excluded.payload_bytes""",
                   (key, time.time_ns(), payload, len(payload.encode())))
        return result


def _read(root, condition="", values=()):
    root = _root(root)
    path = _database(root)
    if not path.is_file():
        return []
    with _connection_scope, contextlib.closing(_open(path, "ro")) as db:
        rows = db.execute("SELECT summary FROM films " + condition + " ORDER BY changed DESC", values)
        return [_external(root, text) for text, in rows]


def list_jobs(root):
    return _read(root)


def get(root, id):
    return next(iter(_read(root, "WHERE id=?", (id,))), {})


def _movies(root):
    """Use real cut files. Never rebuild unfinished jobs or fetch missing media."""
    base = root / "VidMuse/Production"
    for folder in base.glob("*/orders/*/*"):
        _safe(folder)
        ticket = next((f for f in folder.glob("ticket.json*")
                       if f.name in {"ticket.json", "ticket.json.archived132"}), None)
        if not ticket:
            continue
        record = json.loads(_safe(ticket).read_bytes())
        final = record.get("final") or {}
        for movie in folder.glob("*.mp4"):
            current = movie.name == final.get("file")
            if not current and not movie.name.startswith("cut-"):
                continue
            if not _safe(movie).is_file() or movie.stat().st_size == 0:
                continue
            # A previous export may have different timing from today's ticket.
            sidecar = _safe(movie.with_suffix(".mp4.json"))
            meta = final if current else {}
            if not current and sidecar.is_file():
                try:
                    old = json.loads(sidecar.read_bytes())
                    if old["final"]["file"] == movie.name:
                        meta = old["final"]
                except (KeyError, ValueError, TypeError, OSError):
                    pass  # Optional metadata must not hide a playable movie.
            key = hashlib.sha256(str(movie.relative_to(root)).encode()).hexdigest()[:24]
            row = dict(DEFAULTS, id="history-" + key, state="history",
                       title=str(record.get("title") or folder.name)[:240] + ("" if current else " · 旧版"),
                       folder=str(folder), path=str(movie), batch="history", latest=current,
                       duration=float(meta.get("seconds") or 0), total=len(meta.get("ids") or ()))
            yield row["id"], movie.stat().st_mtime_ns, _compact(root, row)
    yield from _reviews(root, root / CONTROL)


def _reviews(root, source):
    """Repaired exports live beside SHA-named, silent *fragments* in 132."""
    source = _safe(source / "reviews")
    for folder in source.glob("*"):
        if not _safe(folder).is_dir():
            continue
        for movie in folder.glob("*.mp4"):
            if re.fullmatch(r"[a-fA-F0-9]{64}", movie.stem):
                continue
            if not _safe(movie).is_file() or not movie.stat().st_size:
                continue
            dest = root / COLD / "control/reviews" / folder.name / movie.name
            key = hashlib.sha256(str(dest.relative_to(root)).encode()).hexdigest()[:24]
            row = dict(DEFAULTS, id="history-" + key, state="history", batch="history",
                       title=("审片 · " + movie.stem)[:240], latest=False,
                       folder=str(dest.parent), path=str(dest))
            yield row["id"], movie.stat().st_mtime_ns, _compact(root, row)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _project_dir(root, project):
    # 132 project_scope.basename, shared by the former UI and presenter store.
    if project not in ("tech", "drama") and not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", project):
        project = hashlib.sha256(project.encode()).hexdigest()
    return _safe(root / "Orca" / project)


def _voice(home, narration, presenter, settings, warnings):
    key = _text(narration.get("voice"))
    speed = narration.get("rate")
    # Legacy rate is a percent. The new local speaker takes words per minute.
    if type(speed) is int and 80 <= speed <= 125:
        settings["rate"] = round(210 * speed / 100)
    if narration.get("provider") != "eleven":
        settings["voice"] = {"tingting":"Tingting", "meijia":"Meijia", "sinji":"Sinji",
                             "reed":"Reed"}.get(key.lower(), key or "Tingting")
        if not presenter:
            return
    else:
        settings["tts"] = "eleven"
        # A scoped 132 reference is NOT a usable ElevenLabs voice ID.
        if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key) and not re.fullmatch(r"[a-fA-F0-9]{64}", key):
            settings["elevenVoice"] = key
            if not presenter:
                return
    # No account store, credentials, external paths or cloud calls. Match the
    # exact old narration label and (when present) the bound presenter.
    creative = home / "Creative"
    path = _safe(creative / "profiles.json")
    matches = []
    if path.is_file() and presenter.get("scope", key) == key:
        try:
            people = json.loads(path.read_bytes()).get("showroom") or {}
        except (ValueError, AttributeError):
            people = {}
        for person in people.get("people", []) if isinstance(people, dict) else []:
            if not isinstance(person, dict) or not isinstance(person.get("voice"), dict):
                continue
            voice = person.get("voice") or {}
            vid = _text(voice.get("id"))
            if voice.get("locked") is not False or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", vid):
                continue
            if presenter and _text(person.get("name")) != _text(presenter.get("name")):
                continue
            label = _text(voice.get("name")) + " · " + _text(person.get("delivery"))
            if settings["tts"] == "eleven":
                if settings["elevenVoice"]:
                    if settings["elevenVoice"] != vid:
                        continue
                elif not key or _text(narration.get("name")) != label:
                    continue
            matches.append(person)
    if len(matches) == 1:
        person, = matches
        if settings["tts"] == "eleven":
            settings["elevenVoice"] = person["voice"]["id"]
        if presenter and re.fullmatch(r"[a-fA-F0-9-]{36}", _text(person.get("id"))):
            photo = _safe(creative / "Presenters" / (person["id"] + ".jpg"))
            if (photo.is_file() and 0 < photo.stat().st_size <= 12_000_000
                    and hashlib.sha256(photo.read_bytes()).hexdigest() == person.get("photoHash")):
                settings["presenter"] = str(photo)
    if settings["tts"] == "eleven" and not settings["elevenVoice"]:
        warnings.append("无法唯一匹配旧声线，请重新选择 ElevenLabs 声线 ID")
    if presenter and not settings["presenter"]:
        warnings.append("主持人照片缺失或无法唯一匹配，请重新选择")


def _legacy_template(project, item, index, seconds):
    # 132 CopyAgentBridge stores percentage shares and a separate freeform anti-fluff list.
    # Keep roles, rhythm and art directions, but never carry bot or account configuration.
    key = _text(item.get('id')) or str(index)
    ident = 'tpl_' + hashlib.sha256(f'{project}/{key}/{index}'.encode()).hexdigest()[:24]
    name = _text(item.get('name')) or _text(item.get('title')) or '原频道模板 %d'%(index+1)
    blocks = []
    for i, b in enumerate(item.get('blocks') or []):
        if not isinstance(b,dict):
            continue
        visual = _text(b.get('visualHint'))
        track = b.get('preferredTrack')
        weight = b.get('shots', b.get('share',1))
        bid = _text(b.get('id')) or 'b%d'%i
        while any(x['id']==bid for x in blocks):
            bid += '_'
        blocks.append(dict(id=bid, name=_text(b.get('name')) or _text(b.get('role')) or '段落 %d'%(i+1),
                           pattern=_text(b.get('pattern')) + ('。画面提示：'+visual if visual else ''),
                           mustHave=_text(b.get('mustHave')), enabled=b.get('enabled') is not False,
                           shots=weight if type(weight) is int and 1<=weight<=240 else 1,
                           preferredTrack=track if track in ('card','code','video','avatar') else 'auto'))
    if blocks and not any('shots' in b for b in item.get('blocks') if isinstance(b,dict)):
        import math
        scale = math.gcd(*(b['shots'] for b in blocks))
        for b in blocks:
            b['shots'] //= scale
    style = [_text(item.get('persona')) or _text(item.get('voice'))]
    sharpness = {'balanced':'克制有立场','clear':'鲜明判断','sharp':'犀利破局'}.get(_text(item.get('sharpness')))
    for k,label in [('audience','听众'),('toneSample','语气示例（不复述原文）')]:
        if _text(item.get(k)):
            style.append(label+'：'+_text(item[k]))
    if sharpness:
        style.append(sharpness)
    words = item.get('forbiddenWords') or []
    if isinstance(words, str):
        words = re.split(r'[、,，;；\n]',words)
    words = [_text(w) for w in words if _text(w)]
    if item.get('antiFluffPreset') is True:
        words += '值得注意的是、综上所述、总而言之、不可否认、毫无疑问、让我们拭目以待、是一把双刃剑、赋能、抓手、闭环生态、划时代、颠覆性革命、引发广泛热议、值得持续关注'.split('、')
    avoid = _text(item.get('customAvoid')) or _text(item.get('avoid'))
    if avoid:
        style.append('避用规则：'+avoid)
        for line in avoid.splitlines():
            # Preserve full instructions as guidance. Literal word lists become hard exclusions.
            if re.match(r'^(?:禁用词|禁词|禁用)[：:]',line) or re.search(r'[、,，;；]',line):
                line = re.sub(r'^(?:禁用词|禁词|禁用)[：:]','',line)
                words.extend(w.strip() for w in re.split(r'[、,，;；]',line) if w.strip())
    outline = _text(item.get('outline')) or ' → '.join(b['name'] for b in blocks if b['enabled']) or name
    duration = item.get('referenceSeconds')
    return dict(id=ident,name=name,origin='custom',locked=item.get('locked') is True,
                referenceSeconds=duration if type(duration) is int and 4<=duration<=7200 else seconds,
                persona='。'.join(filter(None,style)), rhythm=_text(item.get('rhythm')), outline=outline[:1000],
                fixedOpening=_text(item.get('fixedOpening')),fixedClosing=_text(item.get('fixedClosing')),
                forbiddenWords=list(dict.fromkeys(words)),blocks=blocks)


def _recipe(root, project, team, warnings):
    home = _project_dir(root, project)
    def selected(items, key):
        choices = [v for v in items or [] if isinstance(v, dict) and v.get("project", project) == project]
        return next((v for v in choices if v.get("id") == key), choices[0] if choices else {})
    plan = selected(team.get("productionPlans"), team.get("defaultPlan"))
    spec = (plan.get("picture") or {}).get("spec") or {}
    frame = plan.get("copy") or spec.get("frame") or {}
    copy = selected(team.get("copyBlueprints"), team.get("defaultCopyId") or frame.get("id"))
    narration = spec.get("narration") or team.get("defaultNarration") or {}
    channel = (_text(team.get("channelName")) or _text(team.get("channel")) or
               _text(team.get("title")) or _text(team.get("name")))
    if not (plan or copy or narration or channel):
        return None
    if not channel:
        channel = {"tech":"科技口播", "drama":"短剧制作"}.get(project, project)
        warnings.append("旧项目名仅保存在应用偏好中，请核对频道名称")
    world = spec.get("worldTheme")
    if world not in ("apple_white_lab", "editorial_paper", "cinema_set", "dark_cinema"):
        world = "apple_white_lab"
    settings = dict(world=world, aspect="9:16" if spec.get("aspect") == "9:16" else "16:9",
                    tts="local", voice="Tingting", elevenVoice="", rate=210, presenter="",
                    engine="local", model="", motionEngine="", motionModel="", videoModel="", imageModel="")
    _voice(home, narration, spec.get("presenter") or {}, settings, warnings)
    name = _text(copy.get("name")) or _text(frame.get("title"))
    masters = (("商业博弈","business",240), ("硬核产品","product",180), ("深度实证","research",420),
               ("60 秒竖屏","brief",60), ("科技深度","tech",300))
    active, default = next(((key, sec) for label, key, sec in masters if name.startswith(label)),
                           ("tech", 180 if copy else 300))
    seconds = next((n for n in (copy.get("referenceSeconds"), spec.get("minSeconds"),
                                 spec.get("targetSeconds")) if type(n) is int and 4 <= n <= 7200), default)
    lines = [_text(copy.get(k)) for k in ("persona", "audience", "rhythm", "outline")]
    for block in copy.get("blocks") or []:
        if block.get("enabled", True):
            lines.append(" · ".join(filter(None, (_text(block.get(k)) for k in ("name", "pattern", "mustHave")))))
    outline = "\n".join(filter(None, lines)) or _text(frame.get("outline")) or name or "讲清事实、依据与结论。"
    if len(outline) > 1000:
        warnings.append("文案结构超出 1000 字，完整原稿保存在旧项目备份中")
    # Keep the 138 preview fields for compatibility, plus all 132 templates for schema 2.
    library = [v for v in team.get('copyBlueprints') or [] if isinstance(v,dict) and v.get('project',project)==project]
    if not library and frame:
        library = [frame]
    templates = [_legacy_template(project,v,i,seconds) for i,v in enumerate(library)]
    active_id = next((t['id'] for v,t in zip(library,templates) if v is copy),
                     templates[0]['id'] if templates else active)
    return dict(channel=channel, settings=settings, active=active, legacyProject=project,
                templates=templates,activeTemplateId=active_id,
                copies={active:dict(referenceSeconds=seconds, outline=outline[:1000])})


def _recipes(root, teams, primary):
    catalog, warnings = {}, {}
    for file in sorted(_safe(teams).glob("*.json")):
        key = file.stem
        team = json.loads(_safe(file).read_bytes())
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", key) or team.get("id", key) != key:
            raise ValueError("旧项目编号与文件名不一致")
        notes = []
        recipe = _recipe(root, key, team, notes)
        if recipe:
            catalog[key] = recipe
        if notes:
            warnings[key] = notes
    if primary is not None and primary not in catalog:
        raise ValueError("未找到指定项目的频道配方")
    key = primary or ("tech" if "tech" in catalog else next(iter(catalog), ""))
    return catalog, dict(projects=list(catalog), primary=key, warnings=warnings)


@contextlib.contextmanager
def _install(root, tmp, catalog, report):
    """Publish completely written files by no-replace link. Never overwrite user edits."""
    created = []
    report["recipeInstalled"] = False
    try:
        if catalog:
            for path, data in ((root / COLD / CATALOG, catalog), (root / RECIPE, catalog[report["primary"]])):
                source = tmp / path.name
                source.write_text(json.dumps(data, ensure_ascii=False))
                identity = source.stat()
                marker = root / COLD / PENDING
                if path.name == RECIPE and marker.exists():
                    # Preserve the identity of our proposed write across a hard
                    # kill. Never remove a replacement or a subsequently edited recipe.
                    marker.write_text(json.dumps([identity.st_dev, identity.st_ino, identity.st_mtime_ns]))
                try:
                    os.link(source, path)
                except FileExistsError:
                    continue
                created.append((path, identity))
                source.unlink()
                report["recipeInstalled"] = path.name == RECIPE
        yield
    except BaseException:
        for path, info in reversed(created):
            if (os.path.lexists(path) and os.path.samestat(path.lstat(), info)
                    and path.lstat().st_mtime_ns == info.st_mtime_ns):
                path.unlink()
        raise


def _restore(root, archive):
    """Move the intact old files back. Safe to retry after interruption."""
    if not archive.is_dir():
        raise RuntimeError("找不到迁移备份")
    recipe = root / RECIPE
    if os.path.lexists(recipe):
        info = recipe.lstat()
        fingerprint = [info.st_dev, info.st_ino, info.st_mtime_ns]
        if _safe(archive / PENDING).read_text() == json.dumps(fingerprint):
            recipe.unlink()
    control = _safe(root / CONTROL)
    if _safe(archive / "control").exists():
        if control.exists():
            os.replace(control, archive / "rejected")
        os.replace(archive / "control", control)
    for saved in (archive / "teams").glob("*.json"):
        os.replace(_safe(saved), _safe(root / "AgentTeams" / saved.name))
    os.replace(archive, archive.with_name(COLD + "-aborted-" + str(time.time_ns())))


def migrate(root, project=None):
    """Offline only. Backup via same-volume renames. The commit point is marker removal."""
    with exclusive(root) as root:
        return _migrate(root, project)


def _migrate(root, primary):
    archive = _safe(root / COLD)
    marker = _safe(archive / PENDING)
    if marker.exists():
        _restore(root, archive)
    old = _database(root)
    if not old.is_file():
        raise FileNotFoundError("请指定包含旧版数据库的克隆根目录")
    if archive.exists():
        report = json.loads(_safe(archive / "summary.json").read_bytes())
        # Build 136 already moved control. Backfill the missing exports in
        # place without restoring old orders or displacing new assignments.
        teams = archive / "teams"
        if not _safe(teams).is_dir():
            teams = root / "AgentTeams"
        catalog, info = _recipes(root, teams, primary or report.get("primary") or None)
        report.update(info, alreadyMigrated=True)
        entries = list(_reviews(root, archive / "control"))
        with tempfile.TemporaryDirectory(dir=root, prefix=".oryn-backfill-") as tmp:
            with _install(root, Path(tmp), catalog, report), contextlib.closing(_open(old, "rw")) as db, db:
                db.executemany("INSERT OR IGNORE INTO films(id,changed,summary) VALUES(?,?,?)", entries)
                report["addedReviews"] = db.total_changes
                report["history"] = db.execute("SELECT count(*) FROM films WHERE id LIKE 'history-%'").fetchone()[0]
        report["after"] = old.stat().st_size
        return report

    # Complete and check the new index off the hot path. No old SQLite connection
    # is ever opened, so the old WAL and any uncheckpointed pages stay together.
    teams = _safe(root / "AgentTeams")
    catalog, info = _recipes(root, teams, primary)
    changed = 0
    with tempfile.TemporaryDirectory(dir=root, prefix=".oryn-build-") as tmp:
        tmp = Path(tmp)
        # Inspect a private copy including WAL. Do not mistake a fresh index
        # or unrelated database for the legacy store and archive live work.
        check = tmp / old.name
        for source in (old, old.with_name(old.name + "-wal")):
            if source.is_file():
                shutil.copyfile(source, tmp / source.name)
        with contextlib.closing(_open(check, "ro")) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "films" in tables or not {"orders", "relays"}.issubset(tables):
                raise ValueError("请使用旧版工单数据库副本")
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("旧库校验失败")
        new = tmp / "control/jobs.sqlite3"
        _initialize(new)
        with contextlib.closing(_open(new, "rw")) as db, db:
            entries = list(_movies(root))
            db.executemany("INSERT INTO films(id,changed,summary) VALUES(?,?,?)", entries)
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RuntimeError("成片索引校验失败")
        replacements = []
        for project in teams.glob("*.json"):
            data = json.loads(_safe(project).read_bytes())
            changed += sum(item.get("status") == "running" or bool(item.get("runningCall"))
                           for item in data.get("jobs", []))
            # The entire previous workflow stays in the cold backup, including
            # partially complete teams. Keep settings and identifier watermarks.
            data.update(jobs=[], room=[])
            (tmp / project.name).write_text(json.dumps(data, ensure_ascii=False))
            replacements.append(project)
        report = dict(before=old.stat().st_size, after=new.stat().st_size, **info,
                      history=len(entries), clearedRunning=changed,
                      addedReviews=sum(json.loads(row[2])["path"].startswith(COLD + "/") for row in entries))
        (tmp / "backup/teams").mkdir(mode=0o700, parents=True)
        (tmp / "backup/summary.json").write_text(json.dumps(report))
        (tmp / "backup" / PENDING).touch(exist_ok=False)
        os.replace(tmp / "backup", archive)
        try:
            for project in replacements:
                os.replace(project, archive / "teams" / project.name)
                os.replace(tmp / project.name, project)
            os.replace(old.parent, archive / "control")
            os.replace(new.parent, old.parent)
            with _install(root, tmp, catalog, report):
                marker.unlink()
        except BaseException:
            _restore(root, archive)
            raise
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线瘦身，仅对停机后的隔离克隆执行，旧库原件保存在 OrynArchive-132")
    parser.add_argument("clone", type=Path)
    os.umask(0o077)
    parser.add_argument("--project", help="主项目 ID，默认优先 tech。已有频道配方始终保留")
    args = parser.parse_args()
    print(json.dumps(migrate(args.clone, args.project), ensure_ascii=False))


def import_subscriptions(root, channel, backup):
    """Extract only 132 Collector.Subscription fields from a user-selected offline export."""
    import plistlib
    import monitor
    path=_safe(Path(backup))
    if not path.is_file() or path.stat().st_size>16*1024*1024 or path.suffix.lower() not in ('.json','.plist'):
        raise ValueError('请选择 16 MB 以内的订阅 JSON 或偏好备份 plist')
    try:
        data=path.read_bytes()
        info=plistlib.loads(data) if path.suffix.lower()=='.plist' else json.loads(data)
        if isinstance(info,dict):
            choices={k[9:-7]:v for k,v in info.items() if k.startswith('Studio.3.') and k.endswith('.native')}
            if choices:
                recipe=_safe(root/RECIPE)
                book=json.loads(recipe.read_bytes()) if recipe.exists() else {}
                project=next((x.get('legacyProject') for x in book.get('channels',[]) if x.get('id')==channel),book.get('legacyProject'))
                if project not in choices and len(choices)>1:
                    raise ValueError('请选择对应的旧项目频道，或导入单项目备份')
                info=choices.get(project,next(iter(choices.values())))
            else:info=info.get('sources',info.get('native'))
        if isinstance(info,(str,bytes)):info=json.loads(info)
    except (plistlib.InvalidFileException,json.JSONDecodeError,RecursionError) as e:
        raise ValueError('无法读取旧订阅备份') from e
    if not isinstance(info,list):raise ValueError('未发现旧版订阅')
    folder=monitor._workspace(root,channel)
    catalog={r['routeId']:r for r in monitor.routes(root)}
    pending=[]
    for item in info:
        if not isinstance(item,dict):continue
        route=str(item.get('kind',''))
        if route.startswith('x.'):route='twitter.'+route[2:]
        if route not in catalog:continue
        query=item.get('query','')
        if not isinstance(query,str):continue
        try:
            pending.append(monitor._prepare(catalog[route],dict(query=query,enabled=False,
                         intervalMinutes=item.get('minutes',30),label=item.get('label')),channel))
        except (ValueError,TypeError):continue
    if not pending:raise ValueError('无可识别的旧版订阅，未修改现有来源')
    with monitor._locked(folder):
        state=monitor._state(folder)
        seen={(s['routeId'],s['query']) for s in state['sources'] if s['channelId']==channel}
        for item in pending:
            key=item['routeId'],item['query']
            if key in seen:continue
            seen.add(key)
            state['sources'].append(dict(item,lastCheckedAt=0,nextCheckAt=0,failures=0,cooldownUntil=0,status='旧版导入 · 已暂停'))
        monitor._store(folder,state)
    return monitor.execute(root,dict(action='status',channelId=channel))

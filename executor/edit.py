"""Immutable single-shot revisions. The film index is the only commit point."""
import audioop
import contextlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid
import wave

import conductor
import copy_rules
import media
import pipeline
import providers


def _record(root, key, expected=None):
    if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{32}', key):
        raise ValueError('历史成片只读，请选择本机待审作品')
    row = pipeline.get(root, key)
    if row.get('state') != 'awaiting_human':
        raise ValueError('仅可操作待审成片')
    folder = pipeline._safe(Path(row['folder']))
    home = root / 'Films' / key
    if folder != home and not (folder.parent == home and re.fullmatch(r'rev-[a-f0-9]{32}', folder.name)):
        raise ValueError('工单目录与成片不相符')
    movie = pipeline._safe(folder / 'film.mp4')
    if str(movie) != row['path'] or not movie.is_file():
        raise ValueError('没有找到本版成片')
    if expected is not None and row['path'] != expected:
        raise ValueError('成片已替换，请重新查看当前版本')
    return row


def _identity(path):
    st = pipeline._safe(path).stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _commit(root, changes):
    # Expensive rendering, copying, and decoding have already completed. A
    # concurrently renamed title is preserved. Never approve a newer revision.
    results = []
    with pipeline._connection_scope, contextlib.closing(pipeline._open(pipeline._database(root), 'rw')) as db, db:
        db.execute('BEGIN IMMEDIATE')
        for before, updates, files in changes:
            old = db.execute('SELECT summary FROM films WHERE id=?', (before['id'],)).fetchone()
            current = pipeline._external(root, old[0]) if old else {}
            if (current.get('state') != 'awaiting_human' or current.get('path') != before['path']
                    or any(_identity(path) != stamp for path, stamp in files.items())):
                raise ValueError('成片已变化，请刷新后重试')
            current.update(updates)
            payload = pipeline._compact(root, current)
            db.execute('UPDATE films SET summary=?, changed=?, writes=writes+1, '
                       'payload_bytes=payload_bytes+? WHERE id=?',
                       (payload, time.time_ns(), len(payload.encode()), before['id']))
            results.append(current)
    return results


def _approve(root, q):
    ids = q.get('ids')
    if (not isinstance(ids, list) or not ids or not all(isinstance(k, str) for k in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError('请选择待确认的不同成片')
    expected = q.get('expectedPaths')
    if expected is not None and (not isinstance(expected, dict) or any(not expected.get(k) for k in ids)):
        raise ValueError('请重新选择待确认的版本')
    changes = []
    for key in ids:
        row = _record(root, key, expected[key] if expected else None)
        movie = Path(row['path'])
        clock = movie.parent / 'clock.json'
        files = {movie: _identity(movie), clock: _identity(clock)}
        aspect = json.loads(clock.read_bytes()).get('aspect', '16:9')
        media.visual(movie, round(row['duration'] * media.FPS), audio=True, aspect=aspect)
        changes.append((row, {'state':'approved'}, files))
    return dict(approved=len(ids), ids=ids, films=_commit(root, changes))


def _clone(folder, dest, files):
    # Use copy-on-write on APFS. Independent copies elsewhere have the same
    # semantics. Never hardlink mutable material to an earlier revision.
    paths = [pipeline._safe(folder / name) for name in files]
    if any(not p.is_file() for p in paths):
        raise ValueError('缺少原始片段或配音')
    if subprocess.run(['/bin/cp','-c',*paths,dest], stderr=subprocess.DEVNULL, timeout=30).returncode:
        for p in paths:
            shutil.copyfile(p, dest / p.name)


def _remux(folder, shots, movie, total, aspect):
    playlist = folder / 'timeline.ffconcat'
    playlist.write_text(''.join("file '" + s['clip'] + "'\n" for s in shots))
    out = folder / 'film.mp4'
    # The previous movie's AAC packets are retained exactly, including priming.
    media.ff('-f','concat','-safe','1','-i',playlist,'-i',movie,'-map','0:v:0','-map','1:a:0',
             '-c','copy','-movflags','+faststart',out)
    return media.visual(out, total, audio=True, aspect=aspect)


def _change_line(plan, index, value):
    if not isinstance(value, str) or not any(c.isalnum() for c in value) or len(value.strip()) > 4096:
        raise ValueError('请填写 1 至 4096 字的可读台词')
    line = value.strip()
    shots = plan['shots']
    shot = shots[index]
    old = shot['line']
    if old == line:
        return False
    rules = copy_rules.template({'copyTemplate': plan.get('copyRules')})
    if plan.get('canvasBoardId'):
        # Build 139 copied the channel template even for unrelated board lines.
        # Normalize against the original captions before editing the new revision.
        from canvas_sequence import copy_snapshot
        rules = copy_snapshot(rules, shots)
    if copy_rules.hits({'shots':[{'line':line}]}, rules):
        raise ValueError('改写内容包含本片禁用词，请调整台词')
    if rules.get('locked'):
        if index == 0 and not line.startswith(rules.get('fixedOpening','')):
            raise ValueError('请保留原片锁定的开场句')
        if index == len(shots)-1 and not line.endswith(rules.get('fixedClosing','')):
            raise ValueError('请保留原片锁定的收尾句')
    if shot.get('visual') == old:
        shot['visual'] = line[:1600]
    if shot.get('title') in (old, old[:16]):
        shot['title'] = line[:16]
    if plan.get('canvasBoardId'):
        plan['copyRules'] = rules
    shot['line'] = line
    return True


def _voice_recipe(plan, recipe):
    # The current channel may have switched providers or even changed owner.
    # Never infer a paid provider from a voice name or forward a writing key.
    tts = plan.get('tts')
    if tts not in ('local', 'eleven', 'elevenlabs') or not plan.get('voice') or 'voiceRate' not in plan:
        raise ValueError('旧片未记录原配音设置，可换画面，暂不能改词')
    voice = dict(tts=tts, voice=plan['voice'], rate=plan['voiceRate'])
    if tts != 'local':
        voice['voiceModel'] = plan.get('voiceModel') or 'eleven_multilingual_v2'
        if recipe.get('_elevenKey'):
            voice['_elevenKey'] = recipe['_elevenKey']
    return voice


def _samples(wav):
    if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, media.RATE):
        raise ValueError('配音格式需为 48 kHz 单声道 PCM')
    return wav.getnframes()


def _copy_pcm(source, dest, count):
    while count:
        chunk = source.readframes(min(count, media.RATE * 4))
        if not chunk or len(chunk) % 2:
            raise ValueError('原片配音文件不完整')
        dest.writeframesraw(chunk)
        count -= len(chunk) // 2


def _revoice(folder, revision, plan, index, voice):
    """Replace one PCM interval. Never run the breath detector over unchanged shots."""
    shots = plan['shots']
    target = shots[index]
    start = target['start'] * media.TICK
    end = start + target['frames'] * media.TICK
    aligned = plan['frames'] * media.TICK
    path = revision / ('voice-%03d.wav' % index)
    with wave.open(str(pipeline._safe(folder/'master.wav')), 'rb') as source:
        samples = _samples(source)
        if (plan.get('rate') != media.RATE or samples != plan.get('samples') or
                round(samples / media.TICK) != plan['frames']):
            raise ValueError('原片配音与时间轴不匹配')
        providers.speak([target['line']], voice, path)
        with wave.open(str(path),'rb') as audio:
            n = _samples(audio)
            pcm = audio.readframes(n)
            if n < 2400 or len(pcm) != 2*n or audioop.rms(pcm,2) < 20:
                raise ValueError('新台词配音过短、静音或不完整')
        # Round up so the replacement never loses its final syllable.
        # Retain the same 12-frame minimum as a newly generated shot.
        target['frames'] = max(12, (n + media.TICK - 1) // media.TICK)
        pcm = pcm.ljust(2 * target['frames'] * media.TICK, b'\0')
        with wave.open(str(path),'wb') as take:
            take.setparams((1,2,media.RATE,0,'NONE','not compressed'))
            take.writeframes(pcm)
        with wave.open(str(revision/'master.wav'),'wb') as dest:
            dest.setparams((1,2,media.RATE,0,'NONE','not compressed'))
            _copy_pcm(source, dest, start)
            dest.writeframesraw(pcm)
            if end < aligned:
                # The original take may end a fraction of a frame early.
                # Match media.clock's final shot slice and pad only that gap.
                source.setpos(end)
                _copy_pcm(source, dest, min(samples, aligned) - end)
                dest.writeframesraw(b'\0' * (2 * max(0, aligned - samples)))
    cursor = 0
    for shot in shots:
        shot['start'] = cursor
        cursor += shot['frames']
    plan.update(frames=cursor, samples=cursor * media.TICK)


def _redo(root, q):
    start = time.monotonic()
    row = _record(root, q.get('id'), q.get('expectedPath'))
    folder = Path(row['folder'])
    clock = pipeline._safe(folder / 'clock.json')
    movie = Path(row['path'])
    files = {path: _identity(path) for path in (movie, clock)}
    plan = json.loads(clock.read_bytes())
    shots = plan['shots']
    index = q.get('index')
    if type(index) is not int or not 0 <= index < len(shots):
        raise ValueError('请选择一个有效的镜头')
    target = shots[index]
    track = q.get('track', target['track'])
    if track not in providers.TRACKS:
        raise ValueError('请选择有效的画面轨道')
    aspect = plan.get('aspect', '16:9')
    media.dimensions(aspect)
    recipe = dict(q.get('recipe', {}), world=plan['world'], aspect=aspect)
    # Retain the film's original look even if a channel changed or removed it.
    recipe.pop('customTheme',None)
    recipe.pop('styleId',None)
    if plan.get('customTheme'):
        import style_clone
        recipe['customTheme']=style_clone.clean_theme(plan['customTheme'])
    revoice = 'line' in q and _change_line(plan, index, q['line'])
    material = [] if revoice else ['master.wav']
    if revoice:
        voice = _voice_recipe(plan, recipe)
        recipe.pop('_elevenKey', None)
        files[folder/'master.wav'] = _identity(folder/'master.wav')
    offset = 0
    for i, shot in enumerate(shots):
        if (shot['clip'] != 'clip-%03d.mp4' % i or shot['start'] != offset
                or type(shot['frames']) is not int or shot['frames'] <= 0):
            raise ValueError('原分镜片段或时间轴已损坏')
        offset += shot['frames']
        if i != index or not revoice:
            material.append('voice-%03d.wav' % i)
        if i != index:
            material.append(shot['clip'])
    if offset != plan['frames'] or plan['fps'] != media.FPS:
        raise ValueError('分镜长度与配音不同步')
    if q.get('visual') is not None:
        target['visual'] = conductor.text(q['visual'])[:1600]
    target.update(track=track, board=(int(target.get('board', 0)) + 1) % 3)
    if track == 'code':
        # Generate only this shot. The ordinary fallback path handles an invalid
        # result; offline work uses a deterministic, editable local animation.
        if recipe.get('engine','local') == 'local' and not recipe.get('motionEngine'):
            body = ('kit.gear(0,0,.45,18,p*4);kit.orbitRing(0,0,.67,kit.aux,p)',
                    'kit.dashedFrame(0,0,1.6,1.25,kit.aux,p);kit.loopTrack(0,0,.61,.4,p*2)',
                    'kit.miniServer(0,0,.94,.84,p);kit.orbitRing(0,0,.75,kit.accent,p)')[target['board']]
            target['code'] = 'export function createScene(kit,spec){return (frame,t,p)=>{'+body+'}}'
        else:
            target.pop('code', None)
    else:
        target.pop('code', None)
    revision = root / 'Films' / row['id'] / ('rev-' + uuid.uuid4().hex)
    revision.mkdir(mode=0o700)
    try:
        if material:
            _clone(folder, revision, material)
        if revoice:
            _revoice(folder, revision, plan, index, voice)
        conductor.shot_clip(revision, index, target, recipe, target['clip'])
        if revoice:
            plan['physical'] = media.merge(revision, plan, revision/'film.mp4')
        else:
            plan['physical'] = _remux(revision, shots, movie, plan['frames'], aspect)
        plan['fallback'] = sum(bool(s['substituted']) for s in shots)
        plan['edit'] = dict(index=index, seconds=round(time.monotonic()-start,3))
        if revoice:
            plan['edit']['revoiced'] = True
        conductor.atomic(revision / 'clock.json', plan)
        updates = dict(folder=str(revision), path=str(revision/'film.mp4'), fallback=plan['fallback'])
        if revoice:
            updates['duration'] = plan['frames'] / media.FPS
        return _commit(root, [(row, updates, files)])[0]
    except Exception:
        shutil.rmtree(revision, ignore_errors=True)
        raise


def execute(root, q):
    root = pipeline._root(root)
    if q['op'] == 'redo':
        return _redo(root, q)
    if q['op'] == 'approve':
        return _approve(root, q)
    raise ValueError('不支持的剪辑操作')

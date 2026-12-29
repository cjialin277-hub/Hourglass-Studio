"""Offline integration. /usr/bin/python3 -IBu tests/test_jianying.py RESOURCES APPROVED_ROOT PENDING_ROOT [EVIDENCE]"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import wave


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def inspect(draft, row):
    src = Path(row['folder'])
    clock = json.loads((src / 'clock.json').read_bytes())
    content = json.loads((draft / 'draft_content.json').read_bytes())
    assert (draft/'draft_info.json').read_bytes() == (draft/'draft_content.json').read_bytes()
    meta = json.loads((draft / 'draft_meta_info.json').read_bytes())
    assert content['version'] == 360000 and content['new_version'] == '110.0.0'
    assert content['platform'] == dict(app_id=3704, app_version='5.9.0', app_source='lv', os='mac')
    assert next(t for t in content['tracks'] if t['type']=='text')['flag'] == 1
    task, = content['config']['subtitle_taskinfo']
    assert content['id'] == meta['draft_id']
    assert content['fps'] == clock['fps'] == 60
    assert content['platform'] == content['last_modified_platform']
    w,h=(1080,1920) if clock.get('aspect')=='9:16' else (1920,1080)
    assert content['canvas_config']==dict(width=w,height=h,ratio='original')
    poster=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',
                                              draft / meta['draft_cover']]))['streams'][0]
    assert poster['width'] * h == poster['height'] * w
    assert meta['draft_fold_path'] == str(draft) and meta['draft_root_path'] == str(draft.parent)
    assert (draft / meta['draft_cover']).read_bytes().startswith(b'\xff\xd8')
    assert meta['tm_duration'] == content['duration'] == round(clock['frames'] * 1e6 / 60)
    tracks = {t['type']: t['segments'] for t in content['tracks']}
    assert set(tracks) == {'video', 'audio', 'text'} and len(content['tracks']) == 3
    elements = [m for group in content['materials'].values() for m in group]
    materials = {m['id']: m for m in elements}
    assert len(materials) == len(elements)
    imports = {m['id']: m for m in meta['draft_materials'][0]['value']}
    shots = clock['shots']
    assert len(tracks['video']) == len(tracks['text']) == len(shots) == len(imports)-1
    assert len(tracks['audio']) == 1
    segs = sum(tracks.values(), [])
    assert len({s['id'] for s in segs}) == len(segs)
    assert len({s['material_id'] for s in segs}) == len(segs)
    for segment in segs:
        assert segment['material_id'] in materials and segment['speed'] == 1
        assert all(ref in materials for ref in segment['extra_material_refs'])
    assert all(s['speed'] == 1. for s in content['materials']['speeds'])

    def original(item, name):
        marker = '##_draftpath_placeholder_0E685133-18CE-45ED-8CB8-2904A212EC80_##'
        assert item['path'] == marker + '/media/' + name
        rel = imports[item['local_material_id']]['file_Path']
        assert rel == './media/' + name
        local = draft / rel
        assert local == draft / 'media' / name and local.is_file() and not local.is_symlink()
        assert digest(local) == digest(src / name) and not local.samefile(src / name)
        return local

    start = 0
    max_error = 0.
    details = []
    for shot, video, text in zip(shots, tracks['video'], tracks['text']):
        video_asset = materials[video['material_id']]
        clip = original(video_asset, shot['clip'])
        streams = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams',
                                                      '-of', 'json', str(clip)]))['streams']
        assert len(streams) == 1 and streams[0]['codec_type'] == 'video'
        assert int(streams[0]['nb_frames']) == shot['frames'] and streams[0]['avg_frame_rate'] == '60/1'
        assert video['volume'] == 0 and not video_asset['has_audio']
        for entry in (video_asset, imports[video_asset['local_material_id']], streams[0]):
            assert (entry['width'],entry['height'])==(w,h)
        target = video['target_timerange']
        assert text['target_timerange'] == target and target['start'] == start
        assert video['source_timerange'] == dict(start=0, duration=target['duration'])
        assert abs(float(streams[0]['duration']) * 1e6 - target['duration']) < 2
        caption = materials[text['material_id']]
        assert caption['recognize_task_id'] == task['id'] and caption['recognize_text']==shot['line']
        assert caption['type'] == 'subtitle' and json.loads(caption['content'])['text'] == shot['line']
        start += target['duration']
        delta_us = abs(start - (shot['start'] + shot['frames']) * 1e6 / 60)
        max_error = max(max_error, delta_us)
        assert delta_us <= .5
        details.append([clip.name, target['start'], target['duration'], digest(clip)])
    assert start == content['duration']
    sound = tracks['audio'][0]
    assert sound['volume'] == 1. and sound['target_timerange']['start'] == 0
    assert sound['source_timerange'] == sound['target_timerange']
    wav = original(materials[sound['material_id']], 'master.wav')
    with wave.open(str(wav), 'rb') as audio:
        assert audio.getnframes() == clock['samples'] and audio.getframerate() == 48000
        audio_end = audio.getnframes() * 1e6 / audio.getframerate()
    delta_ms = max(abs(start-audio_end), abs(start-sound['target_timerange']['duration'])) / 1000
    assert delta_ms < 20
    assert meta['draft_timeline_materials_size_'] == sum(p.stat().st_size for p in (draft/'media').iterdir())
    if src.name.startswith('rev-'):
        index = clock['edit']['index']
        assert digest(src.parent / shots[index]['clip']) != details[index][-1]
    return dict(id=row['id'], state=row['state'], revision=src.name, count=len(shots), duration_us=start,
                max_video_subtitle_rounding_us=max_error, master_tail_delta_ms=delta_ms,
                shots=details, master_sha256=digest(wav), path=str(draft))


def failures(root, row, dest):
    import conductor
    import jianying
    import pipeline
    src = Path(row['folder'])
    args = dict(op='jianying', id=row['id'], directory=str(dest), expectedPath=row['path'])
    def reject(reason, **changes):
        before = set(dest.iterdir())
        try:
            conductor.execute(root, dict(args, **changes))
        except (ValueError, OSError):
            assert before == set(dest.iterdir())
            print('PASS', reason)
            return
        raise AssertionError(reason)
    reject('stale version', expectedPath=str(src.parent / 'film.mp4'))
    reject('missing expected path', expectedPath=None)
    reject('foreign id', id='history-x')
    reject('relative target', directory='.')
    reject('source store', directory=str(src))
    reject('missing target', directory=str(dest/'missing'))
    first = src/'clip-000.mp4'
    backup = src/'original'
    first.rename(backup)
    reject('missing shot')
    first.symlink_to(backup)
    reject('linked shot')
    first.unlink()
    first.write_bytes(backup.read_bytes()[:200])
    reject('truncated shot')
    backup.replace(first)
    clock = src/'clock.json'
    raw = clock.read_bytes()
    for key, value in [('start',1), ('line',''), ('clip','../film.mp4')]:
        copy = json.loads(raw)
        copy['shots'][0][key] = value
        clock.write_text(json.dumps(copy))
        reject('invalid shot '+key)
    clock.write_bytes(raw)
    wav = src/'master.wav'
    pcm = wav.read_bytes()
    wav.write_bytes(pcm[:-16000])
    reject('short master')
    wav.write_bytes(pcm)
    copyfile = shutil.copyfile
    def disk_full(src, dst):
        copyfile(src, dst)
        if dst.name == 'clip-000.mp4':
            raise OSError(28, 'out of space')
    with patch.object(shutil, 'copyfile', side_effect=disk_full):
        reject('partial copy cleaned')
    original = jianying._write
    def revision(*args):
        original(*args)
        old = src.parent
        pipeline.save(root, dict(row, folder=str(old), path=str(old/'film.mp4')))
    with patch.object(jianying, '_write', side_effect=revision):
        reject('new revision mid export')
    pipeline.save(root,row)


def run(approved, pending, evidence, scratch):
    from conductor import execute
    import jianying
    evidence.mkdir(parents=True, exist_ok=True)
    for source in [approved, pending]:
        root = scratch / ('post' if source == approved else 'pre')
        subprocess.run(['/bin/cp', '-cR', source, root], check=True)
        rows = execute(root, dict(op='list'))
        row = (next(r for r in rows if r['state']=='approved' and '/rev-' in r['folder'])
               if source == approved else max(rows,key=lambda r:r['total']))
        before = {p:digest(p) for p in root.rglob('*') if p.is_file()}
        started = time.monotonic()
        result = execute(root, dict(op='jianying', id=row['id'], expectedPath=row['path'], directory=str(evidence)))
        elapsed = time.monotonic()-started
        assert before == {p:digest(p) for p in root.rglob('*') if p.is_file()}
        draft = Path(result['path'])
        report = inspect(draft,row)
        print(json.dumps(dict(report, seconds=elapsed),ensure_ascii=False))
        relocated = shutil.copytree(draft, scratch/('移动 ' + root.name))
        for name in ('oryn_media.json','draft_info.json','draft_cover.jpg','media/master.wav'):
            path = relocated/name
            data = path.read_bytes()
            path.write_bytes(data+b' ')
            try:
                jianying.relink(relocated)
            except ValueError:
                assert path.read_bytes()==data+b' '
            else:
                raise AssertionError('changed package relinked')
            path.write_bytes(data)
        jianying.relink(relocated)
        assert dict(inspect(relocated,row),path=str(draft)) == report
        edited = relocated/'draft_content.json'
        modified = edited.read_bytes()+b' '
        edited.write_bytes(modified)
        try:
            jianying.relink(relocated)
        except ValueError:
            assert edited.read_bytes() == modified
        else:
            raise AssertionError('edited draft overwritten')
        print('PASS copied resources, relink before import, edited draft preserved, immutable source')
        if source == approved:
            chosen = scratch / 'com.lveditor.draft'
            chosen.mkdir()
            index = chosen/'root_meta_info.json'
            index.write_bytes(b'user data')
            other = execute(root, dict(op='jianying', id=row['id'], expectedPath=row['path'], directory=str(chosen)))
            assert set(chosen.iterdir()) == {index,Path(other['path'])} and index.read_bytes()==b'user data'
            print('PASS user-selected parent, existing index unchanged')
            failures(root, row, evidence)


if __name__ == '__main__':
    resources, approved, pending = [Path(arg).resolve() for arg in sys.argv[1:4]]
    assert 'hourglass studio' not in str([approved,pending]).casefold()
    sys.path.insert(0,str(resources))
    probes = Path(__file__).resolve().parents[2]/'recheck140/render/jianying'
    probes.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=probes) as tmp:
        scratch = Path(tmp)
        evidence = Path(sys.argv[4]).resolve() if len(sys.argv)>4 else scratch/'exports'
        helpers = resources.parent/'Helpers'
        path = str(helpers)+':/usr/bin:/bin' if helpers.is_dir() else os.environ['PATH']
        os.environ.clear()
        os.environ.update(HOME=tmp, CFFIXED_USER_HOME=tmp, TMPDIR=tmp, PATH=path, LANG='en_US.UTF-8')
        run(approved, pending, evidence, scratch)

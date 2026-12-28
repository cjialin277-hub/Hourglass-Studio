"""Offline Jianying plaintext drafts. Never register or edit a client library."""
import audioop
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
import wave

import media
import pipeline


# Portable Jianying paths and compatibility tags checked against the locally
# installed openfilm 0.5.5 draft schema. No editor, Node or network dependency.
DRAFT_PATH = '##_draftpath_placeholder_0E685133-18CE-45ED-8CB8-2904A212EC80_##'


def _id():
    return uuid.uuid4().hex


def _uuid():
    return str(uuid.uuid4()).upper()


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _us(frame):
    # Quantize absolute boundaries once. Rounding per-shot durations drifts.
    return (frame * 1_000_000 + media.FPS // 2) // media.FPS


def _destination(path, root=None):
    folder = pipeline._root(path)
    if root is not None:
        root = pipeline._root(root)
    if (root == folder or root in folder.parents or
            any((p / pipeline.DATABASE).is_file() for p in (folder, *folder.parents))):
        raise ValueError('草稿位置须在工作库之外')
    if not folder.is_dir() or any(s.casefold().endswith('.app') for s in folder.parts):
        raise ValueError('请另选独立的草稿导出目录')
    return folder


def _current(root, q):
    key = q.get('id')
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key):
        raise ValueError('仅可导出本机成片')
    row = pipeline.get(root, key)
    if row.get('state') not in ('awaiting_human', 'approved'):
        raise ValueError('仅可导出待审或已确认的成片')
    folder = pipeline._safe(Path(row['folder']))
    home = root / 'Films' / key
    if folder != home and not (folder.parent == home and re.fullmatch('rev-[a-f0-9]{32}', folder.name)):
        raise ValueError('工单目录不相符')
    movie = pipeline._safe(folder / 'film.mp4')
    if str(movie) != row['path'] or not movie.is_file() or q.get('expectedPath') != row['path']:
        raise ValueError('成片已变化，请刷新后重新导出')
    return row


def _timeline(plan, row):
    shots = plan['shots']
    if (plan['fps'] != media.FPS or plan['rate'] != media.RATE or not shots
            or len(shots) != row['total']):
        raise ValueError('原始画面与配音时钟不匹配')
    cursor = 0
    for i, shot in enumerate(shots):
        if (shot['clip'] != 'clip-%03d.mp4' % i or type(shot['frames']) is not int
                or shot['frames'] <= 0 or shot['start'] != cursor
                or not isinstance(shot['line'], str) or not shot['line'].strip()):
            raise ValueError('第 %d 镜的片段或字幕时钟异常' % (i + 1))
        cursor += shot['frames']
    if cursor != plan['frames'] or abs(cursor / media.FPS - row['duration']) >= .02:
        raise ValueError('时钟与成片时长不匹配')
    return _us(cursor)


def _audio(path, plan):
    with wave.open(str(path), 'rb') as audio:
        n = audio.getnframes()
        if ((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, media.RATE)
                or n != plan['samples'] or round(n / media.TICK) != plan['frames']):
            raise ValueError('配音与时钟不匹配')
        pcm = audio.readframes(n)
        if not pcm or len(pcm) != 2 * n or audioop.rms(pcm, 2) < 20:
            raise ValueError('原始配音缺失或静音')
        return (n * 1_000_000 + media.RATE // 2) // media.RATE


def _segment(material, start, duration, kind, refs):
    text = kind == 'text'
    visual = dict(alpha=1., flip=dict(horizontal=False, vertical=False), rotation=0.,
                  scale=dict(x=1., y=1.), transform=dict(x=0., y=-.76 if text else 0.))
    return dict(id=_id(), material_id=material['id'], extra_material_refs=refs,
                target_timerange=dict(start=start, duration=duration),
                source_timerange=None if text else dict(start=0, duration=duration),
                render_timerange=dict(start=0, duration=0), speed=1., reverse=False,
                clip=None if kind == 'audio' else visual, uniform_scale=dict(on=True, value=1.),
                render_index=['video', 'audio', 'text'].index(kind), track_render_index=0,
                volume=0. if kind == 'video' else 1., last_nonzero_volume=1., visible=True,
                track_attribute=0, common_keyframes=[], keyframe_refs=[], is_placeholder=False,
                is_tone_modify=False, enable_adjust=True, enable_lut=True, group_id='',
                enable_color_correct_adjust=False, enable_color_curves=True, enable_color_match_adjust=False,
                enable_color_wheels=True, enable_smart_color_adjust=False,
                hdr_settings=dict(intensity=1, mode=1, nits=1000) if kind == 'video' else None)


def _subtitle(line, task, group):
    def paint(color):
        return dict(alpha=1., content=dict(render_type='solid', solid=dict(alpha=1., color=color)))
    style = dict(fill=paint([1., 1., 1.]), strokes=[dict(paint([0., 0., 0.]), width=.075)],
                 range=[0, len(line)], size=6., bold=True, italic=False, underline=False)
    return dict(id=_id(), type='subtitle', content=_json(dict(text=line, styles=[style])),
                add_type=1, recognize_text=line, language=task['language'], group_id=group,
                recognize_task_id=task['id'], subtitle_keywords=dict(range=[]), line_feed=1,
                current_words=dict(start_time=[], end_time=[], text=[]), global_alpha=1.,
                force_apply_line_max_width=False, alignment=1, check_flag=15, font_size=6., font_name='', font_path='', text_alpha=1.,
                text_color='#FFFFFF', line_spacing=.02, line_max_width=.85, typesetting=0,
                letter_spacing=0., fixed_width=-1., fixed_height=-1., is_rich_text=True,
                style_name='', words=dict(start_time=[], end_time=[], text=[]))


def _draft(dest, name, length, plan, audio_us, size):
    size_px = media.dimensions(plan.get('aspect', '16:9'))
    now = time.time_ns() // 1000
    sec = now // 1_000_000
    tracks = {k: dict(id=_id(), type=k, name=n, attribute=0, flag=0, segments=[], is_default_name=False)
              for k, n in [('video', '分镜'), ('audio', '原始配音'), ('text', '可编辑字幕')]}
    tracks['text']['flag'] = 1
    task = dict(id=_id()[:24] + '_0_0', type=10, language='zh-CN', content='',
                remove_invalid_task_id='', is_local_asr=False, supplies_commit_id='',
                ai_accurate_recognize_enable=False)
    group = task['language'] + '_' + str(now // 1000)
    arrays = ('ai_translates audio_balances audio_effects audio_fades audio_track_indexes audios '
              'beats canvases chromas color_curves common_mask digital_humans drafts effects flowers green_screens '
              'handwrites hsl images log_color_wheels loudnesses manual_deformations masks '
              'material_animations material_colors multi_language_refs place_marks placeholders '
              'plugin_effects primary_color_wheels realtime_denoises shapes smart_crops smart_relights '
              'sound_channel_mappings speeds stickers tail_leaders text_templates texts time_marks '
              'transitions video_effects video_trackings videos vocal_beautifys vocal_separations')
    materials = {k: [] for k in arrays.split()}
    imported = []

    def add_media(kind, filename, start, duration):
        video = kind == 'video'
        path = DRAFT_PATH + '/media/' + filename
        width, height = size_px if video else (0, 0)
        local = _uuid()
        imported.append(dict(id=local, file_Path='./media/' + filename, extra_info=filename, metetype='video' if video else 'music',
                             height=height, width=width, duration=duration, type=0, item_source=1, md5='',
                             ai_group_type='', enter_from=0, material_color_tag='',
                             create_time=sec, import_time=sec, import_time_ms=now // 1000,
                             roughcut_time_range=dict(start=-1, duration=-1),
                             sub_time_range=dict(start=-1, duration=-1)))
        item = dict(id=_id(), local_material_id=local, material_id='', path=path, duration=duration,
                    category_id='', category_name='local', source=0, name=filename)
        speed = dict(id=_id(), type='speed', mode=0, speed=1., curve_speed=None)
        materials['speeds'].append(speed)
        refs = [speed['id']]
        if video:
            item.update(type='video', material_id=item['id'], media_path='', audio_fade=None, width=width, height=height, has_audio=False, material_name=filename,
                        check_flag=63487, crop_ratio='free', crop_scale=1., extra_type_option=0,
                        crop=dict(upper_left_x=0., upper_left_y=0., upper_right_x=1., upper_right_y=0.,
                                  lower_left_x=0., lower_left_y=1., lower_right_x=1., lower_right_y=1.))
            canvas = dict(id=_id(), type='canvas_color', color='', blur=0., image='', album_image='')
            materials['canvases'].append(canvas)
            refs.append(canvas['id'])
        else:
            item.update(type='extract_music', check_flag=3, music_id=item['id'], wave_points=[], source_platform=0,
                        app_id=0, copyright_limit_type='none', effect_id='', formula_id='')
        materials[kind + 's'].append(item)
        tracks[kind]['segments'].append(_segment(item, start, min(duration, length), kind, refs))

    for shot in plan['shots']:
        start = _us(shot['start'])
        span = _us(shot['start'] + shot['frames']) - start
        add_media('video', shot['clip'], start, span)
        caption = _subtitle(shot['line'], task, group)
        materials['texts'].append(caption)
        tracks['text']['segments'].append(_segment(caption, start, span, 'text', []))
    add_media('audio', 'master.wav', 0, audio_us)
    platform = dict(app_id=3704, app_source='lv', app_version='5.9.0', os='mac')
    content = dict(id=_uuid(), name=name, duration=length, fps=float(media.FPS), version=360000,
                   new_version='110.0.0', canvas_config=dict(width=size_px[0], height=size_px[1], ratio='original'),
                   create_time=sec, update_time=sec, color_space=0, platform=platform, last_modified_platform=platform,
                   materials=materials, tracks=list(tracks.values()), keyframe_graph_list=[], relationships=[],
                   keyframes={k: [] for k in 'adjusts audios effects filters handwrites stickers texts videos'.split()},
                   render_index_track_mode_on=False, free_render_index_mode_on=False, retouch_cover=None,
                   source='default', cover=None, static_cover_image_path='', path='', extra_info=None,
                   mutable_config=None, time_marks=None, group_container=None,
                   config=dict(maintrack_adsorb=True, material_save_mode=0, video_mute=False, subtitle_sync=True,
                               subtitle_taskinfo=[task], subtitle_keywords_config=None, system_font_list=[], lyrics_taskinfo=[],
                               subtitle_recognition_id='', lyrics_recognition_id='', lyrics_sync=True, export_range=None,
                               multi_language_list=[], multi_language_current='none', multi_language_main='none',
                               multi_language_mode='none', adjust_max_index=1, combination_max_index=1,
                               extract_audio_last_index=1, record_audio_last_index=1, original_sound_last_index=1,
                               sticker_max_index=1, zoom_info_params=None, attachment_info=[]))
    meta = dict(draft_id=content['id'], draft_name=name, draft_cover='draft_cover.jpg', draft_type='',
                draft_new_version='', draft_cloud_materials=[], draft_is_ai_translate=False,
                draft_deeplink_url='', draft_is_from_deeplink='false', draft_is_article_video_draft=False,
                draft_is_ai_packaging_used=False, draft_cloud_last_action_download=False, cloud_package_completed_time='',
                draft_cloud_capcut_purchase_info='', draft_cloud_videocut_purchase_info='', draft_cloud_purchase_info='',
                draft_cloud_template_id='', draft_cloud_tutorial_info='', tm_draft_cloud_completed='', tm_draft_cloud_modified=0,
                draft_enterprise_info=dict(draft_enterprise_extra='', draft_enterprise_id='',
                                           draft_enterprise_name='', enterprise_material=[]),
                draft_fold_path=str(dest), draft_root_path=str(dest.parent),
                draft_is_ai_shorts=False, draft_is_cloud=False, draft_is_invisible=False, draft_removable_storage_device='',
                draft_materials=[dict(type=i, value=imported if i == 0 else []) for i in (0, 1, 2, 3, 6, 7, 8)],
                draft_materials_copied_info=[], draft_timeline_materials_size_=size, draft_segment_extra_info=[],
                tm_draft_create=now, tm_draft_modified=now, tm_draft_removed=0, tm_duration=length)
    return content, meta


def _sha(path):
    digest = hashlib.sha256()
    with pipeline._safe(path).open('rb') as src:
        for data in iter(lambda: src.read(1024 * 1024), b''):
            digest.update(data)
    return digest.hexdigest()


def _manifest(folder, content, meta):
    assets = {}
    for item in meta['draft_materials'][0]['value']:
        relative = item['file_Path']
        if not re.fullmatch(r'\./media/(?:clip-[0-9]{3,}\.mp4|master\.wav)', relative):
            raise ValueError('草稿素材位置异常')
        assets[item['id']] = [relative, _sha(folder / relative)]
    files = ('draft_info.json', 'draft_content.json', 'draft_meta_info.json', 'draft_cover.jpg')
    return dict(format='oryn-jianying-1', id=content['id'], assets=assets,
                hashes={filename: _sha(folder / filename) for filename in files})


def _write(folder, content, meta):
    # macOS and Windows use distinct entry names. Keep byte-identical copies.
    raw = _json(content).encode()
    for name in ('draft_info.json', 'draft_content.json'):
        (folder / name).write_bytes(raw)
    (folder / 'draft_meta_info.json').write_bytes(_json(meta).encode())
    (folder / 'oryn_media.json').write_bytes(_json(_manifest(folder, content, meta)).encode())


def relink(directory, root=None):
    """Optional after moving an unopened bundle. Asset references are already portable."""
    folder = _destination(directory, root)
    manifest = pipeline._safe(folder / 'oryn_media.json').read_bytes()
    content = json.loads(pipeline._safe(folder / 'draft_info.json').read_bytes())
    meta = json.loads(pipeline._safe(folder / 'draft_meta_info.json').read_bytes())
    if _json(_manifest(folder, content, meta)).encode() != manifest:
        raise ValueError('草稿或素材已变化，请在剪映中重新关联')
    meta.update(draft_fold_path=str(folder), draft_root_path=str(folder.parent))
    raw = _json(meta).encode()
    updated = json.loads(manifest)
    updated['hashes']['draft_meta_info.json'] = hashlib.sha256(raw).hexdigest()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        name = 'draft_meta_info.json'
        (work / name).write_bytes(raw)
        (work / 'oryn_media.json').write_bytes(_json(updated).encode())
        shutil.copyfile(folder / name, work / 'original')
        (work / name).replace(folder / name)
        try:
            (work / 'oryn_media.json').replace(folder / 'oryn_media.json')
        except BaseException:
            (work / 'original').replace(folder / name)
            raise
    return {'path': str(folder)}


def export(root, q):
    root = pipeline._root(root)
    parent = _destination(q['directory'], root)
    row = _current(root, q)
    folder = Path(row['folder'])
    clock = pipeline._safe(folder / 'clock.json')
    plan = json.loads(clock.read_bytes())
    length = _timeline(plan, row)
    aspect = plan.get('aspect', '16:9')
    w, h = media.dimensions(aspect)
    title = re.sub(r'[\x00-\x1f/\\:*?"<>|]', '_', row['title']).strip(' .')[:36] or 'Oryn'
    dest = parent / (title + '-' + uuid.uuid4().hex[:10])
    sources = [clock, Path(row['path']), folder / 'master.wav'] + [folder / s['clip'] for s in plan['shots']]
    def stamps():
        return [(s.st_ino, s.st_size, s.st_mtime_ns) for s in (pipeline._safe(f).stat() for f in sources)]
    before = stamps()
    with tempfile.TemporaryDirectory(dir=parent, prefix='.oryn-') as temp:
        draft = Path(temp) / 'draft'
        resources = draft / 'media'
        resources.mkdir(parents=True)
        for f in sources[2:]:
            shutil.copyfile(f, resources / f.name)
        audio_us = _audio(resources / 'master.wav', plan)
        for shot in plan['shots']:
            video = resources / shot['clip']
            info = media.visual(video, shot['frames'], aspect=aspect)
            streams = media.probe(video)['streams']
            if len(streams) != 1 or streams[0]['codec_type'] != 'video' or info['audioSeconds']:
                raise ValueError('分镜必须是静音视频')
            if abs(float(streams[0]['duration']) - shot['frames'] / media.FPS) >= .02:
                raise ValueError('片段时长与分镜时钟不一致')
        media.ff('-i', resources / plan['shots'][0]['clip'], '-frames:v', '1', '-vf', f'scale={w//3}:{h//3}',
                 '-q:v', '3', draft / 'draft_cover.jpg')
        content, meta = _draft(dest, dest.name, length, plan, audio_us, sum(f.stat().st_size for f in resources.iterdir()))
        _write(draft, content, meta)
        if _current(root, q) != row or stamps() != before or json.loads(clock.read_bytes()) != plan:
            raise ValueError('导出中成片已变化，请重新导出')
        draft.rename(dest)
    return {'path': str(dest)}

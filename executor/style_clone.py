"""Local reference sampling, measured StageKit themes and explicit text-only refinement."""
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

import media
import pipeline
import providers
import stage_webkit

_IMAGES = {'.jpg': 'mjpeg', '.jpeg': 'mjpeg', '.png': 'png', '.webp': 'webp'}
_VIDEO = {'.mov', '.mp4', '.m4v'}
_SIZE = 160 * 90 * 3
_COLORS = ('base', 'surfaceDark', 'ink', 'accent', 'aux', 'warn', 'mint')
_BLACK, _WHITE = (0, 0, 0), (255, 255, 255)


def _luma(color):
    def linear(n):
        x = n / 255
        return x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4
    r, g, b = map(linear, color)
    return .2126 * r + .7152 * g + .0722 * b


def _contrast(a, b):
    x, y = sorted((_luma(a), _luma(b)))
    return (y + .05) / (x + .05)


def _mix(a, b, weight):
    return tuple(round(x + (y - x) * weight) for x, y in zip(a, b))


def _legible(colors):
    """Blend along a constant hue. Mid-tones sometimes require moving the base first."""
    base = colors['base']
    high = max((_BLACK, _WHITE), key=lambda c: _contrast(base, c))
    low = _BLACK if high == _WHITE else _WHITE

    def reach(color, target, other, minimum):
        for i in range(256):
            c = _mix(color, target, i / 255)
            if _contrast(c, other) >= minimum:
                return c
        raise ValueError('无法校准画风对比度')

    base = colors['base'] = reach(base, low, high, 7)
    for k in ('ink', 'accent', 'aux', 'warn', 'mint'):
        colors[k] = reach(colors[k], high, base, 7 if k == 'ink' else 3)
    return {k: '#%02x%02x%02x' % colors[k] for k in _COLORS}, _contrast(colors['ink'], base)


def _text(value, limit=800):
    if not isinstance(value, str):
        raise ValueError('画风名称和描述必须是文本')
    text = ' '.join(value.split())
    if (not text or len(text) > limit or '\x00' in text or
            re.search(r'(?i)file://|/(?:Users|private|Volumes|home|tmp|var|Library)/|https?://', text)):
        raise ValueError('请检查画风名称或描述长度，并移除文件路径及链接')
    return text


def _number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError('画风参数超出范围')
    return value


def clean_theme(theme):
    """Construct a fresh, path-free whitelist for the channel and film snapshots."""
    if not isinstance(theme, dict) or not re.fullmatch('style_[a-zA-Z0-9_-]{1,80}', str(theme.get('id', ''))):
        raise ValueError('画风编号无效')
    version = theme.get('schemaVersion', 1)
    if type(version) is not int or version not in (1, 2):
        raise ValueError('请使用兼容的画风版本')
    director = theme.get('director', {}) if version == 2 else {}
    if not isinstance(director, dict):
        raise ValueError('导演文法格式无效')
    palette, fonts, motion, m = (theme.get(k, {}) for k in ('palette', 'typography', 'motion', 'metrics'))
    if not all(isinstance(x, dict) for x in (palette, fonts, motion, m)):
        raise ValueError('画风数据有误')
    if theme.get('baseWorld') not in stage_webkit.WORLDS or not all(
            re.fullmatch('#[0-9A-Fa-f]{6}', str(palette.get(k, ''))) for k in _COLORS):
        raise ValueError('请选择有效的画风基底与七种 #rrggbb 颜色')
    palette, ratio = _legible({k: tuple(bytes.fromhex(palette[k][1:])) for k in _COLORS})
    drift, pace = motion.get('drift', [14, 8]), motion.get('cutPace', 'medium')
    if not isinstance(drift, list) or len(drift) != 2 or pace not in ('fast', 'medium', 'slow'):
        raise ValueError('请检查画风的镜头漂移与节奏')
    frames = int(_number(m.get('frames', 0), 0, 36000 if version == 2 else 240))
    cuts = int(_number(m.get('cuts', 0), 0, 36000 if version == 2 else 239))
    label = m.get('sourceLabel')
    if not isinstance(label, str) or not re.fullmatch(r'参考视频|[1-6] 张参考图', label):
        label = '本机参考'
    metrics = dict(brightness=_number(m.get('brightness', 0), 0, 255),
                   warmth=_number(m.get('warmth', 0), -255, 255),
                   strength=_number(m.get('strength', 0), 0, 1),
                   averageShotSeconds=_number(m.get('averageShotSeconds', 0), 0, 150 if version == 2 else 120),
                   frames=frames, cuts=cuts, sourceLabel=label, contrast=round(ratio, 4),
                   tone=_text(m.get('tone', '自定义'), 16), motion=_text(m.get('motion', '自定义'), 16))
    base = dict(id=theme['id'], name=_text(theme.get('name'), 80), baseWorld=theme['baseWorld'],
                palette=palette, metrics=metrics,
                typography=dict(serifTitle=fonts.get('serifTitle') is True,
                                titleScale=_number(fonts.get('titleScale', 1), .8, 1.25)),
                motion=dict(drift=[_number(x, 0, 36) for x in drift], cutPace=pace,
                            pulse=_number(motion.get('pulse', .03), .005, .12)),
                videoPromptPrefix=_text(director.get('videoPromptPrefix',theme.get('videoPromptPrefix'))),
                codeSceneHint=_text(director.get('codeSceneHint',theme.get('codeSceneHint'))))
    if version == 2:
        from creation import extend
        return extend(base, theme)
    return base


def _decode(source, video, temp, index):
    helper = stage_webkit.HELPERS / 'ffmpeg'
    binary = helper if stage_webkit.ROOT.name == 'Resources' else shutil.which('ffmpeg')
    if not binary:
        raise ValueError('缺少 FFmpeg')
    # Force the selected file format. Never interpret a disguised playlist or filename pattern.
    demux = (['-f', 'mov', '-t', '120'] if video else
             ['-f', 'image2', '-pattern_type', 'none', '-c:v', _IMAGES[source.suffix.lower()]])
    prefix = 'fps=2:round=up,' if video else ''
    output = ['-map', '0:V:0', '-an', '-sn', '-map_metadata', '-1',
              '-frames:v', '240' if video else '1', '-threads', '2', '-vf']
    # Keep the workspace out of image2's printf pattern (e.g. an ORYN_WORKSPACE with '%').
    filename = 'f%d-' % index + '%03d.jpg'
    cmd = [binary, '-nostdin', '-loglevel', 'error', '-protocol_whitelist', 'file',
           '-threads', '2', *demux, '-i', source, *output,
           prefix + 'scale=160:90:flags=area', '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1',
           *output, prefix + r'scale=320:clip(trunc(160*ih/iw)*2\,2\,960):flags=area,setsar=1',
           '-q:v', '3', filename]
    try:
        data = subprocess.run(cmd, cwd=temp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=90, check=True).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError('本机解码参考素材失败，请检查格式、时长与文件完整性') from e
    if not data or len(data) % _SIZE:
        raise ValueError('未读到完整参考帧')
    for n in range(len(data) // _SIZE):
        yield data[n * _SIZE:(n + 1) * _SIZE], temp / ('f%d-%03d.jpg' % (index, n + 1))


def _measure(frames, video):
    # Quantize to 4096 buckets and retain the RGB centroid of each (including true black/white).
    histogram = {}
    squares = warmth = 0
    deltas = [0.]
    prev = None
    for frame, _ in frames:
        if video and prev is not None:
            deltas.append(sum(abs(x - y) for x, y in zip(frame, prev)) / (_SIZE * 255))
        prev = frame
        for r, g, b in zip(frame[::3], frame[1::3], frame[2::3]):
            squares += (54 * r + 183 * g + 19 * b) ** 2
            warmth += r - b
            key = (r >> 4, g >> 4, b >> 4)
            box = histogram.get(key)
            if box is None:
                histogram[key] = [1, r, g, b]
            else:
                box[0] += 1
                box[1] += r
                box[2] += g
                box[3] += b
    count = len(frames)
    pixels = count * (_SIZE // 3)
    brightness = math.sqrt(squares / pixels) / 256
    warmth /= pixels
    cuts = sum(x >= .22 for x in deltas)
    intra = [x for x in deltas[1:] if x < .22]
    strength = sum(intra) / max(1, len(intra))
    length = count / (2 * (1 + cuts)) if video else 0.
    light = '明亮' if brightness >= 168 else '暗调' if brightness < 92 else '中间调'
    balance = '偏暖' if warmth > 10 else '偏冷' if warmth < -10 else '中性'
    motion = '变化活跃' if strength >= .05 else '变化舒缓'
    metrics = dict(tone=light + balance, motion=motion, cuts=cuts, frames=count,
                   brightness=round(brightness, 2), warmth=round(warmth, 2),
                   averageShotSeconds=round(length, 3), strength=round(strength, 5),
                   sourceLabel='参考视频' if video else '%d 张参考图' % count)
    colors = [tuple(round(x / n) for x in rgb) for n, *rgb in sorted(histogram.values(), reverse=True)[:64]]
    base = colors[0]
    dark = min(colors, key=_luma)
    vivid = sorted(colors, key=lambda c: (max(c) - min(c)) * _contrast(base, c), reverse=True)
    accents = [c for c in vivid if max(c) - min(c) >= 16 and c != base]
    accent = accents[0] if accents else (235, 138, 54) if warmth > 10 else (60, 141, 230)
    aux = next((c for c in accents if sum(abs(a - b) for a, b in zip(c, accent)) > 110),
               (53, 168, 163) if warmth > 10 else (222, 142, 66))
    palette, _ = _legible(dict(base=base, surfaceDark=_mix(dark, _BLACK, .4),
                               ink=max(colors, key=lambda c: _contrast(base, c)),
                               accent=accent, aux=aux, warn=(230, 74, 54), mint=(59, 184, 152)))
    return metrics, palette, deltas


def _theme(metrics, palette):
    tone = metrics['tone']
    light = tone.startswith('明亮')
    warm = tone.endswith('偏暖')
    world = (('editorial_paper' if warm else 'apple_white_lab') if light else
             ('dark_cinema' if tone.startswith('暗调') and not warm else 'cinema_set'))
    length = metrics['averageShotSeconds']
    pace = 'medium' if not length else 'fast' if length < 2 else 'slow' if length >= 6 else 'medium'
    energy = min(1, metrics['strength'] * 6)
    drift = [round(8 + 24 * energy), round(5 + 13 * energy)]
    mood = 'high-key' if light else 'low-key' if tone.startswith('暗调') else 'mid-tone'
    lighting = 'warm' if warm else 'cool' if tone.endswith('偏冷') else 'neutral'
    material = 'matte paper and soft shadows' if light else 'brushed metal and rim-lit glass'
    base, accent = palette['base'], palette['accent']
    return clean_theme(dict(
        id='style_' + uuid.uuid4().hex, name=tone + ' · ' + metrics['motion'], baseWorld=world,
        palette=palette, metrics=metrics, typography=dict(serifTitle=warm, titleScale=1.04 if warm else 1.),
        motion=dict(drift=drift, pulse=round(.016 + energy * .068, 4), cutPace=pace),
        videoPromptPrefix=f'{tone}，{metrics["motion"]}，留白构图，主色 {base}，点色 {accent}。'
                          f'{mood}, {lighting} lighting, {material}, negative space, {pace} pacing.',
        codeSceneHint=f'{tone}，以 {base} 铺底，{accent} 描边，细刻度与几何分层。'
                      f'{lighting} palette, fine ticks, layered planes, {pace} camera drift.'))


def _extract(styles, paths):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 6 or not all(isinstance(p, str) for p in paths):
        raise ValueError('请选择一条视频或 1～6 张图片')
    sources = [pipeline.workspace(p) for p in paths]
    video = len(paths) == 1 and sources[0].suffix.lower() in _VIDEO
    if not video and not all(s.suffix.lower() in _IMAGES for s in sources):
        raise ValueError('请单选 MP4、MOV、M4V 或选择 1～6 张 PNG、JPEG、WebP 图片')
    if not all(s.is_file() for s in sources):
        raise ValueError('参考文件不存在')
    with tempfile.TemporaryDirectory(dir=styles) as tmp:
        temp = Path(tmp)
        frames = [pair for i, s in enumerate(sources) for pair in _decode(s, video, temp, i)]
        metrics, palette, deltas = _measure(frames, video)
        theme = _theme(metrics, palette)
        # Keep the start and a salient transition in each subsequent time band.
        n = len(frames)
        kept = list(range(n)) if n <= 6 else [0] + [
            max(range(i * n // 6, (i + 1) * n // 6), key=deltas.__getitem__) for i in range(1, 6)]
        thumbs = temp / 'record' / 'thumbs'
        thumbs.mkdir(parents=True)
        for i, index in enumerate(kept):
            frames[index][1].rename(thumbs / ('%02d.jpg' % i))
        thumbs.parent.rename(styles / theme['id'])
    return theme


def _refine(theme, recipe):
    if not isinstance(recipe, dict) or recipe.get('engine') not in (*providers.ENGINES, 'api'):
        raise ValueError('请先在配方选择 API 或本机写稿模型')
    # Send only numbers and validated colors. Never send paths, thumbnails, names or user text.
    measures = {k: v for k, v in theme['metrics'].items() if type(v) in (float, int)}
    prompt = ('根据以下画风物理测量（亮度 0..255，色温为 R-B，动态强度 0..1）与色板，'
              '仅输出 JSON 对象，两个中英双语字符串，每个最多 800 字。'
              'videoPromptPrefix 指导摄影灯光材质和构图，codeSceneHint 指导代码动画几何审美。'
              + json.dumps(dict(metrics=measures, palette=theme['palette']), separators=(',', ':')))
    obj = providers._generate(prompt, recipe)
    if isinstance(obj.get('code'), dict):
        obj = obj['code']
    return dict(theme, videoPromptPrefix=_text(obj.get('videoPromptPrefix')),
                codeSceneHint=_text(obj.get('codeSceneHint')))


def _thumbs(styles, theme):
    folder = pipeline._safe(styles / theme['id'] / 'thumbs')
    return [str(pipeline._safe(p)) for p in sorted(folder.glob('[0-9][0-9].jpg'))[:6] if p.is_file()]


def _preview(styles, theme, aspect):
    media.dimensions(aspect)
    folder = pipeline._safe(styles / theme['id'])
    folder.mkdir(mode=0o700, exist_ok=True)
    path = pipeline._safe(folder / 'preview.mp4')
    shot = dict(board=2, title=theme['name'], line='留白与层次，光线随镜头缓缓移动。', visual=theme['codeSceneHint'])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        movie = Path(tmp) / 'sample.mp4'
        stage_webkit.render(movie, shot, 180, theme['baseWorld'], aspect=aspect, customTheme=theme)
        media.visual(movie, 180, aspect=aspect)
        os.replace(movie, path)
    return {'path': str(path)}


def execute(root, q):
    action = q.get('action')
    styles = pipeline._safe(pipeline.workspace(root) / 'Styles')
    styles.mkdir(mode=0o700, parents=True, exist_ok=True)
    import style_library
    if action in style_library.ACTIONS:
        return style_library.execute(root,q)
    if action == 'list':
        themes = []
        for path in sorted(styles.glob('style_*.json')):
            try:
                if not pipeline._safe(path).is_file() or path.stat().st_size > 512 * 1024:
                    continue
                theme = clean_theme(json.loads(path.read_text(encoding='utf-8')))
                if path.stem == theme['id']:
                    themes.append(dict(theme, thumbs=_thumbs(styles, theme)))
            except (OSError, ValueError, RecursionError, TypeError):
                continue
        return themes
    if action == 'extract':
        theme = _extract(styles, q.get('paths'))
    else:
        theme = clean_theme(q.get('theme'))
        if action == 'preview':
            if theme.get('schemaVersion')==2:
                import style_preview
                return style_preview.render(styles,theme,q.get('aspect') or '16:9',q.get('topic',''))
            return _preview(styles, theme, q.get('aspect') or (q.get('recipe') or {}).get('aspect', '16:9'))
        if action == 'refine':
            theme = _refine(theme, q.get('recipe'))
            if theme.get('schemaVersion')==2:
                theme['director'].update({k:theme[k] for k in ('videoPromptPrefix','codeSceneHint')})
                theme=clean_theme(theme)
        elif action == 'save':
            with style_library.lock(styles):
                existing=pipeline._safe(styles/(theme['id']+'.json'))
                prior=clean_theme(style_library._read(existing)) if existing.exists() else {}
                if theme.get('schemaVersion')==2:
                    if not style_library.copyable(styles,prior,theme):
                        raise ValueError('请通过标杆镜草案保存收藏')
                    theme['revision']=1
                if prior.get('schemaVersion')==2 or q.get('copy') is True or (existing.exists() and theme.get('schemaVersion')==2):
                    sources = _thumbs(styles, theme)
                    theme['id'] = 'style_' + uuid.uuid4().hex
                    if theme.get('schemaVersion')==2:theme['revision']=1
                    folder = styles / theme['id'] / 'thumbs'
                    folder.mkdir(mode=0o700, parents=True)
                    for source in sources:
                        shutil.copyfile(source, folder / Path(source).name)
                style_library._put(styles / (theme['id'] + '.json'), theme)
        else:
            raise ValueError('未知的画风操作')
    return dict(theme, thumbs=_thumbs(styles, theme))

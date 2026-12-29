"""Board-scoped production. Edges are ordered inputs; only explicit assembly writes a film."""
from collections import deque
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import uuid
import wave

from conductor import atomic
import media
import pipeline
import providers
import stage_webkit


_KINDS = ('character', 'script_shot', 'vidmuse_image', 'vidmuse_video', 'local_stage', 'sequence_out')
_PORTS = {
    'image': (('character', 'vidmuse_image'), {'character': 1, 'vidmuse_image': 4, 'vidmuse_video': 4}),
    'script': (('script_shot',), {'vidmuse_image': 1, 'vidmuse_video': 1, 'local_stage': 1}),
    'video': (('vidmuse_video', 'local_stage'), {'sequence_out': 240}),
    'audio': (('local_stage',), {'sequence_out': 240}),
}
_MODES = {'text_to_video': (0, 0), 'image_to_video': (1, 1),
          'first_last_frame': (2, 2), 'reference_to_video': (1, 4)}
_PATHS = ('assetPath', 'thumbPath', 'audioPath', 'importPath', 'importThumb')
_OUTPUTS = (*_PATHS, 'state', 'error', 'filmId')
_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
_ASSET = re.compile(r'assets/[A-Za-z0-9_-]{1,128}\.(?:jpg|png|webp|mp4|wav)')
_LIMIT = 8 * 1024 * 1024


def _id(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('画布或节点编号无效')
    return value


def _text(value, limit=160):
    if not isinstance(value, str) or '\x00' in value or len(value) > limit:
        raise ValueError('画布文本须在 %d 字以内' % limit)
    return value


def _number(value, lo, hi):
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError('画布数值应在 %s 至 %s 之间' % (lo, hi))
    return value


def _fields(raw):
    if not isinstance(raw, dict) or raw.get('kind') not in _KINDS:
        raise ValueError('不支持的节点类型')
    kind = raw['kind']
    n = dict(id=_id(raw.get('id')), kind=kind)
    for k in ('x', 'y'):
        n[k] = _number(raw.get(k, 0), -1_000_000, 1_000_000)
    for k, limit in dict(name=160, prompt=2300, line=4096, anchor=800, shot=160, model=160,
                         code=60000, voice=128).items():
        n[k] = _text(raw.get(k, ''), limit)
    n.update(aspect=raw.get('aspect') or '16:9', duration=_number(raw.get('duration', 5), 1, 120),
             referenceFormat=raw.get('referenceFormat') or 'image_urls', tts=raw.get('tts') or 'local',
             rate=_number(raw.get('rate', 210), 80, 360), board=_number(raw.get('board', 0), 0, 2),
             resolution=raw.get('resolution') or ('720p' if kind == 'vidmuse_video' else 'default'))
    if (n['aspect'] not in ('16:9', '9:16') or n['tts'] not in ('local', 'eleven', 'elevenlabs')
            or n['referenceFormat'] not in ('auto', 'image_urls', 'elements')
            or not isinstance(n['resolution'], str) or not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,24}', n['resolution'])
            or int(n['board']) != n['board'] or int(n['rate']) != n['rate']):
        raise ValueError('请检查画幅、配音、板型、分辨率或参考格式')
    if kind == 'vidmuse_video':
        n['mode'] = _text(raw.get('mode') or 'text_to_video')
        if n['mode'] not in _MODES:
            raise ValueError('请选择视频生成方式')
    elif kind == 'sequence_out':
        n['mode'] = _text(raw.get('mode') or 'auto')
        if n['mode'] not in ('auto', 'voice'):
            raise ValueError('请指定合片配音方式')
    else:
        n['mode'] = ''
    return n


def _graph(nodes, edges):
    index = {n['id']: n for n in nodes}
    if len(index) != len(nodes):
        raise ValueError('节点编号重复')
    inputs = {k: [] for k in index}
    children = {k: [] for k in index}
    seen = set()
    counts = {}
    for edge in edges:
        if not isinstance(edge, dict):
            raise ValueError('无效连线')
        start, end = _id(edge.get('from')), _id(edge.get('to'))
        port = _text(edge.get('port'))
        if start not in index or end not in index or port not in _PORTS:
            raise ValueError('连线节点或端口不存在')
        if start == end:
            raise ValueError('节点不能连接自身，画布不允许环路')
        if (start, end, port) in seen:
            raise ValueError('请勿重复连接同一端口')
        seen.add((start, end, port))
        sources, targets = _PORTS[port]
        kind = index[end]['kind']
        if index[start]['kind'] not in sources or kind not in targets:
            raise ValueError('连线类型不匹配，请检查输入与输出端口')
        counts[end, port] = counts.get((end, port), 0) + 1
        if counts[end, port] > targets[kind]:
            raise ValueError('该端口最多接入 %d 条线' % targets[kind])
        children[start].append(end)
        inputs[end].append((port, start))
    remaining = {k: len(items) for k, items in inputs.items()}
    queue = deque(k for k in index if not remaining[k])
    ordered = []
    while queue:
        k = queue.popleft()
        ordered.append(k)
        for child in children[k]:
            remaining[child] -= 1
            if not remaining[child]:
                queue.append(child)
    if len(ordered) != len(nodes):
        raise ValueError('连线形成环路，请先断开反向连线')
    return index, inputs, ordered


def _board(raw, old=None):
    if not isinstance(raw, dict):
        raise ValueError('画布数据不可读')
    board = dict(schema=1, id=_id(raw.get('id')), name=_text(raw.get('name', '新画布')).strip() or '新画布',
                 zoom=_number(raw.get('zoom', 1), .2, 4), revision=raw.get('revision', 0))
    for field in ('panX', 'panY'):
        board[field] = _number(raw.get(field, 0), -1_000_000, 1_000_000)
    if type(board['revision']) is not int or board['revision'] < 0:
        raise ValueError('画布修订号无效')
    if old is not None and (board['revision'] != old['revision'] or board['id'] != old['id']):
        raise ValueError('画布已在其他窗口改动，请重新载入以免覆盖素材')
    nodes, edges = raw.get('nodes', []), raw.get('edges', [])
    if not isinstance(nodes, list) or not isinstance(edges, list) or len(nodes) > 500 or len(edges) > 2000:
        raise ValueError('单张画布最多容纳 500 个节点和 2000 条连线')
    board['nodes'] = [_fields(n) for n in nodes]
    previous = {n['id']: n for n in old['nodes']} if old is not None else {}
    for editable, raw_node in zip(board['nodes'], nodes):
        # Clients never gain the ability to attach local media by writing a path into JSON.
        source = previous.get(editable['id'], {}) if old is not None else raw_node
        if source and source['kind'] != editable['kind']:
            raise ValueError('变更类型请新建节点')
        for field in _PATHS:
            value = source.get(field, '')
            if value and (not isinstance(value, str) or not _ASSET.fullmatch(value)):
                raise ValueError('素材路径必须指向本画布的 assets')
            editable[field] = value or ''
        state = source.get('state', 'idle')
        if state not in ('idle', 'running', 'ready', 'failed'):
            raise ValueError('节点状态无效')
        film = source.get('filmId')
        editable.update(state=state, error=_text(source.get('error', ''), 360), filmId=_id(film) if film else '')
    index, inputs, order = _graph(board['nodes'], edges)
    board['edges'] = [{k: e[k] for k in ('from', 'to', 'port')} for e in edges]
    if old is not None:
        _, before, _ = _graph(old['nodes'], old['edges'])
        dirty = set()
        for nid in order:
            n, prev = index[nid], previous.get(nid)
            ignore = {'x', 'y', *_OUTPUTS}
            if (not prev or any(n[k] != prev[k] for k in n.keys() - ignore)
                    or inputs[nid] != before.get(nid) or any(src in dirty for _, src in inputs[nid])):
                dirty.add(nid)  # Assembly labels can change even when a take remains usable.
                reusable_audio = ''
                if prev and n['kind'] in ('local_stage', 'vidmuse_video', 'vidmuse_image'):
                    prior, current = _effective(prev, previous, before), _effective(n, index, inputs)
                    if n['kind'] == 'local_stage':
                        if all(prior[k] == current[k] for k in ('line', 'tts', 'voice', 'rate')):
                            reusable_audio = prev['audioPath']
                    else:
                        keys = ['model', 'aspect', 'prompt', 'resolution']
                        if n['kind'] == 'vidmuse_video':
                            keys += ['duration', 'mode', 'referenceFormat']
                        # An ancestor image may be awaiting regeneration. Compare the actual
                        # ordered pictures as well as their source ids, never just the prompt.
                        same_images = (inputs[nid] == before[nid] and all(
                            index[src]['assetPath'] and index[src]['assetPath'] == previous[src]['assetPath']
                            for port, src in inputs[nid] if port == 'image'))
                        if same_images and all(prior[k] == current[k] for k in keys):
                            continue
                _invalidate(n)
                n['audioPath'] = reusable_audio
        _data_cards(index, inputs, order)
    return board


def _invalidate(n):
    n.update(state='idle', error='', assetPath='', audioPath='', thumbPath='', filmId='')


def _downstream(board, start):
    index, inputs, order = _graph(board['nodes'], board['edges'])
    affected = {start}
    for nid in order:
        if any(source in affected for _, source in inputs[nid]):
            _invalidate(index[nid])
            affected.add(nid)
    return index, inputs, order


def _data_cards(index, inputs, order):
    for nid in order:
        n = index[nid]
        if n['kind'] == 'script_shot':
            n.update(state='ready' if n['line'].strip() or n['prompt'].strip() else 'idle', error='')
        elif n['kind'] == 'character':
            src = index[inputs[nid][0][1]] if inputs[nid] else None
            asset = n['importPath'] if src is None else (src['assetPath'] if src['state'] == 'ready' else '')
            thumb = n['importThumb'] if src is None else src['thumbPath']
            n.update(state='ready' if asset else 'idle', assetPath=asset, thumbPath=thumb if asset else '', error='')


def _path(folder, relative):
    if not isinstance(relative, str) or not _ASSET.fullmatch(relative):
        raise ValueError('未找到本画布生成的素材')
    return pipeline._safe(folder / relative)


def _fresh(suffix):
    return 'assets/' + uuid.uuid4().hex + suffix


def _load(folder):
    path = pipeline._safe(folder / 'board.json')
    if not path.is_file() or path.stat().st_size > _LIMIT:
        raise ValueError('画布不存在或数据过大')
    board = _board(json.loads(path.read_bytes()))
    if board['id'] != folder.name:
        raise ValueError('画布目录与编号不一致')
    for n in board['nodes']:
        for k in _PATHS:
            if n[k]:
                _path(folder, n[k])
    return board


def _store(folder, board):
    board['revision'] += 1
    if len(json.dumps(board, ensure_ascii=False, indent=2).encode()) > _LIMIT:
        raise ValueError('画布内容过大，请减少长段脚本')
    atomic(pipeline._safe(folder / 'board.json'), board)


@contextmanager
def _locked(folder):
    path = pipeline._safe(folder / '.canvas.lock')
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not os.path.samestat(os.fstat(fd), path.lstat()):
            raise ValueError('画布锁已变化')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise pipeline.Busy('该画布正在生成，其他画布可继续使用') from exc
        yield
    finally:
        os.close(fd)


def _recover(folder, board):
    changed = False
    for n in board['nodes']:
        if n['state'] == 'running':
            n.update(state='failed', error='生成已中断，点击重试')
            changed = True
        if n['state'] == 'ready' and any(n[k] and not _path(folder, n[k]).is_file()
                                          for k in ('assetPath', 'audioPath')):
            n.update(state='failed', error='素材已移走，请重新导入或重试')
            changed = True
        if n['state'] == 'failed':
            for k in ('assetPath', 'audioPath', 'thumbPath'):
                if n[k] and not _path(folder, n[k]).is_file():
                    n[k] = ''
    if changed:
        _store(folder, board)


def _picture(data):
    if data.startswith(b'\xff\xd8\xff'):
        return '.jpg', 'mjpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png', 'png'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp', 'webp'
    raise ValueError('请导入有效的 PNG、JPEG 或 WebP 图片')


def _input(source, image):
    if not image:
        return ['-f', 'mov']
    with source.open('rb') as f:
        _, codec = _picture(f.read(16))
    return ['-f', 'image2', '-pattern_type', 'none', '-c:v', codec]


def _thumb(folder, source, image):
    data = media.ff('-xerror', '-protocol_whitelist', 'file', *_input(source, image), '-i', source,
                    '-map', '0:V:0', '-an', '-sn', '-frames:v', '1', '-map_metadata', '-1',
                    '-vf', 'scale=320:320:force_original_aspect_ratio=decrease,setsar=1',
                    '-c:v', 'mjpeg', '-q:v', '3', '-f', 'image2pipe', 'pipe:1')
    if not data.startswith(b'\xff\xd8\xff'):
        raise ValueError('未识别到可显示的素材帧')
    name = _fresh('.jpg')
    _path(folder, name).write_bytes(data)
    return name


def _import(folder, board, node, src):
    if not isinstance(src, str):
        raise ValueError('请选择本地素材')
    source = pipeline.workspace(src)
    kind = node['kind']
    if not source.is_file() or source.stat().st_size > (128 * 1024 if kind == 'script_shot' else 24_000_000):
        raise ValueError('请导入本地普通文件，图片上限 24 MB、脚本上限 128 KB')
    if kind == 'script_shot':
        if source.suffix.lower() not in ('.txt', '.json', '.md'):
            raise ValueError('仅支持 TXT、Markdown 或 JSON 脚本')
        body = source.read_text(encoding='utf-8-sig')
        fields = json.loads(body) if source.suffix.lower() == '.json' else dict(line=body.strip())
        if not isinstance(fields, dict):
            raise ValueError('脚本须为包含台词或提示词的 JSON 对象')
        for k in ('shot', 'prompt', 'line', 'duration'):
            if k in fields:
                node[k] = fields[k]
        node.update(_fields(node))
    elif kind == 'character':
        if any(e['to'] == node['id'] for e in board['edges']):
            raise ValueError('此卡已连接上游图片，请先断开连线')
        data = source.read_bytes()
        ext, _ = _picture(data)
        rel = _fresh(ext)
        path = _path(folder, rel)
        path.write_bytes(data)
        try:
            thumb = _thumb(folder, path, True)
        except Exception as e:
            path.unlink(missing_ok=True)
            raise ValueError('参考图片不完整或无法解码') from e
        node.update(importPath=rel, importThumb=thumb)
    else:
        raise ValueError('仅角色卡和分镜卡可导入本地素材')
    _data_cards(*_downstream(board, node['id']))


def _effective(n, index, inputs):
    result = dict(n)
    prompt = []
    for port, source in inputs[n['id']]:
        parent = index[source]
        if port == 'script':
            result['line'] = n['line'].strip() or parent['line'].strip()
            result['duration'] = parent['duration']
            prompt.append(parent['prompt'])
        elif port == 'image' and parent['kind'] == 'character':
            prompt.append(' '.join([parent['name'], parent['anchor']]))
    result['prompt'] = '\n'.join(p.strip() for p in [*prompt, n['prompt']] if p.strip())
    return result


def _local(folder, n, request, recipe, checkpoint):
    line = request['line'].strip()
    if not line:
        raise ValueError('请填写台词或连接有台词的分镜卡')
    if not n['audioPath'] or not _path(folder, n['audioPath']).is_file():
        n['audioPath'] = _fresh('.wav')
        checkpoint()
        settings = dict(recipe, tts=n['tts'], voice=n['voice'].strip() or recipe.get('voice') or 'Tingting',
                        rate=n['rate'])
        if n['tts'] == 'local' and not n['voice'].strip() and recipe.get('tts') in ('eleven', 'elevenlabs'):
            settings['voice'] = recipe.get('localVoice') or 'Tingting'
        providers.speak([line], settings, _path(folder, n['audioPath']))
    sound = _path(folder, n['audioPath'])
    with wave.open(str(sound), 'rb') as f:
        frames = max(12, round(f.getnframes() / media.TICK))
    if frames > 36000:
        raise ValueError('单镜配音过长，请拆分台词')
    silent = _path(folder, _fresh('.mp4'))
    n['assetPath'] = _fresh('.mp4')
    output = _path(folder, n['assetPath'])
    try:
        shot = dict(title=n['name'] or line[:16], line=line, visual=request['prompt'],
                    code=n['code'], board=n['board'])
        stage_webkit.render(silent, shot, frames, recipe.get('world', 'apple_white_lab'),
                            aspect=n['aspect'], customTheme=recipe.get('customTheme'))
        media.ff('-i', silent, '-i', sound, '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy',
                 '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', output)
        media.visual(output, frames, audio=True, aspect=n['aspect'])
    finally:
        silent.unlink(missing_ok=True)
    n['thumbPath'] = _thumb(folder, output, False)


def _render(root, folder, board, n, recipe):
    import canvas_sequence
    index, inputs, _ = _graph(board['nodes'], board['edges'])
    def parents(port):
        return [index[src] for key, src in inputs[n['id']] if key == port]
    if any(index[src]['state'] != 'ready' for _, src in inputs[n['id']]):
        raise ValueError('上游尚未就绪，请先运行上游节点')
    req = _effective(n, index, inputs)
    def checkpoint():
        _store(folder, board)
    kind = n['kind']
    if kind in ('character', 'script_shot'):
        raise ValueError('请先导入参考图或填写分镜内容')
    if kind == 'local_stage':
        _local(folder, n, req, recipe, checkpoint)
    elif kind == 'sequence_out':
        videos = [_effective(parent, index, inputs) for parent in parents('video')]
        sound = [_effective(parent, index, inputs) for parent in parents('audio')]
        if not videos:
            raise ValueError('请按顺序连接至少一个视频节点')
        film = canvas_sequence.compose(root, folder, req, videos, sound, recipe)
        n['filmId'] = _id(film['id'])
        try:
            n['thumbPath'] = _thumb(folder, pipeline._safe(Path(film['path'])), False)
        except Exception:
            # Registration succeeded. A missing poster must never lead to a second film.
            n['thumbPath'] = videos[0]['thumbPath']
    else:
        image = kind == 'vidmuse_image'
        refs = [_path(folder, p['assetPath']) for p in parents('image')]
        if not image:
            lo, hi = _MODES[n['mode']]
            if not lo <= len(refs) <= hi:
                raise ValueError('文生视频不接图，首帧接一张，首尾接两张，多参考接一至四张')
        if not n['assetPath'] or not _path(folder, n['assetPath']).is_file():
            # The provider delivers atomically. If local preview fails, retry only the preview.
            n['assetPath'] = _fresh('.jpg' if image else '.mp4')
            out = _path(folder, n['assetPath'])
            checkpoint()
            providers.canvas_media(req, req['prompt'], refs, out, recipe)
        out = _path(folder, n['assetPath'])
        try:
            n['thumbPath'] = _thumb(folder, out, image)
        except ValueError:
            # A thumbnail encoder error is recoverable locally. A malformed delivery
            # needs a clean explicit retry, never an automatic second submission.
            try:
                media.ff('-xerror', '-protocol_whitelist', 'file', *_input(out, image), '-i', out,
                         '-map', '0:V:0', '-frames:v', '1', '-f', 'null', '-')
            except ValueError as invalid:
                n['assetPath'] = ''
                raise ValueError('返回的素材无法解码，请点击重试重新生成') from invalid
            raise


def _message(error, recipe):
    if isinstance(error, pipeline.Busy):
        return '频道正在制作，请稍后再合片；上游素材已保留'
    if isinstance(error, (providers.Fatal, providers.DeliveryError, ValueError)):
        message = str(error)
        sensitive = [v for k, v in recipe.items() if k.startswith('_') and isinstance(v, str) and v]
        if (re.search(r'[\u4e00-\u9fff]', message) and not any(v in message for v in sensitive)
                and not re.search(r'https?://|/(?:Users|private|tmp|var)/', message)):
            return message[:240]
    return '本次生成失败，请检查输入、模型及本地素材后重试'


def _run(root, folder, board, node, recipe, force):
    if node['state'] == 'ready' and not force:
        return True
    if node['kind'] in ('character', 'script_shot'):
        if node['state'] != 'ready':
            node.update(state='failed', error='请先导入参考图或填写分镜内容')
            _store(folder, board)
        return True
    if force:
        _invalidate(node)
    _downstream(board, node['id'])
    node.update(state='running', error='')
    _store(folder, board)
    try:
        _render(root, folder, board, node, recipe)
        node.update(state='ready', error='')
        proceed = True
    except Exception as e:
        node.update(state='failed', error=_message(e, recipe))
        for k in ('assetPath', 'thumbPath', 'audioPath'):
            if node[k] and not _path(folder, node[k]).is_file():
                node[k] = ''
        proceed = not isinstance(e, providers.Fatal)
    index, inputs, order = _graph(board['nodes'], board['edges'])
    _data_cards(index, inputs, order)
    _store(folder, board)
    return proceed


def execute(root, q):
    root = pipeline.workspace(root)
    canvas = pipeline._safe(root / 'Canvas')
    canvas.mkdir(mode=0o700, parents=True, exist_ok=True)
    action = q.get('action')
    if action == 'list':
        result = []
        for path in sorted(canvas.iterdir()):
            if not _ID.fullmatch(path.name):
                continue
            try:
                board = _load(pipeline._safe(path))
                result.append(dict(id=board['id'], name=board['name']))
            except (ValueError, OSError, RecursionError):
                continue
        return result
    if action == 'create':
        ident = _id(q.get('boardId') or 'board_' + uuid.uuid4().hex)
        folder = pipeline._safe(canvas / ident)
        folder.mkdir(mode=0o700)
        (folder / 'assets').mkdir(mode=0o700)
        board = _board(dict(id=ident, name=q.get('name') or '新画布'))
        with _locked(folder):
            _store(folder, board)
        return board
    raw = q.get('board') or {}
    ident = _id(q.get('boardId') or raw.get('id'))
    folder = pipeline._safe(canvas / ident)
    if not folder.is_dir():
        raise ValueError('未找到画布')
    if action == 'load':
        return _load(folder)
    with _locked(folder):
        board = _load(folder)
        _recover(folder, board)
        if action == 'recover':
            return board
        if action == 'save':
            board = _board(raw, board)
            _store(folder, board)
            return board
        index, inputs, order = _graph(board['nodes'], board['edges'])
        recipe = q.get('recipe') or {}
        if not isinstance(recipe, dict):
            raise ValueError('频道配方无效')
        if action == 'runAll':
            for nid in order:
                node = index[nid]
                if (node['kind'] in ('character', 'script_shot', 'sequence_out') or node['state'] != 'idle'
                        or any(index[src]['state'] != 'ready' for _, src in inputs[nid])):
                    continue
                if not _run(root, folder, board, node, recipe, False):
                    break
            return board
        node = index.get(_id(q.get('nodeId')))
        if not node:
            raise ValueError('节点不存在')
        if action == 'import':
            _import(folder, board, node, q.get('path'))
            _store(folder, board)
        elif action == 'run':
            _run(root, folder, board, node, recipe, q.get('force') is True)
        else:
            raise ValueError('未知的画布操作')
        return board

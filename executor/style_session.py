"""Foreground-only, preview-bound consent for extracting a reusable visual method."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

import creation
import pipeline
from style_clone import clean_theme, _VIDEO

VERSION='145.1'
_current=None


def cleanup():
    # Only temporary directories we created in this specific short-lived worker.
    global _current
    if _current is not None:
        shutil.rmtree(_current, ignore_errors=True)
        _current=None


def _sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def _key(items):
    return hashlib.sha256(creation.bounded(items)).hexdigest()


def _file(path,limit):
    path=pipeline._safe(path)
    if not path.is_file() or not 0<path.stat().st_size<=limit:
        raise ValueError('分析预览不可用，请重新测量')
    return path


def _read(path):
    return json.loads(_file(path, 4*1024*1024).read_bytes())


def _write(path, value):
    from conductor import atomic
    atomic(pipeline._safe(path),value)


def _folder(base):
    base=pipeline._safe(base)
    base.mkdir(mode=0o700,parents=True,exist_ok=True)
    return base


@contextlib.contextmanager
def _single(path):
    # Two foreground taps must not submit the same work to an external model twice.
    with pipeline._safe(path).open('a+b') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('同一素材正在分析，请等待本次完成。') from None
        yield


def _clip(video,path,start,duration):
    import media
    media.ff('-ss',str(start),'-t',str(min(12,duration)),'-protocol_whitelist','file','-f','mov','-i',video,
             '-map','0:V:0','-an','-sn','-dn','-map_metadata','-1','-map_chapters','-1',
             '-vf',"fps=2,scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=854:480:(ow-iw)/2:(oh-ih)/2,setsar=1",
             '-c:v','libx264','-threads','2','-crf','25','-maxrate','2M','-bufsize','2M','-pix_fmt','yuv420p',path)
    _file(path,6_000_000)


def _redact(value, names):
    data=' '.join(str(value or '').split())
    for name in names:
        if name:data=data.replace(name,'…')
    data=re.sub(r'(?i)(?:(?:https?|file)://|(?:[/~]|[A-Z]:\\)|(?:Bearer|token|secret|api[_-]?key|sk-|xi-)[=:\s-]*)[^，。！？\s]+|[\w.+-]+@[\w.-]+|\d{7,}', '…',data)
    return data[:700]


def _open(folder,token):
    record=_read(folder/'local.json')
    if record.get('version')!=VERSION or record['token']!=token:
        raise ValueError('请重新测片以更新预览')
    files=record['assets']
    if not isinstance(files,dict) or not 2<=len(files)<=5:
        raise ValueError('网格图不足')
    # Read each image once and bind the exact bytes to the preview. No path input from UI.
    sheets=[]; clip=b''; paths=[]
    for name,sha in sorted(files.items()):
        video=name=='clip.mp4'
        if not video and not re.fullmatch(r'sheet-0[1-4]\.jpg',name):
            raise ValueError('无效预览文件')
        f=_file(folder/name,6_000_000)
        blob=f.read_bytes()
        if hashlib.sha256(blob).hexdigest()!=sha:
            raise ValueError('已预览的素材有变化，请重新测量和确认')
        if video:clip=blob
        elif blob.startswith(b'\xff\xd8\xff'):
            paths.append(str(f))
            sheets.append(blob)
        else:raise ValueError('无效网格图')
    if not 2<=len(sheets)<=4:raise ValueError('请重新生成网格图')
    return dict(token=token,theme=clean_theme(record['theme']),sheets=paths,bytes=sum(map(len,sheets)),
                clipBytes=len(clip),clipPath=str(folder/'clip.mp4') if clip else '',
                stats=record['stats'],excerpt=record['excerpt'],
                previewDigest=_key([token,files,record['excerpt']])),sheets,clip


def _measure(base,q):
    import style_probe
    global _current
    src=pipeline.workspace(q.get('path',''))
    if not src.is_file() or src.suffix.lower() not in _VIDEO or src.stat().st_size==0:
        raise ValueError('请选择一条本机 MP4、MOV 或 M4V 视频')
    sub=pipeline.workspace(q['subtitle']) if q.get('subtitle') else None
    if sub:
        if sub.suffix.lower() not in ('.srt','.vtt','.txt'):raise ValueError('请选择 SRT、VTT 或 TXT 字幕')
        _file(sub,2_000_000)
    start,end=q.get('start'),q.get('end')
    for value in (start,end):
        if value is not None and (type(value) not in (float,int) or not 0<=value<=86400):
            raise ValueError('请检查取样时间')
    if end is not None and end<=(start or 0):raise ValueError('结束时间须大于开始时间')
    want=q.get('includeClip') is True
    speech=q.get('transcribe') is True and not sub
    token=_key([VERSION,_sha(src),start,end,_sha(sub) if sub else '',speech,want])
    folder=pipeline._safe(base/token)
    with _single(base/(token+'.lock')):
        if folder.exists():
            try:
                cached=_open(folder,token)[0]
                if not (speech and not cached['excerpt']):return dict(cached,cached=True)
            except (KeyError,TypeError,ValueError,OSError):
                pass
        folder=_folder(folder)
        with tempfile.TemporaryDirectory(dir=base,prefix='.measuring-') as d:
            work=_current=Path(d)
            try:
                result=style_probe.measure(src,work,start=start,end=end,subtitle=sub,transcribe=speech)
                if want:_clip(src, work/'clip.mp4',start or 0,(end-(start or 0)) if end else 12)
                files={p.name:_sha(_file(p,6_000_000)) for p in work.glob('sheet-0[1-4].jpg')}
                if not 2<=len(files)<=4:raise ValueError('请用可播放视频生成至少两张网格图')
                if want:files['clip.mp4']=_sha(work/'clip.mp4')
                theme=clean_theme(result['theme'])
                excerpt=_redact(result.get('excerpt'),[src.name,src.stem,sub.name if sub else ''])
                record=dict(version=VERSION,token=token,theme=theme,stats=result['stats'],assets=files,excerpt=excerpt)
                # Only anonymized review materials survive the local probing session.
                for name in files: os.replace(work/name, pipeline._safe(folder/name))
                _write(folder/'local.json',record)
            finally:_current=None
        return dict(_open(folder,token)[0],cached=False)


def execute(root,q):
    root=pipeline.workspace(root)
    base=_folder(pipeline._safe(root/'Styles')/'Analysis')
    if q.get('action')=='measure':return _measure(base,q)
    settings=q.get('recipe') or {}
    if q.get('action')=='capability':
        if q.get('confirmed') is not True or settings.get('engine')!='api':
            raise ValueError('请先确认要检测的 API 与模型')
        import style_analyze
        return style_analyze.capability(root,settings,probe=q.get('probe') is True)
    token=q.get('token')
    if q.get('action')!='enhance' or not isinstance(token,str) or not re.fullmatch('[0-9a-f]{64}',token):
        raise ValueError('请先在本机测片')
    folder=pipeline._safe(base/token)
    with _single(base/(token+'.lock')):
        local,sheets,clip=_open(folder,token)
        def offline(note):return dict(theme=local['theme'],cached=False,fallback=True,note=note)
        provider=settings.get('engine')
        if q.get('confirmed') is not True or provider not in ('api','agy'):
            return offline('已采用本机测量，未发送任何图像或台词。')
        if q.get('previewDigest')!=local['previewDigest']:
            raise ValueError('预览版本已改变，请重新查看并授权')
        excerpt=local['excerpt'] if q.get('includeExcerpt') is True else ''
        clip=clip if q.get('includeClip') is True and provider=='agy' else b''
        ident=_key([local['previewDigest'],provider,settings.get('apiBase') if provider=='api' else '',
                    settings.get('model'),settings.get('effort'),bool(excerpt),bool(clip)])
        cache=pipeline._safe(folder/('enhanced-'+ident+'.json'))
        if cache.is_file():
            try:return dict(theme=clean_theme(_read(cache)),cached=True,note='已复用分析结果，未重复请求。')
            except (KeyError,OSError,ValueError,TypeError):pass
        import style_analyze
        try:
            import copy
            enriched=clean_theme(style_analyze.analyze(root,copy.deepcopy(local['theme']),sheets,settings,excerpt=excerpt,clip=clip or None))
            if enriched['id']!=local['theme']['id'] or enriched.get('schemaVersion')!=2:
                raise ValueError('不匹配')
        except Exception:
            return offline('增强未完成，已保留本机结果。请核对授权、模型能力及连接。没有自动重试。')
        try:_write(cache,enriched)
        except OSError:return dict(theme=enriched,cached=False,note='已完成一次增强，缓存写入失败。')
        return dict(theme=enriched,cached=False,note='已完成一次增强，请核对导演文法和试片。')

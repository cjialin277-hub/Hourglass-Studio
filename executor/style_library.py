"""One shared Styles directory. Only an explicit, reviewed CAS may replace a live pack."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

from conductor import atomic
from creation import COMPONENTS, LAYOUTS, LIMIT, TRACKS, digest
from pipeline import _safe, get, workspace
from style_clone import clean_theme

ACTIONS = ('collect', 'libraryInfo', 'export', 'compare', 'publish', 'rollback')
_LABELS = dict(code='代码动画', card='图解卡', video='视频', avatar='数字人',
               full_stage='全屏', split_left='左右', hero_data='数据', top_bottom='上下', media_overlay='底图叠层')
_ROLES = ('hook','data','comparison','mechanism','journey','sequence','idea','conclusion')


def _require(value, message='创作包已变化，请重新载入并对比'):
    if not value:
        raise ValueError(message)


def _dir(p):
    _safe(p).mkdir(mode=0o700, parents=True, exist_ok=True)
    return p


@contextmanager
def lock(styles):
    # Never hold this lock during video generation, and never take a production lock here.
    path = _safe(styles/'.revisions.lock')
    fd = os.open(path, os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _read(path, limit=LIMIT):
    _require(_safe(path).is_file() and path.stat().st_size <= limit)
    return json.loads(path.read_bytes())


def _pack(path, ident):
    theme = clean_theme(_read(path))
    _require(theme['id']==ident and theme.get('schemaVersion')==2, '请选择有效的共享创作包')
    return theme


def _put(path, theme):
    # Match the disk budget checked by Swift, including formatting.
    _require(len(json.dumps(theme, ensure_ascii=False, indent=2).encode())<=LIMIT,'创作包超过 512 KB')
    atomic(_safe(path), theme)


def copyable(styles,prior,theme):
    # A draft copied under a new ID can only retain exemplars already verified at collection.
    if not theme['exemplars'] or theme['exemplars']==prior.get('exemplars'):
        return True
    if prior.get('schemaVersion')!=2:return False
    path=_safe(styles/prior['id']/'draft.json')
    if not path.is_file():return False
    row=_read(path,LIMIT*2)
    return row.get('current')==digest(prior) and clean_theme(row['theme'])['exemplars']==theme['exemplars']


def record(root, film_id, index, plan, before, after, revoiced, hadVisualEdit):
    """Append one local observation, with no dialogue, source references or frame data."""
    pack = after.get('customTheme') or plan.get('customTheme') or {}
    event = dict(ts=time.time(), channelId=plan.get('channelId',''), styleId=pack.get('id',plan.get('styleId','')),
                 styleRevision=pack.get('revision',0), filmId=film_id, shotIndex=index,
                 beforeTrack=before.get('track',''), afterTrack=after.get('track',''),
                 beforeLayout=before.get('layoutMode',''), afterLayout=after.get('layoutMode',''),
                 revoiced=bool(revoiced), hadVisualEdit=bool(hadVisualEdit),
                 wasSubstituted=bool(before.get('substituted') or after.get('substituted')))
    p = _safe(_dir(workspace(root)/'Feedback')/'edit_events.jsonl')
    fd = os.open(p,os.O_APPEND|os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        os.write(fd,(json.dumps(event,ensure_ascii=False,separators=(',',':'))+'\n').encode())
    finally:
        os.close(fd)


def _hints(root, current):
    p = _safe(root/'Feedback/edit_events.jsonl')
    if not p.is_file():
        return []
    groups = defaultdict(set)
    with p.open('rb') as stream:
        # Limit history read per visit. Skip a partial first row and malformed tails.
        if p.stat().st_size>4_194_304:
            stream.seek(-4_194_304,2)
            stream.readline()
        for line in stream:
            if len(line)>4096:continue
            try:
                row=json.loads(line)
                if not (isinstance(row,dict) and row.get('wasSubstituted') is False and
                        row.get('styleId')==current['id'] and row.get('styleRevision')==current['revision']
                        and re.fullmatch('[a-f0-9]{32}',str(row.get('filmId','')))):continue
                for field,allowed in [('Track',TRACKS),('Layout',LAYOUTS)]:
                    a,b=row.get('before'+field),row.get('after'+field)
                    if a!=b and a in allowed and b in allowed:
                        groups[a,b].add(str(row['filmId']))
            except (ValueError,RecursionError):
                continue
    return [f'{len(ids)} 部作品把{_LABELS[a]}换成{_LABELS[b]}，可在草案中试试。'
            for (a,b),ids in groups.items() if len(ids)>=3]


def _film(root, film, index):
    _require(isinstance(film,str) and re.fullmatch('[a-f0-9]{32}',film) and type(index) is int and index>=0)
    row=get(root,film)
    _require(row.get('state')=='approved','仅可收藏已人工通过的成片')
    folder=_safe(Path(row['folder']))
    home=root/'Films'/film
    _require(folder==home or (folder.parent==home and re.fullmatch('rev-[a-f0-9]{32}',folder.name)))
    _require(str(folder/'film.mp4')==row.get('path') and _safe(folder/'film.mp4').is_file())
    shots=_read(folder/'clock.json',32*1024*1024)['shots']
    _require(index<len(shots),'请重新选择镜头')
    return shots[index]


def _example(root, q):
    if q.get('nodeId'):
        import canvas
        shot=canvas.exemplar(root,q.get('boardId'),q['nodeId'])
        source=[q['boardId'],q['nodeId']]
    else:
        shot=_film(root,q.get('id'),q.get('index'))
        source=[q['id']]
    _require(shot.get('substituted') is False,'故障替补或状态不明的镜头不可用作标杆')
    identity=hashlib.sha256(json.dumps(source).encode()).hexdigest()
    role=shot.get('role')
    if role not in _ROLES:role='idea'
    layout=shot.get('layoutMode') or 'full_stage'
    track=shot.get('track','card')
    _require(layout in LAYOUTS and track in TRACKS)
    item=dict(id='ex_'+uuid.uuid4().hex, role=role, layout=layout, approved=True, sourceFilmId=identity,
              summary=f'{_LABELS[track]} · {_LABELS[layout]}，按关键词依次揭示信息')
    if shot.get('component') in COMPONENTS:item['component']=shot['component']
    code=shot.get('code')
    if track=='code' and isinstance(code,str) and len(code)<=24000 and re.match(r'\s*export\s+function\s+createScene\b',code):
        item['code']=code
    return item


def _revisions(folder):
    rows={}
    for file in _safe(folder/'revisions').glob('rev-*.json'):
        m=re.fullmatch('rev-([0-9]{3,10}).json',file.name)
        if m and m[1]==f'{int(m[1]):03d}':
            rows[int(m[1])]=_safe(file)
    return rows


def _export(folder, pack):
    # Whitelist structured visual choices. Never copy free-form notes, code, IDs or filenames.
    lines=['# Oryn 创作说明',f'修订 {pack["revision"]}。只读导出，编辑本文不会改变生产。','',
           '## 视觉与运动',json.dumps(pack['palette']), '','## 构图与节奏']
    for section in ['layout','pacing','motion']:
        lines.extend(['```json',json.dumps(pack[section],ensure_ascii=False,indent=2),'```'])
    lines.extend(['','## 导演提示','先核对素材和数字，再按口播关键词揭示画面。固定文案、声线、轨道授权优先。'])
    for k,label in [('allowed16x9','横屏'),('allowed9x16','竖屏')]:
        lines.append(label+'可用版式为'+'、'.join(_LABELS[x] for x in pack['layout'][k])+'。相邻镜头更换版式。')
    pace=pack['pacing']
    lines.append('单镜建议 %.1f 至 %.1f 秒。同轨最多连续 %d 镜。'%(*pace['shotSecondsRange'],pace['maxConsecutiveSameTrack']))
    lines.append('轨道偏好为'+'、'.join('%s %.0f%%'%(_LABELS[k],v*100) for k,v in pace['trackMix'].items())+'。')
    for e in pack['exemplars']:
        role=e['role'] if e['role'] in _ROLES else '示例'
        lines.append(f'- {role} · {_LABELS[e["layout"]]} · {e.get("component","")}')
    lines.extend(['','为保护隐私，省略自由文本、代码和来源信息。'])
    p=_safe(folder/'SKILL.md')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        f=Path(tmp)/'SKILL.md'
        f.write_text('\n'.join(lines)+'\n')
        os.replace(f,p)
    return dict(path=str(p))


def _proof(folder, name, pack, aspect, slot):
    import style_preview, media, stage_webkit
    with tempfile.TemporaryDirectory(dir=folder) as d:
        d=Path(d)
        clips=[]
        for i,s in enumerate(style_preview.trial(pack,aspect,slot=slot,proof=True)):
            s.update(start=90*i,frames=90)
            media.cue_shot(s)
            stage_webkit.render(d/s['clip'],s,90,pack['baseWorld'],aspect,pack)
            clips.append("file '%s'\n"%s['clip'])
        playlist=d/'concat.txt'
        playlist.write_text(''.join(clips))
        path=folder/name
        media.ff('-f','concat','-safe','1','-i',playlist,'-c:v','copy','-an',path)
        media.visual(path,270,aspect=aspect)


def _sha(path):
    _require(_safe(path).is_file() and 0<path.stat().st_size<128*1024*1024)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _proofs(folder, current, proposed, aspect, base):
    from style_preview import EXERCISES
    titles=[s[0][0] for s in EXERCISES]
    directory=_dir(folder/('proof-'+uuid.uuid4().hex))
    try:
        names=[f'{i}-{side}.mp4' for i in range(3) for side in ('current','candidate')]
        with ThreadPoolExecutor(2) as pool:
            jobs=[pool.submit(_proof,directory,name,(current,proposed)[i%2],aspect,i//2) for i,name in enumerate(names)]
            for job in jobs:job.result()
        ticket=dict(base=base, current=digest(current), theme=proposed, directory=directory.name,
                    files={name:_sha(directory/name) for name in names})
        pairs=[dict(title=title,current=str(directory/names[i*2]),candidate=str(directory/names[i*2+1])) for i,title in enumerate(titles)]
        return ticket,dict(pairs=pairs,previewDigest=digest(ticket))
    except BaseException:
        _discard(directory)
        raise


def _discard(directory):
    # Only remove ephemeral clips created by this module. Do not recurse into other content.
    try:
        if not re.fullmatch('proof-[0-9a-f]{32}',directory.name):return
        for p in _safe(directory).iterdir():
            if re.fullmatch('[0-2]-(current|candidate)[.]mp4',p.name):_safe(p).unlink()
        directory.rmdir()
    except (ValueError,OSError):
        pass


def _activate(styles, folder, current, proposed):
    rev=current['revision']
    dest=_safe(_dir(folder/'revisions')/f'rev-{rev:03d}.json')
    if dest.exists():_require(_pack(dest,current['id'])==current)
    else:_put(dest,current)
    _put(styles/(current['id']+'.json'),proposed)
    for n,path in _revisions(folder).items():
        if n<=rev-5:path.unlink()
    for key in ['draft.json','comparison.json']:
        _safe(folder/key).unlink(missing_ok=True)


def execute(root,q):
    root=workspace(root)
    styles=_dir(root/'Styles')
    ident=q.get('styleId')
    _require(isinstance(ident,str) and re.fullmatch(r'style_[a-zA-Z0-9_-]{1,80}',ident),'无效的创作包')
    action=q['action']
    live=styles/(ident+'.json')
    def state():
        current=_pack(live,ident)
        draft=_safe(styles/ident/'draft.json')
        change=_read(draft,LIMIT*2) if draft.exists() else {}
        if change.get('current')==digest(current):
            proposal=clean_theme(change['theme'])
            _require(proposal['id']==ident and proposal['revision']==current['revision'])
            return current,proposal
        return current,current
    example=_example(root,q) if action=='collect' else None
    with lock(styles):
        current,proposal=state()
        folder=_dir(styles/ident)
        ticket=_safe(folder/'comparison.json')
        if action=='export':
            return _export(folder,current)
        if action=='collect':
            items=[e for e in proposal['exemplars'] if e['role']!=example['role']]
            proposal=clean_theme(dict(proposal,exemplars=(items+[example])[-8:]))
            atomic(_safe(folder/'draft.json'),dict(current=digest(current),theme=proposal))
        elif action=='compare':
            candidate=clean_theme(q.get('theme'))
            _require(candidate['id']==ident and candidate.get('revision')==current['revision'])
            _require(candidate['exemplars']==proposal['exemplars'],'请载入最新收藏草案再试片')
            _require(candidate!=current,'请先修改创作包或收藏标杆镜')
            candidate=clean_theme(dict(candidate,revision=current['revision']+1))
        elif action in ('rollback','publish'):
            _require(q.get('confirmed') is True,'请先确认修订')
            if action=='rollback':
                number=q.get('revision')
                _require(type(number) is int and number<current['revision'] and number in _revisions(folder))
                prior=_pack(_revisions(folder)[number],ident)
                _require(prior['revision']==number)
                candidate=clean_theme(dict(prior,revision=current['revision']+1))
            else:
                info=_read(ticket,LIMIT*2)
                _require(q.get('previewDigest')==digest(info) and info['current']==digest(current)
                         and info['base']==digest(proposal))
                _require(re.fullmatch('proof-[0-9a-f]{32}',info['directory']))
                names={f'{i}-{side}.mp4' for i in range(3) for side in ('current','candidate')}
                _require(set(info['files'])==names)
                for name,sha in info['files'].items():
                    _require(_sha(folder/info['directory']/name)==sha,'试片文件已变化，请重新对比')
                candidate=clean_theme(info['theme'])
                _require(candidate['id']==ident and candidate['revision']==current['revision']+1
                         and candidate['exemplars']==proposal['exemplars'])
            _activate(styles,folder,current,candidate)
            current=proposal=candidate
        if action!='compare':
            result=dict(theme=current,hints=_hints(root,current),
                        revisions=sorted((n for n in _revisions(folder) if n<current['revision']),reverse=True)[:5])
            if proposal!=current:result.update(draft=proposal)
            return result
    proof,result=_proofs(folder,current,candidate,q.get('aspect') or '16:9',digest(proposal))
    try:
        with lock(styles):
            _require((current,proposal)==state())
            atomic(ticket,proof)
            # Keep only two completed comparisons. Concurrent renders have no completion marker yet.
            try:
                marker=_safe(folder/proof['directory']/'.complete')
                marker.touch(mode=0o600,exist_ok=False)
                ready=[f for f in folder.glob('proof-*') if re.fullmatch('proof-[0-9a-f]{32}',f.name)
                       and f.name!=proof['directory'] and _safe(f/'.complete').is_file()]
                for old in sorted(ready,key=lambda f:f.stat().st_mtime_ns,reverse=True)[1:]:
                    _safe(old/'.complete').unlink()
                    _discard(old)
            except (OSError,ValueError):
                pass
    except BaseException:
        _discard(folder/proof['directory'])
        raise
    return result

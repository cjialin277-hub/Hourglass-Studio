"""One current, offline StageKit 3.0 WebKit process per shot. No network or Node."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from media import dimensions
import visual_facts

ROOT = Path(__file__).resolve().parent
HELPERS = ROOT.parent / 'Helpers' if ROOT.name == 'Resources' else ROOT.parent / 'tests'
WORLDS = ('apple_white_lab', 'editorial_paper', 'cinema_set', 'dark_cinema')


def render(out: Path, shot: dict, frames: int, world: str = 'apple_white_lab',
           aspect: str = '16:9', customTheme=None, *, backdropImage=None) -> None:
    """Stream full-size JPEGs to the same H.264 profile as the other tracks."""
    if type(frames) is not int or not 1 <= frames <= 36_000:
        raise ValueError('无效帧数')
    out = Path(out).resolve()
    line = str(shot.get('line') or '').strip()[:4096]
    title = str(shot.get('title') or line.split('，')[0] or shot.get('visual') or '本期观察').strip()[:96]
    seed = int(hashlib.sha256((title + line).encode()).hexdigest()[:8], 16)
    width, height = dimensions(aspect)
    job = dict(width=width, height=height, frames=frames, seed=seed, skin={'drift':[18,10]},
               title=title, lineText=line, board=int(shot.get('board',0))%3, visual=str(shot.get('visual') or '')[:1024],
               worldTheme=world if world in WORLDS else WORLDS[0], source=shot.get('code') or '')
    layouts = ('full_stage', 'split_left', 'top_bottom', 'hero_data', 'media_overlay')
    components = ('layered_cutaway', 'flow_journey', 'dual_compare', 'timeline_steps',
                  'metric_impact', 'concept_focus')
    if 'backdropImage' in shot:
        raise ValueError('底图不能引用文件或地址')
    if shot.get('layoutMode') or shot.get('component') or backdropImage is not None:
        layout = shot.get('layoutMode') or 'full_stage'
        component = shot.get('component') or 'concept_focus'
        if layout not in layouts or component not in components:
            raise ValueError('未知舞台版式或组件')
        motion = (customTheme or {}).get('motion') if isinstance(customTheme, dict) else None
        motion = motion if isinstance(motion, dict) else {}
        labels = shot.get('labels')
        # Recompute from the live line, including after revoice. Do not accept
        # numeric charts, scene kinds or comparative metadata from a saved job.
        auto=shot.get('explicitComponent') is not True
        job.update(layoutMode=layout, component=component,
                   explicitComponent=not auto,
                   observations=visual_facts.observations(line) if auto else [],
                   diagram=visual_facts.diagram(line) if auto else '',
                   labels=[v[:16] for v in labels[:5] if isinstance(v, str) and v.strip()]
                          if isinstance(labels, list) else [],
                   metric=str(shot.get('metric') or '')[:36],
                   focusIndex=shot.get('focusIndex') if type(shot.get('focusIndex')) is int else None,
                   trend=shot.get('trend') if shot.get('trend') in ('up','down') else None,
                   subjectFraction=shot.get('subjectFraction') if type(shot.get('subjectFraction')) in (int,float) else None,
                   easing=str(shot.get('easing') or motion.get('easing') or '')[:24],
                   enterStyle=str(shot.get('enterStyle') or motion.get('enterStyle') or 'rise_fade')[:24],
                   exitStyle=str(shot.get('exitStyle') or motion.get('exitStyle') or 'soft_settle')[:24])
    start = shot.get('start', 0)
    job.update(cues=[],start=start if type(start) is int else 0)
    for c in (shot['cues'][:3] if isinstance(shot.get('cues'), list) else []):
        if not isinstance(c,dict) or not isinstance(c.get('word'),str) or not c['word']:
            continue
        frame = c.get('frame')
        if type(frame) is not int:
            if type(c.get('progress')) not in (float,int) or not 0 <= c['progress'] <= 1:
                continue
            frame = job['start'] + round((frames-1)*c['progress'])
        local = max(0,min(frames-1,frame-job['start']))
        job['cues'].append(dict(word=c['word'][:24], frame=local+job['start'],
                                progress=local/max(1,frames-1),kind='callout'))
    if backdropImage is not None:
        if (job.get('layoutMode') != 'media_overlay' or not isinstance(backdropImage,bytes)
                or not backdropImage.startswith(b'\xff\xd8\xff') or len(backdropImage)>8*1024*1024):
            raise ValueError('仅叠层版式可传入受控 JPEG 底图')
        job['backdropImage'] = base64.b64encode(backdropImage).decode('ascii')
    if customTheme is not None:
        if not isinstance(customTheme, dict):
            raise ValueError('无效的复刻画风')
        if customTheme.get('baseWorld') in WORLDS:
            job['worldTheme'] = customTheme['baseWorld']
        # Reference paths, prompt text and measurement metadata never enter the scene.
        fields = {'palette': ('base', 'surfaceDark', 'ink', 'accent', 'aux', 'warn', 'mint'),
                  'typography': ('serifTitle', 'titleScale'), 'motion': ('drift', 'pulse')}
        job['customTheme'] = {group: {k:values[k] for k in keys if k in values}
                              for group,keys in fields.items()
                              if isinstance((values := customTheme.get(group)),dict)}
    if not isinstance(job['source'], str) or len(job['source'].encode()) > 262144:
        raise ValueError('无效单镜代码')
    ffmpeg = HELPERS/'ffmpeg'
    if not ffmpeg.is_file():
        ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    env = {k:os.environ[k] for k in ('PATH','LANG','HOME','CFFIXED_USER_HOME','TMPDIR','LC_ALL') if k in os.environ}
    # File-backed input and diagnostics avoid pipe backpressure between two workers.
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp)
        movie = root/'render.mp4'
        spec = root/'shot.json'
        spec.write_text(json.dumps(job, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        cmd = [ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-threads','2',
               '-f','mjpeg','-framerate','60','-i','pipe:0','-an','-vf','setsar=1',
               '-c:v','libx264','-threads','2','-preset','veryfast','-crf','17',
               '-pix_fmt','yuv420p','-video_track_timescale','60000',movie]
        with spec.open('rb') as data, (root/'errors').open('w+b') as log:
            source = subprocess.Popen([HELPERS/'oryn-stage-webkit'], cwd=root, env=env,
                                      stdin=data, stdout=subprocess.PIPE, stderr=log)
            encoder = None
            try:
                encoder = subprocess.Popen(cmd, cwd=root, env=env, stdin=source.stdout,
                                           stdout=subprocess.DEVNULL, stderr=log)
                source.stdout.close()
                status = source.wait(timeout=max(20, frames * .25))
                done = encoder.wait(timeout=12)
                if status or done or not movie.is_file() or movie.stat().st_size < 500:
                    log.seek(0)
                    note = log.read(640).decode('utf-8', errors='replace').strip()
                    raise ValueError(note or '本机绘制失败')
                os.replace(movie, out)
            finally:
                source.stdout.close()
                for proc in (source, encoder):
                    if proc is not None and proc.poll() is None:
                        proc.kill()
                        proc.wait()

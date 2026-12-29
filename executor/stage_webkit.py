"""One current, offline StageKit 2.2 WebKit process per shot. No network or Node."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from media import dimensions

ROOT = Path(__file__).resolve().parent
HELPERS = ROOT.parent / 'Helpers' if ROOT.name == 'Resources' else ROOT.parent / 'tests'
WORLDS = ('apple_white_lab', 'editorial_paper', 'cinema_set', 'dark_cinema')


def render(out: Path, shot: dict, frames: int, world: str = 'apple_white_lab',
           aspect: str = '16:9', customTheme=None) -> None:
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

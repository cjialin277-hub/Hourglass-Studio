"""Run the packaged worker on a new, fully synthetic 6-cut reference and an isolated library."""
import json,sys,time,hashlib,subprocess,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
import media,stage_webkit
root=box.root
src=box.base/'hold-secret-name.mp4'
sub=box.base/'sample.srt'
sub.write_text('1\n00:00:00,200 --> 00:00:01,800\n海风吹过，沿岸的风车转动。\n\n2\n00:00:02,100 --> 00:00:03,800\n海浪和天空。\n')
# Distinct frame events. Each shot has detail for registration and offline Vision.
colors=['0x173654','0xfad69b','0x22476f','0xebca97','0x1a304c','0xedbd75','0x3c7084']
inputs=[];filters=''
for i,color in enumerate(colors):
    inputs+=['-f','lavfi','-i',f'color=c={color}:s=640x360:r=20:d=1.5']
    filters+=f'[{i}:v]drawgrid=w=70:h=70:c=white@0.16:t=1,drawbox=x={80+i*38}:y=105:w=112:h=135:c=white@0.68:t=fill[v{i}];'
filters+=''.join(f'[v{i}]' for i in range(7))+'concat=n=7:v=1:a=0[v]'
media.ff(*inputs,'-f','lavfi','-i','sine=frequency=400:duration=10.5','-filter_complex',filters,'-map','[v]','-map','7:a','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac',src)
q=dict(op='styleAnalyze',action='measure',path=str(src),subtitle=str(sub),includeClip=True)
start=time.monotonic()
initial=box.job(**q)
seconds=round(time.monotonic()-start,3)
print('measured',seconds,flush=True)
assert not initial['cached'] and '海风' in initial['excerpt'] and src.name not in str(initial)
assert 0<initial['clipBytes']<=6_000_000
info=media.probe(initial['clipPath'])
assert len(info['streams'])==1
assert info['streams'][0]['height']==480 and info['streams'][0]['r_frame_rate']=='2/1'
assert 2<=len(initial['sheets'])<=4
for sheet in initial['sheets']:
    still=media.probe(sheet)['streams'][0]
    assert (still['width'],still['height'])==(1920,1080)
start=time.monotonic()
second=box.job(**q)
cacheSeconds=round(time.monotonic()-start,3)
assert second['cached'] and initial['token']==second['token'] and initial['previewDigest']==second['previewDigest']
local=box.job(op='styleAnalyze',action='enhance',token=initial['token'],confirmed=False,recipe=dict(engine='agy'))
assert local['theme']==initial['theme']
theme=box.job(op='styleClone',action='save',theme=local['theme'])
assert not any(x in str(theme) for x in [str(src),src.name,'海风','private/tmp','clip.mp4','apiKey'])
assert theme['schemaVersion']==2 and len(theme['palette'])==7 and theme['revision']==1
trial=box.job(op='styleClone',action='preview',theme=theme,topic='天边的晚霞。太阳接近地平线。光要经过更长的大气路径。',aspect='9:16')
assert trial['frames']==630 and len(trial['layouts'])==3 and trial['layouts'][1] not in (trial['layouts'][0],trial['layouts'][2])
verify=media.visual(trial['path'],630,audio=trial['audio'],aspect='9:16')
assert not (root/'VidMuse/Production/control/jobs.sqlite3').exists()
record=dict(seconds=seconds,cacheSeconds=cacheSeconds,theme=theme,stats=initial['stats'],sheets=initial['sheets'],clipSize=initial['clipBytes'],preview=trial,verify=verify)
(box.base/'report.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
print('PASS measure',seconds,'cached',cacheSeconds,'preview',verify,trial['layouts'],'local, voice',trial['audio'])

"""Black, white, dark, light. Real decode of every preview, local two-shot film and revision."""
import json,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
import media,providers
def style(action,**kwargs):
    return box.job(op='styleClone',action=action,**kwargs)
def luminance(hexstr):
    c=[int(hexstr[i:i+2],16)/255 for i in (1,3,5)]
    return .05+sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),c))
looks={}
for n,color in [('dark','0x142536'),('light','0xf6e5d1'),('black','black'),('white','white')]:
    src=box.asset(n,color,n in ('dark','light'))
    look=style('extract',paths=[src])
    assert look['thumbs'] and len(look['thumbs'])<=6
    for thumb in look['thumbs']:
        assert media.probe(Path(thumb))['streams'][0]['width']==320
    look['name']='深海蓝 · 微距实验室' if n=='dark' else n
    look=looks[n]=style('save',theme=look)
    light=[luminance(look['palette'][k]) for k in ('ink','base')]
    ratio=max(light)/min(light)
    assert ratio>=7
    preview=style('preview',theme=look)
    media.visual(Path(preview['path']),180)
    (box.base/(n+'.json')).write_text(json.dumps(dict(theme=look,preview=preview['path']),ensure_ascii=False))
    print('PASS preview',n,round(ratio,3),'180 frames',len(look['thumbs']),'thumbnails',flush=True)
assert len(style('list'))==4
theme=looks['dark']
recipe=dict(customTheme=dict(theme,unusedSecret='fixture-private'),engine='local',motionEngine='local',voice='Tingting')
item=dict(title='海底的光',shots=[dict(line='蓝光能穿透更深的海水。',track='card'),dict(line='红光却会被海水吸收。',visual='光波与海面',track='code')])
film=box.job(op='produce',recipe=recipe,topics=[item])
def verify(row):
    plan=json.loads((Path(row['folder'])/'clock.json').read_bytes())
    assert row['styleId']==theme['id']==plan['styleId']
    assert plan['customTheme']['palette']==theme['palette'] and plan['fallback']==0
    assert 'fixture-private' not in str(plan) and 'thumbs' not in plan['customTheme']
    media.visual(row['path'],plan['frames'],audio=True)
    print('PASS film',row['id'],plan['frames'],[s['track'] for s in plan['shots']])
    return plan
plan=verify(film)
changed=box.job(op='redo',id=film['id'],expectedPath=film['path'],index=1,track='card',
                recipe=dict(recipe,customTheme=looks['white']))
assert verify(changed)['customTheme']==plan['customTheme'] and changed['path']!=film['path']
with patch.object(providers,'_render_vm') as render:
    providers.cloud(item['shots'][1],dict(recipe,videoModel='demo',imageModel='demo'),box.base/'v.mp4',None,180)
    assert len(render.call_args_list)==2 and all(x.args[0]['prompt']==item['shots'][1]['visual']+' '+theme['videoPromptPrefix'] for x in render.call_args_list)
with patch.object(providers,'_generate',return_value={'code':'fixture'}) as model:
    providers._scene(item['shots'][1],dict(recipe,motionEngine='opencode'))
    assert theme['codeSceneHint'] in model.call_args.args[0]
print('PASS immutable film style on redo, card/code, VidMuse still/video and model prompts (stubbed)')
fake=box.base/'bin/opencode'
fake.write_text("""#!/usr/bin/python3 -IB
from pathlib import Path
import sys,json
prompt=sys.stdin.read()
path=Path(__file__).parent.parent/'prompt'
with path.open('x') as out:out.write(prompt)
print(json.dumps(dict(type='text',part=dict(text=json.dumps(dict(videoPromptPrefix='深海蓝冷光',codeSceneHint='细线与深色背景'))))))
""")
fake.chmod(0o700)
tuned=style('refine',theme=theme,recipe={'engine':'opencode','model':'fixture'})
prompt=(box.base/'prompt').read_text()
assert '深海蓝冷光' in tuned['videoPromptPrefix'] and str(box.base) not in prompt and 'dark.mp4' not in prompt
print('PASS refinement, one local CLI call, no original or filenames')

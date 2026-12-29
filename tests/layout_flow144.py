"""A real four-film run with the smallest valid overlay-first pack, no image service."""
import sys, json, hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
import media

pair=['media_overlay','full_stage']
theme=dict(schemaVersion=2,id='style_local_small',name='窄版式',videoPromptPrefix='dry',codeSceneHint='按句解释',baseWorld='editorial_paper',
           layout=dict(allowed9x16=pair,allowed16x9=pair),
           palette=dict(base='#FBF2DF',surfaceDark='#ADA587',ink='#132139',accent='#C34431',aux='#146773',
                        warn='#9A3700',mint='#007A60'))
saved=box.job(op='styleClone',action='save',theme=theme)
pool=[dict(title='第'+str(i)+'题',summary='两升装10元，三升装12元。大瓶每升更便宜。') for i in range(1,6)]
records=[]
for aspect in ('16:9','9:16'):
    recipe=dict(channelId='ch_'+aspect[0],engine='local',motionEngine='local',imageModel='',
                styleId=saved['id'],voice='Tingting',rate=240,world=saved['baseWorld'],aspect=aspect)
    topics=[dict(x,title=aspect[0]+'号样本'+x['title']) for x in pool]
    reply=box.job(op='automate',autoTarget=4,autoPullMonitor=False,topics=topics,recipe=recipe)
    assert reply['complete']==4 and len(reply['films'])==4 and not reply['skipped'],reply
    assert reply['reason']=='已达上限' and [x['title'] for x in reply['films']]==[x['title'] for x in topics[:4]]
    for item in reply['films']:
        path=Path(item['path'])
        clock=json.loads((path.parent/'clock.json').read_bytes())
        shots=clock['shots']
        assert item['state']=='awaiting_human' and item['fallback']==0 and len(shots)>=2
        assert all(s['layoutMode']!='media_overlay' and s['fallbackLayout']!='media_overlay' for s in shots)
        assert not list(path.parent.glob('overlay-*.jpg'))
        assert all({x['layoutMode'],x['fallbackLayout']}.isdisjoint({y['layoutMode'],y['fallbackLayout']}) for x,y in zip(shots,shots[1:]))
        media.ff('-xerror','-i',path,'-f','null','-')
        records.append(dict(aspect=aspect,title=item['title'],sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         resolution=clock['physical']['resolution'],layouts=[s['layoutMode'] for s in shots]))
    print('PASS',aspect,'4/4 overlay-first, no images, no skipped topics, all decoded',flush=True)
assert len(box.job(op='list'))==8
(box.base/'report.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))

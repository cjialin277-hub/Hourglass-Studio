"""Bridge 132 plist backup, reporting, actual offline writer input, lock and final movie."""
from pathlib import Path
import sys,json,plistlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
from test_locked_movie import CASES,profile
box=Sandbox(*sys.argv[1:])
import conductor,media
channel='ch_default'
config=profile(CASES[0],['card']*4)
template=config['templates'][0]
config['legacyProject']='tech'
(box.root/'ChannelRecipes.json').write_text(json.dumps(dict(schema=2,activeChannelId=channel,channels=[config])))
sources=[dict(kind='x.account',query='@lab',minutes=15,on=True),dict(kind='bilibili.search',query='科普',minutes=20)]
backup=box.base/'legacy.plist'
backup.write_bytes(plistlib.dumps({'Studio.3.tech.native':json.dumps(sources).encode(),
    'Studio.3.other.native':json.dumps([dict(kind='douyin.search',query='切勿串台')]).encode(),'misc':'unrelated'}))
for _ in range(2):
    snapshot=box.job(op='monitor',action='import132',channelId=channel,path=str(backup))
    assert {s['routeId'] for s in snapshot['sources']}=={'twitter.account','bilibili.search'}
    assert len(snapshot['sources'])==2 and not any(s['enabled'] for s in snapshot['sources'])
print('PASS scoped 132 backup, paused migration, idempotent')
def feedback(action,**q):
    return box.job(op='feedback',action=action,channelId=channel,**q)
csv='title,platform,views,hookRetention,copyId,completionRate\n芯片散热,X,8800,31,tech,70\n芯片材料,X,7400,28,tech,75\n风洞实验,X,1200,35,product,43\n液冷管路,X,950,46,product,33\n天文台,X,610,42,product,32'
assert feedback('import',text=csv,format='csv')['imported']==5
report=feedback('save',record=dict(title='芯片封装',platform='研究站',externalId='science',windowHours=24,
                                   views=8300,hookRetention=38,copyId='tech',completionRate=66))
insight=report['insights']
assert insight['count']==6 and '芯片' in insight['hotTerms'] and '18 字' in insight['writingGuidance']
assert len(insight['writingGuidance'])<=500
titles=['天空的光','芯片温度','钢材硬度']
recipe=dict(config['settings'],feedbackMode='auto',topicOrder='feedback_first',copyId=template['id'],copyTemplate=template,channelId=channel)
for settings,order,guidance in [({},[1,0,2],True),({'topicOrder':'fifo'},[0,1,2],True),
   ({'feedbackMode':'off'},[0,1,2],False),({'feedbackMode':'dashboard'},[0,1,2],False),({'channelId':'ch_other'},[0,1,2],False)]:
    r,t=conductor.prepare_topics(box.root,dict(recipe,**settings),titles)
    assert [x['title'] for x in t]==[titles[i] for i in order] and bool(r.get('writingGuidance'))==guidance
print('PASS six samples, deterministic ranking and FIFO, dashboard, off and second channel')
writer=box.base/'bin/opencode'
writer.write_text("""#!/usr/bin/python3 -IB
from pathlib import Path
import sys,json
dest=Path(__file__).parent.parent/'prompt'
dest.write_text(sys.stdin.read())
data={'title':'芯片温度','shots':[dict(track='card',line='众所周知'+s) for s in ['电流发热。','热量传递。','比较材料。','改善风道。']]}
print(json.dumps(dict(type='text',part=dict(text=json.dumps(data)))))
""")
writer.chmod(0o700)
batch=box.job(op='batch',count=1,topics=titles,recipe=recipe)
assert batch['complete']==1 and batch['films'][0]['title']==titles[1],batch
prompt=(box.base/'prompt').read_text()
assert '18 字' in prompt and '固定金句' in prompt and '8800' not in prompt
row=batch['films'][0]
clock=json.loads((Path(row['folder'])/'clock.json').read_bytes())
lines=[s['line'] for s in clock['shots']]
assert lines[0].startswith(template['fixedOpening']) and lines[-1].endswith(template['fixedClosing'])
assert '众所周知' not in ''.join(lines) and len(set(s['blockId'] for s in clock['shots']))==4
media.visual(row['path'],clock['frames'],audio=True)
print('PASS real packaged movie with 18-character guidance, fixed four-block structure, unmodified opening and ending, no forbidden word')

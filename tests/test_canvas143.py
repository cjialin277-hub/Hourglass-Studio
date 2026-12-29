"""Two independently rendered looks, one sequence, offline redo and verified collection."""
import hashlib
import json
import subprocess
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox

box=Sandbox(*sys.argv[1:])
root=box.root
import creation
import media
import canvas
import edit

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def rejected(run):
    try:
        run()
    except ValueError:
        return
    raise AssertionError('invalid edit or collection accepted')

def style(key,world):
    theme=dict(schemaVersion=2,id=key,name='画布测试',baseWorld=world,
               palette=dict(base='#F4F2FF',surfaceDark='#8899BB',ink='#888888',accent='#EE5871',
                            aux='#987654',warn='#CA3840',mint='#2FA192'),
               director=dict(videoPromptPrefix='soft studio',codeSceneHint='说明主体与过程'))
    return box.job(op='styleClone',action='save',theme=theme)

first=style('style_one','apple_white_lab')
second=style('style_two','editorial_paper')
recipe=dict(channelId='ch_a',styleId=first['id'],voice='Tingting',rate=225,engine='local')
other=dict(recipe,channelId='ch_b',styleId=second['id'])
for choices,expected in [(['split_left','top_bottom'],'top_bottom'),(['split_left','media_overlay'],'full_stage')]:
    theme=dict(schemaVersion=2,layout=dict(allowed9x16=choices))
    for selected in ('','split_left'):
        card=dict(line='先看大小，再看单价。',name='',prompt='',code='',board=1,aspect='9:16',layoutMode=selected)
        planned=canvas._stage_shot(card,120,theme)
        assert planned['layoutMode']==expected and theme['layout']['allowed9x16']==choices
board=box.job(op='canvas',action='create',name='混合画布')
bid=board['id']

def send(action,**kw):
    return box.job(op='canvas',action=action,boardId=bid,**kw)

def clock(row):
    return json.loads((Path(row['folder'])/'clock.json').read_bytes())

def redo(row,**kw):
    return box.job(op='redo',id=row['id'],index=0,expectedPath=row['path'],recipe=other,**kw)

code='export function createScene(kit,spec){return (frame,t,p)=>{kit.gear(0,0,.34,18,p*4)}}'
board['nodes']=[dict(id='a',kind='local_stage',name='总价',board=2,line='这杯水只要5元。',code=code),
                dict(id='b',kind='local_stage',name='水滴',board=1,line='水滴沿着杯壁滑落。'),
                dict(id='out',kind='sequence_out',name='实验影片',mode='auto')]
board['edges']=[dict(port='video',to='out',**{'from':i}) for i in ('a','b')]
board=send('save',board=board)
rejected(lambda: canvas.exemplar(root,bid,'a'))
board=send('run',nodeId='a',recipe=recipe)
a=board['nodes'][0]
assert a['state']=='ready',a['error']
assert a['renderedLook']['styleId']==first['id']
a['renderedLook']=dict(a['renderedLook'],styleId='style_forgery')
assert send('save',board=board)['nodes'][0]['renderedLook']['styleId']==first['id']
receipt=box.job(op='styleClone',action='collect',boardId=bid,nodeId='a',styleId=second['id'])
assert receipt['draft']['exemplars'][0]['code']==code and not receipt['theme']['exemplars']
stored=root/'Styles'/'style_one.json'
prev=stored.read_bytes()
stored.write_text(json.dumps(dict(json.loads(prev),revision=2,name='另一个修订')))
board=send('run',nodeId='b',recipe=other)
b=board['nodes'][1]
assert b['state']=='ready',b['error']
# Retry after the referenced sidecar is damaged must never relabel with the present channel.
side=root/'Canvas'/bid/'assets'/('look-'+b['renderedLook']['digest']+'.json')
data=side.read_bytes()
side.write_text(json.dumps(dict(json.loads(data),revision=99)))
rejected(lambda: canvas.exemplar(root,bid,'b'))
side.write_bytes(data)
out=send('run',nodeId='out',recipe=recipe)['nodes'][-1]
assert out['state']=='ready',out['error']
film=box.job(op='list')[0]
original=digest(film['path'])
plan=clock(film)
assert plan['styleId']=='builtin:mixed' and 'customTheme' not in plan
a,b=plan['shots']
assert a['board']==2 and a['code']==code and a['metric']=='5元'
for s,pack in zip((a,b),(first,second)):
    theme=s['customTheme']
    assert theme['id']==pack['id'] and theme['revision']==1 and theme['digest']==creation.digest(theme)
    assert s['cues'] and all(s['start']<=c['frame']<s['start']+s['frames'] for c in s['cues'])
broken=dict(a,customTheme=dict(a['customTheme'],revision=3))
rejected(lambda: edit._look(plan,broken,{}))
print('PASS per-node digest and revision, mixed composition, forged appearance ignored, damaged snapshots rejected')
stream=root/'Feedback'/'edit_events.jsonl'
rejected(lambda: edit.execute(root,dict(op='redo',id=film['id'],index=0,layoutMode='invalid')))
assert not stream.exists()
edited=redo(film,line='这杯水改为12元。')
p=clock(edited)
fresh=p['shots'][0]
assert all(a[k]==fresh[k] for k in ('component','layoutMode','board','code','customTheme','track'))
assert fresh['metric']=='12元' and '12元' in str(fresh['cues']) and '5元' not in str(fresh)
assert digest(film['path'])==original and p['fallback']==0
revised=redo(edited,layoutMode='top_bottom')
p=clock(revised)
fresh=p['shots'][0]
assert fresh['layoutMode']=='top_bottom' and fresh['component']==a['component'] and fresh['board']==2
assert fresh['customTheme']==a['customTheme']
assert digest(Path(edited['folder'])/'master.wav')==digest(Path(revised['folder'])/'master.wav')
events=[json.loads(line) for line in stream.read_bytes().splitlines()]
assert len(events)==2 and events[0]['revoiced'] and not events[0]['hadVisualEdit']
assert events[1]['hadVisualEdit'] and not events[1]['revoiced'] and events[1]['afterLayout']=='top_bottom'
assert all(e['styleId']=='style_one' and e['channelId']=='ch_a' and e['styleRevision']==1 for e in events)
assert not any(key in str(events) for key in ('12元','5元','Tingting','ch_b','createScene'))
verified=media.visual(revised['path'],p['frames'],audio=True)

# BUG-143-04. Use the same spoken line and decoded frame on every run.
# Comparing MP4 names or container hashes would also pass on a no-op render.
board=box.job(op='canvas',action='create',name='舞台构图')
bid=board['id']
folder=root/'Canvas'/bid
board['nodes']=[dict(id='water',kind='local_stage',line='海水蒸发变成水蒸气。',name='蒸发',
                     layoutMode='full_stage',component='concept_focus'),
                dict(id='joined',kind='sequence_out',name='蒸发原理')]
board['edges']=[{'from':'water','to':'joined','port':'video'}]
board=send('save',board=board)
for bad in [dict(layoutMode='media_overlay'),dict(component='invalid')]:
    rejected(lambda: canvas._fields(dict(board['nodes'][0],**bad)))

def stage_pixels(node):
    assert node['state']=='ready',node['error']
    data=subprocess.check_output([box.helpers/'ffmpeg','-v','error','-xerror','-nostdin','-ss','0.7',
        '-i',folder/node['assetPath'],'-map','0:v','-frames:v','1','-pix_fmt','yuv420p','-f','rawvideo','-'])
    assert len(data)==1920*1080*3//2
    return hashlib.sha256(data).hexdigest()

board=send('run',nodeId='water',recipe=recipe)
water=board['nodes'][0]
pixels=[stage_pixels(water)]
wav=digest(folder/water['audioPath'])
board=send('run',nodeId='joined',recipe=recipe)
joined=board['nodes'][1]
assert joined['state']=='ready',joined
board['nodes'][0]['board']=2
board=send('save',board=board)
assert board['nodes'][0]['state']=='ready' and board['nodes'][0]['assetPath']==water['assetPath']
assert board['nodes'][1]['state']=='ready' and board['nodes'][1]['filmId']==joined['filmId']
for key,value in [('component','layered_cutaway'),('layoutMode','split_left')]:
    board['nodes'][0][key]=value
    board=send('save',board=board)
    assert [x['state'] for x in board['nodes']]==['idle','idle']
    assert board['nodes'][0]['audioPath']==water['audioPath']
    board=send('run',nodeId='water',recipe=recipe)
    node=board['nodes'][0]
    pixels.append(stage_pixels(node))
    assert digest(folder/node['audioPath'])==wav
    actual=canvas.exemplar(root,bid,'water')
    assert actual[key]==value and actual['explicitComponent']
assert len(set(pixels))==3,pixels
board=send('run',nodeId='joined',recipe=recipe)
assembled=box.job(op='get',id=board['nodes'][1]['filmId'])
plan=clock(assembled)['shots'][0]
assert plan['layoutMode']=='split_left' and plan['component']=='layered_cutaway'
assert plan['explicitComponent'] and plan['board']==2
print('PASS v2 stale legacy board preserved stage and film, 3 distinct YUV frames for diagram and layout, same WAV',pixels)

# Built-in portrait stages still use the legacy board. Their exported exemplar
# must not fall back to the horizontal sequence layout.
board['nodes'].append(dict(id='tall',kind='local_stage',line='先量好水温，然后盖上盖子。',aspect='9:16'))
board=send('save',board=board)
plain=dict(voice='Tingting',rate=225,engine='local',world='apple_white_lab',aspect='9:16')
board=send('run',nodeId='tall',recipe=plain)
tall=board['nodes'][-1]
assert tall['state']=='ready',tall['error']
portrait=canvas.exemplar(root,bid,'tall')
assert portrait['layoutMode'] in ('full_stage','hero_data','top_bottom')
board['nodes'][-1]['board']=2
board=send('save',board=board)
assert board['nodes'][-1]['state']=='idle' and board['nodes'][-1]['audioPath']==tall['audioPath']
assert board['nodes'][1]['state']=='ready'
print('PASS built-in portrait exemplar, legacy board remains active',portrait['layoutMode'])
(box.base/'report.json').write_text(json.dumps(dict(events=events,physical=verified,styles=[s['styleId'] for s in p['shots']],
    stage=dict(yuv420pAt700ms=pixels,wav=wav,layout=plan['layoutMode'],component=plan['component'],
               portraitExemplar=portrait['layoutMode']),
    first=original,last=digest(revised['path'])),ensure_ascii=False,indent=2))
print('PASS changed speech and 5→12 label, cues, original code, explicit layout, exact master, append only after commit',verified)

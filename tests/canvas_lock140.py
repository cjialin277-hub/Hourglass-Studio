"""BUG-139-05. Packaged local stages, assembly, native voice revisions and clock snapshots."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess as sp
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box = Sandbox(*sys.argv[1:])
import edit

template = dict(locked=True, fixedOpening='锁定开场。', fixedClosing='锁定收尾。', forbiddenWords=['插播广告'])
recipe = dict(engine='local', tts='local', voice='Tingting', rate=230, channelId='ch_default',
              copyTemplate=template, world='apple_white_lab')
board = box.job(op='canvas', action='create', name='自由画布测试')
lines = ['齿轮缓慢转动。', '电流接通信号。']
board['nodes'] = [dict(kind='local_stage', id='take'+str(i), line=line, name='镜头'+str(i),
                       board=i, voice=recipe['voice'], rate=recipe['rate'], tts='local')
                  for i, line in enumerate(lines)]
board['edges'] = [{'from':node['id'], 'to':'out', 'port':'video'} for node in board['nodes']]
board['nodes'].append(dict(kind='sequence_out', id='out', name='画布双镜', mode='auto'))

def send(action, **args):
    return box.job(op='canvas', boardId=board['id'], action=action, recipe=recipe, **args)

send('save', board=board)
built = send('runAll')
assert all(n['state']=='ready' for n in built['nodes'][:-1]), built
output = send('run', nodeId='out')['nodes'][-1]
assert output['state']=='ready' and not output['assetPath'] and output['filmId'], output
original = box.job(op='get', id=output['filmId'])
assert original['state']=='awaiting_human' and original['canvasBoardId']==board['id']

def clock(row):
    return json.loads((Path(row['folder'])/'clock.json').read_bytes())

def digests(row):
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in Path(row['folder']).iterdir() if p.is_file()}

first = clock(original)
assert [s['line'] for s in first['shots']]==lines
print('Initial canvas clock:', first['copyRules'], 'lines:', lines)
legacy = dict(first, copyRules=deepcopy(template), shots=deepcopy(first['shots']))
for i in (0, 1):
    assert edit._change_line(legacy, i, '自由画布的新台词。')
assert not legacy['copyRules'].get('locked')
assert not first['copyRules'].get('fixedOpening') and not first['copyRules'].get('fixedClosing')
assert first['copyRules']['forbiddenWords']==template['forbiddenWords']
print('PASS no phantom locks in new film. Build 139 clock accepts edits at both ends')

def reject(plan, i, line, reason):
    try:
        edit._change_line(deepcopy(plan), i, line)
    except ValueError as e:
        assert reason in str(e), e
    else:
        raise AssertionError('Missing '+reason)

for plan in (first, legacy):
    reject(plan, 0, '禁止插播广告。', '禁用词')
for canvas in (True, False):
    plan = dict(copyRules=template, shots=[dict(line='锁定开场。开始。'), dict(line='结束。锁定收尾。')])
    if canvas:
        plan['canvasBoardId']=board['id']
    reject(plan, 0, '改写。', '开场句')
    reject(plan, 1, '改写。', '收尾句')
    assert edit._change_line(plan, 0, '锁定开场。改写。')
    assert edit._change_line(plan, 1, '改写。锁定收尾。')
    if canvas:
        plan['shots'][0]['line']='自定义。'
        assert edit._change_line(plan, 0, '自由台词。')
        reject(plan, 1, '删掉收尾。', '收尾句')
print('PASS forbidden words, genuine opener and closer in regular and canvas clocks, one-sided locks')

current = original
for i, new in enumerate(['齿轮在加速旋转。','电流通过导线传递信号。']):
    before = digests(current)
    updated = box.job(op='redo', id=current['id'], expectedPath=current['path'], index=i,
                      track='card', line=new, recipe=recipe)
    after = digests(updated)
    assert before==digests(current)
    assert before['master.wav']!=after['master.wav'] and before['voice-%03d.wav'%i]!=after['voice-%03d.wav'%i]
    for name in ('voice-%03d.wav'%(1-i), 'clip-%03d.mp4'%(1-i)):
        assert before[name]==after[name]
    plan = clock(updated)
    lines[i]=new
    assert [s['line'] for s in plan['shots']]==lines
    assert plan['edit']['revoiced'] and plan['edit']['index']==i
    assert plan['copyRules']==first['copyRules'] and plan['voice']==recipe['voice']
    assert updated['state']=='awaiting_human' and updated['id']==original['id']
    assert Path(updated['path']).parent.name.startswith('rev-')
    sp.run([box.helpers/'ffmpeg','-v','error','-xerror','-i',updated['path'],'-f','null','-'],env=box.env,check=True)
    print('PASS real local revoice and full A/V decode, immutable prior take, shot',i+1,plan['physical'])
    current=updated
assert box.job(op='list')==[current]
print('PASS both revisions retain one awaiting_human film. Native preview fixture:',current['id'])

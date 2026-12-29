"""Real offline assets and movie. Only VidMuse CLI and its HTTP bytes are synthetic.
Pass absolute preview app and a fresh scratch directory. Never contact a live provider."""
import sys,os,subprocess as sp,json,sqlite3,hashlib,shutil
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
from test_jianying import inspect
box=Sandbox(*sys.argv[1:])
import media,stage_webkit,conductor,pipeline,providers,canvas
from test_jianying import digest
root=box.root
recipe=dict(engine='local',channelId='ch_default',voice='Tingting',rate=215,tts='local',world='apple_white_lab')
names=['机械星 · 环环','算力星 · 方舟']
images=[];movies=[]
for i,(name,cue,world) in enumerate(zip(names,['机械齿轮','数据服务器'],['editorial_paper','dark_cinema'])):
    video=box.base/f'role{i}.mp4'
    shot=dict(title=name,visual=cue,line=['能量如何传递？','信息如何流动？'][i])
    stage_webkit.render(video,dict(shot,code=conductor.local_code(shot)),120,world)
    media.visual(video,120)
    image=video.with_suffix('.jpg')
    media.ff('-ss','1.4','-i',video,'-frames:v',1,'-q:v','2',image)
    images.append(image);movies.append(video)
print('PASS two local original character-card fixtures')
fixture=box.base/'bin/vidmuse'
fixture.write_text("""#!/usr/bin/python3 -IB
from pathlib import Path
import sys,json
f=Path(__file__).resolve().parents[1]
if sys.argv[2]=='run':
    params=json.loads(sys.argv[sys.argv.index('--param')+1])
    with (f/'calls').open('a') as log:log.write(json.dumps(params)+'\\n')
    if (f/'refuse').exists():
        print(json.dumps({'status':'failed'}));sys.exit()
    print(json.dumps(dict(task_id='demo-'+params['generation_type'])))
else:
    assert sys.argv[2]=='result'
    print(json.dumps(dict(task_id=sys.argv[3],status='success',output='https://mock.vidmuse.ai/'+sys.argv[3])))
""")
fixture.chmod(0o700)
box.env['ORYN_PROVIDER_FIXTURE']=str(fixture)
os.environ.update(box.env)
def calls():
    return [json.loads(x) for x in (box.base/'calls').read_text().splitlines()]
def offline(url,*a,**kw):
    assert url.startswith('https://mock.vidmuse.ai/demo-') and kw['media']
    asset=images[0] if url.endswith('_image') else movies[int(url.endswith('reference_to_video'))]
    return 200,asset.read_bytes()
def save(board):
    return canvas.execute(root,dict(op='canvas',action='save',board=board,boardId=board['id']))
def request(action,**data):
    return canvas.execute(root,dict(op='canvas',boardId=board_id,action=action,recipe=recipe,**data))
def node(key,kind,x,y,name,**kw):
    return dict(id=key,kind=kind,x=x,y=y,name=name,**kw)
def edge(a,b,port):return {'from':a,'to':b,'port':port}
def card(key):
    return next(n for n in board['nodes'] if n['id']==key)
board=box.job(op='canvas',action='create',name='双星实验室 · 能量与信号')
board_id=board['id'];folder=root/'Canvas'/board_id
board.update(nodes=[
  node('ring','character',50,44,'环环',anchor='铜色齿轮与环形轨道'),
  node('chip','character',50,284,'方舟',anchor='蓝色服务器与指示灯'),
  node('one','script_shot',50,524,'转动',shot='01',prompt='环环转动，镜头推近',line='转动带来能量。',duration=2),
  node('two','script_shot',50,764,'点亮',shot='02',prompt='方舟亮起，轨道上出现信号',line='电路传递信号。',duration=2),
  node('still','vidmuse_image',345,90,'环环的首帧',model='demo-image',aspect='16:9'),
  node('move','vidmuse_video',644,90,'首尾过渡',model='demo-video',mode='first_last_frame',duration=2,aspect='16:9'),
  node('both','vidmuse_video',644,347,'双角色同框',model='demo-video',mode='reference_to_video',referenceFormat='elements',duration=2,aspect='16:9'),
  node('voice','local_stage',644,610,'旁白与白棚',tts='local',voice='Tingting',rate=210,line='齿轮转动带来能量，电路让它成为信号。',board=1),
  node('final','sequence_out',967,260,'双星实验室',mode='auto',aspect='16:9')
],edges=[
  edge('ring','still','image'),edge('one','still','script'),
  edge('one','move','script'),edge('still','move','image'),edge('chip','move','image'),
  edge('two','both','script'),edge('ring','both','image'),edge('chip','both','image'),
  edge('move','final','video'),edge('both','final','video'),edge('voice','final','audio')])
board=save(board)
for key,img in zip(['ring','chip'],images):
    board=box.job(op='canvas',action='import',boardId=board_id,nodeId=key,path=str(img))
    assert card(key)['state']=='ready',card(key)
bad=dict(board,edges=board['edges']+[edge('still','ring','image')])
try:save(bad)
except ValueError as exc:print('PASS cycle rejected',str(exc))
else:raise AssertionError('cycle accepted')
assert request('load')['edges']==board['edges']
with patch.object(providers,'_http',side_effect=offline):
    # Exercise the transport, including a terminal delivery failure with no resubmit.
    for mode,refs,api in [('text_to_video',[], 'text_to_video'),('image_to_video',images[:1],'image_to_video'),('reference_to_video',images,'reference_to_video')]:
        providers.canvas_media(dict(kind='vidmuse_video',model='demo-video',mode=mode,duration=2), '测试画面', refs,box.base/(mode+'.mp4'),dict(recipe,customTheme={'videoPromptPrefix':'低角度'}))
        param=calls()[-1]
        assert param['generation_type']==api and param['prompt'].startswith('低角度')
        assert param.get('image_urls',[])==list(map(str,refs))
    for n,api in enumerate(['text_to_image','image_to_image','images_to_image']):
        providers.canvas_media(dict(kind='vidmuse_image',model='demo-image'),'测试图像',images[:n],box.base/(api+'.jpg'),recipe)
        assert calls()[-1]['generation_type']==api
    start=len(calls())
    with patch.object(providers,'_http',side_effect=OSError('offline')),patch.object(providers.time,'sleep'):
        try:providers.canvas_media(dict(kind='vidmuse_image',model='demo-image'),'模拟过期交付',[],box.base/'missing.jpg',recipe)
        except providers.DeliveryError:pass
        else:raise AssertionError('delivery accepted')
    assert len(calls())==start+1
    print('PASS all image modes, text/image/reference video, 1 submission on CDN failure')
    (box.base/'refuse').touch()
    board=request('run',nodeId='still')
    assert card('still')['state']=='failed' and len(calls())==start+4,(card('still'),calls())
    (box.base/'refuse').unlink()
    with pipeline.exclusive(root):
        board=request('run',nodeId='still')
        assert card('still')['state']=='ready' and len(calls())==start+5,card('still')
        board=request('runAll')
    for n in board['nodes']:
        if n['kind']!='sequence_out':assert n['state']=='ready',n
    assert card('final')['state']=='idle' and not pipeline.list_jobs(root)
    payloads={p['generation_type']:p for p in calls()[start+4:]}
    vf=payloads['images_to_video'];refs=payloads['reference_to_video']
    assert len(vf['image_urls'])==2 and Path(vf['image_urls'][0])==folder/card('still')['assetPath']
    assert Path(vf['image_urls'][1])==folder/card('chip')['assetPath']
    assert len(refs['elements'])==2 and all(x in refs['prompt'] for x in ('铜色','蓝色'))
    print('PASS independent board during batch, clean retry, ordered first and last frame, two referenced characters')
    before=len(calls())
    board=box.job(op='canvas',boardId=board_id,action='run',nodeId='final',recipe=recipe)
    assert card('final')['state']=='ready' and len(calls())==before,card('final')
    row=box.job(op='get',id=card('final')['filmId'])
    assert row['state']=='awaiting_human'
    plan=json.loads((Path(row['folder'])/'clock.json').read_bytes())
    media.visual(row['path'],plan['frames'],audio=True)
    assert len(plan['shots'])==2
    sp.run([box.helpers/'ffmpeg','-v','error','-xerror','-i',row['path'],'-f','null','-'],env=box.env,check=True)
    assert not [p for p in root.rglob('*') if '.ack-v1' in p.name or 'cloud_receipts' in p.name]
    db=root/'VidMuse/Production/control/jobs.sqlite3'
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as conn:
        assert conn.execute("select name from sqlite_master where type='table'").fetchall()==[('films',)]
        assert conn.execute("select count(*) from films").fetchone()==(1,)
    print('PASS one film, awaiting_human, full decode and no other workflow tables')
    dest=box.base/'export';dest.mkdir()
    draft=Path(box.job(op='jianying',id=row['id'],expectedPath=row['path'],directory=str(dest))['path'])
    inspect(draft,row)
    moved=draft.rename(box.base/'Moved')
    box.job(op='relink',directory=str(moved))
    report=inspect(moved,row)
    (box.base/'report.json').write_text(json.dumps(dict(physical=plan['physical'],board=board_id,film=row['id'],duration=row['duration'],draft=report,sha256=digest(Path(row['path']))),ensure_ascii=False,indent=2))
    print('PASS Jianying tracks, captions, full media and relink in new directory')

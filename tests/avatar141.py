"""G2 offline integration. python3 -IBu tests/avatar141.py APP NEW_DIR [SWIFT_PRESENTER_ROOT]
Use --source as the final argument for a worktree run with APP's bundled native Helpers.
"""
from pathlib import Path
from unittest.mock import patch
import json
import os
import sys
import wave

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from sandbox21 import Sandbox
from test_jianying import inspect,digest

source=sys.argv[-1]=='--source'
if source:sys.argv.pop()
if not __debug__ or len(sys.argv) not in (3,4):
    raise SystemExit(__doc__)
assert Path(sys.argv[2]).resolve().is_relative_to('/private/tmp')
box=Sandbox(*sys.argv[1:3])
base,root=box.base,box.root
os.environ['ORYN_TEST_LOOPBACK']='1'
if source:sys.path.insert(0,str(HERE.parent/'executor'))
import media,conductor,providers,pipeline,canvas,stage_webkit,canvas_sequence,eleven_oauth,edit,production,jianying
if source:stage_webkit.HELPERS=box.helpers
search_path=list(sys.path)
from test_eleven141 import Loopback,VOICE,V4,CDN
sys.path[:]=search_path # Keep lazy imports in the selected executor tree.
if not source:
    assert all(Path(m.__file__).parent==box.resources for m in
               (providers,canvas,canvas_sequence,eleven_oauth,stage_webkit,edit,production,jianying,conductor))
print('G2 executors',Path(canvas.__file__).parent)

def node(key,kind,x,y,name,**kw):
    return dict(id=key,kind=kind,x=x,y=y,name=name,**kw)

def edge(a,b,port):return {'from':a,'to':b,'port':port}

def read(path):return json.loads(path.read_bytes())

def wav(path):
    with wave.open(str(path),'rb') as f:
        assert (f.getframerate(),f.getnchannels(),f.getsampwidth())==(48000,1,2)
        pcm=f.readframes(f.getnframes())
        assert any(pcm)
        return pcm

def jpeg(file):
    assert file.is_file() and not file.is_symlink() and file.stat().st_size<=8*1024**2
    raw=file.read_bytes()
    assert raw.startswith(b'\xff\xd8\xff') and b'\xff\xc0' in raw and b'\xff\xc2' not in raw
    stream=media.probe(file)['streams'][0]
    assert max(stream['width'],stream['height'])<=2048 and 'a' not in stream['pix_fmt']

def presenters(service):
    out=[]
    if len(sys.argv)==4:
        home=Path(sys.argv[3]).resolve()
        assert home.is_relative_to('/private/tmp')
        mapping=read(home/'presenter-map.json')
        for kind in ('png','webp'):
            image=Path(mapping[kind])
            assert image.resolve().parent==home/'Presenters'
            jpeg(image)
            recipe=service.recipe(presenter=str(image),avatarModel='heygen-avatar6')
            topics=[dict(title='已固化 '+kind,shots=[dict(track='avatar',line='这是固化后的主持人。')])]
            batch=conductor.execute(root,dict(op='batch',count=1,topics=topics,recipe=recipe))
            assert batch['complete']==1,batch['summary']
            row=batch['films'][0]
            assert row['fallback']==0 and row['state']=='awaiting_human'
            assert service.uploads['image/jpeg']==image.read_bytes()
            out.append(dict(kind=kind,host=digest(image),film=digest(Path(row['path']))))
            print('PASS channel batch',kind,'persisted JPEG + real mux',row['path'])
    else:
        print('Swift presenter map not supplied. Only canvas and legacy inputs tested.')
    return out


class Board:
    def __init__(self,s):
        self.s=s
        self.recipe=s.recipe(avatarModel='eleven_lipsync_v1',channelId='ch_default',world='apple_white_lab')
        self.recipe['copyTemplate']=dict(locked=True,fixedOpening='光从哪里来？',forbiddenWords=['插播广告'])
        self.key='board_avatar141'
        self.folder=root/'Canvas'/self.key
        self.do('create',name='数字人工作室 · 光的旅程')
        speech=dict(tts='eleven',voice=VOICE,voiceModel=V4)
        self.board.update(zoom=.70,panX=20,panY=24,nodes=[
            node('host','avatar',576,225,'数字人 · 开场',avatarModel='heygen-avatar6-turbo',prompt='目光平视',**speech),
            node('face','character',0,4,'主持人参考',anchor='浅蓝色光线'),
            node('words','script_shot',0,226,'开场分镜',line='光从哪里来？',prompt='从远处推近',duration=1),
            node('still','vidmuse_image',288,4,'第一束光',model='demo-image',prompt='一道光'),
            node('scene','vidmuse_video',576,4,'镜头 · 光谱',model='demo-video',mode='image_to_video',
                 duration=1,prompt='光线缓慢散开',line='棱镜将白光分散为彩虹。'),
            node('stage','local_stage',288,448,'白棚 · 光线',line='光沿直线前行。',board=1,**speech),
            node('echo','avatar',576,448,'数字人 · 同声',prompt='点头',**speech),
            node('final','sequence_out',867,220,'光的旅程 · 合片',mode='auto')],edges=[
            edge('face','host','image'),edge('words','host','script'),
            edge('face','still','image'),edge('still','scene','image'),edge('stage','echo','audio'),
            *[edge(key,'final','video') for key in ('host','scene','stage','echo')]])
        self.save()
        self.do('import',nodeId='face',path=str(base/'face.png'))
        assert self.card('face')['state']=='ready'
        for bad in (edge('still','host','image'),edge('scene','host','audio'),edge('host','echo','audio')):
            try:
                canvas.execute(root,dict(action='save',board=dict(self.board,edges=self.board['edges']+[bad])))
            except ValueError:pass
            else:raise AssertionError(bad)

    def do(self,action,**kw):
        self.board=conductor.execute(root,dict(op='canvas',action=action,boardId=self.key,recipe=self.recipe,**kw))
    def save(self):self.do('save',board=self.board)
    def card(self,key):return next(n for n in self.board['nodes'] if n['id']==key)
    def run(self,key,state='ready',**kw):
        self.do('run',nodeId=key,**kw)
        n=self.card(key)
        assert n['state']==state,n
        return n
    def tts(self):return len(self.s.args('creative_generate_speech'))

    def avatars(self):
        start=self.tts()
        def unavailable(recipe,out,voice,seconds):
            saved=read(self.folder/'board.json')
            host=next(n for n in saved['nodes'] if n['id']=='host')
            assert host['state']=='running' and self.folder/host['audioPath']==voice
            wav(voice)
            raise RuntimeError('synthetic transient failure')
        with patch.object(providers,'_avatar',side_effect=unavailable) as attempt:
            failed=self.run('host','failed')
            assert attempt.call_count==3,attempt.call_count
        previous=failed['audioPath']
        sound=digest(self.folder/previous)
        self.do('recover')
        host=self.run('host',force=True)
        assert host['audioPath']==previous and digest(self.folder/previous)==sound
        assert self.tts()==start+1
        result=self.s.args('creative_generate_video')[-1]
        assert result['model_id']=='heygen-avatar6-turbo' and all(w in result['prompt'] for w in ('目光平视','从远处推近'))
        assert self.s.args('creative_generate_speech')[-1]['prompt']=='光从哪里来？'
        assert self.s.uploads['image/jpeg'].startswith(b'\xff\xd8\xff')
        self.original_face=self.s.uploads['image/jpeg']
        print('PASS saved WAV before 3 video failures, retry + reload, 1 TTS total, PNG, script, model override')
        stage=self.run('stage')
        assert self.tts()==start+2
        self.recipe['presenter']=str(base/'face.webp')
        echo=self.run('echo')
        assert self.tts()==start+2 and echo['audioPath']==stage['audioPath']
        assert (self.folder/echo['audioPath']).read_bytes()==self.s.uploads['audio/wav']
        assert self.s.args('creative_generate_video')[-1]['model_id']=='eleven_lipsync_v1'
        assert self.s.uploads['image/jpeg'].startswith(b'\xff\xd8\xff')
        self.fallback_face=self.s.uploads['image/jpeg']
        (base/'face.webp').unlink()  # Discard only this script's temporary legacy fixture.
        print('PASS local StageKit 2.2 → audio → avatar, no second TTS, WebP fallback & inherited model')
        return previous

    def revoice(self,row,plan):
        original=Path(row['folder'])
        checksum=digest(Path(row['path']))
        before=plan['shots'][0]
        assert before['avatarAsset']==self.card('face')['assetPath']
        assert before['voiceSettings']['voiceModel']==V4
        recipe=dict(self.recipe,channelId='ch_elsewhere',avatarModel='wrong-avatar',
                    tts='local',voice='wrong-voice',voiceModel='wrong-model')
        recipe.pop('presenter')
        redo=dict(op='redo',id=row['id'],expectedPath=row['path'],index=0,recipe=recipe)
        purchased=self.tts(),len(self.s.args('creative_generate_video'))
        try:
            conductor.execute(root,dict(redo,line='我试图移除原片开头。'))
        except ValueError as error:assert '开场' in str(error)
        else:raise AssertionError('lost opening lock')
        assert purchased==(self.tts(),len(self.s.args('creative_generate_video')))
        line='光从哪里来？修改后的答案是太阳。'
        changed=conductor.execute(root,dict(redo,line=line))
        target=Path(changed['folder'])
        assert target!=original and not changed['fallback'] and changed['state']=='awaiting_human'
        assert digest(Path(row['path']))==checksum
        assert (self.tts(),len(self.s.args('creative_generate_video')))==tuple(c+1 for c in purchased)
        assert self.s.args('creative_generate_speech')[-1]['model_id']==V4
        assert self.s.args('creative_generate_video')[-1]['model_id']=='heygen-avatar6-turbo'
        assert self.s.uploads['image/jpeg']==self.original_face
        revised=read(target/'clock.json')
        assert revised['shots'][0]['line']==line
        for i in range(1,len(plan['shots'])):
            for name in ('clip-%03d.mp4'%i,'voice-%03d.wav'%i):
                assert digest(original/name)==digest(target/name)
        media.visual(changed['path'],revised['frames'],audio=True)
        print('PASS locked intro, changed channel, original host/Turbo/v4, 1 TTS + 1 avatar and untouched siblings')
        return dict(movie=changed['path'],sha256=digest(Path(changed['path'])),tts=1,avatar=1)

    def assemble(self,mode):
        if self.card('final')['mode']!=mode:
            self.card('final')['mode']=mode
            self.save()
        start=self.tts()
        final=self.run('final')
        assert self.tts()==start+(mode=='voice')
        row=pipeline.get(root,final['filmId'])
        plan=read(Path(row['folder'])/'clock.json')
        assert row['state']=='awaiting_human' and row['fallback']==0
        assert [n['nodeId'] for n in plan['shots']]==['host','scene','stage','echo']
        assert [n['track'] for n in plan['shots']]==['avatar','video','card','avatar']
        assert plan['shots'][3]['line']==self.card('stage')['line'],plan['shots'][3]
        stage=self.card('stage')
        stream=next(x for x in media.probe(self.folder/stage['assetPath'])['streams'] if x['codec_type']=='video')
        if mode=='auto':
            assert abs(int(stream['nb_frames'])-plan['shots'][2]['frames'])<=1,plan['shots'][2]
        else:
            take,=(self.folder/'assets').glob('narration-*.wav')
            rendered=wav(Path(row['folder'])/'master.wav')
            recorded=wav(take)
            assert rendered.startswith(recorded) and len(rendered)-len(recorded)<media.TICK*2
        echo=plan['shots'][3]
        asset=Path(echo['avatarAsset'])
        assert asset.parent==Path('assets') and asset.suffix=='.jpg'
        original=self.folder/asset
        assert original.resolve()==original and original.read_bytes()==self.fallback_face
        jpeg(original)
        changed=dict(avatarModel='wrong',presenter=str(self.s.photo))
        edit._avatar_source(root,plan,echo,changed)
        assert Path(changed['presenter'])==original and changed['avatarModel']=='eleven_lipsync_v1'
        print('PASS',mode,'aligned timeline, fallback portrait in board after deleting WebP',asset)
        if mode=='auto':
            for i,n in enumerate(plan['shots']):
                if i==1:continue
                actual=wav(Path(row['folder'])/('voice-%03d.wav'%i))
                assert actual.startswith(wav(self.folder/self.card(n['nodeId'])['audioPath']))
        else:
            assert plan['voiceModel']==V4
        media.visual(row['path'],plan['frames'],audio=True)
        media.ff('-xerror','-i',row['path'],'-f','null','-')
        dest=base/mode
        dest.mkdir()
        draft=Path(conductor.execute(root,dict(op='jianying',id=row['id'],expectedPath=row['path'],directory=str(dest)))['path'])
        moved=draft.rename(dest/'portable')
        conductor.execute(root,dict(op='relink',directory=str(moved)))
        inspected=inspect(moved,row)
        print('PASS',mode,'avatar + VidMuse + stage + avatar, 1080p60 decode, moved draft',row['path'])
        result=dict(mode=mode,physical=plan['physical'],draft=inspected,movie=row['path'],sha256=digest(Path(row['path'])))
        if mode=='auto':
            result['revision']=self.revoice(row,plan)
        return result


def main(s):
    s.assets()
    for ext in ('png','webp'):
        media.ff('-i',s.photo,'-vf','format=rgba,colorchannelmixer=aa=0.5','-frames:v','1',base/('face.'+ext))
    # A stream with embedded sound tests auto composition and priority of the avatar WAV.
    media.ff('-i',s.mp4,'-f','lavfi','-i','sine=frequency=900:duration=2','-c:v','copy','-c:a','aac',base/'av.mp4')
    (base/'av.mp4').replace(s.mp4)
    media.ff('-f','lavfi','-i','sine=frequency=310:duration=1.1','-c:a','libmp3lame',base/'tone1.mp3')
    pipeline.init(root)
    hosts=presenters(s)
    b=Board(s)
    b.avatars()
    calls=[]
    def vm(args,seconds):
        if args[0]=='run':
            data=json.loads(args[args.index('--param')+1])
            calls.append(data)
            return dict(task_id=data['generation_type'])
        task=args[1]
        return dict(task_id=task,status='success',output=CDN+('synthetic.jpg' if task=='image_to_image' else 'synthetic.mp4'))
    transport=s.dispatch
    def serve(method,path,raw,h):
        if path=='/synthetic.jpg':
            assert not h.get('Authorization') and method=='GET'
            return 200,s.photo.read_bytes(),{'Content-Type':'image/jpeg'}
        return transport(method,path,raw,h)
    with patch.object(providers,'_vm',side_effect=vm),patch.object(s,'dispatch',side_effect=serve):
        b.do('runAll')
    assert [x['generation_type'] for x in calls]==['image_to_image','image_to_video'],calls
    assert all(n['state']=='ready' for n in b.board['nodes'] if n['kind']!='sequence_out'),b.board
    movies=[b.assemble(mode) for mode in ('auto','voice')]
    b.do('load')
    assert all(n['state']=='ready' for n in b.board['nodes'])
    assert set(n['kind'] for n in b.board['nodes'])==set(canvas._KINDS)
    assert all(any(n['id'] in (e['from'],e['to']) for e in b.board['edges']) for n in b.board['nodes'])
    s.clean(root)
    data=dict(board=b.key,workspace=str(root),nodes=len(b.board['nodes']),edges=len(b.board['edges']),
              movies=movies,presenters=hosts,tts=b.tts(),video=len(s.args('creative_generate_video')))
    (base/'report.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
    print('PASS reload all seven node kinds, no fixture tokens in workspace',base/'report.json')


with Loopback(base) as service:
    main(service)

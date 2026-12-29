"""Isolated A/V regression. Pass Resources or a standalone test Helpers directory, then a new evidence directory."""
import json
import os
from pathlib import Path
import shutil
import sys
import time
from unittest.mock import patch


def reject(action):
    try:
        action()
    except ValueError:
        return
    raise AssertionError('unexpected success')


def checks(work):
    import media
    import conductor
    import providers

    source = work / 'motion.mp4'
    media.ff('-f','lavfi','-i','testsrc2=s=960x540:r=60:d=1','-an','-c:v','libx264','-threads',2,source)
    media.ff('-i',source,'-frames:v',1,work/'still.jpg')
    for aspect in ['16:9','9:16']:
        label = aspect.replace(':','-')
        for kind in ['motion.mp4','still.jpg']:
            dst = work/(label+kind+'.mp4')
            media.normalize(work/kind,dst,36,kind=='still.jpg',aspect=aspect)
            meta=media.visual(dst,36,aspect=aspect)
            assert meta['resolution'] == ('1080x1920' if aspect=='9:16' else '1920x1080')
            reject(lambda:media.visual(dst,36,aspect='16:9' if aspect=='9:16' else '9:16'))
            print('PASS normalized',aspect,kind)
    reject(lambda:media.dimensions('4:3'))

    def video(name, vf, frames, expected):
        path = work/(name+'.mp4')
        media.ff('-i',source,'-vf',vf+',scale=1920:1080:flags=lanczos,setsar=1',
                 '-frames:v',frames,'-c:v','libx264','-crf',17,'-preset','veryfast','-threads',2,path)
        assert int(media.probe(path)['streams'][0]['nb_frames']) == frames
        if expected:
            print('PASS accepted',name,media.visual(path,frames)['moving'])
        else:
            reject(lambda:media.visual(path,frames))
            print('PASS rejected',name)
        return path
    dark = video('half-second-black','tpad=start=30:color=black',90,True)
    video('white-flash','tpad=start=30:color=white',90,True)
    video('speaking-pause','tpad=start=210:start_mode=clone',270,True)
    black = video('all-black','drawbox=c=black:t=fill',60,False)
    video('two-second-black','tpad=start=120:color=black',180,False)
    video('still-frame','trim=end_frame=1,tpad=stop_mode=clone:stop=59',60,False)
    for sample, expected in [(dark,'video'),(black,'quick22')]:
        def fake(s,recipe,asset,audio,frames):
            shutil.copyfile(sample,asset)
        with patch.object(providers,'cloud',side_effect=fake) as cloud:
            shot=dict(title='暗场',line='短暂停顿',frames=90,track='video',board=1)
            got=conductor.shot_clip(work,0,shot,dict(aspect='16:9'),expected+'.mp4')
            assert cloud.call_count==1 and got['mode']==expected, got
            print('PASS synthetic cloud result',sample.name,got['mode'],'calls',cloud.call_count)


def portrait(work):
    import conductor
    import media
    import jianying
    from test_jianying import inspect, digest
    root=work/'workspace'
    def send(**q):
        return conductor.execute(root,q)
    shots=[dict(title='芯片发热',track='card',line=s) for s in ('电流流动。','热量传递。','空气散热。')]
    topic=dict(title='芯片为什么会发热？',shots=shots)
    recipe=dict(engine='local',tts='local',voice='Tingting',aspect='9:16')
    before=time.monotonic()
    row=send(op='produce',topics=[topic],recipe=recipe)
    folder=Path(row['folder'])
    original=json.loads((folder/'clock.json').read_bytes())
    assert [s['board'] for s in original['shots']]==[0,1,2]
    assert original['aspect']=='9:16' and original['physical']['resolution']=='1080x1920'
    print('PASS portrait film',round(time.monotonic()-before,3),original['physical'])
    row=send(op='redo',id=row['id'],index=1,track='card',layoutMode='top_bottom',recipe=dict(recipe,aspect='16:9'),expectedPath=row['path'])
    revision=Path(row['folder'])
    revised=json.loads((revision/'clock.json').read_bytes())
    assert revised['aspect']=='9:16' and revised['shots'][1]['board']==1
    assert revised['shots'][1]['layoutMode']=='top_bottom'
    assert digest(folder/'master.wav')==digest(revision/'master.wav')
    for i in range(3):
        path='clip-%03d.mp4'%i
        assert (digest(folder/path)==digest(revision/path))==(i!=1)
    media.visual(Path(row['path']),revised['frames'],audio=True,aspect='9:16')
    print('PASS redo keeps original aspect, voice and untouched shots',revised['edit'])
    approved=send(op='approve',ids=[row['id']],expectedPaths={row['id']:row['path']})
    assert approved['approved']==1
    result=send(op='jianying',id=row['id'],expectedPath=row['path'],directory=str(work))
    draft=Path(result['path'])
    print(json.dumps(inspect(draft,row),ensure_ascii=False))
    within=shutil.copytree(draft,root/'inside')
    reject(lambda:jianying.relink(within,root))
    reject(lambda:jianying.relink(within))
    moved=shutil.copytree(draft,work/'moved')
    send(op='relink',directory=str(moved))
    inspect(moved,row)
    print('PASS portable, independent editable media and portrait cover. Workspace relink rejected.')


if __name__=='__main__':
    resources,work=[Path(s).resolve() for s in sys.argv[1:3]]
    assert 'hourglass studio' not in str(work).lower()
    work.mkdir(parents=True,exist_ok=False)
    helper=resources.name=='Helpers'
    sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'executor' if helper else resources)]
    path=os.environ['PATH'] if helper else str(resources.parent/'Helpers')+':/usr/bin:/bin'
    os.environ.clear()
    os.environ.update(PATH=path,HOME=str(work),TMPDIR=str(work),CFFIXED_USER_HOME=str(work),LANG='en_US.UTF-8')
    if helper:
        import stage_webkit
        stage_webkit.HELPERS=resources
    checks(work)
    portrait(work)

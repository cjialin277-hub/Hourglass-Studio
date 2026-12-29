"""Run with preview APP and a new scratch dir. No credentials or external voice calls."""
import hashlib
import json
from pathlib import Path
import subprocess as sp
import sys
import wave

sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
import edit
import media
import pipeline


def inspect(row):
    folder=Path(row['folder'])
    plan=json.loads((folder/'clock.json').read_bytes())
    sums={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()}
    return folder,plan,sums


def pcm(path):
    with wave.open(str(path),'rb') as w:
        assert (w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,48000)
        return w.readframes(w.getnframes())


def decoded(row):
    raw=media.ff('-xerror','-i',row['path'],'-map','0:v:0','-vsync','0','-f','framemd5','-')
    return [line.split(b',')[-1].strip() for line in raw.splitlines() if not line.startswith(b'#')]


def aac(row):
    return media.ff('-xerror','-i',row['path'],'-map','0:a:0','-c','copy','-f','hash','-hash','sha256','-')


def request(row,index=1,**extra):
    # Deliberately use settings that no longer match the film, and no lock rules.
    q=dict(op='redo',id=row['id'],index=index,expectedPath=row['path'],
           recipe=dict(tts='local',voice='OrynInvalidLocalVoice',rate=80,world='dark_cinema',
                       engine='local',motionEngine='local',aspect='16:9'))
    q.update(extra)
    return q


def reject(row,reason,**changes):
    folder=box.root/'Films'/row['id']
    prior=set(folder.iterdir())
    test=sp.run([box.app/'Contents/MacOS/Oryn','--job',box.root],input=json.dumps(request(row,**changes))+'\n',
                text=True,env=box.env,cwd=box.home,check=True,capture_output=True,timeout=60)
    reply=json.loads(test.stdout)
    assert not reply['ok'] and reason in reply['error'],reply
    assert set(folder.iterdir())==prior and pipeline.get(box.root,row['id'])==row


def check_revoice(before,after,line):
    _,old,previous=inspect(before)
    folder,plan,current=inspect(after)
    assert after['state']=='awaiting_human' and before['id']==after['id'] and before['path']!=after['path']
    assert after==pipeline.get(box.root,after['id'])
    assert plan['edit']['revoiced'] and plan['edit']['index']==1
    assert (plan['voice'],plan['voiceRate'],plan['rate'],plan['tts'])==('Tingting',228,48000,'local')
    assert all(plan[k]==old[k] for k in ('copyRules','world','aspect','channelId','styleId','copyId','voiceModel'))
    assert plan['aspect']=='9:16' and plan['physical']['resolution']=='1080x1920'
    assert plan['frames']==plan['physical']['frames']==sum(s['frames'] for s in plan['shots'])
    assert after['duration']==plan['frames']/60 and plan['samples']==plan['frames']*800
    assert abs(plan['physical']['audioSeconds']-after['duration'])<.05
    assert current['voice-001.wav']!=previous['voice-001.wav']
    assert current['master.wav']!=previous['master.wav'] and current['clip-001.mp4']!=previous['clip-001.mp4']
    assert plan['shots'][1]['line']==line
    cursor=0
    for i,(prior,new) in enumerate(zip(old['shots'],plan['shots'])):
        assert new['start']==cursor
        cursor+=new['frames']
        if i!=1:
            delta=new['start']-prior['start']
            expected=[dict(cue,frame=cue['frame']+delta) for cue in prior['cues']]
            assert new==dict(prior,start=new['start'],cues=expected)
            for name in (new['clip'],'voice-%03d.wav'%i):
                assert current[name]==previous[name],name
    original=pcm(Path(before['folder'])/'master.wav')
    master=pcm(folder/'master.wav')
    start=plan['shots'][1]['start']*1600
    tail=plan['shots'][2]['start']*1600
    assert master[:start]==original[:start]
    assert master[start:tail]==pcm(folder/'voice-001.wav')
    assert master[tail:]==original[old['shots'][2]['start']*1600:old['frames']*1600].ljust(len(master)-tail,b'\0')
    v0,v1=decoded(before),decoded(after)
    assert len(v0)==old['frames'] and len(v1)==plan['frames']
    assert v0[:old['shots'][1]['start']]==v1[:plan['shots'][1]['start']]
    assert v0[old['shots'][2]['start']:]==v1[plan['shots'][2]['start']:]
    assert aac(before)!=aac(after)


def draft(row):
    folder,plan,_=inspect(row)
    dest=box.base/'drafts'
    dest.mkdir()
    directory=Path(box.job(op='jianying',directory=str(dest),id=row['id'],expectedPath=row['path'])['path'])
    data=json.loads((directory/'draft_info.json').read_bytes())
    tracks={track['type']:track['segments'] for track in data['tracks']}
    assert data['duration']==round(plan['frames']*1_000_000/60)
    assert tracks['audio'][0]['target_timerange']['duration']==data['duration']
    assert pcm(directory/'media/master.wav')==pcm(folder/'master.wav')
    for i,shot in enumerate(plan['shots']):
        text=data['materials']['texts'][i]
        assert json.loads(text['content'])['text']==shot['line']
        a=tracks['text'][i]['target_timerange']
        assert a==tracks['video'][i]['target_timerange']
        assert a['start']==round(shot['start']*1_000_000/60)
        assert a['start']+a['duration']==round((shot['start']+shot['frames'])*1_000_000/60)
    print('PASS exported Jianying draft, exact revised narration, captions and video boundaries')


def main():
    rules=dict(locked=True,fixedOpening='先看实物。',fixedClosing='再看结果。',forbiddenWords=['绝对','ABC'])
    recipe=dict(channelId='ch_default',copyId='tpl_local',copyTemplate=rules,voice='Tingting',
                tts='local',rate=228,engine='local',motionEngine='local',aspect='9:16')
    topic=dict(title='散热结构',shots=[dict(line=s,track='card') for s in
                                     ['先看实物。','铝片导热。','再看结果。']])
    first=box.job(op='produce',recipe=recipe,topics=[topic])
    folder,plan,source=inspect(first)
    assert plan['copyRules']==rules and plan['voiceRate']==228
    assert edit._voice_recipe(plan,{'_apiKey':'stub','_creativeToken':'stub','_elevenKey':'stub'})==dict(
        tts='local',voice='Tingting',rate=228)
    paid=edit._voice_recipe(dict(plan,tts='eleven',voice='fixture',voiceModel='stored'),
                            dict(_apiKey='unused',_elevenKey='stub',_creativeToken='unused'))
    assert paid==dict(tts='eleven',voice='fixture',voiceModel='stored',rate=228,_elevenKey='stub',_creativeToken='unused')
    auth=dict(access='test',refresh='stub',expiry=5)
    oauth=edit._voice_recipe(dict(plan,tts='eleven',voice='fixture',voiceModel='eleven_v4'),
                             dict(_apiKey='unused',_elevenOAuth=auth))
    assert oauth['voiceModel']=='eleven_v4' and oauth['_elevenOAuth'] is auth and '_apiKey' not in oauth
    for change,reason in [(dict(line=' '),'可读台词'),(dict(line='绝对有效。'),'禁用词'),
                          (dict(line='Test AbC'),'禁用词'),(dict(line='移除开场',index=0),'开场句'),
                          (dict(line='移除收尾',index=2),'收尾句')]:
        reject(first,reason,**change)
    print('PASS immutable original settings, minimum speech-only credentials, locked edges and forbidden words')
    # Fail after a new revision directory has been allocated but before any TTS.
    original=(folder/'clock.json').read_bytes()
    try:
        (folder/'clock.json').write_text(json.dumps(dict(plan,samples=0)))
        reject(first,'原片配音与时间轴不匹配',line='测试失败回退。')
    finally:
        (folder/'clock.json').write_bytes(original)
    assert inspect(first)[2]==source
    print('PASS failed revision rolled back without touching the original film')
    line='薄片增大接触面积，风扇把热量带走。'
    revised=box.job(**request(first,line=line,track='code',visual='齿轮与风扇'))
    check_revoice(first,revised,line)
    changed=inspect(revised)
    assert revised['duration']>first['duration'] and changed[1]['shots'][1]['mode']=='code'
    assert changed[1]['shots'][1]['visual']=='齿轮与风扇'
    reject(revised,'已替换',expectedPath=first['path'],line='版本不匹配')
    print('PASS longer replacement, code track, decoded frames and unchanged PCM, original retained')
    draft(revised)
    short='散热。'
    shorter=box.job(**request(revised,line=short,track='card'))
    check_revoice(revised,shorter,short)
    assert shorter['duration']<revised['duration']
    print('PASS shorter replacement from a revision and full stream decode')
    swapped=box.job(**request(shorter,track='code',visual='芯片'))
    current=inspect(swapped)
    assert swapped['duration']==shorter['duration'] and aac(shorter)==aac(swapped)
    assert current[2]['master.wav']==inspect(shorter)[2]['master.wav']
    assert current[1]['shots'][1]['line']==short and 'revoiced' not in current[1]['edit']
    assert inspect(first)[2]==source and inspect(revised)==changed
    print('PASS visual-only swap retains exact AAC packets and PCM, every prior revision remains intact')
    print(json.dumps(dict(original=first['duration'],longer=revised['duration'],shorter=shorter['duration'],
                          state=swapped['state'],path=swapped['path'])))


if __name__=='__main__':
    main()

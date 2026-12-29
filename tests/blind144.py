"""Fresh automatic A/B. Run on isolated extracted copies. No hand-coded shot input."""
from pathlib import Path
import sys,os,shutil,json,hashlib,subprocess as sp,plistlib,random
assert __debug__
mode=sys.argv[1]
base=Path(sys.argv[2]).resolve()
assert base.parent==Path('/private/tmp') and base.name.startswith('oryn-ab144.')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def read(p):return json.loads(p.read_bytes())
questions=Path(__file__).with_name('blind144.json')
topics=read(questions)
assert len(topics)==6 and all(set(v)=={'title','summary'} for v in topics)

def run(build,path):
    app=Path(path).resolve()
    assert base in app.parents and app.name=='Oryn.app'
    c=app/'Contents'
    assert plistlib.loads((c/'Info.plist').read_bytes())['CFBundleIdentifier']=='studio.oryn.channel.preview.b'+build
    sp.run(['codesign','--verify','--deep','--strict',app],check=True)
    d=base/build
    d.mkdir()
    home=d/'home';home.mkdir()
    env=dict(ORYN_ISOLATED_PATH='1',HOME=str(home),CFFIXED_USER_HOME=str(home),TMPDIR=str(home)+'/',
             PATH=f"{c}/Helpers:/usr/bin:/bin:/usr/sbin:/sbin",LANG='en_US.UTF-8')
    records=[]
    for orientation,aspect in enumerate(['16:9','9:16']):
        root=d/str(orientation);root.mkdir()
        def job(**request):
            p=sp.run([c/'MacOS/Oryn','--job',root],env=env,cwd=home,input=json.dumps(request)+'\n',
                     text=True,capture_output=True,timeout=280,check=True)
            r=json.loads(p.stdout)
            assert r['ok'],r
            return r['value']
        for group in [0,1]:
            palette=[['#0B2337','#0C1925','#EBF8FF','#FFBD51','#57DBD1'],
                     ['#FAF3E2','#BDAE94','#1F3046','#CD502F','#146660']][group]
            colors=dict(zip(['base','surfaceDark','ink','accent','aux'],palette),mint='#2FA192',warn='#C54127')
            theme=dict(id='style_blind'+str(group),schemaVersion=2,name='知识图解' if not group else '价格比较',
                       baseWorld=['dark_cinema','editorial_paper'][group],palette=colors,
                       director=dict(codeSceneHint='解释主题',videoPromptPrefix='studio'))
            saved=job(op='styleClone',action='save',theme=theme)
            recipe=dict(styleId=saved['id'],engine='local',motionEngine='local',world=theme['baseWorld'],
                        voice='Tingting',rate=244,aspect=aspect)
            result=job(op='automate',autoTarget=3,autoPullMonitor=False,topics=topics[3*group:3*group+3],recipe=recipe)
            assert result['complete']==3 and not result['skipped'],result
            for j,item in enumerate(result['films']):
                path=Path(item['path'])
                assert item['state']=='awaiting_human' and item['fallback']==0
                plan=read(path.parent/'clock.json')
                i=group*3+j
                assert len(plan['shots'])==3 and item['title']==topics[i]['title']
                assert all(s['track'] in ('code','card') for s in plan['shots'])
                assert all(not s.get('code') or 'kit.semantic(' in s['code'] for s in plan['shots'])
                sp.run([c/'Helpers/ffmpeg','-v','error','-xerror','-i',path,'-f','null','-'],check=True,env=env)
                audio=sp.check_output([c/'Helpers/ffmpeg','-v','error','-i',path,'-map','0:a:0','-c','copy','-f','adts','-'],env=env)
                assert len(audio)>2048
                records.append(dict(i=i,aspect=aspect,file=str(path),video=sha(path),audio=hashlib.sha256(audio).hexdigest(),
                                    frames=[s['frames'] for s in plan['shots']],lines=[s['line'] for s in plan['shots']],
                                    pack=plan['customTheme']['digest'],shots=plan['shots']))
            print('PASS',build,aspect,group,len(records),flush=True)
        assert len(job(op='list'))==6
    dump(d/'results.json',dict(records=records,topicSHA=sha(questions),main=sha(c/'MacOS/Oryn'),
                              kit=sha(c/'Resources/looks/orynStageKit22.mjs')))

def bundle(dest):
    assert not dest.exists()
    public=dest/'review'; audit=dest/'audit'
    public.mkdir(parents=True);audit.mkdir()
    old,new=[read(base/b/'results.json') for b in ['143','144']]
    assert old['topicSHA']==new['topicSHA']==sha(questions)
    rng=random.SystemRandom()
    pairs=list(zip(old['records'],new['records']))
    assert len(pairs)==12
    rng.shuffle(pairs)
    order=[0,1]*6;rng.shuffle(order)
    key=[];items=[]
    for i,(a,b) in enumerate(pairs):
        assert all(a[k]==b[k] for k in ('aspect','i','lines','pack','frames','audio'))
        tag=f'{i+1:02d}'
        folder=public/tag;folder.mkdir()
        for letter,item in zip('XY', (a,b) if not order[i] else (b,a)):
            source=Path(item['file'])
            assert base in source.resolve().parents and sha(source)==item['video']
            shutil.copyfile(source,folder/(letter+'.mp4'))
        wide=a['aspect']=='16:9'
        w,h=(640,360) if wide else (320,568)
        for label,ratio in [('sheet',.73),('early',.30)]:
            frames=[sum(a['frames'][:k])+int(x*ratio) for k,x in enumerate(a['frames'])]
            select='+'.join('eq(n\\,%d)'%f for f in frames)
            graph=';'.join(f'[{j}:v]select={select},scale={w}:{h}:flags=lanczos,tile=1x3:padding=4:color=0x171d22,pad=iw+5:ih:0:0:0x171d22[s{j}]' for j in range(2))
            sp.run(['ffmpeg','-v','error','-i',folder/'X.mp4','-i',folder/'Y.mp4','-filter_complex',graph+';[s0][s1]hstack=inputs=2[out]',
                    '-map','[out]','-frames:v','1','-q:v','1',folder/(label+'.jpg')],check=True)
        items.append(dict(id=tag,aspect=a['aspect'],lines=a['lines']))
        key.append(dict(id=tag,topic=a['i'],aspect=a['aspect'],candidate='XY'[1-order[i]]))
    for build,f in zip(['143','144'],[old,new]):
        for r in f['records']:r.pop('file')
        dump(audit/(build+'.json'),f)
    dump(audit/'key.json',key)
    dump(public/'lines.json',items)
    print('PASS 12 anonymous pairs, counterbalanced. All 24 films fully decoded. Same AAC, timing, pack and lines.')

if mode=='bundle':bundle(Path(sys.argv[3]))
else:
    assert mode in ('143','144')
    run(mode,sys.argv[3])

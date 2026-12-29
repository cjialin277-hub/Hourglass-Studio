"""Reproducible local 60-fps, same-voice comparisons. No API keys or network.
Usage: python3 -IBu tests/blind143.py run SCRATCH A|B|C /path/to/Candidate/Oryn.app
Then:  python3 -IBu tests/blind143.py bundle SCRATCH /path/to/empty/report
Run A first to establish the original audio and clock in a private /private/tmp/oryn-blind143.* directory.
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time

# Before any rendering, freeze the script, labels, and cue anchors. These are inputs, not the grading key.
CORPUS = [
    [
        ('潜望镜','潜望镜怎样看过高墙？',['高墙','观察者'],'高墙','越过高墙'),
        ('两次反射','两面平行的镜子，让光线拐两次弯。',['上镜','下镜','人眼'],'光线','两次'),
        ('光路转移','视线就绕过了障碍。',['反射','绕过障碍'],'障碍','绕过障碍'),
    ],[
        ('液柱温度计','温度升高，液柱为何上升？',['玻璃管','液柱'],'液柱','液柱上升'),
        ('受热膨胀','感温液比玻璃膨胀得更多。',['感温液','玻璃'],'膨胀','膨胀差'),
        ('细管放大','多出的体积，沿细管向上延伸。',['体积变化','高度变化'],'细管','液面升高'),
    ],[
        ('针孔成像','针孔后的像，为何倒立？',['物体','针孔','像'],'倒立','倒立的像'),
        ('光路交叉','物体上方的光穿过小孔，落在下方。',['物体顶部','像的底部'],'小孔','穿过小孔'),
        ('上下倒转','下方的光，正好相反。',['物体底部','像的顶部'],'相反','上下倒转'),
    ],[
        ('凑单包邮','三十元的书，加六元运费。',['书价30元','运费6元'],'运费','36元'),
        ('算总账','直接买三十六元，凑单包邮要四十元。',['直接买36元','凑单40元'],'凑单','40元'),
        ('实际支出','省了运费，却多花四元。',['省下运费','多花四元'],'四元','4元'),
    ],[
        ('年付划算吗','会员月费十元，年费九十元。',['月费10元','年费90元'],'年费','90元'),
        ('使用八个月','只用八个月，月付一共八十元。',['月付80元','年付90元'],'八十元','80元'),
        ('按需订阅','这时按月付，省十元。',['按需付费','省十元'],'十元','10元'),
    ],[
        ('第二件半价','同款两件，原价各二十元。',['第一件20元','第二件20元'],'二十元','40元'),
        ('两件合计','第二件半价，总价从四十降到三十。',['原价40元','实付30元'],'三十','30元'),
        ('看总折扣','两件合起来，打了七五折。',['合计价格','七五折'],'七五折','七五折'),
    ]
]
ASPECTS = ('16:9', '9:16')

def dump(f, obj):
    f.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2)+'\n')

def load(f):
    return json.loads(f.read_bytes())

def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()

def guard(root):
    if root.parent != Path('/private/tmp') or not root.name.startswith('oryn-blind143.') or not root.is_dir():
        raise ValueError('Use a disposable directory under /private/tmp/oryn-blind143.*')
    if Path.home() != root/'home' or os.environ.get('ORYN_ISOLATED_PATH') != '1':
        raise ValueError('First isolate HOME / CFFIXED_USER_HOME and set ORYN_ISOLATED_PATH=1')

def reference(root, group):
    folder=root/'reference'
    folder.mkdir(exist_ok=True)
    cached=folder/f'{group}.json'
    if not cached.exists():
        # Two synthetic swatches, reused as the measured palette for the handcrafted packs.
        colors = (('10263A','29D9BB','EBF8FF','FBBA62','05597E'),
                  ('F6EFDC','D84F31','202D43','126B67','DFC4A6'))[group]
        f = folder/f'{group}.png'
        media.ff('-f','lavfi','-i','color=0x'+colors[0]+':s=640x360',
                 '-frames:v','1','-vf',','.join(f'drawbox=x={36+i*136}:y={26+i*60}:w=143:h=70:c=0x{c}:t=fill'
                                                for i,c in enumerate(colors[1:])),f)
        measured = style_clone.execute(folder,dict(action='extract',paths=[str(f)]))
        measured.pop('thumbs',None)
        dump(cached,measured)
    return load(cached)

def takes(root):
    for group in range(2):
        reference(root,group)
    for k,rows in enumerate(CORPUS):
        dest=root/f'take-{k}'
        dest.mkdir(exist_ok=True)
        if (dest/'clock.json').exists():
            assert load(dest/'clock.json')['script']==list(map(list,rows))
            continue
        shots = [dict(title=title,line=line,visual='、'.join(labels),track=track,board=i)
                 for i,((title,line,labels,*_),track) in enumerate(zip(rows,['card','code','card']))]
        providers.speak([x['line'] for x in shots], dict(rate=264,voice='Tingting'),dest/'master.wav')
        plan=media.clock(dest,shots)
        dump(dest/'clock.json',dict(plan,script=rows,sound=sha(dest/'master.wav')))
        print('frozen',k,plan['frames'],'frames',flush=True)

def run(root,which,app):
    global media, providers, stage_webkit, style_clone, conductor
    guard(root)
    import plistlib
    contents=app/'Contents'
    assert app.name=='Oryn.app' and '/Applications/' not in str(app)
    build='142' if which=='A' else '143'
    assert plistlib.loads((contents/'Info.plist').read_bytes())['CFBundleIdentifier']=='studio.oryn.channel.preview.b'+build
    stage=contents/'Resources'
    sys.path.insert(0,str(stage))
    import media, providers, stage_webkit, style_clone, conductor
    if which=='A':takes(root)
    target = root/which
    target.mkdir(exist_ok=True)
    for k,rows in enumerate(CORPUS):
        path = root/f'take-{k}'
        for index,aspect in enumerate(ASPECTS):
            tag='%02d'%(2*k+index+1)
            dest = target/tag
            dest.mkdir(exist_ok=True)
            movie = dest/'film.mp4'
            if (dest/'clock.json').exists():
                assert sha(movie)==load(dest/'clock.json')['video']
                continue
            plan=load(path/'clock.json')
            assert plan['script']==list(map(list,rows)) and sha(path/'master.wav')==plan['sound']
            shutil.copyfile(path/'master.wav',dest/'master.wav')
            plan['aspect']=aspect
            theme = reference(root,k//3)
            if which=='A':
                plan['customTheme']=theme
                for shot in plan['shots']:
                    if shot['track']=='code':
                        shot['code']=conductor.local_code(shot)
            else:
                theme=direct(which,plan,k,dest,theme)
            def render(row):
                i,s=row
                s['clip']=f'shot{i}.mp4'
                stage_webkit.render(dest/s['clip'],s,s['frames'],theme['baseWorld'] if theme else 'apple_white_lab',
                                    aspect=aspect,customTheme=theme)
            start=time.monotonic()
            with cf.ThreadPoolExecutor(3) as pool:
                list(pool.map(render,enumerate(plan['shots'])))
            plan['decode']=media.merge(dest,plan,movie)
            assert sha(dest/'master.wav')==plan['sound']
            plan['video']=sha(movie)
            plan['audio']=hashlib.sha256(media.ff('-i',movie,'-map','0:a:0','-c','copy','-f','adts','-')).hexdigest()
            plan['elapsed']=round(time.monotonic()-start,3)
            plan['stage']=sha(stage/'looks/orynStageKit22.mjs')
            plan['helper']=sha(contents/'Helpers/oryn-stage-webkit')
            dump(dest/'clock.json',plan)
            print(which,tag,plan['frames'],aspect,plan['elapsed'],flush=True)

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='action',required=True)
    p=sub.add_parser('run')
    p.add_argument('root',type=Path)
    p.add_argument('group',choices='ABC')
    p.add_argument('app',type=Path)
    p=sub.add_parser('bundle')
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    p=sub.add_parser("score")
    p.add_argument("key",type=Path)
    p.add_argument("ballots",nargs="+",type=Path)
    args=parser.parse_args()
    if args.action=='run':
        run(args.root.resolve(),args.group,args.app.resolve())
    elif args.action=='bundle':
        bundle(args.root.resolve(),args.out.resolve())
    elif args.action=="score":
        print(json.dumps(score(load(args.key),[load(b) for b in args.ballots]),ensure_ascii=False,indent=2))


# Offline, explicitly hand-authored mechanism illustrations. No synthetic model output.
LEADER = """export function createScene(kit,spec) {
  const {accent,aux,ink,halo,line,drawEtchedLabel,roundBox,circle,svgPath,flowParticles}=kit
  const ease=x=>1-Math.pow(1-Math.max(0,Math.min(1,x)),3)
  const cue=spec.cues&&spec.cues.length ? spec.cues[0].progress : .42
  return (frame,t,p)=>{
    const u=ease((p-.03)/.78), v=ease((p-cue)/.19)
    kit.camera({x:0,y:0,zoom:1+.027*u+.012*v,rot:0})
"""
SCOPE = LEADER+"""
    roundBox(-.49,.175,.245,.76,.008,'metal',ink,{alpha:.68})
    for(let i=0;i<10;i++) line(-.592,-.172+i*.077,-.387,-.172+i*.077,ink,.0025,.37)
    drawEtchedLabel(-.49,.638,'高墙',{sizeU:.068,serif:false})
    svgPath('M-.34 -.536 H.16 V.187 H.563 L.563 .531 H-.198 V-.166 H-.34 Z',
            {fill:'glass',col:accent,width:.004,shadow:true})
    for (const y of [-.35,.35]) {
      line(-.167,y-.153,.139,y+.153,ink,.036,.98)
      line(-.167,y-.153,.139,y+.153,accent,.009,.9)
    }
    halo(-.818,-.35,.14,.14,aux,.36)
    circle(-.818,-.35,.048,'goldMetal',aux)
    const path='M-.818 -.35 H-.014 V.35 H.72'
    svgPath(path,{col:aux,trimEnd:u,width:.012,gradient:true})
    flowParticles(path,12,p*1.45,{col:aux})
    svgPath('M.696 .35 Q.781 .209 .905 .35 Q.781 .491 .696 .35 Z',{col:ink,fill:'glass'})
    circle(.798,.35,.044,'metal',accent)
    kit.callout(.54,-.49,.085,-.265,'上镜',ease((p-.08)/.3),{col:accent})
    kit.callout(.545,.61,.126,.49,'下镜',ease((p-.32)/.35),{col:accent})
  }
}"""
THERMOMETER = LEADER+"""
    halo(0,.411,.45,.3,aux,.4+.15*v)
    for(let i=0;i<=20;i++){
      const h=.26-i*.039
      line(-.088,h,i%5===0?-.23:-.163,h,ink,i%5===0?.005:.003,.72)
    }
    svgPath('M-.073 .305 V-.563 Q-.073 -.654 0 -.654 Q.073 -.654 .073 -.563 V.305 C.302 .464 .129 .646 0 .646 C-.129 .646 -.302 .464 -.073 .305 Z',
            {col:accent,fill:'glass',width:.006,shadow:true})
    const y=.27-.79*ease((p-.07)/.97)
    circle(0,.465,.148,'goldMetal',aux)
    line(0,.451,0,y,aux,.071,1,.032)
    line(-.008,.391,-.008,y+.03,ink,.008,.56)
    line(.107,y,.249,y,aux,.006,.87)
    halo(0,y,.11,.092,aux,.37+.23*v)
    kit.callout(.553,-.368,.075,-.237,'玻璃管',ease(p/.38),{col:accent})
    kit.callout(.57,.282,.128,.471,'感温液',ease(p/.32),{col:aux})
    svgPath('M-.493 .243 V-.321 M-.553 -.261 L-.493 -.321 L-.433 -.261',{col:aux,trimEnd:u,width:.014})
    drawEtchedLabel(-.56,.383,'升温',{alpha:u,sizeU:.085,serif:false})
  }
}"""
PINHOLE = LEADER+"""
    for (const y of [-.307,.307]) roundBox(0,y,.041,.57,.006,'metal',ink)
    drawEtchedLabel(0,-.699,'针孔',{sizeU:.072,serif:false})
    halo(0,0,.094,.086,aux,.45)
    line(.775,-.424,.775,.424,ink,.039,.39)
    svgPath('M-.695 .335 V-.328 M-.79 -.232 L-.695 -.328 L-.6 -.232',{col:accent,width:.029})
    svgPath('M.695 -.335 V.328 M.60 .232 L.695 .328 L.79 .232',{col:aux,width:.029,trimEnd:u})
    const ray='M-.695 -.328 L.695 .328'
    const lower='M-.695 .335 L.695 -.335'
    svgPath(ray,{col:aux,width:.01,trimEnd:u})
    flowParticles(ray,8,p*.85,{col:aux})
    svgPath(lower,{col:accent,width:.006,trimEnd:u})
    flowParticles(lower,6,p*.85,{col:accent})
    drawEtchedLabel(-.688,.525,'物体',{sizeU:.086,serif:false})
    drawEtchedLabel(.690,.525,'倒像',{sizeU:.086,alpha:u,serif:false})
    circle(.695,.328,.036,'goldMetal',aux,{alpha:v})
  }
}"""

def receipts(name1,num1,name2,num2):
    # Both bars use the same ruler. No rounding intermediate values into fictitious prices.
    return LEADER+"""
    const names=%s, values=[%d,%d]
    const max=Math.max(values[0],values[1])
    for (let i=0; i<2; i++){
      const y=i*.575-.35
      const c=i?accent:aux
      const anim=ease((p-.01-.13*i)/.63)
      const width=1.53*values[i]/max
      drawEtchedLabel(-.766,y-.126,names[i],{sizeU:.086,serif:false,align:'left'})
      drawEtchedLabel(.766,y-.162,values[i]+'元',{sizeU:.147,weight:700,align:'right',alpha:anim})
      roundBox(0,y+.067,1.53,.13,.022,'glass',c,{alpha:.86,shadow:false})
      if(anim>.001){
        const end=-.765+width*anim
        line(-.765,y+.067,end,y+.067,c,.101,.94,0)
        line(end,y+.003,end,y+.131,c,.009,1,0)
      }
      for(let d=0;d<=9;d++) line(-.765+.17*d,y+.157,-.765+.17*d,y+.18,ink,.003,.38,0)
    }
    line(-.765,-.025,.765,-.025,ink,.002,.29,0)
    line(-.765,.584,-.765+1.53*v,.584,accent,.006,.92,0)
  }
}""" % (json.dumps([name1,name2],ensure_ascii=False),num1,num2)

DIAGRAMS = [
    SCOPE, THERMOMETER, PINHOLE,
    receipts('直接买',36,'凑单包邮',40),
    receipts('按月付 · 八个月',80,'年付',90),
    receipts('原价总和',40,'第二件半价后',30)
]

def pack(base,group):
    brief = [
        ('知识图解','先提问，再用剖面、真实光路与可见的位移解释原理，最后收束概念。','用斜切镜面和流动光点表达光线转折，用刻度、液面和箭头区分温度变化。'),
        ('商业拆解','先交待条件，再并列比较总账，用一句可核验的数字收束。','双栏数值对齐，采用从零开始的同尺度刻度，连同单位和计费条件显示。')
    ][group]
    name,grammar,hint=brief
    samples=[
        [('mechanism','平行反射镜的光路',0),('comparison','液柱对齐刻度',1)],
        [('comparison','比较两种购买方式的总价',3),('data','按相同计费期统一金额',4)]
    ][group]
    layouts=['full_stage','hero_data','top_bottom']
    method = dict(schemaVersion=2,revision=1,name=name,analysisMeta=dict(provider='manual'),
        director=dict(visualMetaphorStyle=grammar,codeSceneHint=hint,
                      videoPromptPrefix=base['videoPromptPrefix'],avoidCliches=['无关齿轮','无关机柜']),
        layout=dict(allowed16x9=layouts,allowed9x16=layouts,maxConsecutiveSameLayout=1,subjectFraction=[.53,.73]),
        pacing=dict(trackMix=dict(card=2/3,code=1/3,video=0,avatar=0),shotSecondsRange=[1.4,3.5],maxConsecutiveSameTrack=2),
        exemplars=[dict(id=f'ex_{i+1:02d}',role=role,approved=True,layout='full_stage',summary=summary,code=DIAGRAMS[d])
                   for i,(role,summary,d) in enumerate(samples)])
    theme=style_clone.clean_theme(dict(base,**method))
    assert theme['schemaVersion']==2 and len(theme['exemplars'])==2
    return theme

def direct(which,plan,k,dest,base):
    import director_plan
    theme=pack(base,k//3) if which=='C' else None
    shots=plan['shots']
    for i,(s,(_,line,labels,word,metric)) in enumerate(zip(shots,plan['script'])):
        s['cueWords']=[word]
        if theme:
            s['role']=('hook',('mechanism','comparison','mechanism','comparison','data','comparison')[k],'conclusion')[i]
            s['layoutMode']=('top_bottom','full_stage','hero_data')[i]
            s['component']=(('flow_journey' if k<3 else 'dual_compare'),'layered_cutaway','concept_focus')[i]
            s['labels']=labels
            if i==1:s['code']=DIAGRAMS[k]
    recipe=dict(aspect=plan['aspect'],customTheme=theme,engine='local')
    director_plan.plan(shots,recipe,manual=True)
    if theme:
        plan['customTheme']=theme
        for s,(_,line,labels,word,metric) in zip(shots,plan['script']):
            # The hand-cut reference uses authored compact numerals for spoken Chinese numbers.
            s.update(labels=labels,metric=metric)
    for shot in shots:
        media.cue_shot(shot)
        assert shot['cues'] and shot['cues'][0]['word'] in shot['line']
    assert all(a['layoutMode']!=b['layoutMode'] for a,b in zip(shots,shots[1:]))
    assert [s['track'] for s in shots]==['card','code','card']
    return theme

# All media stays on disk. Even the ballot viewer works with networking disabled.
REVIEW = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src 'self' file:; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>镜头盲评 · 12 组</title>
<style>
:root{color-scheme:dark;font:16px/1.55 -apple-system,"PingFang SC",sans-serif;background:#12171e;color:#f3efe5}body{max-width:1500px;margin:2rem auto;padding:0 3%}h1{font-size:1.6rem;margin:.5rem 0}button,input,select{border:1px solid #52616f;border-radius:6px;padding:.5rem .75rem;background:#1f2b39;font:inherit}button{cursor:pointer}button:hover,button:focus-visible{background:#324960}b{color:#94e9cf}.controls{display:flex;align-items:center;gap:.6rem;flex-wrap:wrap;margin:1rem 0}.clips{display:grid;grid-template-columns:repeat(3,1fr);gap:1rem}article{min-width:0;background:#202b36;border-radius:.75rem;padding:.6rem}article p{margin:.5rem auto}video{display:block;width:100%;max-height:53vh;background:#101010}label{display:inline-flex;align-items:center;gap:.4rem}small{display:block;color:#bacbd7}.score{width:3rem}#note{width:90%}#export{background:#94e9cf;color:#16261f}#status{margin-left:auto}#speaker{max-width:9rem}a{color:#94e9cf}@media(max-width:850px){.clips{grid-template-columns:1fr}}
</style>
<h1>镜头盲评 <b id="count"></b></h1>
<small>独立观看同题的三条短片。结合原理或算式是否成立、图文清晰度、画面节奏与动作关系、质感和记忆点，在 1 到 10 分间综合打分。相同分数表示平局。勾选任何硬伤请在下方记录镜号与原因。</small>
<div class="controls"><label>评审代号 <input id="speaker" maxlength="24" placeholder="个人代号"></label>
<button id="prev">上一组</button><select id="topic"></select><button id="next">下一组</button><b id="status"></b><button id="export">导出评分</button></div>
<div id="script"></div>
<div class="controls"><button id="play">同步重播</button><button id="pause">全部暂停</button><a id="sheet" target="_blank" rel="noopener">查看各镜代表帧</a></div>
<div class="clips" id="clips"></div>
<p><input type="text" id="note" maxlength="400" placeholder="评审记录，例如 Y 第 2 镜标注被遮挡"></p>
<small>本页全程离线。数据仅在本页保持，刷新或关闭前请完成全部组别并导出 JSON。导出后交给统计人。</small>
<script>
const data=__REPLACE__, $=id=>document.getElementById(id);
let idx=0;
const scores=data.groups.map(g=>({id:g.id,scores:{X:null,Y:null,Z:null},flags:{X:[],Y:[],Z:[]},note:''}));
const problems=['事实','逻辑或画法','遮挡','材质糊平','相邻版式重复'];
function valid(r){return Object.values(r.scores).every(v=>Number.isInteger(v)&&v>=1&&v<=10)&&(!Object.values(r.flags).flat().length||r.note.trim());}
function count(){$('status').textContent='完成 '+scores.filter(valid).length+' / '+scores.length}
const videos=()=>Array.from(document.querySelectorAll('video'));
function pause(){videos().forEach(v=>v.pause())}
function show(n){
  pause();
  idx=(n+data.groups.length)%data.groups.length;
  const g=data.groups[idx], r=scores[idx];
  $('topic').selectedIndex=idx;
  $('count').textContent='第 '+g.id+' 组 · '+g.aspect;
  $('script').textContent=g.lines.join(' ');
  $('sheet').href=g.id+'/sheet.jpg';
  $('note').value=r.note;
  $('clips').replaceChildren();
  for(const name of ['X','Y','Z']){
    const a=document.createElement('article');
    const v=document.createElement('video');
    v.controls=true;v.playsInline=true;v.preload='auto';v.muted=(name!=='X');
    v.src=g.id+'/'+name+'.mp4'; a.append(v);
    const row=document.createElement('p');const label=document.createElement('label');label.textContent=name+' 综合评分 ';
    const score=document.createElement('input');score.type='number';score.className='score';score.min=1;score.max=10;
    score.value=r.scores[name]??''; score.oninput=()=>{r.scores[name]=Number(score.value)||null;count()};label.append(score);row.append(label);a.append(row);
    for(const error of problems){
      const item=document.createElement('label'),f=document.createElement('input');f.type='checkbox';f.checked=r.flags[name].includes(error);
      f.onchange=()=>{r.flags[name]=f.checked?[...r.flags[name],error]:r.flags[name].filter(x=>x!==error);count()};item.append(f,document.createTextNode(error));a.append(item,document.createTextNode(' '));
    }
    $('clips').append(a)
  }
}
data.groups.forEach(g=>$('topic').add(new Option('第 '+g.id+' 组')));
$('topic').onchange=e=>show(e.target.selectedIndex);
$('prev').onclick=()=>show(idx-1);$('next').onclick=()=>show(idx+1);
$('play').onclick=()=>videos().forEach((v,i)=>{v.currentTime=0;v.muted=i!==0;v.play()});
$('pause').onclick=pause;
$('note').oninput=()=>{scores[idx].note=$('note').value;count()};
$('export').onclick=()=>{
  const reviewer=$('speaker').value.trim(); if(!reviewer) return alert('请输入个人评审代号。');
  const unfinished=scores.findIndex(r=>!valid(r));
  if(unfinished>=0){show(unfinished);return alert('请为三条片分别打分，勾选硬伤后请写明原因。')}
  const object=URL.createObjectURL(new Blob([JSON.stringify({batch:data.batch,reviewer,scores},null,2)],{type:'application/json'}));
  const link=document.createElement('a');link.href=object;link.download='ballot-'+reviewer+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(object),3000)
};
show(0);count()
</script></html>"""

def sheet(folder,plan):
    # 3 angles (columns) x 3 moments (rows). Sampling only the original encoded frame data.
    wide=plan['aspect']=='16:9'
    w,h=(576,324) if wide else (288,512)
    frames=[s['start']+int(.75*s['frames']) for s in plan['shots']]
    cmd=['ffmpeg','-nostdin','-loglevel','error','-threads','2']
    for code in 'XYZ':
        cmd+=['-i',folder/f'{code}.mp4']
    select='+'.join('eq(n\\,%d)'%f for f in frames)
    graph=';'.join(f'[{i}:v]select={select},scale={w}:{h}:flags=lanczos,tile=1x3:padding=6:color=0x17212a,pad=iw+6:ih:0:0:0x17212a[s{i}]' for i in range(3))
    graph+=';[s0][s1][s2]hstack=inputs=3[out]'
    subprocess.run(cmd+['-filter_complex',graph,'-map','[out]','-an','-frames:v','1','-q:v','2','-y',folder/'sheet.jpg'],
                   check=True,timeout=45)
    assert (folder/'sheet.jpg').stat().st_size>5000

def bundle(root,out):
    guard(root)
    if out.exists() and any(out.iterdir()):raise ValueError('Choose an empty blind-study output')
    public=out/'review'
    audit=out/'audit'
    audit.mkdir(parents=True)
    public.mkdir()
    rng=random.SystemRandom()
    groups=list(range(1,13));rng.shuffle(groups)
    # Counterbalance every order over the 12 groups. Never disclose the key inside the review folder.
    orders=['ABC','ACB','BAC','BCA','CAB','CBA']*2
    rng.shuffle(orders)
    batch='%032x'%rng.getrandbits(128)
    mapping=dict(batch=batch,groups=[])
    inputs=dict(batch=batch,groups=[])
    seen={}
    for n,(topic,order) in enumerate(zip(groups,orders),1):
        tag=f'{topic:02d}'
        blind=f'{n:02d}'
        dest=public/blind
        dest.mkdir()
        plans=[]
        for slot,arm in zip('XYZ',order):
            src=root/arm/tag
            plan=load(src/'clock.json')
            assert plan['video']==sha(src/'film.mp4') and plan['fps']==60
            assert plan['decode']['moving']>0 and plan['decode']['audioSeconds']>0
            if arm in 'BC':
                a,b,c=[s['layoutMode'] for s in plan['shots']]
                assert a!=b and b!=c
            assert seen.setdefault(arm,(plan['stage'],plan['helper']))==(plan['stage'],plan['helper'])
            shutil.copyfile(src/'film.mp4',dest/f'{slot}.mp4')
            dump(audit/f'{tag}-{arm}.json',plan)
            plans.append(plan)
        assert all(len({p[k] for p in plans})==1 for k in ('aspect','frames','sound','audio'))
        assert all(p['script']==plans[0]['script'] for p in plans)
        assert all([(s['line'],s['frames'],s['start'],s['track']) for s in p['shots']]==
                   [(s['line'],s['frames'],s['start'],s['track']) for s in plans[0]['shots']] for p in plans)
        sheet(dest,plan)
        mapping['groups'].append(dict(id=blind,topic=topic,category='science' if topic<=6 else 'business',
                                      aspect=plan['aspect'],order=order))
        inputs['groups'].append(dict(id=blind,aspect=plan['aspect'],lines=[s['line'] for s in plan['shots']]))
        print('blind group',blind,'PASS')
    assert seen['B']==seen['C']
    dump(audit/'key.json',mapping)
    dump(public/'groups.json',inputs)
    (public/'index.html').write_text(REVIEW.replace('__REPLACE__',json.dumps(inputs,ensure_ascii=False)))
    for group in range(2):
        for ext in ['.png','.json']:
            shutil.copyfile(root/f'reference/{group}{ext}',audit/f'reference-{group}{ext}')

def score(key,ballots):
    """Pairwise majority only. Equal scores do not count as wins. Third ballot breaks disagreement."""
    groups=key['groups']; ids={g['id'] for g in groups}
    assert len(groups)==len(ids)==12
    assert len(ballots) in (2,3)
    assert len({b['reviewer'].strip() for b in ballots if b['reviewer'].strip()})==len(ballots)
    matrix=[]
    for b in ballots:
        assert b['batch']==key['batch'] and len(b['scores'])==len(ids)
        rows={r['id']:r for r in b['scores']}
        assert rows.keys()==ids
        for r in rows.values():
            assert set(r['scores'])==set('XYZ')==set(r['flags'])
            assert all(type(v) is int and 1<=v<=10 for v in r['scores'].values())
            assert all(isinstance(v,list) for v in r['flags'].values())
        matrix.append(rows)
    report=dict(wins={},unresolved=[],defects=[],result='HOLD')
    for g in groups:
        for j,rows in enumerate(matrix):
            row=rows[g['id']]
            flags=row['flags']['XYZ'[g['order'].index('C')]]
            if flags:report['defects'].append(dict(group=g['id'],flags=flags,assessor=j+1,note=row.get('note','')))
    for rival in 'AB':
        wins=dict(total=0,science=0,business=0)
        wins.update({'16:9':0,'9:16':0})
        for g in groups:
            def vote(rows):
                x=rows[g['id']]['scores']
                a,b=[x['XYZ'[g['order'].index(m)]] for m in ('C',rival)]
                return (a>b)-(a<b)
            votes=[vote(r) for r in matrix]
            if votes[0]!=votes[1] and (len(votes)<3 or len(set(votes))==3):
                report['unresolved'].append(dict(group=g['id'],vs=rival))
            elif votes.count(1)>=2:
                for k in ['total',g['category'],g['aspect']]:wins[k]+=1
        report['wins'][rival]=wins
    if (not report['unresolved'] and not report['defects'] and
            all(wins['total']>=threshold and all(wins[k]>=4 for k in ('16:9','9:16','science','business'))
                for wins,threshold in zip(report['wins'].values(),[10,8]))):
        report['result']='PASS'
    return report

if __name__=='__main__':main()

"""Offline BUG-143-02 and BUG-144-01 replays. Only synthetic films are approved."""
from pathlib import Path
import hashlib
import json
import re
import subprocess as sp
import sys
import unicodedata

sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
from blind143 import receipts
box=Sandbox(*sys.argv[1:])
import media

# A separate, local Vision observer checks exported pixels, independently of clock.json.
swift=box.base/'AmountOCR.swift'
swift.write_text("""
import Foundation
import Vision
var data = [String:[String]]()
for file in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath:file)
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans","en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(url:url,options:[:]).perform([request])
    data[url.lastPathComponent] = (request.results ?? []).compactMap{$0.topCandidates(1).first?.string}
}
FileHandle.standardOutput.write(try JSONEncoder().encode(data))
""")
ocr=box.base/'AmountOCR'
sp.run(['/usr/bin/swiftc','-module-cache-path',box.base/'modules',swift,'-o',ocr],
       env=box.env,check=True,timeout=150)
frames=box.base/'frames'
frames.mkdir()
report={}
palette=dict(base='#F4F2FF',surfaceDark='#8899BB',ink='#888888',accent='#EE5871',
             aux='#987654',warn='#CA3840',mint='#2FA192')
packs={}
for version in (1,2):
    style=dict(schemaVersion=version,id='style_amount'+str(version),name='价签实验'+str(version),
               baseWorld='apple_white_lab',palette=palette,
               videoPromptPrefix='soft studio',codeSceneHint='展示实际费用')
    packs[version]=box.job(op='styleClone',action='save',theme=style)['id']


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def one(key,version,title,line,new,old_number,new_number,source=None,*,preserve=False):
    settings=dict(engine='local',channelId='ch_amount',voice='Tingting',rate=218,
                  world='apple_white_lab',aspect='16:9')
    if version:
        settings.update(styleId=packs[version])
    shot=dict(line=line,visual=title,title=title,track='card')
    if source:
        shot.update(track='code',code=source)
    answer=box.job(op='batch',count=1,allowRepeat=True,recipe=settings,
                   topics=[dict(title='返工测试 '+key,shots=[shot])])
    assert answer['complete']==1, answer
    first=answer['films'][0]
    original=sha(first['path'])
    before=json.loads((Path(first['folder'])/'clock.json').read_bytes())['shots'][0]
    assert first['fallback']==0 and before.get('code')==source, before
    row=box.job(op='redo',id=first['id'],index=0,expectedPath=first['path'],recipe=settings,line=new)
    assert sha(first['path'])==original and row['path']!=first['path']
    plan=json.loads((Path(row['folder'])/'clock.json').read_bytes())
    current=plan['shots'][0]
    assert current['line']==new and current['substituted'] is False and not current['errors'],current
    assert current['track']==shot['track'] and current['attempts']<=1
    assert row['fallback']==plan['fallback']==0 and row['state']=='awaiting_human'
    if preserve:
        assert source and current['mode']=='code' and current['code']==source, (key,current)
    elif source:
        assert current['mode']=='code' and 'kit.semantic(' in current['code']
    for field in ('code','visual','title','metric','labels','cueWords','line'):
        if preserve and field=='code':
            continue  # The tooth count is intentionally identical to the old price.
        assert old_number not in str(current.get(field,'')),(key,field,current)
    assert all(old_number not in cue['word'] for cue in current['cues'])
    clip=media.visual(row['path'],plan['frames'],audio=True)
    collected=False
    if key=='2B':
        checked=box.job(op='approve',ids=[row['id']],expectedPaths={row['id']:row['path']})
        assert checked['approved']==1
        receipt=box.job(op='styleClone',action='collect',id=row['id'],index=0,styleId=packs[2])
        exemplar=receipt['draft']['exemplars'][0]
        assert exemplar['approved'] and exemplar['code']==current['code']
        collected=True
    paths=[]
    for portion in (0.55,0.82):
        path=frames/f'{key}-{round(portion*100)}.jpg'
        media.ff('-ss',str(plan['frames']*portion/60),'-i',row['path'],'-frames:v','1','-q:v','1',path)
        paths.append(path)
    expected[key]=(old_number,new_number,paths)
    report[key]=dict(original=original,revised=sha(row['path']),version=version,corrected=current,
                     originalTitle=title,physical=clip,collected=collected)



# Both drawings print the initial price but keep it out of quoted text and
# arrays. Changing the script must invalidate the numeric argument or branch.
helper="""export function createScene(kit,spec) {
  const {accent,aux,drawEtchedLabel,roundBox}=kit
  function bar(y,name,price,col,p) {
    drawEtchedLabel(-.75,y-.12,name,{sizeU:.09,serif:false,align:'left'})
    drawEtchedLabel(.75,y-.14,price+'元',{sizeU:.145,weight:700,align:'right'})
    roundBox(0,y+.06,1.5*(price/40)*Math.min(1,.2+p),.12,.02,'glass',col)
  }
  return (frame,t,p)=>{
    kit.camera({x:0,y:0,zoom:1+.03*p,rot:0})
    bar(-.26,"直接买",36,aux,p)
    bar(.28,"凑单包邮",40,accent,p)
  }
}"""
ternary="""export function createScene(kit,spec) {
  const {accent,aux,drawEtchedLabel,roundBox}=kit
  return (frame,t,p)=>{
    kit.camera({x:0,y:0,zoom:1+.03*p,rot:0})
    for(let i=0;i<2;i++){
      const price=i===0 ? 36 : 40
      const name=i===0 ? "直接买" : "凑单包邮"
      const y=i*.54-.26
      drawEtchedLabel(-.75,y-.12,name,{sizeU:.09,serif:false,align:'left'})
      drawEtchedLabel(.75,y-.14,price+'元',{sizeU:.145,weight:700,align:'right'})
      roundBox(0,y+.06,1.5*(price/40)*Math.min(1,.2+p),.12,.02,'glass',i?accent:aux)
    }
  }
}"""
geometry="""export function createScene(kit,spec) {
  return (frame,t,p)=>{
    kit.gear(0,-.14,.32,18,p*4)
    kit.drawEtchedLabel(0,.44,spec.line,{sizeU:.115,maxWidthU:1.78,serif:false})
  }
}"""

expected={}
one('2A',2,'算总账','直接买36元，凑单包邮40元。','直接买28元，凑单包邮40元。','36','28',
    receipts('直接买',36,'凑单包邮',40))
one('2B',2,'算总价','两升装10元，三升装12元。','两升装10元，三升装15元。','12','15',
    "export function createScene(kit,spec){return (f,t,p)=>kit.chart('compare',[10,12],p)}")
one('2C',2,'票价20元','单买车票每人二十元。','单买车票每人二十五元。','20','二十五')
for version in (0,1):
    one('2D-'+str(version),version,'月费50元','会员月费50元。','会员月费35元。','50','35')
one('R1',2,'门票最高50元','门票价格30-50元。','门票价格30-40元。','50','40')
one('R2',2,'门票30-50元','门票三十到五十元。','门票三十到四十元。','50','四十')
for key,code in [('H1',helper),('H2',ternary)]:
    one(key,2,'算总账','直接买36元，凑单包邮40元。','直接买28元，凑单包邮40元。','36','28',code)
one('U1',2,'限时7.5折','两件合起来打了七五折。','两件合起来打了六折。','7.5','六折')
one('U2',2,'单价3.5元','每包只要3块5。','每包只要3块8。','3.5','3块8')
one('U3',2,'大瓶1.5升','大瓶容量1500毫升。','大瓶容量2000毫升。','1.5','2000')
one('G1',2,'订阅成本','2026年月费18元。','2026年月费28元。','18','28',geometry,preserve=True)
detected=json.loads(sp.check_output([ocr,*sorted(frames.glob('*.jpg'))],env=box.env,timeout=150))
assert len(expected)==13 and len(detected)==26
for key,(old_number,new_number,paths) in expected.items():
    words={path.name:detected[path.name] for path in paths}
    seen=[unicodedata.normalize('NFKC',re.sub(r'\s+','',text)) for group in words.values() for text in group]
    assert seen and not any(old_number in text for text in seen),(key,words)
    assert any(new_number in text for text in seen),(key,new_number,words)
    if key=='G1':
        assert any('2026' in text for text in seen),words
    report[key]['vision']=words
    print('PASS',key,words,'substituted',report[key]['corrected']['substituted'],'collected',report[key]['collected'])
(box.base/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('PASS 13 isolated films, 26 Vision frames, geometry preservation and post-approval collection')

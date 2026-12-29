"""Direct WebKit regression with encoded frames. Unit/price charts are checked in decoded pixels."""
from pathlib import Path
import hashlib,json,subprocess,sys,re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box=Sandbox(*sys.argv[1:])
import stage_webkit,media,director_plan,visual_facts

out=box.base/'checks'
out.mkdir()
checks={}
def render(name,title,line,component,aspect='16:9',attrs=None):
    shot=dict(title=title,line=line,layoutMode='hero_data',component=component,track='card')
    director_plan.plan([shot],dict(aspect=aspect),manual=True)
    shot.update(attrs or {})
    path=out/(name+'.mp4')
    stage_webkit.render(path,shot,48,'dark_cinema',aspect)
    test=media.visual(path,48,aspect=aspect)
    assert test['moving']>0
    frame=out/(name+'.jpg')
    media.ff('-ss','0.55','-i',path,'-frames:v','1','-q:v','1',frame)
    checks[name]=dict(line=line,metric=shot['metric'],labels=shot['labels'],
        diagram=visual_facts.diagram(line),observations=visual_facts.observations(line),
        frame=hashlib.sha256(frame.read_bytes()).hexdigest(),physical=test)
    print('PASS',name,test['moving'],flush=True)
    return path

for i,aspect in enumerate(['16:9','9:16']):
    tag='flow'+str(i)
    render(tag,'两次反射','两面平行的镜子，让光线拐两次弯。','flow_journey',aspect)
    render('journey'+str(i),'传递信号','信号通过中继站，送到接收机。','flow_journey',aspect)
    render('ordinal'+str(i),'折扣规则','第二件半价，总价从四十降到三十。','timeline_steps',aspect)
    assert not checks['ordinal'+str(i)]['metric']
    for j,(a,b) in enumerate([(4,5),(45,30)]):
        key='bars'+str(i)+str(j)
        path=render(key,'票价对比',f'普通票{a}元，优待票{b}元。','dual_compare',aspect)
        # Within the original H.264, locate the longest contiguous saturated
        # cyan and gold run near each bar. No synthetic expected image.
        w,h=media.dimensions(aspect)
        rgb=media.ff('-ss','0.55','-i',path,'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-')
        assert len(rgb)==w*h*3
        unit=min(w*(.952 if i==0 else .94)/2.27,h*(.628 if i==0 else .624)/1.76)
        runs=[]
        for n in range(2):
            y=int(h*(.488 if not i else .492)+unit*(-.267+n*.726))
            row=rgb[3*y*w:3*(y+1)*w]
            high=[]
            for x in range(w):
                r,g,blue=row[x*3:x*3+3]
                if (g>140 and blue-r>40 if not n else r>162 and r-blue>60):
                    high.append(x)
            assert high, (key,n)
            runs.append(max(high)-min(high)+1)
        ratio=runs[0]/runs[1]
        assert abs(ratio-a/b)<.045,(key,runs,ratio)
        checks[key].update(measuredPixels=runs,ratio=ratio,expectedRatio=a/b)
for key,title,line in [('acoustic','空气传播','声源振动，声波在空气中传播。'),
                       ('receive','传声','声波沿着空气传播，耳膜随之振动。'),
                       ('strike','敲击','鼓面振动，引起周围空气振动。'),
                       ('ice','相变','温度适宜时，固态物质直接升华成气体。'),
                       ('cool','凝结','水蒸气遇冷，凝结成小水滴。'),
                       ('hot','蒸发','水从液面蒸发，变成水蒸气。'),
                       ('electric','并联电路','电流分流，进入并联支路。'),
                       ('mirror','光线方向','光照到平面镜，发生镜面反射。'),
                       ('glass','界面折射','光线从空气斜射进入玻璃。')]:
    render(key,title,line,'flow_journey')
    assert checks[key]['diagram']
render('reverse','光路','光从水里斜射入空气，折射角比水里更大。','flow_journey')
assert not checks['reverse']['diagram']
render('spoken','每包价格','每包只要3块8。','concept_focus')
assert not checks['spoken']['metric'] and not checks['spoken']['observations']
render('subject','购物','两份同样多，选乙店能省十元。','metric_impact')
render('question','冬天的窗户为什么会结霜','冬天的窗户为什么会结霜','concept_focus')
# A numeric literal in a chart cannot be licensed by an ordinal anywhere in title or speech.
for idx,(word,num) in enumerate([('第二件',2),('第三人',3),('第12件',12),('第 十二件',12)]):
    shot=dict(title=word,line=word+'免单。',layoutMode='hero_data',component='concept_focus',
              code="export function createScene(kit,spec){return (f,t,p)=>kit.chart('bar',["+str(num)+"],p)}")
    path=out/f'reject{idx}.mp4'
    try:stage_webkit.render(path,shot,18)
    except ValueError as e:
        assert '图表需要真实数值' in str(e) and not path.exists(),str(e)
    else:raise AssertionError(word)
swift=box.base/'ReadLabels.swift'
swift.write_text("""
import Foundation
import Vision
var result=[String:[String]]()
for f in CommandLine.arguments.dropFirst(){
  let url=URL(fileURLWithPath:f)
  let o=VNRecognizeTextRequest()
  o.recognitionLevel = .accurate
  o.recognitionLanguages=["zh-Hans","en-US"]
  o.usesLanguageCorrection=false
  try VNImageRequestHandler(url:url,options:[:]).perform([o])
  result[url.lastPathComponent]=(o.results ?? []).compactMap{$0.topCandidates(1).first?.string}
}
FileHandle.standardOutput.write(try JSONEncoder().encode(result))
""")
reader=box.base/'read'
subprocess.run(['/usr/bin/swiftc','-module-cache-path',box.base/'modules',swift,'-o',reader],check=True,env=box.env)
ocr=json.loads(subprocess.check_output([reader,*sorted(out.glob('*.jpg'))],env=box.env,timeout=100))
for key,result in checks.items():result['ocr']=ocr[key+'.jpg']
for k,phrase in [('spoken','3块8'),('reverse','射入空气'),('question','冬天的窗户为什么会结霜'),('subject','选乙店能省十元')]:
    assert phrase in re.sub(r'\s+','',''.join(checks[k]['ocr'])),(k,checks[k]['ocr'])
for i in ['0','1']:
    for prefix,labels in [('flow',['两面平行的镜子','让光线拐两次弯']),('journey',['信号通过中继站','送到接收机'])]:
        text=re.sub(r'\s+','',''.join(checks[prefix+i]['ocr']))
        assert checks[prefix+i]['labels']==labels
        assert labels[1] in text,(prefix,i,text)
        if prefix=='flow':
            # Vision sometimes drops 的 even from a crop of these seven
            # characters. Check the full span and seven individual glyph cells.
            w,h,y,advance=(1920,1080,263,38) if i=='0' else (1080,1920,639,44)
            gray=media.ff('-i',out/f'flow{i}.jpg','-pix_fmt','gray','-f','rawvideo','-')
            cells=[sum(gray[r*w+x]>188 for r in range(y-25,y+26)
                      for x in range(w//2+(k-3)*advance-advance//2+3,w//2+(k-3)*advance+advance//2-3))
                      for k in range(7)]
            assert min(cells)>60 and labels[0].replace('的','') in text.replace('的',''), (text,cells)
            checks[prefix+i]['glyphPixels']=cells
        else:
            assert labels[0] in text,(prefix,i,text)
    assert not any(t.strip()=='二件' for t in checks['ordinal'+i]['ocr'])
(out/'checks.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2))
print('PASS 23 encoded clips, two ratios both directions in two aspects, 4 ordinal controls, Vision and seven glyph cells')

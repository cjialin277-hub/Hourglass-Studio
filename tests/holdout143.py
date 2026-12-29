"""Unseen storyboard suite. Same offline measurement and score protocol as blind143.py."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind143 as blind

blind.CORPUS=[
    [
        ('回声测距','声呐怎样测出距离？',['发射声波','收到回声'],'声呐','回声测距'),
        ('声音往返','声波遇到目标，反射回来。',['发射','目标','接收'],'反射','往返路程'),
        ('匀速往返，双方静止','声速乘往返时间，再除以二。',['声速','往返时间'],'除以二','声速×往返时间÷2'),
    ],[
        ('水从海面到云层','海水蒸发，变成水蒸气。',['海水','水蒸气'],'蒸发','液态变气态'),
        ('冷却凝结','水蒸气遇冷，能凝结成小水滴。',['水蒸气','小水滴'],'凝结','气态变液态'),
        ('液态云','大量小水滴，组成了云。',['小水滴','云'],'小水滴','小水滴成云'),
    ],[
        ('两灯并联','两盏灯并联，关掉一盏。',['电源','两条支路'],'并联','并联'),
        ('只断开上支路','另一条支路，仍然是通路。',['上路断开','下路连通'],'通路','单独通路'),
        ('电源正常','所以另一盏，还亮着。',['并联','独立通路'],'亮着','另一盏仍亮'),
    ],[
        ('五十元商品，优惠二选一','商品五十元，减五元或打八折。',['立减5元','打八折'],'八折','原价50元'),
        ('比较实付','立减后四十五元，八折后四十元。',['立减后45元','八折后40元'],'四十元','八折后40元'),
        ('八折相比立减','选八折，再省五元。',['八折','立减'],'五元','再省5元'),
    ],[
        ('两种瓶装水','两升装十元，三升装十二元。',['2升装10元','3升装12元'],'三升装','比较单价'),
        ('折合每升','每升分别是五元和四元。',['小瓶每升5元','大瓶每升4元'],'四元','大瓶4元每升'),
        ('三升装相比两升装','三升装，每升省一元。',['大瓶','小瓶'],'一元','每升省1元'),
    ],[
        ('四人平摊车费','单买票每人二十元，包车共六十元。',['票价每人20元','包车共60元'],'包车','四人平摊'),
        ('每人分摊','四人平摊包车费，每人十五元。',['车票20元','平摊15元'],'十五元','包车每人15元'),
        ('包车相比买票','这样每人少花五元。',['包车','车票'],'五元','每人省5元'),
    ]
]


ECHO = blind.LEADER+"""
    roundBox(-.768,0,.237,.71,.043,'metal',ink)
    roundBox(-.643,0,.055,.53,.018,'glass',accent)
    drawEtchedLabel(-.74,.517,'声呐',{sizeU:.091,serif:false})
    roundBox(.797,0,.11,.888,.022,'metal',aux)
    drawEtchedLabel(.78,.565,'目标',{sizeU:.091,serif:false})
    const a=ease(p/.55),b=ease((p-.42)/.58)
    const q='M-.601 -.186 H.737', r='M.737 .186 H-.601'
    svgPath(q,{col:accent,width:.013,trimEnd:a})
    if(a>.96)svgPath('M.616 -.248 L.737 -.186 L.616 -.124',{col:accent,width:.02})
    if(b>.95)svgPath('M-.48 .124 L-.601 .186 L-.48 .248',{col:aux,width:.02})
    svgPath(r,{col:aux,width:.013,trimEnd:b})
    flowParticles(q,7,p*1.7,{col:accent})
    if(b>0)flowParticles(r,7,p*1.7,{col:aux})
    drawEtchedLabel(.06,-.38,'声波发出',{sizeU:.097,alpha:a,serif:false})
    drawEtchedLabel(.06,.375,'回声返回',{sizeU:.097,alpha:b,serif:false})
    halo(.746,0,.224,.321,aux,v*.41)
  }
}"""
CONDENSE = blind.LEADER+"""
    for(let i=0;i<32;i++){
      const angle=i*2.399+t*.49,d=.18+.18*Math.sin(i*.46)
      const x=-.515+d*Math.sin(angle),y=-.058+d*Math.cos(angle)
      circle(x,y,.012+.01*Math.sin(angle*.68),'goldMetal',accent)
    }
    svgPath('M-.078 0 H.183 M.096 -.073 L.183 0 L.096 .073',{col:aux,width:.014,trimEnd:u})
    drawEtchedLabel(.055,-.196,'冷却',{sizeU:.082,serif:false})
    const path='M.57 -.5 C.506 -.271 .299 -.139 .299 .027 C.299 .417 .84 .417 .84 .027 C.84 -.139 .633 -.271 .57 -.5 Z'
    halo(.57,.074,.359,.449,accent,.26*u)
    if(p>.12)svgPath(path,{col:accent,width:.009,trimEnd:u,fill:'glass',alpha:ease((p-.12)/.51)})
    svgPath('M.49 .188 Q.35 .133 .383 .01',{col:ink,width:.019,trimEnd:v})
    drawEtchedLabel(-.52,.535,'水蒸气',{sizeU:.102,serif:false})
    drawEtchedLabel(.565,.535,'小水滴',{sizeU:.102,alpha:u,serif:false})
  }
}"""
PARALLEL = blind.LEADER+"""
    const wire='M-.83 -.056 V-.359 H-.559 V.359 H.071 M.409 .359 H.822 V-.359 H.409'
    svgPath(wire,{col:ink,width:.009})
    svgPath('M-.83 .056 V.648 H.822 V.359 M-.559 -.359 H-.33 M-.091 -.359 H.071',{col:ink,width:.009})
    line(-.941,-.056,-.719,-.056,ink,.018)
    line(-.886,.056,-.774,.056,ink,.018)
    drawEtchedLabel(-.826,-.186,'+',{sizeU:.096})
    line(-.33,-.359,-.118,-.514,aux,.019)
    for(const x of [-.33,-.091])circle(x,-.359,.021,'goldMetal',aux)
    for(const y of [-.359,.359]){
      if(y>0)halo(.24,y,.51,.465,aux,.43+.22*v)
      circle(.24,y,.168,y<0?'glass':'goldMetal',y<0?ink:aux)
      line(.12,y-.12,.36,y+.12,ink,.012)
      line(.12,y+.12,.36,y-.12,ink,.012)
      drawEtchedLabel(.625,y+(y<0?-.165:.171),y<0?'断开':'连通',{sizeU:.087,serif:false})
    }
    flowParticles('M-.83 -.056 V-.359 H-.559 V.359 H.073 M.409 .359 H.822 V.648 H-.83 V.056',16,p,{col:accent})
  }
}"""

blind.DIAGRAMS=[
    ECHO,CONDENSE,PARALLEL,
    blind.receipts('立减后实付',45,'八折后实付',40),
    blind.receipts('两升装 · 每升',5,'三升装 · 每升',4),
    blind.receipts('买票 · 每人',20,'包车 · 每人',15)
]

def holdout_pack(base,group):
    examples = [
        [('mechanism','声波的往返路径',0),('comparison','冷却与凝结的变化',1)],
        [('comparison','比较两种优惠的实际支出',3),('data','比较相同容量的单价',4)]
    ][group]
    grammar,hint=[
        ('先提出问题，再用路径、状态和支路变化说明原理，最后给出适用条件与结论。','用往返方向箭头、聚集的微粒或带开关的回路表达机制。'),
        ('先交代比较条件，统一计量口径，最后保留差额方向和单位。','双栏同尺度对照实付价格、每升单价或每人分摊金额。')
    ][group]
    layouts=['full_stage','hero_data','top_bottom']
    return blind.style_clone.clean_theme(dict(base,schemaVersion=2,revision=1,
        name=['知识图解','商业拆解'][group],codeSceneHint=hint,analysisMeta=dict(provider='manual'),
        director=dict(visualMetaphorStyle=grammar,codeSceneHint=hint,
                      videoPromptPrefix=base['videoPromptPrefix'],avoidCliches=['无关齿轮','无关机柜']),
        layout=dict(allowed16x9=layouts,allowed9x16=layouts,maxConsecutiveSameLayout=1,subjectFraction=[.53,.73]),
        pacing=dict(trackMix=dict(card=2/3,code=1/3,video=0,avatar=0),shotSecondsRange=[1.2,3.8],maxConsecutiveSameTrack=2),
        exemplars=[dict(id=f'ex_{i+1:02d}',role=role,approved=True,layout='full_stage',summary=summary,code=blind.DIAGRAMS[d])
                   for i,(role,summary,d) in enumerate(examples)]))

blind.pack=holdout_pack

if __name__=='__main__':blind.main()

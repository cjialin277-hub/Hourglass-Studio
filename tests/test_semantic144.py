"""Spoken facts and offline illustration dispatch, without network or rendering."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import director_plan as dp
import visual_facts as vf
import media

class Semantic(unittest.TestCase):
    def test_ordinals(self):
        for word in ('第二件','第3人','第十二件','第 １２ 件','第  二十三人','第100件','第三人','第二十人','每人','每一件'):
            line=word+'半价，结伴更省。'
            s=dict(line=line,metric=word[1:].strip(),labels=[word[1:]])
            dp._semantic(s,0)
            self.assertEqual('',s['metric'],line)
            self.assertNotIn(word[1:],s['labels'])
            self.assertNotIn(word[1:].strip(),media.cue_words(s,[word[1:].strip()]))
        for word in ('第二件半价，总价从四十降到三十。','第三人免单，结伴更省。'):
            s=dp.plan([dict(line=word,track='card')],{})[0]
            self.assertFalse(s['metric'])
            self.assertIn(word.split('，')[0],s['labels'])
            self.assertNotEqual('metric_impact',s['component'])
    def test_metric_context(self):
        for phrase,expected in [('第三件只需5元','5元'),('打八折','八折'),('装满3.5升','3.5升'),
                ('总计1,200.5元','1,200.5元'),('成本下降20%','下降20%'),('水量两升','两升')]:
            self.assertEqual(vf.metrics(phrase),[expected])
    def test_complete_cue(self):
        line='冬天的窗户为什么会结霜'
        self.assertEqual(media.cue_words(dict(line=line)),[line])
        self.assertEqual(media.cue_words(dict(line='长'*30)),[])
        self.assertEqual(vf.diagram('固态物质直接升华成气体。'),'sublime')
        self.assertFalse(vf.observations('甲店每页3元，乙店每本2元。'))
    def test_pairs(self):
        for line,values in [('小瓶4元，大瓶5元。',[4,5]),('红店每页0.6元，蓝店每页0.4元。',[.6,.4]),('原价四十元，现价三十元。',[40,30]),
            ('两升装10元，三升装12元。',[10,12]),('甲1,299元，乙９８０元。',[1299,980]),
            ('旧款0.8升，新款1.6升。',[.8,1.6]),('甲组零件0元，乙组零件10元。',[0,10])]:
            rows=vf.observations(line)
            self.assertEqual([x['value'] for x in rows],values,line)
            self.assertTrue(all(r['word'] in r['label'] and r['label'] in line for r in rows))
    def test_compound(self):
        for line in ('一瓶三元五角，一袋三元二角。','A用1分30秒，B用2分10秒。','A用1小时30分，B用2小时10分。','A是3元5角，B是3元2角。'):
            self.assertEqual(vf.observations(line),[])
            self.assertEqual(vf.metrics(line),[])
            self.assertFalse(set(media.cue_words(dict(line=line))) & {'1','3元','30秒'})
    def test_colloquial_price_is_one_phrase(self):
        for price in ('3块8','三块八','3块半','三元五','3圆8','３块８','三块钱八'):
            line='每包只要'+price+'。'
            with self.subTest(price=price):
                self.assertEqual(vf.metrics(line),[])
                self.assertEqual(vf.observations(line+'另一包4块5。'),[])
                cues=media.cue_words(dict(line=line,title=price[:-1]),
                                    [price[0],price[:-1],price[-1],line[:-2]])
                self.assertEqual(cues,[line[:-1]])
                shot=dp.plan([dict(line=line,track='card',cueWords=cues)],{})[0]
                self.assertFalse(shot['metric'])
                self.assertEqual(shot['labels'],[line[:-1]])
                self.assertNotEqual(shot['component'],'dual_compare')
        self.assertEqual(vf.metrics('饼干3块一包'),['3块'])
        for price in ('3块','三块钱','3圆'):
            self.assertEqual(vf.metrics('每包只要'+price+'。'),[price])
    def test_refraction_direction(self):
        for line in ('光从水里斜射入空气，折射角比水里更大。','光由玻璃射向空气，比玻璃中偏得更远。',
                     '光线从水中射入空气,在水里更慢。','光从空气进入水中，再从水里射入空气。',
                     '光通过空气，随后进入玻璃。','光从空气垂直射入水中。','光从空气中的水滴射入空气。'):
            self.assertEqual(vf.diagram(line),'',line)
        for line in ('光从空气斜射入水中，折射角更小。','光由空气中射向水里。','光从空气进入玻璃。'):
            self.assertEqual(vf.diagram(line),'refract',line)
    def test_ambiguous_axis(self):
        for line in ('原价40元，少付5元。','最高40元，至少15元。','每人8元，团体40元。',
                     '原价18元，新价打八折。','温度-5度，温度3度。','时间5秒，路程10米。',
                     '第二件半价，第三件免单。','大约60件，收到12件。','电视3万元，杂费1元。',
                     '单件8元或10元，套装20元。','甲组0元，乙组0元。','会员每周10元，散客每次8元。','A月付20元，B年付180元。','一组10元/斤，二组7元/克。'):
            self.assertEqual(vf.observations(line),[],line)
    def test_hero_preserves_content(self):
        s={'line':'两面平行的镜子，让光线拐两次弯。','layoutMode':'hero_data','component':'flow_journey'}
        dp.plan([s],{},manual=True)
        self.assertEqual(s['component'],'flow_journey')
        self.assertEqual(s['labels'],['两面平行的镜子','让光线拐两次弯'])
        self.assertFalse(s['metric'])
    def test_science_predicates(self):
        for line,key in [('空气振动产生声波','sound'),('水汽凝结成水滴','condense'),('液态水蒸发成水蒸气','evaporate'),
             ('光从空气斜射进入玻璃','refract'),('两面平行的镜子，让光线拐两次弯','periscope'),
             ('电流在并联支路分流','parallel'),('光照在平面镜上','reflect'),('光不会进入玻璃',''),
             ('两股水流进入同一条河',''),('员工并不讨论声波',''),('声音在真空中不传播。',''),('股市蒸发了三百亿元。',''),('凝结了科学家的智慧。','')]:
            self.assertEqual(vf.diagram(line),key)
if __name__=='__main__':unittest.main(verbosity=2)

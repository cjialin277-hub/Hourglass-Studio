"""Copy-only numeric changes must remain accurate and offline, regardless of style."""
from decimal import Decimal
from pathlib import Path
import sys
import unittest

source=Path(__file__).resolve().parents[1]/'executor'
if __name__=='__main__' and len(sys.argv)>1 and not sys.argv[1].startswith('-'):
    source=Path(sys.argv.pop(1)).resolve()
    assert 'Applications' not in source.parts
sys.path.insert(0,str(source))
import edit
import numeric_edit


class Amount(unittest.TestCase):
    def revise(self, old, new, title, code='', version=2, track='code', visual=None, request=None, **fields):
        opts=dict(aspect='16:9',engine='api',motionEngine='api',imageModel='synthetic')
        if version:
            opts['customTheme']=dict(schemaVersion=version)
        shot=dict(line=old,title=title,visual=visual or title,track=track,code=code,labels=[title],
                  metric=title,cueWords=[title],**fields)
        fresh=shot.copy()
        self.assertTrue(edit._change_line(dict(shots=[fresh]),0,new))
        changed=edit._revise_design(fresh,shot,request or {},opts,0,track,True)
        if not request:
            self.assertFalse(changed)
            self.assertNotIn('imageModel',opts)
            if track=='code':
                self.assertEqual(opts['engine'],'local')
                self.assertNotIn('motionEngine',opts)
        return fresh

    def test_second_round_fixtures(self):
        for tag,old,new,label,code in [
            ('R1','门票价格30-50元。','门票价格30-40元。','门票最高50元',''),
            ('R2','门票三十到五十元。','门票三十到四十元。','门票30-50元',''),
            ('H1','直接买36元，凑单包邮40元。','直接买28元，凑单包邮40元。','36元','bar(-.26,"直接买",36,aux,p)'),
            ('H2','直接买36元，凑单包邮40元。','直接买28元，凑单包邮40元。','36元','const price=i===0?36:40'),
            ('U1','两件合起来打了七五折。','两件合起来打了六折。','限时7.5折','label("75%")'),
            ('U2','每包只要3块5。','每包只要3块8。','单价3.5元','draw(3.5)'),
            ('U3','大瓶容量1500毫升。','大瓶容量2000毫升。','大瓶1.5升','label("1.5升")')]:
            with self.subTest(tag):
                fresh=self.revise(old,new,label,code)
                self.assertEqual((fresh['title'],fresh['visual']),(new[:16],new))
                self.assertFalse(fresh.get('code'))
        geometry='kit.gear(0,-.14,.32,18,p*4);kit.drawEtchedLabel(0,.44,spec.line)'
        fresh=self.revise('2026年月费18元。','2026年月费28元。','2026年',geometry)
        self.assertEqual((fresh['code'],fresh['title']),(geometry,'2026年'))

    def test_equivalent_units_and_aliases(self):
        for left,right in [('七五折','75%'),('八折','80%'),('三块半','3.5元'),('五角','0.5元'),
                           ('5毛','0.5元'),('5分','0.05元'),('三块五','3.5元'),('1500毫升','1.5升'),
                           ('1.5L','1500mL'),('一千克','1000克'),('1公斤','1000g'),('半径1米','100厘米'),
                           ('1千米','1公里'),('2小时','120分钟'),('1分钟','60秒'),('2米','2000毫米')]:
            for old,label in [(left,right),(right,left)]:
                with self.subTest(old=old,label=label):
                    self.assertFalse(numeric_edit._changed(old,label))
                    fresh=self.revise(old,'没有了',label,"label('"+label+"')")
                    self.assertEqual(fresh['title'],'没有了')
                    self.assertNotIn('code',fresh)
        fresh=self.revise('单价50元','单价40元','50毫升','label("50毫升")')
        self.assertEqual((fresh['title'],fresh['code']),('50毫升','label("50毫升")'))

    def test_both_endpoints_and_scale_only_labels(self):
        for old,new,label in [('饼干3块一包','饼干5块一包','单价3元'),
                              ('饮料3块一瓶','饮料4块一瓶','每瓶3元'),
                              ('三元五','三元八','每瓶3.5元'),
                              ('票价30元-50元','票价30元-40元','最高50元'),
                              ('长度20厘米 − 30厘米','长度20厘米到40厘米','最高30厘米'),
                              ('年费5万元','年费6万元','年费5万'),
                              ('年费五万','年费六万','年费50000元'),
                              ('年费50000元','年费60000元','年费5万')]:
            with self.subTest(label=label):
                fresh=self.revise(old,new,label,"label('"+label+"')")
                self.assertEqual((fresh['title'],fresh['visual']),(new,new))
                self.assertNotIn('code',fresh)

    def test_range_sign_and_arithmetic(self):
        for sep in ['-','−','~','～','到','至',' - ']:
            self.assertFalse(numeric_edit._changed('30'+sep+'50元','30到50元'))
        self.assertEqual(list(numeric_edit._quantities('-30--20度')), [(-30,''),(-20,'度')])
        self.assertEqual(list(numeric_edit._quantities('3元5件')),[(3,'元'),(5,'件')])
        for code in ['const n=(40 - 36)','const n=36 / 40','label(format((36)))',
                     'const amount=ok?36:40','draw(0,36,p)','kit.drawEtchedLabel(0,0,(36+1))']:
            self.assertTrue(numeric_edit._obsolete_scene(code,{36}),code)
        for name in ['gear','roundBox','circle','line','arcStroke','halo','ticks']:
            self.assertFalse(numeric_edit._obsolete_scene('kit.'+name+'(0,p*36,36,p)',{36}))

    def test_yuan_jiao_fen(self):
        for a,b,n in [('三元五角','三元六角','3.50'),('3块5毛','3元6角','3.5'),('3元零5分','3元零7分','3.05'),('三元五角九分','三元五角八分','3.59')]:
            fresh=self.revise('每份'+a,'每份'+b,'单价'+n+'元',"kit.chart('compare',["+n+",5],p)")
            self.assertNotIn('code',fresh)
            self.assertNotIn(n,str(fresh))

    def test_2a_numeric_array(self):
        fresh=self.revise('直接买36元，凑单包邮40元。','直接买28元，凑单包邮40元。','总价',
                          "const a=[36,40];kit.drawEtchedLabel(0,0,a[i]+'元')")
        self.assertNotIn('code',fresh)
        self.assertNotIn('36',str(fresh))

    def test_2b_chart_and_reordered_series(self):
        for new in ('两升装10元，三升装15元。','两升装12元，三升装10元。'):
            fresh=self.revise('两升装10元，三升装12元。',new,'总价',"kit.chart('compare',[10, 12],p)")
            self.assertNotIn('code',fresh)
        fresh=self.revise('票价15元，餐费15元','票价10元，餐费15元','本日开销',
                          "kit.chart('compare',[15,15],p)")
        self.assertNotIn('code',fresh)

    def test_2c_both_scripts_and_decimals(self):
        for old, label, new in (
            ('二十元','20元','二十五元'),('20元','二十元','25元'),
            ('１２．５元','十二点五元','19元'), ('二十万元','200000元','十三万元'),
            ('200000元','二十万元','三十万元'), ('百分之二十','20%','百分之四十'), ('-5度','负五度','5度')):
            title='计量'+label
            fresh=self.revise('旧值'+old,'新值'+new,title,"kit.callout(0,0,1,1,'"+label+"',p)")
            self.assertNotIn('code',fresh)
            self.assertEqual((fresh['title'],fresh['visual']),('新值'+new,'新值'+new))

    def test_2d_builtin_and_v1(self):
        for version in (0,1,2):
            for track in ('code','card'):
                fresh=self.revise('会员月费50元。','会员月费35元。','月费50元',
                                  "const fee=50;label(fee+'元')",version,track)
                self.assertNotIn('50',str(fresh))
                self.assertIn('35',fresh['title'])
                self.assertIn('35',fresh['visual'])

    def test_keep_unrelated_geometry_and_visual(self):
        code='// 售价5元\nkit.gear(0,0,.34,5,p*4);kit.svgPath("M5 .5 L0 0",opt)'
        fresh=self.revise('这杯水只要5元。','这杯水改为12元。','成本',code,visual='展示15元对照组')
        self.assertEqual((fresh['code'],fresh['title'],fresh['visual']),(code,'成本','展示15元对照组'))
        self.assertEqual(fresh['metric'],'12元')

    def test_explicit_visual_and_track_unchanged(self):
        fresh=self.revise('票价5元','票价12元','5元门票','const fee=5;',request={'visual':'左边展示5元硬币作比较'})
        self.assertEqual(fresh['visual'],'左边展示5元硬币作比较')
        self.assertNotIn('5元',fresh['title'])
        self.assertNotIn('code',fresh)

    def test_no_ghost_metric_or_overlay_fallback(self):
        fresh=self.revise('票价5元','入场免费','票价5元',component='metric_impact',
                          layoutMode='media_overlay',fallbackLayout='top_bottom')
        self.assertNotEqual(fresh['component'],'metric_impact')
        self.assertEqual(fresh['fallbackLayout'],'top_bottom')
        self.assertNotIn('5元',str(fresh))

    def test_clause_not_thousands(self):
        fresh=self.revise('套餐1，200元起。','套餐1，250元起。','起价200元',
                          'const values=[200];',visual='首档200元')
        self.assertNotIn('200',str(fresh))
        self.assertNotIn('code',fresh)
        for value in ['1,200元','一千二百元']:
            self.assertEqual(list(numeric_edit._quantities(value)),[(1200,'元')])

    def test_decimal_lexer(self):
        for raw,expected in [('十一',11),('10,225.5',10225.5),('一亿零四万零二',100040002),
                             ('负十三点五',-13.5),('两千三百四十五',2345)]:
            self.assertEqual(numeric_edit.decimal_value(raw),Decimal(expected))
        for source in ["kit.drawEtchedLabel(0,0,20)", "kit.callout(0,0,1,1,20,p)",
                       "const v = 2e1;", "const v=[2_0]", "kit.chart('bar',[10,20])",
                       "label('价'+20)", r"label('\u0032\u0030元')",'label(`20元`)']:
            self.assertTrue(numeric_edit._obsolete_scene(source,{20}),source)
        for source in ["const v=120", "label('205元')", "const price20=4", "kit.gear(0,0,.4,20,p)"]:
            self.assertFalse(numeric_edit._obsolete_scene(source,{20}),source)

    def test_format_only_and_nonfinancial_change(self):
        code="const v=[20,25];label(v[i]+'元')"
        for new in ('票价20元，车费25元。','票价二十元，车费二十五元。','票价20元，车费25元，另收服务费3元。'):
            fresh=self.revise('原票价20元，车费25元。',new,'费用',code)
            self.assertEqual(fresh['code'],code)

if __name__=='__main__':
    unittest.main(verbosity=2)

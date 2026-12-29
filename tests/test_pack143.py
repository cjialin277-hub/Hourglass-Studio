"""Creation-pack contract, combinations and deterministic serial allocation."""
import itertools
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
from style_clone import clean_theme
import creation as c
import director_plan as dp

def fixture(**options):
    theme=dict(schemaVersion=2,id='style_independent',name='知识图解',baseWorld='apple_white_lab',
               palette=dict(base='#F4F2FF',surfaceDark='#8899BB',ink='#888888',accent='#EE5871',aux='#987654',
                            warn='#CA3840',mint='#2FA192'),
               director=dict(videoPromptPrefix='soft studio',codeSceneHint='说明主体与过程'))
    return clean_theme(dict(theme,**options))


class Pack(unittest.TestCase):
    def test_roundtrip(self):
        theme=fixture()
        self.assertEqual(clean_theme(theme),theme)
        self.assertEqual(c.digest(theme),c.digest(dict(theme,digest='ignored')))
        self.assertGreaterEqual(theme['metrics']['contrast'],7)
        self.assertNotIn('channelId',theme)
        self.assertNotEqual(c.digest(theme),c.digest(dict(theme,revision=2)))

    def test_path_fields(self):
        for bad in [dict(channelId='x'),dict(name='../a'),dict(name='http://invalid.test'),
                    dict(motion={'backdropImage':'/etc/hosts'}),dict(metrics={'url':'https://invalid.test'}),
                    dict(exemplars=[dict(id='ex_demo',approved=False)]),dict(revision=-1),
                    dict(layout={'allowed9x16':['split_left']}),dict(analysisMeta=dict(model='A'*530000)),
                    dict(typography={'titleScale':float('nan')}),dict(pacing={'trackMix':{'code':0}})]:
            with self.subTest(bad=list(bad)),self.assertRaises(ValueError):
                fixture(**bad)

    def test_all_adjacent_orders(self):
        count=0
        for size in range(2,6):
            for subset in itertools.combinations(c.LAYOUTS,size):
                for aspect in ('16:9','9:16'):
                    pack=fixture(layout=dict(allowed16x9=list(subset),allowed9x16=list(subset)))
                    rows=[dict(line=x,track='code') for x in ['原理','传播','变化','对比','进入','减少50%','相比','然后','普通']*3]
                    shots=dp.plan(rows,dict(aspect=aspect,customTheme=pack))
                    for a,b in zip(shots,shots[1:]):
                        self.assertTrue({a['layoutMode'],a['fallbackLayout']}.isdisjoint({b['layoutMode'],b['fallbackLayout']}))
                        self.assertTrue({a['component'],a['fallbackComponent']}.isdisjoint({b['component'],b['fallbackComponent']}))
                        safe=set(subset)-{'media_overlay'}
                        if len(safe)==1:
                            # Only one native layout remains. A second local layout
                            # keeps the next shot usable without buying an image.
                            self.assertIn(a['layoutMode'],c.LAYOUTS[:-1])
                        else:
                            self.assertIn(a['layoutMode'],safe)
                        count+=4
                    self.assertTrue(all(len({s['track'] for s in shots[i:i+3]})>=2 for i in range(len(shots)-2)))
        print('Layout pairs',count)

    def test_reserve_manual_choice(self):
        sequence=['top_bottom','full_stage','hero_data']
        layouts=list(c.LAYOUTS[:-1])
        pack=fixture(layout={'allowed16x9':layouts})
        shots=dp.plan([dict(track='card',layoutMode=k,line='示意') for k in sequence],dict(customTheme=pack),manual=True)
        self.assertEqual([s['layoutMode'] for s in shots],sequence)

    def test_units_and_signs(self):
        for token in ['-12.5%', '不超过 3万元','25.5公里','至少五倍']:
            shot=dp.plan([dict(line='演示值'+token,track='card')],{})[0]
            self.assertEqual(shot['metric'],token)

    def test_no_delta_as_total(self):
        for text,token in [('却少付三十元','少付三十元'),('费用增加 12万元','增加 12万元'),('能节省八元','节省八元')]:
            shot=dp.plan([dict(line=text,track='card')],{})[0]
            self.assertEqual(shot['metric'],token)
        pair=dp.plan([dict(line='标准票40元，优惠票25元',metric='40元',track='card')],{})[0]
        self.assertEqual((pair['metric'],pair['component'],pair['labels']),('','dual_compare',['标准票40元','优惠票25元']))

    def test_options_are_peers(self):
        s=dp.plan([dict(line='零售价六十元，减八元或者打九折。',track='card')],{})[0]
        self.assertEqual(s['labels'],['减八元','打九折'])

    def test_limits(self):
        pack=fixture(pacing=dict(trackMix={'avatar':.7,'video':.3}))
        for options in [{},dict(presenter='local',videoModel='demo')]:
            s=dp.plan([dict(line='口播',track='card') for _ in range(30)],dict(customTheme=pack,**options))
            self.assertTrue(all(x['track'] in ('card','code') for x in s))
        rows=[dict(line='销售数量由10件变为20件',track='video',labels=['100件','销售数量'],metric='100件')]
        dp.plan(rows,dict(customTheme=pack))
        self.assertNotEqual(rows[0]['track'],'video')
        self.assertEqual(rows[0]['labels'],['10件','20件'])
        self.assertEqual(rows[0]['metric'],'')
        self.assertEqual(rows[0]['component'],'dual_compare')

    def test_copy_override(self):
        template=dict(locked=True,blocks=[dict(id='a',preferredTrack='card')])
        pack=fixture(pacing=dict(trackMix=dict(code=1)))
        s=dp.plan([dict(line='示例',track='code',blockId='a') for _ in range(3)],
                  dict(customTheme=pack,copyTemplate=template))
        self.assertEqual([x['track'] for x in s],['card']*3)

    def test_examples(self):
        rows=[dict(role=k,layout='full_stage',id='ex_'+k,approved=True,summary='案例'+k)
              for k in ['hook','data','journey','end']]
        snippet=dp.prompt(fixture(exemplars=rows),role='end')
        self.assertEqual(snippet.count('案例'),2)
        self.assertIn('案例end',snippet)
        with self.assertRaises(ValueError):fixture(exemplars=rows+rows)
        with self.assertRaises(ValueError):fixture(exemplars=[dict(rows[0],code='window.alert(1)')])


if __name__=='__main__':unittest.main(verbosity=2)

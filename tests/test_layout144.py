"""Regression for ordered layout pools. Media, speech and provider calls are simulated."""
import itertools
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_pack143 import fixture
import test_produce143 as production
import conductor
import director_plan as dp
from creation import LAYOUTS

OVERLAY='media_overlay'


def orders(sizes):
    for n in sizes:
        yield from itertools.permutations(LAYOUTS,n)


def pack(layouts):
    return fixture(layout=dict(allowed16x9=list(layouts),allowed9x16=list(layouts)),
                   exemplars=[dict(id='ex_overlay',role='comparison',summary='对比',
                                   layout=OVERLAY,approved=True)])


class Layouts(unittest.TestCase):
    def verify(self,shots,layouts,image):
        safe=set(layouts)-{OVERLAY}
        for shot in shots:
            mode,backup=shot['layoutMode'],shot['fallbackLayout']
            self.assertNotEqual(backup,OVERLAY)
            self.assertIn(backup,LAYOUTS)
            if mode==OVERLAY:
                self.assertTrue(image and OVERLAY in layouts)
                self.assertIn(shot['track'],('card','code'))
            if len(safe)>1:
                self.assertIn(backup,safe)
                self.assertIn(mode,layouts)
            else:
                self.assertIn(mode,LAYOUTS)
            self.assertNotEqual(shot['component'],shot['fallbackComponent'])
        for a,b in zip(shots,shots[1:]):
            self.assertTrue({a['layoutMode'],a['fallbackLayout']}.isdisjoint(
                            {b['layoutMode'],b['fallbackLayout']}),(layouts,a,b))
            self.assertTrue({a['component'],a['fallbackComponent']}.isdisjoint(
                            {b['component'],b['fallbackComponent']}))

    def test_every_order_and_track(self):
        total=0
        for layouts in orders(range(2,6)):
            theme=pack(layouts)
            for aspect,image,manual in itertools.product(('16:9','9:16'),('','demo'),(False,True)):
                options=dict(customTheme=theme,aspect=aspect,imageModel=image,videoModel='demo',presenter='demo')
                tracks=['card','video','avatar','code','card','code','video','video']
                shots=[dict(track=t,line='两升装10元，三升装12元。',role='comparison') for t in tracks]
                dp.plan(shots,options,manual=manual)
                self.verify(shots,layouts,image)
                if manual:
                    self.assertEqual([s['track'] for s in shots],tracks)
                if image and OVERLAY in layouts:
                    self.assertEqual(shots[0]['layoutMode'],OVERLAY)
                total+=1
        self.assertEqual(total,2560)
        print('PASS 320 ordered pools × two aspects × image available/unavailable × manual/auto')

    def test_manual_downgrade_reserves_next_choice(self):
        for layouts in orders(range(2,6)):
            if OVERLAY not in layouts:continue
            for requested in layouts:
                if requested==OVERLAY:continue
                for track,image in [('card',''),('video','demo'),('avatar','demo')]:
                    settings=dict(customTheme=pack(layouts),imageModel=image,videoModel='demo',presenter='demo')
                    shots=[dict(line='第一镜',layoutMode=OVERLAY,track=track),
                           dict(line='第二镜',layoutMode=requested,track='card')]
                    dp.plan(shots,settings,manual=True)
                    self.verify(shots,layouts,image)
                    self.assertEqual(shots[1]['layoutMode'],requested)

    def test_manual_conflict_never_buys_backdrop(self):
        theme=pack([OVERLAY,'full_stage'])
        shots=[dict(line='对比',layoutMode='full_stage',role='comparison') for _ in range(4)]
        dp.plan(shots,dict(customTheme=theme,imageModel='demo',aspect='9:16'),manual=True)
        self.assertEqual([s['layoutMode'] for s in shots],['full_stage','top_bottom']*2)
        self.verify(shots,theme['layout']['allowed9x16'],True)

    def test_single_native_choice_stays_available_after_overlay(self):
        layouts=[OVERLAY,'full_stage']
        theme=pack(layouts)
        for image in (None,True,' ', 'model'):
            shots=[dict(line='对照',role='comparison',track='card') for _ in range(4)]
            dp.plan(shots,dict(customTheme=theme,imageModel=image,aspect='16:9'),manual=True)
            valid=image=='model'
            expected=[OVERLAY,'full_stage'] if valid else ['full_stage','split_left']
            self.assertEqual([s['layoutMode'] for s in shots],expected*2)
            self.verify(shots,layouts,valid)

    def test_ordered_small_pools_in_produce_and_automate(self):
        # Reuse the baseline's isolated workspace and media doubles. Run the actual
        # dispatcher, freezer, planner, worker pool, SQLite and per-film clocks.
        env=production.Production()
        self.addCleanup(env.doCleanups)
        env.setUp()
        runs=0
        with patch.object(conductor.providers,'overlay') as overlay, \
             patch.object(conductor.providers,'cloud') as cloud, \
             patch.object(conductor.media,'normalize'):
            for i,layouts in enumerate(orders((2,3))):
                conductor.atomic(env.file,pack(layouts))
                recipe=dict(env.recipe,videoModel='demo',imageModel='',aspect=('9:16' if i%2 else '16:9'))
                lines=['两升装10元，三升装12元。','大瓶每升更便宜。']
                manual=[dict(line=line,track=t,layoutMode=OVERLAY) for t,line in zip(('video','card'),lines)]
                single=conductor.execute(env.root,dict(op='produce',recipe=recipe,
                    topics=[dict(title='手排%d'%i,shots=manual)]))
                topics=[dict(title='选题%d组%d'%(i,k),summary=''.join(lines)) for k in range(5)]
                topics[1]['shots']=manual
                result=conductor.execute(env.root,dict(op='automate',autoTarget=4,autoPullMonitor=False,
                                                       recipe=recipe,topics=topics))
                self.assertEqual((result['complete'],len(result['films']),result['skipped']),(4,4,[]),layouts)
                for row in [single,*result['films']]:
                    self.assertEqual((row['state'],row['fallback']),('awaiting_human',0))
                    clock=json.loads((Path(row['folder'])/'clock.json').read_bytes())
                    self.verify(clock['shots'],layouts,False)
                runs+=1
            overlay.assert_not_called()
            self.assertEqual(cloud.call_count,2*runs)
        self.assertEqual(runs,80)
        print('PASS 80 ordered 2/3-layout pools; 80 produce + 80 automate × 4, mock media only')


if __name__=='__main__':unittest.main(verbosity=2)

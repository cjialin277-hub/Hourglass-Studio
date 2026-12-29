"""Isolated production contract. Only synthetic topics and in-process model doubles."""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import json
import sys
import tempfile
import threading
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_pack143 import fixture
import conductor as c
import creation
import director_plan as dp
import media
import pipeline
import providers as p
import style_clone


class Production(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.stack=stack
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory(dir='/private/tmp')))
        pipeline.init(self.root)
        self.theme=fixture()
        self.recipe=dict(styleId=self.theme['id'],customTheme=self.theme,engine='local')
        self.file=self.root/'Styles'/(self.theme['id']+'.json')
        self.file.parent.mkdir(exist_ok=True)
        c.atomic(self.file,self.theme)
        self.visual=stack.enter_context(patch.object(media,'visual'))
        self.render=stack.enter_context(patch.object(c.stage_webkit,'render'))
        stack.enter_context(patch.object(p,'_vm',side_effect=AssertionError('no paid media')))
        stack.enter_context(patch.object(p,'_cli',side_effect=AssertionError('no external agents')))
        stack.enter_context(patch.object(p,'_http',side_effect=AssertionError('no network')))
        stack.enter_context(patch.object(p,'speak',return_value=None))
        def clock(folder,shots,alignment):
            for i,s in enumerate(shots):s.update(start=i*60,frames=60)
            return dict(shots=shots,frames=60*len(shots))
        stack.enter_context(patch.object(media,'clock',side_effect=clock))
        stack.enter_context(patch.object(media,'merge',return_value={}))

    def test_locked_snapshot_and_channel_isolation(self):
        shared=dict(self.recipe,channelId='alpha')
        first=creation.digest(self.theme)
        shared['customTheme']=dict(self.theme,revision=4)  # stale UI
        self.assertEqual(c.freeze(self.root,shared)['customTheme']['digest'],first)
        mounted=fixture(revision=2,baseWorld='dark_cinema')
        second=creation.digest(mounted)
        number=[]
        real_draft=p.draft
        def switch(topic,recipe):
            number.append(recipe['customTheme']['digest'])
            if len(number)==1:
                with self.assertRaises(pipeline.Busy):
                    with pipeline.exclusive(self.root):pass
                c.atomic(self.file,mounted)
                shared.update(styleId='builtin:editorial_paper',channelId='beta')
                shared['customTheme']['revision']=8
            return real_draft(topic,recipe)
        polls=[(['第一题','第二题'],''),(['第三题','第四题','不可生产的第五题'],'')]
        with patch.object(style_clone,'clean_theme',wraps=style_clone.clean_theme) as clean, \
             patch.object(c,'_poll_supply',side_effect=polls),patch.object(c.time,'sleep'), \
             patch.object(p,'draft',side_effect=switch):
            report=c.execute(self.root,dict(op='automate',autoTarget=4,cruiseMode=30,recipe=shared))
            self.assertEqual(report['complete'],4,report)
            self.assertEqual(clean.call_count,1)
        self.assertEqual(number,[first]*4)
        for row in report['films']:
            plan=json.loads((Path(row['folder'])/'clock.json').read_bytes())
            self.assertEqual(plan['channelId'],'alpha')
            self.assertEqual(plan['customTheme'],dict(self.theme,digest=first))
        for channel in ['beta','alpha','beta']:
            result=c.execute(self.root,dict(op='produce',topics=['新题'],recipe=dict(self.recipe,channelId=channel)))
            plan=json.loads((Path(result['folder'])/'clock.json').read_bytes())
            self.assertEqual((plan['customTheme']['digest'],plan['channelId'],plan['world']),(second,channel,'dark_cinema'))
        self.assertEqual(json.loads(self.file.read_bytes()),mounted)
        print('PASS 1 validated pack, 2 polls, 4 clocks; alpha/beta/alpha/beta isolated')

    def test_broken_or_mismatched_disk_pack(self):
        for bad in [dict(self.theme,id='style_other'),dict(self.theme,name='../fixture'),
                    dict(self.theme,layout={'thumb':'https://invalid.test'})]:
            c.atomic(self.file,bad)
            with self.assertRaises(ValueError):
                c.execute(self.root,dict(op='batch',topics=['新题'],recipe=self.recipe))
        self.assertEqual(pipeline.list_jobs(self.root),[])
        self.render.assert_not_called()
        with self.assertRaises(ValueError):c.freeze(self.root,dict(styleId='style_../no'))
        with self.assertRaises(ValueError):c.freeze(self.root,dict(styleId='style_missing'))

    def test_copy_priority_and_no_tentative_paid_calls(self):
        locked=dict(locked=True,forbiddenWords=['秘密'],fixedOpening='今天',fixedClosing='再见',
                    blocks=[dict(id='a',preferredTrack='card'),dict(id='b',preferredTrack='auto'),
                            dict(id='c',preferredTrack='video')])
        recipe=dict(self.recipe,copyTemplate=locked,motionEngine='api')
        with patch.object(p,'make_code') as gen,patch.object(p,'cloud') as cloud:
            row=c.execute(self.root,dict(op='produce',topics=['开场'],recipe=recipe))
            plan=json.loads((Path(row['folder'])/'clock.json').read_bytes())
            shots=plan['shots']
            self.assertEqual([s['blockId'] for s in shots],['a','b','c'])
            self.assertEqual([s['track'] for s in shots],['card','code','card'])
            self.assertEqual([s['line'] for s in shots],['今天','开场','再见'])
            self.assertTrue(shots[1]['localOnly'])
            self.assertEqual(row['fallback'],0)
            gen.assert_not_called()
            cloud.assert_not_called()

    def test_simultaneous_cloud_failures(self):
        gate=threading.Barrier(2,timeout=2)
        def fail(shot,*args):
            self.assertIn('fallbackLayout',shot)
            gate.wait()
            raise p.DeliveryError('accepted task lost')
        item=dict(title='双失败',shots=[dict(track=t,line='步骤'+str(i)) for i,t in enumerate(('video','video','card'))])
        with patch.object(p,'cloud',side_effect=fail) as cloud:
            row=c.execute(self.root,dict(op='produce',topics=[item],recipe=dict(self.recipe,videoModel='fake')))
        shots=json.loads((Path(row['folder'])/'clock.json').read_bytes())['shots']
        self.assertEqual(cloud.call_count,2)
        self.assertEqual([s['mode'] for s in shots],['semantic30','semantic30','card'])
        self.assertEqual(row['fallback'],2)
        for a,b in zip(shots,shots[1:]):
            self.assertNotEqual(a['layoutMode'],b['layoutMode'])
            self.assertNotEqual(a['component'],b['component'])

    def test_failure_streak_and_normal_local(self):
        # A normal semantic program is not a substitute. A broken program is.
        items=[dict(title='独立测例'+str(i),shots=[dict(track='code',line='灯亮了')]) for i in range(4)]
        def broken(out,shot,*args,**options):
            if shot.get('code'):raise ValueError('fault')
        self.render.side_effect=broken
        with patch.object(p,'fix_code',return_value='bad') as fix,patch.object(p,'make_code',return_value='bad') as gen:
            report=c.execute(self.root,dict(op='batch',topics=items,recipe=dict(self.recipe,motionEngine='api')))
            self.assertEqual((gen.call_count,fix.call_count),(2,2))
            self.assertIn('60%',report['reason'])
            self.assertEqual(report['complete'],2)
            for row in report['films']:
                s=json.loads((Path(row['folder'])/'clock.json').read_bytes())['shots'][0]
                self.assertEqual((s['attempts'],s['substituted'],s['mode']),(2,True,'semantic30'))
                self.assertNotIn('code',s)
        self.render.side_effect=None
        report=c.execute(self.root,dict(op='batch',topics=items,allowRepeat=True,recipe=self.recipe))
        self.assertEqual(report['complete'],4)
        self.assertFalse(any(x['fallback'] for x in report['films']))

    def test_successful_repair_and_fatal(self):
        s=dp.plan([dict(line='灯',track='code',frames=60)],self.recipe,manual=True)[0]
        self.render.side_effect=[ValueError('bad source'),None]
        with patch.object(p,'make_code',return_value='bad'),patch.object(p,'fix_code',return_value='correct') as fix:
            row=c.shot_clip(self.root,0,s,dict(self.recipe,motionEngine='api'),'shot.mp4')
            self.assertEqual((row['attempts'],row['substituted'],row['code'],fix.call_count),(2,False,'correct',1))
        with patch.object(p,'make_code',side_effect=p.Fatal('余额不足')),patch.object(p,'fix_code') as fix:
            s.pop('code')
            with self.assertRaises(p.Fatal):c.shot_clip(self.root,0,s,dict(self.recipe,motionEngine='api'),'shot.mp4')
            fix.assert_not_called()

    def test_pending_is_already_accepted(self):
        with patch.object(p,'_vm',side_effect=lambda args,timeout:dict(taskId='job143',status='pending')) as task, \
             patch.object(p.time,'monotonic',side_effect=[0,.1,.2,.4,2]),patch.object(p.time,'sleep'):
            error=p.submit_poll_retry_or_fallback(lambda _:p._render_vm({},self.root/'clip.mp4',1),lambda e:e)
        self.assertIsInstance(error,p.DeliveryError)
        self.assertEqual([c.args[0][0] for c in task.call_args_list],['run','result'])

    def test_manual_layout_and_component_outrank_example(self):
        sample=dict(id='ex_1',role='idea',approved=True,layout='media_overlay',component='dual_compare',summary='对照')
        theme=fixture(exemplars=[sample])
        settings=dict(self.recipe,customTheme=theme,imageModel='fixture')
        s=dp.plan([dict(line='示意',layoutMode='split_left',component='layered_cutaway',
                        track='card',role='idea',frames=60)],settings,manual=True)[0]
        self.assertEqual((s['layoutMode'],s['component']),('split_left','layered_cutaway'))
        with patch.object(p,'overlay') as overlay:
            c.shot_clip(self.root,0,s,settings,'frame.mp4')
            overlay.assert_not_called()

    def test_removed_literal_on_copy_only_edit(self):
        import edit
        original=dict(track='code',line='票价5元',title='今日票价5元',visual='价格5元',
                      layoutMode='hero_data',component='metric_impact',role='data',
                      code='export function createScene(kit,spec){return (f,t,p)=>kit.callout(0,0,1,1,"5元",p)}')
        after=dict(original,line='票价12元')
        settings=dict(self.recipe,aspect='16:9',engine='api')
        edit._revise_design(after,original,{},settings,0,'code',True)
        self.assertNotIn('5元',str(after))
        self.assertEqual((after['metric'],after['component'],settings['engine']),('12元','metric_impact','local'))

    def test_long_subject_before_style(self):
        visual='预热'*696+'灯光逐渐变亮了。'
        self.assertEqual(len(visual),1400)
        style='质感'*390
        recipe=dict(self.recipe,customTheme=dict(self.theme,videoPromptPrefix=style),videoModel='video',imageModel='image')
        with patch.object(p,'_render_vm') as submit:
            p.cloud(dict(visual=visual),recipe,self.root/'v.mp4',None,120)
            self.assertEqual(submit.call_count,2)
            for call in submit.call_args_list:
                self.assertEqual(call.args[0]['prompt'],(visual+' '+style)[:1500])

    def test_overlay_one_purchase_reuse_and_fallback(self):
        s=dict(line='光线',track='card',layoutMode='media_overlay',component='layered_cutaway',
               fallbackLayout='split_left',fallbackComponent='dual_compare',frames=60)
        recipe=dict(self.recipe,imageModel='fake')
        image=b'\xff\xd8\xff'+b'y'*180
        def convert(*args):args[-1].write_bytes(image)
        with patch.object(p,'_render_vm') as submit,patch.object(media,'ff',side_effect=convert):
            for i in range(2):
                out=c.shot_clip(self.root,0,s.copy(),recipe,'s.mp4')
                self.assertFalse(out['substituted'])
                self.assertEqual(self.render.call_args.kwargs['backdropImage'],image)
            self.assertEqual(submit.call_count,1)
            params=submit.call_args.args[0]
            self.assertEqual(params['generation_type'],'text_to_image')
            self.assertTrue(params['prompt'].startswith('光线 无字概念底图'))
            submit.side_effect=TimeoutError()
            out=c.shot_clip(self.root,1,s.copy(),recipe,'s.mp4')
            self.assertEqual(submit.call_count,2)
            self.assertTrue(out['substituted'])
            self.assertNotIn('backdropImage',self.render.call_args.kwargs)
            self.assertEqual(out['layoutMode'],'split_left')
            submit.side_effect=p.Fatal('余额不足')
            with self.assertRaises(p.Fatal):c.shot_clip(self.root,2,s.copy(),recipe,'s.mp4')
            self.assertEqual(submit.call_count,3)

    def test_direction_prompt_and_matching_examples(self):
        examples=[dict(id='ex_'+role,role=role,layout='full_stage',summary=role+'_hint',approved=True)
                  for role in ['hook','mechanism','idea']]
        pack=fixture(exemplars=examples)
        with patch.object(p,'_generate',return_value=dict(shots=[dict(line='档案',track='card')])) as generate:
            p.draft(dict(title='档案'),dict(engine='api',customTheme=pack))
            prompt=generate.call_args.args[0]
            for keyword in ['visualMetaphorStyle','shotSecondsRange','trackMix','hook_hint','mechanism_hint']:
                self.assertIn(keyword,prompt)
            self.assertNotIn('idea_hint',prompt)
            generate.return_value=dict(code='result')
            p.make_code(dict(line='档案',role='idea',layoutMode='hero_data'),dict(motionEngine='api',customTheme=pack))
            prompt=generate.call_args.args[0]
            for keyword in ['hero_data','idea_hint','kit.camera','kit.svgPath','StageKit 3.0']:self.assertIn(keyword,prompt)
            self.assertNotIn('mechanism_hint',prompt)


if __name__=='__main__':unittest.main(verbosity=2)

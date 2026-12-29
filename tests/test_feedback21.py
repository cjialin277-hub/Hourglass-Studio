"""Stage 21C. Synthetic reports in a disposable workspace, no real model or public query."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import conductor
import feedback
import monitor
import pipeline
import providers


class Feedback(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root=Path(scratch.name).resolve()
        self.path=self.root/'Feedback'/'records.json'
        pipeline.init(self.root)
        self.channel='ch_demo'
        self.titles=['芯片散热','芯片封装','机械表走时','无人车避障','天气变化','蓝牙耳机']
        for i,title in enumerate(self.titles+['另一频道']):
            folder=self.root/'Films'/f'f{i}'
            folder.mkdir(parents=True)
            channel=self.channel if i<6 else 'ch_other'
            pipeline.save(self.root,dict(id=folder.name,folder=str(folder),title=title,state='approved' if i else 'awaiting_human',
                          channelId=channel,topicKey=conductor.topic_key(title),copyId='fast' if i<2 else 'long',
                          styleId='style_phone',sourceId='feed_a' if i<2 else 'feed_b'))
            conductor.atomic(folder/'clock.json',dict(shots=[dict(line='甲'*18),dict(line='乙'*20)]))
        self.book=dict(schema=2,channels=[dict(id=self.channel,templates=[
            dict(id='fast',name='短句模板',rhythm='开门见山',locked=False),dict(id='long',name='分析模板',locked=True)])])
        conductor.atomic(self.root/pipeline.RECIPE,self.book)

    def call(self,action='list',**kwargs):
        q=dict(op='feedback',action=action,channelId=self.channel)
        q.update(kwargs)
        return conductor.execute(self.root,q)

    def six(self):
        self.call('save',record=dict(filmId='f0',platform='YouTube',externalId='https://youtu.be/x0?si=redacted',
                                    views=5000,hookRetention='38%',completionRate=70))
        csv=('\ufeffVideo,Video title,Views,开头留存率,完播率,Impressions click-through rate (%)\r\n'
             'Total,,9000,,,\r\nx1,芯片 封装,"4,000",39%,68%,8.1\r\n'
             'x2,机械表走时,350,46%,40%,4\r\nx3,无人车避障,340,49%,44%,5\r\n'
             'x4,天气变化,210,40%,33%,3\r\nx5,蓝牙耳机,150,45%,34%,1\r\n')
        result=self.call('import',text=csv,format='csv')
        self.assertEqual(result['imported'],5)
        self.assertEqual(len(result['records']),6)
        self.assertEqual(result['insights']['count'],6)
        self.assertNotIn('redacted',self.path.read_text())
        return result

    def test_six_samples_change_real_queue_and_prompt_but_keep_locked_copy(self):
        data=self.six()
        info=data['insights']
        self.assertEqual(info,feedback.derive_channel_feedback(self.root,self.channel))
        self.assertEqual(info['medians']['views'],345)
        self.assertIn('芯片',info['hotTerms'])
        self.assertEqual(info['hotSources'],['feed_a'])
        self.assertTrue(info['hookLow'])
        self.assertEqual(info['averageShotChars'],19)
        self.assertIn('短句模板',info['writingGuidance'])
        self.assertIn('首镜第一句必须在 18 字内',info['writingGuidance'])
        self.assertLessEqual(len(info['writingGuidance']),500)
        self.assertNotIn('5000',info['writingGuidance'])
        blocks=[dict(id='b'+str(n),name='积木'+str(n),preferredTrack=track,shots=1,enabled=True)
                for n,track in enumerate(['card','code','card','code'])]
        template=dict(id='long',locked=True,fixedOpening='首先看原理。',fixedClosing='复盘结果。',blocks=blocks)
        recipe=dict(channelId=self.channel,topicOrder='feedback_first',feedbackMode='auto',
                    engine='agy',copyTemplate=template)
        original=copy.deepcopy(recipe)
        topics=[dict(title='雨水'),dict(title='芯片制程'),dict(title='定价',sourceId='feed_a'),
                dict(title='芯片成本'),dict(title='气流')]
        ready,queue=conductor.prepare_topics(self.root,recipe,topics)
        self.assertEqual([t['title'] for t in queue],['芯片制程','定价','芯片成本','雨水','气流'])
        self.assertEqual(queue,conductor.prepare_topics(self.root,recipe,topics)[1])
        answer={'shots':[dict(line='简短说明。',track='card') for _ in range(4)]}
        with patch.object(providers,'_generate',return_value=answer) as model:
            script=providers.draft(queue[0],ready)
            prompt=model.call_args.args[0]
            self.assertIn('首镜第一句必须在 18 字内',prompt)
            self.assertIn('仅优化措辞紧凑度',prompt)
        shots=script['shots']
        self.assertTrue(shots[0]['line'].startswith(template['fixedOpening']))
        self.assertTrue(shots[-1]['line'].endswith(template['fixedClosing']))
        self.assertEqual([s['blockId'] for s in shots],[b['id'] for b in blocks])
        self.assertEqual([s['track'] for s in shots],[b['preferredTrack'] for b in blocks])
        self.assertEqual(original,recipe)
        for mode in ('off','dashboard'):
            frozen,queue=conductor.prepare_topics(self.root,dict(recipe,feedbackMode=mode),topics)
            self.assertEqual(queue,topics)
            self.assertNotIn('writingGuidance',frozen)
        fifo,queue=conductor.prepare_topics(self.root,dict(recipe,topicOrder='fifo'),topics)
        self.assertEqual(queue,topics)
        self.assertIn('18 字',fifo['writingGuidance'])
        self.book['channels'][0]['templates'][0]['locked']=True
        conductor.atomic(self.root/pipeline.RECIPE,self.book)
        self.assertNotIn('短句模板',self.call()['insights']['writingGuidance'])

    def test_json_binding_and_channel_isolation(self):
        self.six()
        rows=[dict(externalId='x0',platform='youtube',title='更名后作品',views=5100,ctr='5.6％'),
              dict(title='历史内容',externalId='custom01',platform='自建社区',views=48,windowHours='7d'),
              dict(作品ID='7654',作品标题='蓝牙耳机',播放量=75,开头留存率='50%',平台='快手',观察窗口='72h')]
        for _ in range(2):
            data=self.call('import',format='json',text=json.dumps(dict(records=rows),ensure_ascii=False))
        self.assertEqual(len(data['records']),8)
        by_id={r['externalId']:r for r in data['records']}
        self.assertEqual(by_id['x0']['filmId'],'f0')
        self.assertEqual(by_id['x0']['hookRetention'],38)
        self.assertEqual(by_id['x0']['ctr'],5.6)
        self.assertEqual(by_id['x0']['sourceId'],'feed_a')
        self.assertEqual(by_id['7654']['filmId'],'f5')
        self.assertEqual(by_id['custom01']['filmId'],'')
        self.assertEqual(by_id['custom01']['windowHours'],168)
        self.assertEqual(data['insights']['count'],7)
        self.assertEqual(self.call(channelId='ch_other')['records'],[])
        self.call('save',channelId='ch_other',record=dict(filmId='f6',platform='YouTube',externalId='x0',views=10))
        self.assertEqual(len(self.call(channelId='ch_other')['records']),1)
        self.assertEqual(self.call()['records'],data['records'])
        before=self.path.read_bytes()
        for record in (dict(filmId='f6',views=12),dict(filmId='f0',channelId='ch_other',views=456),
                       dict(filmId='f1',platform='YouTube',externalId='x0',views=33)):
            with self.assertRaises(ValueError):
                self.call('save',record=record)
        self.assertEqual(before,self.path.read_bytes())

    def test_observation_windows_threshold_and_decline(self):
        for window in ('24h','72h','7d'):
            data=self.call('save',record=dict(filmId='f0',windowHours=window,views=20,hookRetention=75))
        self.assertEqual(len(data['records']),3)
        self.assertEqual(data['insights']['count'],1)
        self.assertEqual(data['insights']['writingGuidance'],'')
        self.call('save',record=dict(filmId='f1',platform='抖音',externalId='888'))
        self.assertEqual(self.call()['insights']['count'],1)
        self.call('save',record=dict(filmId='f1',platform='抖音',views=20,hookRetention=70))
        data=self.call('save',record=dict(filmId='f2',views=20,hookRetention=60))
        self.assertEqual(data['insights']['count'],3)
        self.assertTrue(data['insights']['hookLow'])
        self.assertEqual(data['insights']['hotTerms'],[])
        self.assertEqual(data['insights']['hotSources'],[])

    def test_public_sync_validates_route_and_uses_only_saved_id(self):
        data=self.call('save',record=dict(filmId='f2',platform='抖音',externalId='https://www.douyin.com/video/123',
                                          completionRate=66,ctr=2.5))
        rid=data['savedId']
        self.assertIn('douyin.detail',[r['id'] for r in data['detailRoutes']])
        with patch.object(monitor,'_fetch',return_value=dict(data=dict(statistics=dict(
                play_count=2000,digg_count=130,comment_count=50,share_count=20)))) as fetch:
            for args in [dict(routeId='douyin.account'),dict(routeId='youtube.detail'),
                         dict(channelId='ch_other'),dict(_monitorKey=''),dict(recordId='absent')]:
                request=dict(recordId=rid,routeId='douyin.detail',_monitorKey='offline-fixture')
                request.update(args)
                with self.assertRaises(ValueError):
                    self.call('sync',**request)
            fetch.assert_not_called()
            result=self.call('sync',routeId='douyin.detail',recordId=rid,_monitorKey='offline-fixture',
                             externalId='never-use-request-id')
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(fetch.call_args.args[-1],'123')
            self.assertEqual(fetch.call_args.args[-2]['mode'],'detail')
        self.assertEqual(len(result['records']),1)
        row=result['records'][0]
        self.assertEqual([row[k] for k in ('views','likes','comments','shares','engagementRate','completionRate','ctr')],
                         [2000,130,50,20,10,66,2.5])
        self.assertNotIn('offline-fixture',self.path.read_text()+str(result))

    def test_missing_platform_and_cross_window_metrics(self):
        self.call('save',record=dict(filmId='f3',platform='快手',externalId='abc',hookRetention=33))
        data=self.call('import',format='csv',text='作品ID,作品名称,播放量,观察窗口\nabc,更名后,1.25万次,7天')
        self.assertEqual(data['records'][0]['filmId'],'f3')
        self.assertEqual(data['records'][0]['platform'],'快手')
        self.assertEqual(data['insights']['count'],1)
        self.assertEqual(data['insights']['medians'],dict(hookRetention=33,views=12500))
        self.call('save',record=dict(filmId='f4',platform='小红书',externalId='abc',views=10))
        before=self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.call('import',format='csv',text='作品ID,播放量\nabc,10')
        self.assertEqual(self.path.read_bytes(),before)

    def test_corrupt_records_preserved_and_malformed_clock_skipped(self):
        (self.root/'Films/f1/clock.json').write_text('not json')
        self.assertEqual(self.six()['insights']['averageShotChars'],19)
        self.path.write_text('[{"id":"id","channelId":"ch_demo"}]')
        before=self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.call('save',record=dict(filmId='f5',views=9))
        self.assertEqual(self.path.read_bytes(),before)

    def test_atomic_bad_reports_and_symlink(self):
        self.call('save',record=dict(filmId='f4',views=8))
        before=self.path.read_bytes()
        for bad in [dict(views=-1),dict(completionRate=101),dict(windowHours=48),dict(views=float('nan')),
                    dict(externalId='file:///somewhere'),dict(views=True),dict(channelId='ch_other')]:
            rows=[dict(title='应整体回滚',views=100),dict(dict(title='错误行',views=44),**bad)]
            with self.assertRaises(ValueError):
                self.call('import',format='json',text=json.dumps(rows))
            self.assertEqual(self.path.read_bytes(),before)
        original=self.path.with_suffix('.original')
        self.path.rename(original)
        self.path.symlink_to(original)
        with self.assertRaises(ValueError):
            self.call('save',record=dict(filmId='f4',views=9))
        self.assertEqual(original.read_bytes(),before)


if __name__=='__main__':
    unittest.main(verbosity=2)

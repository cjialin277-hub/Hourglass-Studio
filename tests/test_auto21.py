"""Stage 21D scheduling faults. Real storage/monitor ingestion; local film and wire doubles."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'executor'))
import conductor as c
import feedback
import monitor
import pipeline
import providers

GIB = 1024 ** 3
TOKEN = 'private-tikhub-fixture'
ACCELERATED = dict(ORYN_TEST_LOOPBACK='1', ORYN_ISOLATED_PATH='1', ORYN_TEST_CRUISE_SECONDS='1')


class Automate(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        pipeline.init(self.root)
        self.request = dict(op='automate', sessionId=str(uuid.uuid4()), topics=[], recipe={'channelId': 'ch_a'},
                            autoTarget=6, autoPullMonitor=True, cruiseMode=30, _tikhubKey=TOKEN)
        self.calls, self.events = [], []
        self.outcomes = []
        self.atomic = c.atomic
        self.stack.enter_context(patch.object(c, 'atomic', self.capture))
        self.stack.enter_context(patch.object(c, 'produce', self.produce))
        self.stack.enter_context(patch.object(monitor, '_request', side_effect=AssertionError('unexpected network')))
        self.stack.enter_context(patch.dict(os.environ, ACCELERATED))
        # Simulate the passage of a 30 minute cruise cycle without altering
        # monitor.nextCheckAt or bypassing the production due-time check.
        self.now=int(time.time())
        self.stack.enter_context(patch.object(monitor.time,'time',side_effect=lambda:self.now))

    def capture(self, path, data):
        self.atomic(path, data)
        if path.name == 'automation.json':
            self.events.append(json.loads(path.read_bytes()))
            if data['phase']=='waiting':
                self.now+=1800
                if len(self.events)>50:raise AssertionError('runaway cruise')

    def produce(self, root, topic, recipe, batch):
        self.calls.append((topic, recipe, batch))
        self.assertNotIn('_tikhubKey', recipe)
        step = self.outcomes.pop(0) if self.outcomes else (0, 5)
        if isinstance(step, Exception):
            raise step
        fallback, total = step
        return pipeline.save(root, dict(id=uuid.uuid4().hex, topicKey=c.topic_key(topic['title']),
                             title=topic['title'], state='awaiting_human', channelId=recipe['channelId'],
                             batch=batch, fallback=fallback, total=total, sourceId=topic.get('sourceId', '')))

    def auto(self, **opts):
        result = c.execute(self.root, dict(self.request, **opts))
        latest = json.loads((self.root/'automation.json').read_bytes())
        self.assertEqual(latest['phase'], 'done')
        self.assertEqual(latest['nextPollAt'], 0)
        self.assertEqual(latest['sessionId'], self.request['sessionId'])
        self.assertEqual(latest['complete'], result['complete'])
        self.assertEqual(latest['batch'], result['batch'])
        self.assertEqual(len(result['films']), result['complete'])
        self.assertTrue(all(x['state'] == 'awaiting_human' for x in result['films']))
        self.assertTrue(all(x['batch'] == result['batch'] for x in result['films']))
        self.assertNotIn(TOKEN, json.dumps(self.events))
        self.assertNotIn(TOKEN, json.dumps(result))
        return result

    def source(self, **options):
        src = dict(routeId='youtube.rss', query='UC_x5XG1OV2P6uZZ5FSM9Ttw', **options)
        return monitor.execute(self.root, dict(action='save', channelId='ch_a', source=src))['sources'][-1]

    @staticmethod
    def feed(n):
        return json.dumps(dict(items=[dict(id=str(i), title='快讯 %d' % i, summary='专题 %d' % i)
                                     for i in range(1, n + 1)])).encode()

    def test_two_plus_five_six_films_exact_then_stop(self):
        source = self.source()
        with patch.object(monitor, '_request', side_effect=[self.feed(2), self.feed(7)]) as wire:
            result = self.auto()
        self.assertEqual(wire.call_count, 2)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual([t['title'] for t, _, _ in self.calls], ['快讯 %d' % i for i in range(1, 7)])
        self.assertEqual(result['complete'], 6)
        self.assertEqual(result['reason'], '已达上限')
        self.assertEqual(len(pipeline.list_jobs(self.root)), 6)
        self.assertTrue(all(f['sourceId'] == source['id'] for f in result['films']))
        self.assertEqual(len(monitor.queued_topics(self.root, 'ch_a')), 7)
        waits = [s for s in self.events if s['phase'] == 'waiting']
        self.assertEqual([s['complete'] for s in waits], [2])
        self.assertGreater(waits[0]['nextPollAt'], 0)
        self.assertEqual(sum(s['phase'] == 'polling' for s in self.events), 2)
        self.assertEqual({s['batch'] for s in self.events}, {result['batch']})
        # Only the seventh candidate remains available the next morning.
        self.calls.clear()
        with patch.object(monitor, '_request', return_value=self.feed(7)):
            following = self.auto(cruiseMode=0)
        self.assertEqual(following['complete'], 1)
        self.assertEqual(following['alreadyMade'], 6)
        self.assertEqual(self.calls[0][0]['title'], '快讯 7')

    def test_no_supply_pause_and_errors(self):
        with patch.object(c.time, 'sleep', side_effect=AssertionError('cannot wait')):
            self.assertIn('监控源', self.auto()['reason'])
            self.assertIn('未开启', self.auto(autoPullMonitor=False)['reason'])
            self.source(autoEnqueue=False)
            with patch.object(monitor, '_request', return_value=self.feed(4)):
                self.assertEqual(self.auto()['complete'], 0)
            with patch.object(monitor, 'execute', side_effect=ValueError('broken source')):
                self.assertEqual(self.auto(topics=['手工仍可做'])['complete'], 1)
        self.assertNotIn('waiting', [s['phase'] for s in self.events])

    def test_stop_when_all_sources_pause(self):
        self.source()
        with patch.object(c.time, 'sleep') as sleep, patch.object(monitor, '_request',
                side_effect=monitor._Problem('模拟超时', True)) as wire:
            result = self.auto()
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(wire.call_count, 3)
        self.assertIn('监控源', result['reason'])

    def test_skipped_once_across_cruise_and_feedback(self):
        self.source()
        self.outcomes = [ValueError('bad'), (0, 1), (0, 1)]
        (self.root/'Feedback').mkdir()
        (self.root/'Feedback'/'records.json').write_text('{}')
        insight = dict(count=3, hotTerms=[], hotSources=[], writingGuidance='注重开头')
        with patch.object(c.time, 'sleep') as sleep, patch.object(monitor, '_request', side_effect=[
                self.feed(2), self.feed(4)]) as wire, patch.object(feedback, 'derive_channel_feedback',
                return_value=insight), patch.object(feedback, 'score_topics', side_effect=lambda rows, _: rows) as rank:
            result = self.auto(autoTarget=2, allowRepeat=True)
        self.assertEqual(rank.call_count, 2)
        self.assertEqual(wire.call_count, 2)
        sleep.assert_called_once_with(1)
        self.assertEqual([r['title'] for r, _, _ in self.calls], ['快讯 1', '快讯 2', '快讯 3'])
        self.assertTrue(all(recipe['writingGuidance'] == '注重开头' for _, recipe, _ in self.calls))
        self.assertEqual(result['complete'], 2)
        self.assertEqual(result['skipped'], [dict(title='快讯 1', kind='ValueError')])

    def test_streak_spans_polls_and_exact_sixty_resets(self):
        self.source()
        self.outcomes = [(4, 5), (3, 5), (61, 100), (2, 3)]
        with patch.object(c.time, 'sleep') as sleep, patch.object(monitor, '_request',
                side_effect=[self.feed(3), self.feed(6)]):
            result = self.auto()
        sleep.assert_called_once_with(1)
        self.assertIn('60%', result['reason'])
        self.assertEqual(result['complete'], 4)
        self.assertEqual(len(pipeline.list_jobs(self.root)), 4)

    def test_auth_disk_stop_preserving_completed(self):
        self.outcomes = [(0, 1), providers.Fatal('HTTP 401 ' + TOKEN)]
        topics = ['一', '二', '三']
        result = self.auto(topics=topics)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(result['complete'], 1)
        self.assertIn('401', result['reason'])
        with patch.object(c.shutil, 'disk_usage', side_effect=lambda _: type('Space', (), {
                'free': GIB if len(self.calls) < 3 else GIB - 1})):
            result = self.auto(topics=topics)
        self.assertIn('磁盘', result['reason'])
        self.assertEqual(result['complete'], 1)
        self.assertEqual(result['alreadyMade'], 1)
        self.assertEqual(len(pipeline.list_jobs(self.root)), 2)
        with patch.object(c.shutil, 'disk_usage', side_effect=OSError('fixture')):
            self.assertIn('存储', self.auto(topics=topics)['reason'])

    def test_validation_batch_limit_mutex_and_time_gates(self):
        topics = ['题 %d' % n for n in range(25)]
        for bad in (dict(autoTarget=21), dict(autoTarget=0), dict(autoTarget=True), dict(autoTarget=1.1),
                    dict(cruiseMode=12), dict(cruiseMode=True), dict(autoPullMonitor=1), dict(sessionId='../bad')):
            with self.assertRaises(ValueError):
                self.auto(topics=topics, **bad)
        with self.assertRaises(ValueError):
            c.execute(self.root, dict(op='batch', count=5, topics=topics))
        with pipeline.exclusive(self.root), self.assertRaises(pipeline.Busy):
            self.auto(topics=topics)
        self.assertEqual(self.calls, [])
        self.assertEqual(c._cruise_delay(30), 1)
        for key in ('ORYN_ISOLATED_PATH', 'ORYN_TEST_LOOPBACK'):
            with patch.dict(os.environ, {key: '0'}):
                self.assertEqual(c._cruise_delay(60), 3600)
        with patch.dict(os.environ, ORYN_TEST_CRUISE_SECONDS='0'):
            self.assertEqual(c._cruise_delay(30), 1800)
        result = self.auto(topics=topics, autoTarget=20)
        self.assertEqual(result['complete'], 20)
        self.assertEqual(len(self.calls), 20)

    def test_stop_recovery_matches_database_without_resuming(self):
        self.source()
        with patch.object(c.time, 'sleep', side_effect=KeyboardInterrupt), patch.object(monitor, '_request',
                return_value=self.feed(2)), self.assertRaises(KeyboardInterrupt):
            self.auto()
        path = self.root/'automation.json'
        status = json.loads(path.read_bytes())
        self.assertEqual(status['phase'], 'waiting')
        self.assertEqual(status['complete'], 2)
        path.write_text(json.dumps(dict(status, complete=0)))
        c.execute(self.root, {'op': 'recover'})
        state = json.loads(path.read_bytes())
        self.assertEqual((state['phase'], state['complete'], state['nextPollAt']), ('done', 2, 0))
        self.assertEqual(len(self.calls), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)

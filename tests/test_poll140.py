"""Use synthetic wall time and a local wire double. Optional argument is a candidate Resources directory."""
from pathlib import Path
import json, sys, tempfile, time, unittest
from unittest.mock import patch
sys.path.insert(0,sys.argv.pop(1) if len(sys.argv)>1 else str(Path(__file__).resolve().parents[1]/'executor'))
import conductor,monitor,pipeline

class Polls(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root=Path(scratch.name).resolve()
        pipeline.init(self.root)
        self.now=int(time.time())
        self.key='local-placeholder'
        self.calls=[]
        self.iteration=0
        def wire(url,**opts):
            self.calls.append((url,self.now))
            self.assertEqual(opts['key'],self.key)
            return b'{"data":{"items":[]}}'
        for obj in (patch.object(monitor.time,'time',side_effect=lambda:self.now),
                    patch.object(monitor,'_request',side_effect=wire)):
            obj.start()
            self.addCleanup(obj.stop)

    def subscribe(self,name,minutes):
        monitor.execute(self.root,dict(channelId='ch_default',action='save',
            source=dict(routeId='bilibili.search',id=name,query=name,enabled=True,
                        autoEnqueue=True,intervalMinutes=minutes)))

    def pull(self):
        rows,reason=conductor._poll_supply(self.root,'ch_default',self.key)
        self.assertEqual((rows,reason),([],''),'an unexpired source still supplies future cruise cycles')
        return monitor.execute(self.root,dict(action='status'))

    def test_due_720_and_30_minute_accounting(self):
        self.subscribe('slow',720)
        self.subscribe('fast',30)
        anchor=self.now
        for step,expected in [(0,2),(10,2),(1799,2),(1800,3),(3600,4),(43199,5),(43200,6)]:
            self.now=anchor+step
            state=self.pull()
            self.assertEqual((state['dailyUsed'],state['channelUsed'],len(self.calls)),(expected,)*3)
        self.assertEqual([t-anchor for u,t in self.calls if 'slow' in u],[0,43200])
        monitor.execute(self.root,dict(action='poll',id='slow',force=True,_tikhubKey=self.key))
        self.assertEqual(len(self.calls),7)  # only an explicit user command can override interval
        print('PASS 720 min: two scheduled calls at [0,43200], 30 min source independent. Manual refresh +1.')

    def test_cooldown_even_for_manual_and_budget(self):
        self.subscribe('cooldown',1)
        with patch.object(monitor,'_request',side_effect=monitor._Problem('HTTP 429',True,600)):
            first=self.pull()
        self.assertEqual(first['dailyUsed'],1)
        self.now+=599
        self.assertEqual(self.pull()['dailyUsed'],1)
        manual=monitor.execute(self.root,dict(action='poll',force=True,_tikhubKey=self.key))
        self.assertEqual(manual['channelUsed'],1)
        self.now+=1
        self.assertEqual(self.pull()['dailyUsed'],2)
        self.assertEqual(len(self.calls),1)

    def test_waiting_to_waiting_writes_durable_counter(self):
        self.subscribe('slow',720)
        states=[]
        write=conductor.atomic
        def capture(path,data):
            write(path,data)
            if path.name=='automation.json':
                states.append(json.loads(path.read_bytes()))
        def sleep(seconds):
            self.iteration+=1
            self.assertLessEqual(self.iteration,24)
            self.now+=seconds
            if self.iteration==24:
                monitor.execute(self.root,dict(action='remove',id='slow'))
        with patch.object(conductor.time,'sleep',side_effect=sleep), patch.object(conductor,'atomic',side_effect=capture):
            q=dict(op='automate',autoTarget=4,autoPullMonitor=True,cruiseMode=30,topics=[],_tikhubKey=self.key)
            r=conductor.execute(self.root,q)
            self.assertIn('监控源',r['reason'])
        waits=[e['polls'] for e in states if e['phase']=='waiting']
        self.assertEqual(waits,list(range(1,25)))
        self.assertEqual((states[0]['polls'],states[-1]['polls'],states[-1]['phase']),(0,25,'done'))
        self.assertEqual(len(self.calls),1)
        self.assertTrue(all(x['polls']<=y['polls'] for x,y in zip(states,states[1:])))
        self.assertNotIn(self.key,json.dumps(states))
        print('PASS 24 consecutive waiting snapshots, one charged request, monotonic completed cycles 0..25.')
        conductor.execute(self.root,dict(q,autoPullMonitor=False))
        self.assertEqual(json.loads((self.root/'automation.json').read_text())['polls'],0)

if __name__=='__main__':unittest.main(verbosity=2)

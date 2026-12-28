import tempfile,unittest,json,time,sys,shutil,os,sqlite3,subprocess as sp
from pathlib import Path
from unittest.mock import patch
app=Path(sys.argv.pop(1)).resolve()
r=app/'Contents/Resources'
sys.path.insert(0,str(r))
os.environ['PATH']=str(r.parent/'Helpers')+':/usr/bin:/bin'
import production,conductor as c,media,pipeline as db,providers
class Check(unittest.TestCase):
    def setUp(self):
        wd=tempfile.TemporaryDirectory()
        self.addCleanup(wd.cleanup);self.d=Path(wd.name).resolve()
    def test_real_input(self):
        rows=list(c.topic_pool([{},'??','已删帖',{'summary':'仅简介'},'已删除','Ａ，Ｂ。','A,B.',dict(title='only')]))
        self.assertEqual([x['title'] for x in rows],['仅简介','Ａ，Ｂ。','only'])
        self.assertEqual(len(list(c.topic_pool(rows))),3)
        with self.assertRaises(PermissionError):production.storage('/Users/example/Library/Application Support/Hourglass Studio')
    def test_not_blank(self):
        for color in ('black','white','blue'):
            f=self.d/'clip.mp4'
            media.ff('-f','lavfi','-i','color=c='+color+':s=1920x1080:r=60:d=0.5','-c:v','libx264','-preset','ultrafast',f)
            with self.assertRaises(ValueError):media.visual(f,30)
            with self.assertRaises(ValueError):media.visual(f,32)
            with self.assertRaises(ValueError):media.visual(f,30,True)
    def test_no_legacy(self):
        for n in ('Stage116','Stage125','Stage129','cloud_receipts.py','tier2_blind_eval.py','browser_rail.py','ProductionCanvas.html','AgentTeams.html'):
            self.assertFalse((r/n).exists())
        for src in r.glob('*.py'):
            for token in ('archivePlan','cloud_receipts','relay_history','unknown_in_flight','optical_hold','hg_path','source_fingerprint','task==\'describe\'','task==\'score\''):
                self.assertNotIn(token,src.read_text(),src.name)
    def test_code_bounds(self):
        shot=dict(track='code',line='热量从哪来？',title='热',code='bad',frames=60)
        with patch.object(c.stage_webkit,'render',side_effect=[ValueError('语法'),ValueError('运行'),None]) as draw,patch.object(providers,'fix_code',return_value='changed') as fix,patch.object(media,'visual'):
            got=c.shot_clip(self.d,0,shot,dict(engine='codex'),'clip-000.mp4')
            self.assertTrue(got['substituted'])
            self.assertEqual((fix.call_count,draw.call_count),(1,3))
    def test_motion_isolation(self):
        shot=dict(track='code',line='灯亮了',title='开关',frames=60)
        with patch.object(c.stage_webkit,'render'),patch.object(media,'visual'),patch.object(providers,'make_code',return_value='x') as generate,patch.object(providers,'fix_code') as fix:
            result=c.shot_clip(self.d,0,shot.copy(),dict(engine='api',model='writer',motionEngine='agy',motionModel=''),'clip-000.mp4')
            self.assertEqual(generate.call_args.args[1]['motionModel'],'')
            self.assertEqual(generate.call_count,1)
            c.shot_clip(self.d,0,shot.copy(),dict(engine='api',motionEngine='local'),'clip-000.mp4')
            self.assertEqual(generate.call_count,1)
            fix.assert_not_called()
            generate.side_effect=providers.Fatal('401')
            with self.assertRaises(providers.Fatal): c.shot_clip(self.d,0,shot.copy(),dict(engine='api',motionEngine='api'),'x')
            fix.assert_not_called()
    def test_push(self):
        media.ff('-f','lavfi','-i','testsrc2=s=1280x720','-frames:v',1,self.d/'source-000.jpg')
        with patch.object(providers,'cloud',side_effect=TimeoutError) as submit:
            got=c.shot_clip(self.d,0,dict(track='video',line='测试',frames=60),{},'clip-000.mp4')
            self.assertEqual((submit.call_count,got['mode']),(3,'push'))
    def test_failures(self):
        with patch.object(providers,'draft',side_effect=RuntimeError):
            db.init(self.d)
            with self.assertRaises(RuntimeError):c.produce(self.d,dict(title='失败'),{},'test')
            self.assertEqual(db.list_jobs(self.d)[0]['state'],'failed')
if __name__=='__main__':unittest.main(verbosity=2)

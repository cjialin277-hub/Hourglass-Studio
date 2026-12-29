"""Only generated inputs. No service credentials, traffic, automatic permission or real workspace."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent))
from test_pack143 import fixture
import style_session as session
import style_analyze as analyzer
import style_clone


class Local(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(dir='/private/tmp')
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        video=self.root/'private-original.mp4'
        video.write_bytes(b'fixture')
        self.video=video
        self.q=dict(action='measure',path=str(video))
        self.calls=0
        def measure(video,folder,**options):
            self.calls+=1
            for n in ('01','02'):
                (folder/f'sheet-{n}.jpg').write_bytes(b'\xff\xd8\xff'+n.encode())
            (folder/'not-saved.txt').write_text('never kept')
            return dict(theme=fixture(),stats={'cuts':[.8,2.1]},excerpt='private-original.mp4 demo@invalid.test 15555555555 一句测试')
        test=patch.dict(sys.modules,style_probe=types.SimpleNamespace(measure=measure))
        test.start();self.addCleanup(test.stop)
        self.data=session.execute(self.root,self.q)
        self.submit=dict(action='enhance',token=self.data['token'],previewDigest=self.data['previewDigest'],
                         recipe=dict(engine='agy',model='test'),confirmed=True)

    def test_cache_only_local(self):
        for s in ['private-original','demo@','155555','not-saved']:
            self.assertNotIn(s,str(self.data))
        self.assertTrue(session.execute(self.root,self.q)['cached'])
        self.assertEqual(self.calls,1)
        self.assertFalse(list(self.root.rglob('not-saved.txt')))
        self.video.write_bytes(b'new')
        self.assertNotEqual(session.execute(self.root,self.q)['token'], self.data['token'])
        session.execute(self.root,dict(self.q,start=1))
        self.assertEqual(self.calls,3)

    def test_never_default_to_upload(self):
        with patch.object(analyzer,'analyze') as remote:
            for confirm in (False,None,1,'true'):
                result=session.execute(self.root,dict(self.submit,confirmed=confirm))
                self.assertTrue(result['fallback'])
                self.assertEqual(result['theme'],self.data['theme'])
            with self.assertRaises(ValueError):session.execute(self.root,dict(self.submit,previewDigest='old'))
            Path(self.data['sheets'][0]).write_bytes(b'new')
            with self.assertRaises(ValueError):session.execute(self.root,self.submit)
            remote.assert_not_called()
        with patch.object(analyzer,'capability') as detect:
            with self.assertRaises(ValueError):session.execute(self.root,dict(action='capability',recipe=dict(engine='api'),probe=True))
            detect.assert_not_called()

    def test_preview_tamper(self):
        local=Path(self.data['sheets'][0]).parent/'local.json'
        r=json.loads(local.read_bytes())
        r['excerpt']='other transcript'
        local.write_text(json.dumps(r))
        with patch.object(analyzer,'analyze') as remote:
            with self.assertRaises(ValueError):session.execute(self.root,self.submit)
            remote.assert_not_called()

    def test_success_and_cache_identity(self):
        with patch.object(analyzer,'analyze',return_value=self.data['theme']) as remote:
            self.assertFalse(session.execute(self.root,self.submit)['cached'])
            self.assertTrue(session.execute(self.root,self.submit)['cached'])
            self.assertEqual(remote.call_count,1)
            self.assertFalse(remote.call_args.kwargs['excerpt'])
            self.assertFalse(remote.call_args.kwargs['clip'])
            session.execute(self.root,dict(self.submit,includeExcerpt=True))
            self.assertIn('一句测试',remote.call_args.kwargs['excerpt'])
            session.execute(self.root,dict(self.submit,recipe=dict(engine='agy',model='new')))
            self.assertEqual(remote.call_count,3)

    def test_timeout_keeps_measurement(self):
        with patch.object(analyzer,'analyze',side_effect=TimeoutError('secret')) as remote:
            out=session.execute(self.root,self.submit)
            self.assertEqual(out['theme'],self.data['theme'])
            self.assertNotIn('secret',out['note'])
            remote.assert_called_once()

    def test_overlap(self):
        lock=Path(self.data['sheets'][0]).parent.with_suffix('.lock')
        with session._single(lock),patch.object(analyzer,'analyze') as remote:
            with self.assertRaisesRegex(ValueError,'正在分析'):
                session.execute(self.root,self.submit)
            remote.assert_not_called()

    def test_bound_paths_and_window(self):
        for case in [dict(start=-1),dict(end=1,start=2),dict(end=100000),dict(subtitle=self.q['path'])]:
            with self.assertRaises(ValueError):session.execute(self.root,dict(self.q,**case))
        for k in ('../shared','/tmp/no','0'*63):
            with self.assertRaises(ValueError):session.execute(self.root,dict(self.submit,token=k))

    def test_cached_extraction_does_not_overwrite(self):
        t=self.data['theme']
        a=style_clone.execute(self.root,dict(action='save',theme=t))
        b=style_clone.execute(self.root,dict(action='save',theme=dict(t,name='变体')))
        self.assertNotEqual(a['id'],b['id'])
        self.assertEqual(len(style_clone.execute(self.root,dict(action='list'))),2)


if __name__=='__main__': unittest.main(verbosity=2)

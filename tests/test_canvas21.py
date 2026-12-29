"""Offline board contracts. FFmpeg is real, all cloud calls and the voice fixture are local."""
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'executor'))
import canvas
import canvas_sequence
import media
import pipeline
import providers
import stage_webkit


def card(key, kind, **fields):
    return dict(id=key, kind=kind, **fields)


def wire(a, b, port='image'):
    return {'from': a, 'to': b, 'port': port}


class Canvas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name).resolve()
        cls.pic = root / '私人样本.png'
        cls.video = root / 'demo.mp4'
        cls.wave = root / 'tone.wav'
        media.ff('-f', 'lavfi', '-i', 'testsrc2=size=320x180', '-frames:v', 1, cls.pic)
        media.ff('-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=60', '-frames:v', 30, '-pix_fmt',
                 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', cls.video)
        media.ff('-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=0.5', cls.wave)

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.board = canvas.execute(self.root, dict(action='create', name='测试板'))
        self.folder = self.root / 'Canvas' / self.board['id']
        self.cloud = self.stack.enter_context(patch.object(providers, 'canvas_media', side_effect=self.fixture))
        self.speech = self.stack.enter_context(patch.object(providers, 'speak',
                                              side_effect=lambda lines, settings, out: shutil.copyfile(self.wave, out)))
        self.stage = self.stack.enter_context(patch.object(stage_webkit, 'render',
                                             side_effect=lambda out, *a, **kw: shutil.copyfile(self.video, out)))

    def fixture(self, node, prompt, images, out, recipe):
        shutil.copyfile(self.pic if node['kind'] == 'vidmuse_image' else self.video, out)

    def request(self, action, **kw):
        self.board = canvas.execute(self.root, dict(action=action, boardId=self.board['id'], **kw))
        return self.board

    def save(self, nodes=None, edges=None):
        if nodes is not None:
            self.board['nodes'] = nodes
        if edges is not None:
            self.board['edges'] = edges
        self.request('save', board=self.board)

    def get(self, key):
        return next(n for n in self.board['nodes'] if n['id'] == key)

    def test_dag_ports_stale_and_immutable_outputs(self):
        self.save([card('a', 'character', assetPath='/tmp/injected', state='ready', apiKey='not-saved'),
                   card('b', 'vidmuse_image'), card('c', 'script_shot', line='说明')], [wire('a', 'b')])
        self.assertEqual(self.get('a')['state'], 'idle')
        self.assertEqual(self.get('a')['assetPath'], '')
        self.assertEqual(self.get('c')['state'], 'ready')
        before = deepcopy(self.board)
        for invalid in (wire('b', 'a'), wire('c', 'a'), wire('a', 'b'), wire('x', 'b'),
                        wire('a', 'a'), wire('b', 'a', 'audio')):
            with self.assertRaises(ValueError):
                self.request('save', board=dict(before, edges=[wire('a', 'b'), invalid]))
            self.assertEqual(self.request('load'), before)
        self.board.update(zoom=1.5, panX=-170, panY=220)
        self.save()
        with self.assertRaises(ValueError):
            self.request('save', board=before)
        self.assertEqual(self.request('load')['panX'], -170)
        self.assertNotIn('not-saved', (self.folder/'board.json').read_text())
        self.save(nodes=[card('a', 'character')], edges=[])
        self.assertEqual(len(self.board['nodes']), 1)

    def test_import_rejects_non_images_links_and_outside_paths(self):
        self.save([card('a', 'character'), card('b', 'script_shot')])
        bad = self.root / 'fake.jpg'
        bad.write_text('invalid')
        link = self.root / 'ref.jpg'
        link.symlink_to(self.pic)
        for source in (bad, link, self.root):
            with self.assertRaises(ValueError):
                self.request('import', nodeId='a', path=str(source))
        self.request('import', nodeId='a', path=str(self.pic))
        imported = self.folder / self.get('a')['assetPath']
        self.assertEqual(imported.read_bytes(), self.pic.read_bytes())
        self.assertFalse(imported.is_symlink())
        self.assertEqual(media.probe(self.folder / self.get('a')['thumbPath'])['streams'][0]['width'], 320)
        self.assertNotIn(str(self.pic), (self.folder/'board.json').read_text())
        p = self.root/'script.json'
        p.write_text(json.dumps(dict(shot='03', duration=8, line='这是第三镜。', prompt='夜空', assetPath='../bad')))
        self.request('import', nodeId='b', path=str(p))
        self.assertEqual(self.get('b')['line'], '这是第三镜。')
        self.assertEqual(self.get('b')['assetPath'], '')
        raw = deepcopy(self.board)
        raw['nodes'][0]['assetPath'] = '../bad'
        (self.folder/'board.json').write_text(json.dumps(raw))
        with self.assertRaises(ValueError):
            self.request('load')

    def test_topological_order_dirty_propagation_and_assembly(self):
        self.save([card('final', 'sequence_out'), card('move', 'vidmuse_video', mode='first_last_frame'),
                   card('hero', 'character', anchor='铜色'), card('script', 'script_shot', line='旁白', prompt='过桥'),
                   card('still', 'vidmuse_image'), card('second', 'vidmuse_video', prompt='山林')],
                  [wire('hero', 'still'), wire('script', 'still', 'script'), wire('still', 'move'),
                   wire('hero', 'move'), wire('move', 'final', 'video'), wire('second', 'final', 'video')])
        self.request('import', nodeId='hero', path=str(self.pic))
        self.request('run', nodeId='move')
        self.assertEqual(self.cloud.call_count, 0)
        self.assertEqual(self.get('move')['state'], 'failed')
        self.request('runAll')
        self.assertEqual(self.get('move')['state'], 'ready')
        self.assertEqual(self.get('final')['state'], 'idle')
        self.assertEqual(self.cloud.call_count, 3)
        take = next(c.args for c in self.cloud.call_args_list if c.args[0]['id'] == 'move')
        self.assertEqual(take[2], [self.folder / self.get(k)['assetPath'] for k in ('still', 'hero')])
        still = next(c.args for c in self.cloud.call_args_list if c.args[0]['id'] == 'still')
        self.assertIn('铜色', still[1])
        self.assertIn('过桥', still[1])
        self.get('hero')['x'] = -251
        self.get('still')['name'] = '改名不重做'
        self.save()
        self.request('runAll')
        self.assertEqual(self.cloud.call_count, 3)
        with patch.object(canvas_sequence, 'compose', return_value=dict(id='film_001', path=str(self.video))) as compose:
            self.request('run', nodeId='final')
            self.assertEqual(self.get('final')['filmId'], 'film_001')
            self.assertEqual([n['id'] for n in compose.call_args[0][3]], ['move', 'second'])
        self.get('script')['line'] = '只改台词'
        self.save()
        self.request('runAll')
        self.assertEqual(self.cloud.call_count, 3)
        self.get('script')['prompt'] = '走过城市'
        self.save()
        for key in ('still', 'move', 'final'):
            self.assertEqual(self.get(key)['state'], 'idle')
        self.assertEqual(self.get('second')['state'], 'ready')
        self.assertEqual(self.get('final')['filmId'], '')

    def test_retry_failed_node_only_and_no_submit_when_preview_fails(self):
        self.save([card('a', 'vidmuse_image', prompt='星空'), card('b', 'vidmuse_image', prompt='海面')])
        self.cloud.side_effect = RuntimeError('fixture-secret')
        self.request('run', nodeId='a')
        self.assertEqual(self.get('a')['state'], 'failed')
        self.assertNotIn('fixture-secret', self.get('a')['error'])
        self.cloud.side_effect = self.fixture
        self.request('runAll')
        self.assertEqual(self.get('a')['state'], 'failed')
        self.assertEqual(self.get('b')['state'], 'ready')
        with patch.object(canvas, '_thumb', side_effect=OSError('preview error')):
            self.request('run', nodeId='a')
        self.assertEqual(self.get('a')['state'], 'failed')
        self.assertEqual(self.cloud.call_count, 3)
        self.request('run', nodeId='a')
        self.assertEqual(self.get('a')['state'], 'ready')
        self.assertEqual(self.cloud.call_count, 3)
        self.request('run', nodeId='a', force=True)
        self.assertEqual(self.cloud.call_count, 4)

    def test_bad_cloud_file_explicit_retry_only(self):
        self.save([card('a', 'vidmuse_image', prompt='测试')])
        self.cloud.side_effect = lambda node, prompt, images, out, recipe: out.write_bytes(b'bad')
        self.request('run', nodeId='a')
        self.assertEqual(self.get('a')['state'], 'failed')
        self.assertEqual(self.get('a')['assetPath'], '')
        self.assertEqual(self.cloud.call_count, 1)
        self.cloud.side_effect = self.fixture
        self.request('run', nodeId='a')
        self.assertEqual(self.get('a')['state'], 'ready')
        self.assertEqual(self.cloud.call_count, 2)

    def test_board_lock_isolated_and_cancel_recover(self):
        self.save([card('a', 'vidmuse_image', prompt='海面')])
        b = canvas.execute(self.root, dict(action='create', name='第二张板'))
        with pipeline.exclusive(self.root), canvas._locked(self.folder):
            with self.assertRaises(pipeline.Busy):
                self.request('runAll')
            canvas.execute(self.root, dict(action='save', board=b))
            self.assertEqual(len(canvas.execute(self.root, dict(action='list'))), 2)
        self.cloud.side_effect = KeyboardInterrupt
        with pipeline.exclusive(self.root), self.assertRaises(KeyboardInterrupt):
            self.request('runAll')
        self.request('recover')
        self.assertEqual(self.get('a')['state'], 'failed')
        self.assertIn('中断', self.get('a')['error'])
        self.cloud.side_effect = self.fixture
        self.request('run', nodeId='a')
        self.assertEqual(self.get('a')['state'], 'ready')
        self.assertTrue((self.folder/'.canvas.lock').is_file())
        self.assertEqual(pipeline.list_jobs(self.root), [])

    def test_local_audio_mux_multi_audio_labels_and_output(self):
        self.save([card('s', 'script_shot', line='联动台词'), card('a', 'local_stage'),
                   card('b', 'local_stage', line='另一个声部'), card('final', 'sequence_out')],
                  [wire('s', 'a', 'script'), wire('a', 'final', 'video'), wire('b', 'final', 'audio'),
                   wire('a', 'final', 'audio')])
        self.request('runAll')
        self.assertEqual(self.get('a')['state'], 'ready', self.get('a')['error'])
        self.assertEqual(self.speech.call_count, 2)
        self.get('a')['board'] = 1
        self.save()
        self.request('runAll')
        self.assertEqual(self.speech.call_count, 2)
        self.assertEqual(self.stage.call_count, 3)
        self.assertEqual(self.stage.call_args_list[0].args[2], 30)
        output = self.folder / self.get('a')['assetPath']
        self.assertEqual(media.visual(output, 30, True)['frames'], 30)
        with patch.object(canvas_sequence, 'compose', return_value=dict(id='film_002', path=str(output))) as compose:
            self.request('run', nodeId='final')
            self.assertEqual([x['line'] for x in compose.call_args[0][4]], ['另一个声部', '联动台词'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

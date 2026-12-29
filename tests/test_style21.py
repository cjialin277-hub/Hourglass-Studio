"""Stage 21B offline suite. Use candidate Helpers in PATH. No cloud/API, app or legacy files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'executor'))
import conductor
import media
import providers
import stage_webkit
import style_clone as sc


def check_contrast(palette):
    def luminance(color):
        def linear(c):
            x = c / 255
            return x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4
        rgb = bytes.fromhex(color[1:])
        return sum(linear(c) * factor for c, factor in zip(rgb, (.2126, .7152, .0722)))
    dark, bright = sorted(luminance(palette[k]) for k in ('ink', 'base'))
    return (bright + .05) / (dark + .05)


class StyleClone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.fixture = Path(cls.temp.name).resolve()
        for name, color in [('black.png', 'black'), ('white.jpg', 'white'), ('gray.png', '0x808080'),
                            ('warm.png', '0xffe4be'), ('cool.png', '0x182d4f'), ('参考 20%.webp', '0x182d4f')]:
            cls.ff('-f', 'lavfi', '-i', 'color=c=%s:s=180x320' % color, '-frames:v', '1', name)
        for name, source in [('black.mp4', 'color=black'), ('white.mov', 'color=white'),
                             ('dark.m4v', 'color=0x182d4f'), ('light.mp4', 'color=0xffe4be')]:
            cls.ff('-f', 'lavfi', '-i', source + ':s=320x180:r=2', '-t', '4',
                   '-c:v', 'libx264', '-f', 'mp4', name)
        cls.ff('-f', 'lavfi', '-i', 'color=black:s=160x90:d=2:r=2', '-f', 'lavfi', '-i',
               'color=white:s=160x90:d=2:r=2', '-filter_complex', 'concat=n=2:v=1:a=0', 'cut.mov')
        cls.ff('-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=2', '-t', '123', 'long.mp4')

    @classmethod
    def ff(cls, *args):
        subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', *args], cwd=cls.fixture, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def call(self, action, **kw):
        return conductor.execute(self.root, dict(op='styleClone', action=action, **kw))

    def extract(self, *names):
        return self.call('extract', paths=[str(self.fixture / name) for name in names])

    def test_images_movies_extremes_and_tones(self):
        with patch.object(providers, '_generate', side_effect=AssertionError('unexpected AI')):
            for name, tone in [('black.png', '暗调'), ('white.jpg', '明亮'), ('gray.png', '中间调'),
                               ('warm.png', '明亮偏暖'), ('cool.png', '暗调偏冷'), ('参考 20%.webp', '暗调偏冷'),
                               ('light.mp4', '明亮偏暖'),
                               ('dark.m4v', '暗调偏冷'), ('black.mp4', '暗调'), ('white.mov', '明亮')]:
                with self.subTest(name=name):
                    result = self.extract(name)
                    self.assertGreaterEqual(check_contrast(result['palette']), 7)
                    self.assertIn(tone, result['metrics']['tone'])
                    self.assertEqual(len(result['thumbs']), min(6, result['metrics']['frames']))
                    for p in result['thumbs']:
                        self.assertTrue(Path(p).is_file())
                        self.assertEqual(Path(p).parent, self.root / 'Styles' / result['id'] / 'thumbs')
                    self.assertEqual(media.probe(result['thumbs'][0])['streams'][0]['width'], 320)
                    self.assertNotIn(name, json.dumps(result))
                    self.assertEqual(sc.clean_theme(result), sc.clean_theme(sc.clean_theme(result)))
            images = ['white.jpg', 'black.png', 'cool.png', 'warm.png', 'gray.png', 'black.png']
            batch = self.extract(*images)
            self.assertEqual(len(batch['thumbs']), 6)
            self.assertEqual(batch['metrics']['cuts'], 0)
            self.assertEqual(batch['metrics']['averageShotSeconds'], 0)
            self.assertEqual(batch['palette'], self.extract(*images)['palette'])
            self.assertEqual(self.call('list'), [])

    def test_every_neutral_mid_tone_can_reach_seven(self):
        theme = self.extract('gray.png')
        for value in range(256):
            hexcolor = '#%02x%02x%02x' % (value, value, value)
            theme['palette'].update(base=hexcolor, ink=hexcolor)
            adjusted = sc.clean_theme(theme)
            self.assertGreaterEqual(check_contrast(adjusted['palette']), 7, hexcolor)
            self.assertEqual(adjusted, sc.clean_theme(adjusted))

    def test_timing_motion_cut_and_input_cap(self):
        self.root /= '验收 100% %02d'
        theme = self.extract('cut.mov')
        self.assertEqual(theme['metrics']['frames'], 8)
        self.assertEqual(theme['metrics']['cuts'], 1)
        self.assertEqual(theme['metrics']['averageShotSeconds'], 2.)
        self.assertEqual(theme['metrics']['strength'], 0.)
        dynamic = self.extract('long.mp4')
        self.assertEqual(dynamic['metrics']['frames'], 240)
        self.assertGreater(dynamic['metrics']['strength'], 0.)
        self.assertGreater(dynamic['motion']['drift'][0], theme['motion']['drift'][0])
        self.assertGreater(dynamic['motion']['pulse'], theme['motion']['pulse'])
        self.assertEqual(len(dynamic['thumbs']), 6)
        self.assertEqual(len(list((self.root / 'Styles').rglob('*.jpg'))), 12)

    def test_storage_snapshot_and_copy(self):
        theme = self.extract('warm.png')
        ident = theme['id']
        theme.update(sourcePath='never-save', _apiKey='never-save', thumbs=['never-save'])
        for key in ('metrics', 'typography', 'motion', 'palette'):
            theme[key]['reference'] = 'never-save'
        theme['metrics']['sourceLabel'] = 'never-save'
        theme['palette'].update(ink='#777777', base='#777777')
        saved = self.call('save', theme=theme)
        self.assertGreaterEqual(check_contrast(saved['palette']), 7)
        self.assertNotIn('never-save', json.dumps(saved))
        path = self.root / 'Styles' / (ident + '.json')
        self.assertEqual(json.loads(path.read_text()), sc.clean_theme(saved))
        self.assertNotIn('thumbs', path.read_text())
        self.assertNotIn(str(self.fixture), path.read_text())
        (path.parent / 'style_incomplete.json').write_text('{"oops":')
        self.assertEqual(self.call('list'), [saved])
        saved['name'] = '新版'
        copy = self.call('save', theme=saved, copy=True)
        self.assertNotEqual(copy['id'], ident)
        self.assertEqual(len(self.call('list')), 2)
        self.assertNotEqual(json.loads(path.read_text())['name'], '新版')
        self.assertNotEqual(saved['thumbs'], copy['thumbs'])
        self.assertEqual(Path(saved['thumbs'][0]).read_bytes(), Path(copy['thumbs'][0]).read_bytes())

    def test_optional_one_model_call_only_metrics(self):
        theme = self.extract('cool.png')
        theme.update(name='私有名称', videoPromptPrefix='私有提示词')
        answer = dict(videoPromptPrefix='暗棚 low-key', codeSceneHint='金属 metallic',
                      palette={'base': '#ff0000'}, name='不采纳')
        recipe = dict(engine='api', _apiKey='dummy-key-123456')
        with patch.object(providers, '_completion', return_value=json.dumps(answer)) as provider:
            result = self.call('refine', recipe=recipe, theme=theme)
            provider.assert_called_once()
            prompt = provider.call_args[0][0]
            self.assertIn('brightness', prompt)
            self.assertIn(theme['palette']['base'], prompt)
            for item in ('私有', 'cool.png', 'thumbs', str(self.root), str(self.fixture), recipe['_apiKey']):
                self.assertNotIn(item, prompt)
            self.assertEqual(result['videoPromptPrefix'], answer['videoPromptPrefix'])
            self.assertEqual(result['codeSceneHint'], answer['codeSceneHint'])
            for k in set(theme) - {'videoPromptPrefix', 'codeSceneHint'}:
                self.assertEqual(result[k], theme[k])
        with patch.object(providers, '_cli', return_value=json.dumps({'code': answer})) as cli:
            result = self.call('refine', recipe=dict(engine='agy', _apiKey=recipe['_apiKey']), theme=theme)
            cli.assert_called_once()
            self.assertEqual(cli.call_args[0][1], {'engine': 'agy'})
            self.assertEqual(result['codeSceneHint'], answer['codeSceneHint'])
        with patch.object(providers, '_completion', return_value='invalid') as provider:
            with self.assertRaises(ValueError):
                self.call('refine', recipe=recipe, theme=theme)
            provider.assert_called_once()
        with patch.object(providers, '_generate') as provider:
            with self.assertRaises(ValueError):
                self.call('refine', recipe={'engine': 'local'}, theme=theme)
            provider.assert_not_called()

    def test_preview_keeps_last_good_until_visual_passes(self):
        theme = self.extract('gray.png')
        def render(out, *args, **kwargs):
            out.write_bytes(b'fixture')
        with patch.object(stage_webkit, 'render', side_effect=render) as mock, patch.object(media, 'visual') as visual:
            result = self.call('preview', theme=theme, aspect='9:16')
            self.assertEqual(mock.call_args[0][2], 180)
            self.assertEqual(mock.call_args[1]['customTheme'], sc.clean_theme(theme))
            self.assertEqual(mock.call_args[1]['aspect'], '9:16')
            self.assertEqual(visual.call_args[0][1], 180)
            dest = Path(result['path'])
            self.assertEqual(dest.read_bytes(), b'fixture')
            dest.write_bytes(b'previous-good')
            visual.side_effect = ValueError('invalid frame')
            with self.assertRaises(ValueError):
                self.call('preview', theme=theme)
            self.assertEqual(dest.read_bytes(), b'previous-good')

    def test_invalid_input_and_paths(self):
        (self.fixture / 'bad.png').write_text('bad')
        for selection in [[], ['black.png'] * 7, ['black.mp4', 'black.png'], ['black.mp4'] * 2,
                          ['missing.jpg'], ['bad.png'], ['ignored.json']]:
            with self.assertRaises(ValueError):
                self.extract(*selection)
        theme = self.extract('warm.png')
        for invalid in [dict(id='../outside'), dict(name='/Users/ignored/source.jpg'), dict(baseWorld='unknown'),
                        dict(palette={}), dict(motion={'drift': [10, 100]}), dict(motion={'pulse': float('nan')}),
                        dict(typography={'titleScale': 900}), dict(videoPromptPrefix='z' * 801)]:
            with self.assertRaises(ValueError):
                self.call('save', theme=dict(theme, **invalid))
        location = self.root / 'Styles' / (theme['id'] + '.json')
        target = self.root / 'forbidden'
        target.write_text('untouched')
        location.symlink_to(target)
        with self.assertRaises(ValueError):
            self.call('save', theme=theme)
        self.assertEqual(target.read_text(), 'untouched')
        self.assertEqual(self.call('list'), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)

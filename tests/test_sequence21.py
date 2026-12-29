"""Stage 21E. Disposable boards, real FFmpeg, synthetic voices. Never contact any provider."""
import contextlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import canvas_sequence as sequence
import edit
import jianying
import media
import pipeline
import providers


def tone(samples,value):
    cycle=int(value).to_bytes(2,'little',signed=True)*48+int(-value).to_bytes(2,'little',signed=True)*48
    return (cycle*(samples//96+1))[:2*samples]


class Sequence(unittest.TestCase):
    def test_preserve_mixed_shot_reference_and_model(self):
        plan=dict(tts='local',voice='local',voiceRate=200,canvasBoardId='board_A')
        shot=dict(voiceSettings=dict(tts='eleven',voice='sample',rate=215,voiceModel='eleven_v4'),
                  avatarModel='heygen-avatar6-turbo',avatarAsset='assets/cast.webp')
        recipe=dict(_creativeToken='fixture',avatarModel='other',_apiKey='not-for-audio')
        voice=edit._voice_recipe(plan,recipe,shot)
        self.assertEqual(voice,dict(shot['voiceSettings'],_creativeToken='fixture'))
        with tempfile.TemporaryDirectory() as h:
            root=Path(h).resolve()
            image=root/'Canvas/board_A/assets/cast.webp'
            image.parent.mkdir(parents=True)
            image.write_bytes(b'fixture')
            edit._avatar_source(root,plan,shot,recipe)
            self.assertEqual((recipe['presenter'],recipe['avatarModel']),(str(image),'heygen-avatar6-turbo'))
            tampered='assets/presenter-'+'0'*64+'.jpg'
            (root/'Canvas/board_A'/tampered).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'与原片不符'):
                edit._avatar_source(root,plan,dict(shot,avatarAsset=tampered),recipe)
            for name in ['../cast.webp','assets/../../cast.webp','assets/film.mp4','assets/missing.png']:
                with self.assertRaises(ValueError):
                    edit._avatar_source(root,plan,dict(shot,avatarAsset=name),recipe)
            with self.assertRaises(ValueError):
                edit._avatar_source(root,dict(plan,canvasBoardId='..'),shot,recipe)


    @classmethod
    def setUpClass(cls):
        fixture=tempfile.TemporaryDirectory()
        cls.addClassCleanup(fixture.cleanup)
        cls.assets=Path(fixture.name).resolve()
        for name,color,frequency in [('first','red',0),('second','blue',440)]:
            audio=['-f','lavfi','-i',f'sine=frequency={frequency}:duration=0.6','-c:a','aac'] if frequency else []
            media.ff('-f','lavfi','-i','testsrc2=s=160x90:r=20:d=0.6',*audio,'-vf',
                     'drawbox=x=0:y=0:w=iw:h=ih:color='+color+'@0.4:t=fill',
                     '-c:v','libx264','-pix_fmt','yuv420p',cls.assets/(name+'.mp4'))
        sequence._wav(cls.assets/'one.wav',tone(12000,1000))
        sequence._wav(cls.assets/'two.wav',tone(38400,1500))
        sequence._wav(cls.assets/'speech.wav',tone(96000,2000))

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve()
        self.root=base/'root'
        self.board=self.root/'Canvas'/'board_test'
        self.assets=self.board/'assets'
        shutil.copytree(type(self).assets,self.assets)
        self.video=[dict(id='a',name='甲',line='第一镜。',kind='vidmuse_video',duration=.4,assetPath='assets/first.mp4'),
                    dict(id='b',name='乙',line='第二镜。',kind='local_stage',duration=.6,assetPath='assets/second.mp4')]
        self.tracks=[dict(line='旁白甲。',audioPath='assets/one.wav'),dict(line='旁白乙。',audioPath='assets/two.wav')]
        self.node=dict(id='out',name='合片',kind='sequence_out',aspect='16:9',mode='auto')
        self.recipe=dict(channelId='ch_canvas',copyId='tpl_1',tts='local',voice='Tingting',rate=205,
                         copyTemplate={'locked':True,'forbiddenWords':['广告']})
        self.stack=contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.speak=self.stack.enter_context(patch.object(providers,'speak',side_effect=AssertionError('unexpected TTS')))
        for method in ('_http','_render_vm','cloud'):
            self.stack.enter_context(patch.object(providers,method,side_effect=AssertionError('unexpected provider call')))

    def compose(self,tracks=None):
        return sequence.compose(self.root,self.board,self.node,self.video,tracks,self.recipe)

    def read(self,row):
        self.assertEqual(row,pipeline.get(self.root,row['id']))
        self.assertEqual(row['state'],'awaiting_human')
        self.assertEqual(row['channelId'],'ch_canvas')
        folder=Path(row['folder'])
        plan=json.loads((folder/'clock.json').read_bytes())
        self.assertEqual(plan['copyId'],'tpl_1')
        self.assertEqual(plan['canvasBoardId'],'board_test')
        self.assertEqual(plan['canvasNodeId'],'out')
        self.assertEqual(plan['rate'],48000)
        self.assertEqual(plan['frames']*800,plan['samples'])
        self.assertEqual(row['duration'],plan['frames']/60)
        self.assertEqual(plan['fps'],60)
        self.assertEqual(plan['physical']['frames'],plan['frames'])
        self.assertNotIn('assets/',str(plan))
        self.assertNotIn('_elevenKey',str(plan))
        self.assertEqual([s['nodeId'] for s in plan['shots']],[v['id'] for v in self.video])
        master=sequence._pcm(folder/'master.wav')
        self.assertEqual(len(master),plan['samples']*2)
        for i,shot in enumerate(plan['shots']):
            start=shot['start']*1600
            self.assertEqual(master[start:start+shot['frames']*1600],sequence._pcm(folder/('voice-%03d.wav'%i)))
        return plan,master

    def test_landscape_tracks_order_and_lock_scope(self):
        self.video.reverse()
        original=media.normalize
        def assert_free(*args,**kwargs):
            with pipeline.exclusive(self.root):
                pass
            original(*args,**kwargs)
        with patch.object(media,'normalize',side_effect=assert_free):
            row=self.compose(self.tracks)
        plan,master=self.read(row)
        self.assertEqual(plan['physical']['resolution'],'1920x1080')
        self.assertEqual([s['line'] for s in plan['shots']],['旁白甲。','旁白乙。'])
        self.assertEqual([s['frames'] for s in plan['shots']],[36,48])
        self.assertEqual(master,tone(12000,1000).ljust(36*1600,b'\0')+tone(38400,1500))
        self.assertEqual(plan['copyRules']['forbiddenWords'],['广告'])
        self.assertEqual(edit._record(self.root,row['id']),row)
        self.assertEqual(jianying._timeline(plan,row),1_400_000)
        self.speak.assert_not_called()

    def test_one_long_connected_track_portrait_and_snapshot(self):
        self.node.update(aspect='9:16')
        self.recipe['customTheme']=dict(id='style_board',baseWorld='apple_white_lab',name='样片',
            codeSceneHint='清晰线稿',videoPromptPrefix='白色背景',
            palette=dict(base='#ffffff',surfaceDark='#202336',ink='#101010',accent='#3b73e7',
                         aux='#665eff',warn='#f88b29',mint='#22bd96'),thumbs=['do-not-copy'])
        row=self.compose({'audioPath':'assets/speech.wav'})
        plan,master=self.read(row)
        self.assertEqual(master,tone(96000,2000))
        self.assertEqual([s['frames'] for s in plan['shots']],[48,72])
        self.assertEqual(plan['physical']['resolution'],'1080x1920')
        self.assertEqual(plan['styleId'],'style_board')
        self.assertNotIn('thumbs',plan['customTheme'])
        self.assertEqual(plan['shots'][1]['start'],48)
        self.assertEqual([s['line'] for s in plan['shots']],['第一镜。','第二镜。'])
        self.assertEqual(jianying._timeline(plan,row),2_000_000)

    def test_embedded_audio_then_local_only_if_silent(self):
        self.recipe.update(tts='eleven',voice='offline-fixture',localVoice='SystemVoice')
        def local(lines,recipe,path):
            self.assertEqual(lines,['第一镜。'])
            self.assertEqual(recipe,dict(tts='local',voice='SystemVoice',rate=205))
            sequence._wav(path,tone(12000,1300))
        self.speak.side_effect=local
        plan,master=self.read(self.compose())
        self.speak.assert_called_once()
        self.assertEqual(plan['tts'],'local')
        self.assertEqual(master[:24000],tone(12000,1300))
        self.assertTrue(any(master[24*1600:]))
        self.assertTrue(plan['physical']['moving']>0)

    def test_connected_voiceover_replaces_script_in_exported_captions(self):
        track=dict(audioPath='assets/speech.wav',line='齿轮转动带来能量，电路让它成为信号。',
                   tts='local',voice='OriginalVoice',rate=228)
        plan,_=self.read(self.compose(track))
        self.assertEqual([s['line'] for s in plan['shots']],['齿轮转动带来能量，','电路让它成为信号。'])
        self.assertEqual((plan['voice'],plan['voiceRate']),('OriginalVoice',228))

    def test_one_tts_pass_preserves_breath_boundary(self):
        self.node['mode']='voice'
        for shot in self.video:
            shot['duration']=.3
        pcm=tone(24000,1000)+b'\0'*1600*8+tone(24000,1800)
        self.speak.side_effect=lambda lines,recipe,path:sequence._wav(path,pcm)
        plan,master=self.read(self.compose())
        self.speak.assert_called_once()
        self.assertEqual(master,pcm)
        self.assertTrue(30<=plan['shots'][1]['start']<=38)

    def test_failed_input_no_pending_row_or_residue(self):
        self.video[0].update(line='')
        with self.assertRaisesRegex(ValueError,'没有声音'):
            self.compose()
        self.speak.assert_not_called()
        (self.assets/'alias.wav').symlink_to(self.assets/'one.wav')
        for bad in ('../two.wav','assets/alias.wav',str(self.assets/'one.wav'),'assets/first.mp4'):
            with self.assertRaises(ValueError):
                self.compose({'audioPath':bad})
        with patch.object(media,'normalize',side_effect=ValueError('fixture')):
            with self.assertRaisesRegex(ValueError,'fixture'):
                self.compose(self.tracks)
        self.assertEqual(list((self.root/'Films').iterdir()),[])
        self.assertEqual(pipeline.list_jobs(self.root),[])

    def test_busy_or_storage_failure_never_repurchases(self):
        self.recipe.update(tts='eleven',voice='fixture',_elevenKey='stub')
        self.node['mode']='voice'
        def purchased(lines,recipe,path):
            self.assertEqual(lines,['第一镜。','第二镜。'])
            self.assertEqual(recipe['_elevenKey'],'stub')
            with pipeline.exclusive(self.root):
                pass
            sequence._wav(path,tone(48000,3210))
        self.speak.side_effect=purchased
        with pipeline.exclusive(self.root):
            with self.assertRaises(pipeline.Busy):
                self.compose()
        self.speak.assert_not_called()
        register=sequence._register
        def race(*args):
            with pipeline.exclusive(self.root):
                return register(*args)
        with patch.object(sequence,'_register',side_effect=race):
            with self.assertRaises(pipeline.Busy):
                self.compose()
        self.assertEqual(self.speak.call_count,1)
        self.assertEqual(pipeline.list_jobs(self.root),[])
        self.assertEqual(list((self.root/'Films').iterdir()),[])
        with patch.object(pipeline,'save',side_effect=sqlite3.OperationalError('rollback')):
            with self.assertRaises(sqlite3.OperationalError):
                self.compose()
        self.assertEqual(list((self.root/'Films').iterdir()),[])
        result=self.compose()
        plan,master=self.read(result)
        self.assertEqual(self.speak.call_count,1)
        self.assertEqual(master,tone(48000,3210).ljust(len(master),b'\0'))
        self.assertEqual(plan['tts'],'eleven')
        self.assertEqual(len(pipeline.list_jobs(self.root)),1)
        self.assertNotIn('stub',json.dumps(plan))

    def test_ordered_many_and_snapshot_not_overwritten(self):
        self.video=(self.video*3)[:5]
        for item in self.video:
            item['audioPath']='assets/one.wav'
        row=self.compose()
        before=Path(row['path']).read_bytes()
        plan,_=self.read(row)
        self.assertEqual([s['start'] for s in plan['shots']],[0,24,60,84,120])
        self.video=self.video[:1]
        newer=self.compose()
        self.assertNotEqual(row['id'],newer['id'])
        self.assertEqual(len(pipeline.list_jobs(self.root)),2)
        self.assertEqual(Path(row['path']).read_bytes(),before)


if __name__=='__main__':
    unittest.main(verbosity=2)

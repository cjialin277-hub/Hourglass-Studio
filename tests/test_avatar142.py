"""BUG-141-02. Real board, ffmpeg/afconvert, synthesis/Creative request paths, and film edits.
Only the HTTP transport is simulated. Run with the candidate Helpers on PATH or pass Oryn.app.
"""
from pathlib import Path
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[1]/'executor'
if __name__=='__main__' and len(sys.argv)>1 and sys.argv[1].endswith('.app'):
    app = Path(sys.argv.pop(1)).resolve()
    if app.name!='Oryn.app' or 'Applications' in app.parts:
        raise SystemExit('Use an isolated candidate')
    CODE = app/'Contents/Resources'
    os.environ['PATH'] = str(app/'Contents/Helpers')+':/usr/bin:/bin'
sys.path.insert(0,str(CODE))
import canvas
import conductor
import media
import pipeline
import providers

CDN = 'https://cdn.elevenlabs.io/'
MODEL = 'heygen-avatar6-turbo'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


class PortraitRetry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='avatar142-fixtures-',dir='/private/tmp')
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name)
        cls.photos = {}
        for key,color in [('a','red'),('b','blue'),('c','green')]:
            f = base/(key+'.jpg')
            media.ff('-f','lavfi','-i','color=c='+color+':size=320x180','-frames:v','1',f)
            cls.photos[key] = f.read_bytes()
        media.ff('-f','lavfi','-i','testsrc2=size=320x180:rate=30:duration=1.5',
                 '-pix_fmt','yuv420p','-c:v','libx264','-preset','ultrafast',base/'clip.mp4')
        media.ff('-f','lavfi','-i','sine=frequency=380:duration=0.8','-c:a','libmp3lame',base/'take.mp3')
        media.ff('-f','lavfi','-i','anullsrc=channel_layout=mono:duration=0.8','-c:a','libmp3lame',base/'silent.mp3')
        cls.video = (base/'clip.mp4').read_bytes()
        cls.tone = (base/'take.mp3').read_bytes()
        cls.silent = (base/'silent.mp3').read_bytes()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='avatar142-board-',dir='/private/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'workspace'
        self.hosts = {}
        for key,data in self.photos.items():
            path = Path(tmp.name)/('host_'+key+'.jpg')
            path.write_bytes(data)
            self.hosts[key] = path
        self.tts = 0
        self.images = []
        self.checkpoints = []
        self.failure = None
        self.recipe = dict(tts='eleven',voice='TestVoice',voiceModel='eleven_v3',avatarModel=MODEL,
                           _elevenKey='fake-voice-142',_creativeToken='fake-creative-142',
                           presenter=str(self.hosts['a']),channelId='ch_test')
        for stub in (patch.object(providers,'_http',side_effect=self.transport),
                     patch.object(conductor.stage_webkit,'render',side_effect=AssertionError('Unexpected fallback'))):
            stub.start()
            self.addCleanup(stub.stop)
        self.board = self.request('create')
        self.folder = self.root/'Canvas'/self.board['id']
        self.disk = self.folder/'board.json'
        self.board['nodes'] = [dict(kind='avatar',id='host',line='第一次测试。',tts='eleven'),
                               dict(kind='sequence_out',id='film',mode='auto')]
        self.board['edges'] = [{'from':'host','to':'film','port':'video'}]
        self.request('save',board=self.board)

    def transport(self,url,data=None,headers=None,method=None,**options):
        # Observe what is visible after every checkpoint, including failed TTS and failed video.
        host = read(self.disk)['nodes'][0]
        if host['state']=='running':
            self.checkpoints.append(host.get('renderedPortrait',''))
        if url.endswith('/v1/text-to-speech/TestVoice/with-timestamps'):
            self.tts += 1
            if self.failure=='speech':
                raise providers.Fatal('模拟配音失败')
            return {},self.silent if self.failure=='silence' else self.tone
        if method=='PUT':
            self.assertTrue(url.startswith(CDN))
            if headers['Content-Type']=='image/jpeg':
                self.images.append(digest(data))
            return {},b''
        if url==CDN+'result.mp4':
            self.assertTrue(options['media'])
            return {},self.video
        self.assertEqual(url,'https://api.elevenlabs.io/v1/mcp-creative')
        msg = json.loads(data)
        if msg['method']=='notifications/initialized':
            return {},b''
        if msg['method']=='initialize':
            result = dict(protocolVersion='2025-06-18')
        else:
            name = msg['params']['name']
            args = msg['params']['arguments']
            if name=='creative_create_flow':
                row = dict(flow_id='fake-flow')
            elif name=='creative_create_asset_upload':
                row = dict(asset_id=args['name'],upload_url=CDN+args['name'])
            elif name=='creative_finalize_asset_upload':
                row = dict(status='ready',node_id=args['asset_id'])
            else:
                self.assertEqual(name,'creative_generate_video')
                self.assertEqual(args['model_id'],MODEL)
                if self.failure=='interrupted':
                    raise KeyboardInterrupt()
                row = (dict(status='failed') if self.failure=='video' else
                       dict(session_ids=['session'],status='completed',
                            generations=[dict(id='test',status='ready',content_url=CDN+'result.mp4')]))
            result = dict(structuredContent=row)
        return {},json.dumps(dict(id=msg['id'],result=result)).encode()

    def request(self,action,**fields):
        self.board = conductor.execute(self.root,dict(op='canvas',action=action,boardId='board_142',recipe=self.recipe,**fields))
        return self.board

    def run_host(self,key,force=False,expected='ready'):
        self.recipe['presenter'] = str(self.hosts[key])
        result = self.request('run',nodeId='host',force=force)['nodes'][0]
        self.assertEqual(result['state'],expected,result.get('error'))
        return result

    def verify_ready(self,node,key):
        actual = self.images[-1]
        expected = digest(self.photos[key])
        print('PUT JPEG',key,'expected',expected,'actual',actual,'TTS',self.tts,flush=True)
        self.assertEqual(actual,expected)
        self.assertEqual(node['renderedPortrait'],'assets/presenter-'+expected+'.jpg')
        self.assertEqual((self.folder/node['renderedPortrait']).read_bytes(),self.photos[key])
        self.assertEqual(read(self.disk)['nodes'][0]['renderedPortrait'],node['renderedPortrait'])
        self.assertTrue((self.folder/node['thumbPath']).is_file())
        self.assertFalse(any(self.checkpoints),'unfinished portrait persisted while running')

    def fail_video(self):
        self.failure = 'video'
        failed = self.run_host('a',expected='failed')
        self.failure = None
        self.assertEqual(self.images,[digest(self.photos['a'])]*3)
        self.assertEqual(self.tts,1)
        self.assertTrue((self.folder/failed['audioPath']).is_file())
        print('failed A',failed['renderedPortrait'] or '<none>',flush=True)
        return failed

    def legacy(self,state):
        # Build 141 wrote this even before it had received a video.
        board = read(self.disk)
        rel = 'assets/presenter-'+digest(self.photos['a'])+'.jpg'
        (self.folder/rel).write_bytes(self.photos['a'])
        board['nodes'][0].update(renderedPortrait=rel,state=state)
        conductor.atomic(self.disk,board)
        return self.request('recover')['nodes'][0]

    def test_video_failure_retry_then_compose_and_cross_channel_redo(self):
        failed = self.fail_video()
        wav = (self.folder/failed['audioPath']).read_bytes()
        self.request('load')
        ready = self.run_host('b')
        self.verify_ready(ready,'b')
        self.assertFalse(failed['renderedPortrait'])
        self.assertEqual(self.tts,1)
        self.assertEqual(ready['audioPath'],failed['audioPath'])
        self.assertEqual((self.folder/ready['audioPath']).read_bytes(),wav)
        self.hosts['b'].unlink()
        self.recipe['presenter'] = str(self.hosts['c'])
        film = self.request('run',nodeId='film')['nodes'][1]
        self.assertEqual(film['state'],'ready',film['error'])
        row = pipeline.get(self.root,film['filmId'])
        movie = Path(row['path'])
        before = digest(movie.read_bytes())
        original = read(Path(row['folder'])/'clock.json')
        self.assertEqual(original['shots'][0]['avatarAsset'],ready['renderedPortrait'])
        self.assertEqual(self.tts,1)
        self.assertEqual(len(self.images),4)
        other = dict(self.recipe,channelId='ch_other',avatarModel='other-model')
        changed = conductor.execute(self.root,dict(op='redo',id=row['id'],expectedPath=row['path'],
                                   index=0,line='修改后的测试。',recipe=other))
        revised = read(Path(changed['folder'])/'clock.json')
        self.assertEqual(revised['shots'][0]['avatarAsset'],ready['renderedPortrait'])
        self.assertEqual(revised['shots'][0]['line'],'修改后的测试。')
        self.assertEqual(changed['fallback'],0)
        self.assertEqual(digest(movie.read_bytes()),before)
        self.assertEqual(self.images[-1],digest(self.photos['b']))
        self.assertEqual(len(self.images),5)
        self.assertEqual(self.tts,2)  # One original and one new spoken line.
        print('composed after C, redo after channel switch, still B',self.images[-1],flush=True)

    def test_legacy_failed_force_retry_and_ready_force(self):
        failed = self.fail_video()
        recovered = self.legacy('failed')
        ready = self.run_host('b',force=True)
        self.verify_ready(ready,'b')
        self.assertFalse(recovered['renderedPortrait'])
        again = self.run_host('c',force=True)
        self.verify_ready(again,'c')
        self.assertEqual(again['audioPath'],failed['audioPath'])
        self.assertEqual(self.tts,1)

    def test_interrupted_legacy_checkpoint(self):
        self.failure = 'interrupted'
        with self.assertRaises(KeyboardInterrupt):
            self.run_host('a')
        snap = read(self.disk)['nodes'][0]
        self.assertEqual(snap['state'],'running')
        self.failure = None
        recovered = self.legacy('running')
        self.assertEqual(recovered['state'],'failed')
        self.assertFalse(read(self.disk)['nodes'][0]['renderedPortrait'])
        ready = self.run_host('b')
        self.verify_ready(ready,'b')
        self.assertEqual(ready['audioPath'],snap['audioPath'])
        self.assertEqual(self.tts,1)

    def test_tts_failure_does_not_archive_an_unused_host(self):
        self.failure = 'speech'
        failed = self.run_host('a',expected='failed')
        self.assertFalse(failed['renderedPortrait'])
        self.assertFalse(list((self.folder/'assets').glob('presenter-*.jpg')))
        self.assertFalse(self.images)
        self.failure = None
        self.verify_ready(self.run_host('b'),'b')
        self.assertEqual(self.tts,2)

    def test_silent_take_is_not_a_successful_voice_cache(self):
        self.failure = 'silence'
        failed = self.run_host('a',expected='failed')
        self.assertIn('无声',failed['error'])
        self.assertFalse(failed['renderedPortrait'])
        self.assertFalse(self.images)
        self.failure = None
        self.verify_ready(self.run_host('b'),'b')
        self.assertEqual(self.tts,2)

    def test_overwritten_source_after_preview_failure(self):
        with patch.object(canvas,'_thumb',side_effect=ValueError('预览失败')):
            failed = self.run_host('a',expected='failed')
        self.assertTrue((self.folder/failed['assetPath']).is_file())
        self.hosts['a'].write_bytes(self.photos['b'])
        self.verify_ready(self.run_host('a',force=True),'b')
        self.assertEqual(self.tts,1)
        self.assertEqual(len(self.images),2)

    def test_thumbnail_failure_replacement_and_missing_photo(self):
        with patch.object(canvas,'_thumb',side_effect=ValueError('模拟后期失败')):
            failed = self.run_host('a',expected='failed')
        self.assertTrue((self.folder/failed['assetPath']).is_file())
        self.assertFalse(failed['renderedPortrait'])
        self.hosts['c'].unlink()
        self.run_host('c',expected='failed')
        self.assertEqual(len(self.images),1)
        ready = self.run_host('b')
        self.verify_ready(ready,'b')
        self.assertEqual(self.tts,1)
        self.assertEqual(len(self.images),2)


if __name__=='__main__':
    if not __debug__ or not Path(os.environ['HOME']).resolve().is_relative_to('/private/tmp'):
        raise SystemExit('Use a disposable HOME inside /private/tmp with assertions enabled')
    def isolated(event,args):
        if event=='socket.connect' or event=='subprocess.Popen' and Path(args[0]).name in ('open','security'):
            raise AssertionError('No external access permitted')
    sys.addaudithook(isolated)
    unittest.main(verbosity=2)

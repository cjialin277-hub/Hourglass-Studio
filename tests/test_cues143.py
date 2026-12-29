"""Stage 1. Synthetic paid responses, actual MP3 → PCM and 60 fps clocks, no network."""
import audioop
import base64
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

source = Path(__file__).resolve().parents[1]/'executor'
if __name__ == '__main__' and len(sys.argv)>1 and not sys.argv[1].startswith('-'):
    source = Path(sys.argv.pop(1)).resolve()
    assert 'Applications' not in source.parts
sys.path.insert(0,str(source))
import conductor
import edit
import media
import providers


def timing(text, starts):
    assert len(text)==len(starts)
    return dict(characters=list(text), character_start_times_seconds=[n/60 for n in starts],
                character_end_times_seconds=[(n+5)/60 for n in starts])


class Cues(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=tempfile.TemporaryDirectory(dir='/private/tmp')
        cls.addClassCleanup(d.cleanup)
        mp3=Path(d.name)/'fixture.mp3'
        # Discrete 5-frame diagnostic tones mark the synthetic character onsets.
        # Verify timing again AFTER MP3 compression and system PCM conversion.
        cls.starts=[2,28,76,130,144,166,182,203]
        pulse=media.ff('-f','lavfi','-i','sine=frequency=640:duration=0.1','-ar','48000','-ac','1','-f','s16le','-')[:8000]
        pcm=bytearray(240*1600)
        for n in cls.starts:pcm[n*1600:(n+5)*1600]=pulse
        raw=Path(d.name)/'pulses.pcm'
        raw.write_bytes(pcm)
        media.ff('-f','s16le','-ar','48000','-ac','1','-i',raw,'-ar','44100','-ac','1',mp3)
        cls.audio=mp3.read_bytes()
        cls.encoded=base64.b64encode(cls.audio).decode()

    def setUp(self):
        d=tempfile.TemporaryDirectory(dir='/private/tmp')
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)
        self.wav=self.folder/'master.wav'
        for p in (patch.dict(os.environ,dict(HOME=d.name,TMPDIR=tempfile.gettempdir(),PATH=os.environ['PATH']),clear=True),
                  patch('urllib.request.build_opener',side_effect=AssertionError('no network'))):
            p.start()
            self.addCleanup(p.stop)
        self.shots=[dict(line='看芯片。',cueWords=['芯片']),
                    dict(line='达到 85 度！',cueWords=['85 度','达到'])]
        self.alignment=timing('看芯片达到85度',self.starts)
        self.recipe=dict(tts='eleven',_elevenKey='stub-access',voice='TestVoice',voiceModel='eleven_v3')

    def synth(self, obj):
        body=obj if isinstance(obj,bytes) else json.dumps(obj).encode()
        with patch.object(providers,'_http',return_value=({},body)) as request:
            value=providers.submit_poll_retry_or_fallback(
                lambda _:providers.speak([s['line'] for s in self.shots],self.recipe,self.wav),lambda e:e)
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0],'https://api.elevenlabs.io/v1/text-to-speech/TestVoice/with-timestamps')
        self.assertTrue(request.call_args.kwargs['generation'])
        self.assertEqual(json.loads(request.call_args.args[1])['text'],'看芯片。\n达到 85 度！')
        return value

    def test_paid_pcm_clock(self):
        alignment=self.synth(dict(audio_base64=self.encoded,alignment=self.alignment))
        plan=media.clock(self.folder,self.shots,alignment)
        self.assertEqual(plan['fps'],60)
        self.assertEqual(plan['rate'],48000)
        self.assertEqual(self.shots[1]['start'],(81+130)//2)
        cues=[c for s in self.shots for c in s['cues']]
        self.assertEqual([c['frame'] for c in cues],[24,126,162])
        for s in self.shots:
            for c in s['cues']:
                self.assertEqual(c['kind'],'callout')
                self.assertAlmostEqual(c['progress']*s['frames']+s['start'],c['frame'])
        with wave.open(str(self.wav),'rb') as master:
            loud=[audioop.rms(master.readframes(800),2)>900 for _ in range(plan['frames'])]
        onsets=[i for i,v in enumerate(loud) if v and (not i or not loud[i-1])]
        self.assertEqual(len(onsets),len(self.starts))
        gaps=[onsets[i]-c['frame'] for i,c in zip((1,3,5),cues)]
        self.assertTrue(all(0<=g<=6 for g in gaps),gaps)
        print('PCM leading frames',gaps,'at 60 fps, onsets',onsets)
        self.assertNotIn('alignment',json.dumps(plan))
        with wave.open(str(self.folder/'voice-000.wav'),'rb') as part:
            self.assertEqual(part.getnframes(),self.shots[1]['start']*800)

    def test_missing_timing_keeps_the_only_take(self):
        for body in (dict(audio_base64=self.encoded),self.audio):
            self.assertIsNone(self.synth(body))
            media.clock(self.folder,self.shots)
            s=self.shots[1]
            self.assertEqual(s['cues'][1]['frame'],s['start']+round(2*s['frames']/5)-4)
        self.assertEqual(self.synth(dict(audio_base64=self.encoded,alignment=None,
                                         normalized_alignment=self.alignment)),self.alignment)

    def test_corrupt_success_never_repurchased(self):
        self.wav.write_bytes(b'original')
        for body in (dict(audio_base64='!'),dict(alignment=self.alignment),b'{"audio_base64":"'):
            self.assertIsInstance(self.synth(body),providers.DeliveryError)
            self.assertEqual(self.wav.read_bytes(),b'original')

    def test_bad_alignment_falls_back(self):
        self.synth(self.audio)
        old=media.clock(self.folder,copy.deepcopy(self.shots))
        for data in (None,{},[],{'characters':['a']},dict(self.alignment,characters=['a']*8),
                     dict(self.alignment,character_start_times_seconds=[float('nan')]*8),
                     dict(self.alignment,character_start_times_seconds=[False]*8),
                     dict(self.alignment,character_end_times_seconds=[10]*8),
                     timing('看芯片达到85度',[3,2,7,15,26,40,55,66])):
            self.assertEqual(media.clock(self.folder,copy.deepcopy(self.shots),data),old)

    def test_cue_filter_after_draft(self):
        row=dict(line='芯片达到85度。',title='测试',labels=['热','冷'],metric='85度',role='impact',
                 cueWords=[None,'未出现','85度','芯片','芯片','。','达到','度'])
        s=conductor.make_shots(providers.draft(dict(title='题',shots=[row]),{}))[0]
        self.assertEqual(s['cueWords'],['芯片','达到','85度'])
        self.assertTrue(all(row[k]==s[k] for k in ('labels','role','metric')))
        s.update(start=50,frames=60)
        media.cue_shot(s)
        self.assertEqual(s['cues'][0]['frame'],50)
        s['line']='2.5% 的差距'
        media.cue_shot(s)
        self.assertEqual(s['cueWords'],['2.5%'])

    def test_repeat_word_not_mapped_to_earlier_shot(self):
        self.synth(self.audio)
        rows=[dict(line='芯片，芯片。',cueWords=['芯片']),dict(line='芯片。',cueWords=['芯片'])]
        data=timing('芯片\n芯片芯片',[0,10,25,39,45,130,175])
        media.clock(self.folder,rows,data)
        self.assertEqual([s['cues'][0]['frame'] for s in rows],[0,126])

    def test_revoice_shifts_only_absolute_positions(self):
        self.synth(self.audio)
        plan=media.clock(self.folder,self.shots,self.alignment)
        first,second=self.shots
        old=copy.deepcopy(second)
        first.update(line='温度',cueWords=['度'])
        dest=self.folder/'rev'
        dest.mkdir()
        response=dict(audio_base64=self.encoded,alignment=timing('温度',[4,145]))
        with patch.object(providers,'_http',return_value=({},json.dumps(response).encode())) as request:
            edit._revoice(self.folder,dest,plan,0,self.recipe)
        request.assert_called_once()
        self.assertEqual(first['cues'][0]['frame'],141)
        shift=second['start']-old['start']
        self.assertGreater(shift,0)
        self.assertEqual(second['cues'],[dict(c,frame=c['frame']+shift) for c in old['cues']])

    def test_produce_persists_alignment_but_no_raw_metadata(self):
        conductor.pipeline.init(self.folder)
        response=dict(audio_base64=self.encoded,alignment=self.alignment)
        def shot(folder,i,s,recipe,name):
            s.update(clip=name,substituted=False)
        with patch.object(providers,'_http',return_value=({},json.dumps(response).encode())) as request, \
                patch.object(conductor,'shot_clip',side_effect=shot),patch.object(media,'merge',return_value={}):
            film=conductor.produce(self.folder,dict(title='示例',shots=self.shots),self.recipe,'batch')
        request.assert_called_once()
        data=(Path(film['folder'])/'clock.json').read_text()
        for k in ('stub-access','character_start','audio_base64'):
            self.assertNotIn(k,data)
        self.assertEqual(json.loads(data)['shots'][1]['cues'][1]['frame'],162)


if __name__=='__main__':
    unittest.main(verbosity=2)

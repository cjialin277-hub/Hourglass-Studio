"""BUG-141-03. Offline model-run replay, including real child CLI argument vectors.

vidmuse142.json projects 77 image/video entries from a 110-row public model list.
Raw input SHA-256 b3619419a779bd3de94de4dc46ec8f5a135bc27f3c90b12d7ed0a3ecce488151.
Only model IDs, display fields, selected capability flags and accepted request schema remain.
"""
from collections import Counter
import json
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
CODE=HERE.parent/'executor'
if __name__=='__main__' and len(sys.argv)>1 and Path(sys.argv[1]).is_dir():
    CODE=Path(sys.argv.pop(1)).resolve()
    if CODE.suffix=='.app':
        CODE=CODE/'Contents/Resources'
    assert 'Applications' not in CODE.parts and (CODE/'vidmuse_catalog.py').is_file()
sys.path.insert(0,str(CODE))
import providers
import vidmuse_catalog as vm

ONLINE=json.loads((HERE/'vidmuse142.json').read_bytes())
OFFLINE=json.loads((CODE/'vidmuse_presets.json').read_bytes())
REJECT='该 VidMuse 模型不支持所选生成方式，请更换模型或调整参考图'
# A stand-in bundled binary permits offline routing tests without enabling the
# ORYN_PROVIDER_FIXTURE compatibility bypass. No VidMuse executable runs.
CLI=r'''#!/bin/sh
set -eu
[ "$1" = model ]
printf '%s\n' "$2" >> "$HOME/commands"
case "$2" in
  run)
    [ "$#" = 7 ] && [ "$3" = --async ] && [ "$4" = --param ] && [ "$6" = -o ] && [ "$7" = json ] || exit 2
    printf '%s\n' "$5" >> "$HOME/payloads"
    printf '{"task_id":"vm-local-142"}\n' ;;
  result)
    [ "$3" = vm-local-142 ]
    printf '{"task_id":"vm-local-142","status":"success","output":"https://vidmuse.ai/fixture"}\n' ;;
  *) exit 2 ;;
esac
'''


def family(name):
    return re.sub('/(text-to-video|image-to-video|reference-to-video|frame_to_video|frame-to-video)$','',name)


def expected(rows,name,mode):
    """Independent admission oracle from the declared mode table, not the router under test."""
    relatives=[row for row in rows if row['type']=='video' and family(row['name'])==family(name)]
    requested='images_to_video' if mode=='first_last_frame' else mode
    candidates=[r for r in relatives if requested in r['options']['required_params']]
    if mode=='reference_to_video':
        # A dedicated reference variant or the family base is eligible. A sibling
        # named image-to-video is not a reference choice unless selected directly.
        choices={name,family(name),family(name)+'/reference-to-video'}
        candidates=[r for r in candidates if r['name'] in choices]
    if not candidates and mode=='image_to_video':
        requested='reference_to_video'
        candidates=[r for r in relatives if requested in r['options']['required_params']
                    and 'image_urls' in r['options']['supported_params']]
    # The two talking-head-only interfaces also require user-provided audio.
    usable=[r['name'] for r in candidates if not any(set(group)<=set(('audio_url','audios'))
            for group in r['options'].get('required_one_of_params',{}).get(requested,[]))]
    return requested,usable


class VidMuse142(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='canvas-vidmuse-142-',dir='/private/tmp')
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/'workspace'
        self.cache=self.root/'Catalogs'/'vidmuse-models.json'
        self.cache.parent.mkdir(parents=True)
        self.images=[self.base/f'frame-{n}.png' for n in range(4)]
        for image in self.images:
            image.write_bytes(image.name.encode())
        resources=self.base/'Resources'
        self.cli=self.base/'Helpers'/('vidmuse-'+platform.machine())
        self.cli.parent.mkdir()
        self.cli.write_text(CLI)
        self.cli.chmod(0o700)
        self.commands=self.base/'commands'
        self.payloads=self.base/'payloads'
        self.out=self.base/'out.mp4'
        self.commands.touch()
        self.payloads.touch()
        for stub in (patch.dict(os.environ,dict(PATH='/usr/bin:/bin',TMPDIR=str(self.base),HOME=str(self.base)),clear=True),
                     patch.object(tempfile,'tempdir',str(self.base)),patch.object(providers,'HERE',resources),
                     patch.object(providers,'_download',side_effect=lambda url,out,*args:out.write_bytes(b'fixture')),
                     patch.object(providers,'_http',side_effect=AssertionError('unexpected network'))):
            stub.start()
            self.addCleanup(stub.stop)

    def request(self,name,mode,count):
        self.commands.write_bytes(b'')
        self.payloads.write_bytes(b'')
        node=dict(kind='vidmuse_video',mode=mode,model=name,duration=5,resolution='720p',aspect='16:9')
        providers.canvas_media(node,'首尾帧测试',self.images[:count],self.out,dict(_workspace=self.root))
        self.assertEqual(self.commands.read_text().splitlines(),['run','result'])
        payload,=self.payloads.read_text().splitlines()
        body=json.loads(payload)
        paths=body.get('image_urls') or [path for item in body['elements'] for path in item['reference_image_urls']]
        self.assertEqual(paths,list(map(str,self.images[:count])))
        return body

    def denied(self,name,mode,count,message=REJECT):
        with self.assertRaises(ValueError) as error:
            self.request(name,mode,count)
        self.assertEqual(str(error.exception),message)
        self.assertEqual(self.commands.read_bytes(),b'')
        self.assertEqual(self.payloads.read_bytes(),b'')

    def matrix(self,rows):
        totals=Counter()
        for row in rows:
            name=row['name']
            for mode,count in [('first_last_frame',2),('image_to_video',1),('reference_to_video',2)]:
                with self.subTest(name=name,mode=mode):
                    requested,candidates=expected(rows,name,mode)
                    if not candidates:
                        audio=mode=='image_to_video' and 'avatar' in row['options']['required_params']
                        self.denied(name,mode,count,'当前 VidMuse 模型还需要其他输入，请更换模型或补充参考素材' if audio else REJECT)
                        totals[mode+' denied']+=1
                        continue
                    body=self.request(name,mode,count)
                    self.assertEqual(body['generation_type'],requested)
                    self.assertIn(body['model_name'],candidates)
                    selected=next(r for r in rows if r['name']==body['model_name'])
                    o=selected['options']
                    required=set(o['required_params'][requested])
                    self.assertTrue(required<=body.keys())
                    self.assertFalse(body.keys()-required-set(o['supported_params'])-{'generation_type','model_name'})
                    for field in ('duration','resolution'):
                        if field in body and o.get(field+'_options'):
                            self.assertIn(body[field],o[field+'_options'])
                    totals[mode+' sent']+=1
        print('Matrix',len(rows),'models',sum(totals.values()),'cases',dict(totals),flush=True)

    def test_offline(self):
        self.assertEqual(len(OFFLINE),35)
        self.matrix(OFFLINE)

    def test_catalog(self):
        self.assertEqual(Counter(r['type'] for r in ONLINE),dict(video=42,image=35))
        self.assertEqual(vm.parse(ONLINE),ONLINE)
        self.cache.write_text(json.dumps(ONLINE))
        self.matrix(ONLINE)

    def test_explicit_mode_and_all_reference_counts(self):
        for catalog in ([],ONLINE):
            self.cache.write_text(json.dumps(catalog))
            for name,ref in [('magi-2','magi-2'),('fal-ai/veo3.1','fal-ai/veo3.1/reference-to-video')]:
                with self.subTest(online=bool(catalog),model=name):
                    for count in range(1,5):
                        body=self.request(name,'reference_to_video',count)
                        self.assertEqual((body['model_name'],body['generation_type']),(ref,'reference_to_video'))
                    self.denied(name,'first_last_frame',2)

    def test_unconfirmed_keyframes_and_fixture_compatibility(self):
        name='future-v142'
        for flags in (None,{},dict(image2video=True),dict(images2video=True,ref2video=True),
                      dict(keyframe2video=False,ref2video=True)):
            with self.subTest(flags=flags):
                self.cache.write_text(json.dumps([] if flags is None else [dict(type='video',name=name,capabilities=flags)]))
                self.denied(name,'first_last_frame',2)
        self.cache.write_text(json.dumps([dict(type='video',name=name,capabilities=dict(keyframe2video=True))]))
        self.assertEqual(self.request(name,'first_last_frame',2)['generation_type'],'images_to_video')
        self.cache.write_text(json.dumps(ONLINE))
        with patch.dict(os.environ,dict(ORYN_PROVIDER_FIXTURE=str(self.cli))):
            self.denied('magi-2','first_last_frame',2)
            self.assertEqual(self.request(name,'first_last_frame',2)['generation_type'],'images_to_video')


if __name__=='__main__':
    unittest.main(verbosity=2)

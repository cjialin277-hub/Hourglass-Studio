"""End-to-end Vision validation on a locally generated chart. No photographs or remote services."""
import json
from pathlib import Path
import random
import subprocess
import sys
from math import sqrt, exp

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox21 import Sandbox
box = Sandbox(*sys.argv[1:])
import style_probe as probe
import style_clone
import media
out=box.base
ffmpeg=box.helpers/'ffmpeg'


def run(*args, data=None):
    return subprocess.run([ffmpeg,'-v','error','-nostdin',*map(str,args)],input=data,check=True,
                          cwd=out,env=box.env,capture_output=True,timeout=60).stdout


def iou(a,b):
    x,y,w,h=a
    X,Y,W,H=b
    overlap=max(0,min(x+w,X+W)-max(x,X))*max(0,min(y+h,Y+H)-max(y,Y))
    return overlap/(w*h+W*H-overlap)


def portrait(width=256):
 # Generic synthetic face test chart, visible oval x=64..192, y=48..208.
 result=bytearray()
 rng=random.Random(143)
 for j in range(width):
    y=(j-width/2)/(width*.3125)
    for i in range(width):
        u=(i-width/2)/(width*.25)
        x=abs(u)
        r=x*x+y*y
        if r>1:
            b=54 if (x**2+((y+.29)*.91)**2<1.12) else 160
            result.append(b)
            continue
        def spot(x0,y0,wx,wy):
            return exp(-((x-x0)/wx)**2-((y-y0)/wy)**2)
        value=98+118*sqrt(1-r)-32*u-8*y
        if y<-.82+.22*x-.09*u:value=27+14*x
        value-=58*spot(.39,-.15,.32,.23)
        value-=103*spot(.40,-.36+.135*x+.8*(x-.4)**2,.246,.045)
        eye=((x-.404)/.214)**2+((y+.121+.07*(x-.404))/.067)**2
        if eye<1.6:value=93
        if eye<1:value=209
        if (x-.4)**2+((y+.12)*1.25)**2<.08**2:value=45
        if (x-.416)**2+((y+.14)*1.25)**2<.017**2:value=250
        value+=29*spot(.05,.02,.09,.24)-42*spot(.153,.105,.068,.18)
        value-=68*spot(.0,.284,.189,.05)+71*spot(.12,.25,.052,.025)
        value-=40*spot(.125,.52,.204,.105)+80*spot(.056,.52-.03*x-.345*x*x,.31,.024)
        value-=35*spot(.289,.465,.041,.048)
        value+=33*spot(.08,.603,.168,.028)-44*spot(.05,.69,.22,.054)
        value+=rng.uniform(-3,3)
        result.append(max(0,min(255,round(value))))
 return bytes(result)


def movie():
    source=out/'chart.mp4'
    truth=['static','static','pan','tilt','zoom','pan','tilt','zoom','static']
    rng=random.Random(20261229)
    # Four known motions on a stable texture, alternating light and dark fields.
    text="drawtext=fontfile=/System/Library/Fonts/Supplemental/Arial Bold.ttf:text=TEST 123:fontcolor=black:fontsize=80:x=26:y=220"
    segments=[]
    for n,label in enumerate(truth):
        clip=out/f'clip-{n}.mp4'
        pixels=None
        if n==0:
            inp=['-f','lavfi','-i','color=white:s=640x360:r=24:d=1.5']
            vf=text
        elif n==1:
            inp=['-f','rawvideo','-s','256x256','-pix_fmt','gray','-i','pipe:0']
            pixels=portrait()
            vf='scale=360:360,pad=640:360:140:0:color=black,loop=loop=35:size=1:start=0,setpts=N/(24*TB)'
        else:
            inp=['-f','rawvideo','-s','80x45','-pix_fmt','gray','-i','pipe:0']
            pixels=bytes((8 if n%2 else 132)+rng.randrange(113) for _ in range(80*45))
            filter_move={
                'static':'crop=640:360:80:45',
                'pan':"crop=640:360:x='40+2*n':y=44",
                'tilt':"crop=640:360:x=80:y='8+2*n'",
                'zoom':"zoompan=z='1.01+on*0.005':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=640x360:fps=24"
            }[label]
            vf='scale=800:450:flags=bicubic,loop=loop=35:size=1:start=0,setpts=N/(24*TB),'+filter_move
        run(*inp,'-vf',vf+',setsar=1','-an','-r','24','-frames:v','36','-c:v','libx264','-preset','veryfast',
            '-pix_fmt','yuv420p','-video_track_timescale','60000',clip,data=pixels)
        segments.append("file '"+clip.name+"'")
    (out/'all.ffconcat').write_text('\n'.join(segments)+'\n')
    run('-f','concat','-safe','1','-i','all.ffconcat','-f','lavfi','-i','sine=f=330:d=13.5',
        '-af',"volume=enable='between(t,2,3.5)':volume=0",'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac',source)
    return source,truth


def execute():
    source,truth=movie()
    print('fixture ready',flush=True)
    subtitle=out/'local.srt'
    subtitle.write_text('1\n00:00:00,200 --> 00:00:01,400\nANONYMOUS contact_here@invalid.example\n\n'
                        '2\n00:00:01,600 --> 00:00:02,800\n第二镜示意文本')
    dest=out/'contact'
    dest.mkdir()
    result=probe.measure(source,dest,subtitle=subtitle)
    data=result['stats']
    (out/'measurement.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
    (out/'creation.json').write_text(json.dumps(result['theme'],ensure_ascii=False,indent=2))
    print(data['elapsed'],data['cuts'],data.get('silenceRatio'),flush=True)
    shots=data['shots']
    classified=[x['camera'] for x in shots]
    print('motion',truth,classified,flush=True)
    expected=[1.5*i for i in range(1,9)]
    matches=[]
    for t in expected:
        delta=min(abs(x-t) for x in data['cuts'])
        if delta<=.35:matches.append(delta)
    f1=2*len(matches)/(len(data['cuts'])+len(expected))
    accuracy=sum(a==b for a,b in zip(truth,classified))/len(truth)
    # Ground truth on the 640x360 raster. Face reference is the entire oval
    # (including the area under the drawn fringe), not a Vision prediction.
    textBounds=[26/640,220/360,359/640,60/360]
    faceBounds=[(140+90)/640,.1875,180/640,.625]
    boxes=shots[0]['observations'][2].get('text',[])
    assert boxes, '文字框缺测，检查本机 Vision 模型状态和可用磁盘空间' 
    faces=shots[1]['observations'][2]['faces']
    textIoU=max((iou(textBounds,row['box']) for row in boxes),default=0)
    faceIoU=max((iou(faceBounds,row['box']) for row in faces),default=0)
    summary=dict(cutsF1=f1,cutError=max(matches),cameraAccuracy=accuracy,textIoU=textIoU,faceIoU=faceIoU,
                 textBounds=textBounds,faceBounds=faceBounds,textBoxes=boxes,faceBoxes=faces,
                 seconds=data['elapsed'],cameraExpected=truth,cameraActual=classified)
    print('measured',json.dumps(summary),flush=True)
    (out/'truth.json').write_text(json.dumps(summary,indent=2))
    assert f1>=.85 and max(matches)<=.35 and accuracy>=.85 and min(textIoU,faceIoU)>=.75
    assert .07<data['silenceRatio']<.15 and data['speechSource']=='subtitles' and len(data['speech'])==2
    assert 'ANONYMOUS' in result['excerpt'] and '@invalid.example' not in result['excerpt']
    assert 'ANONYMOUS' not in json.dumps(data) and 'ANONYMOUS' not in json.dumps(result['theme'])
    assert source.name not in json.dumps(result) and str(out) not in json.dumps(result)
    assert style_clone.clean_theme(result['theme'])==result['theme']
    assert result['theme']['metrics']['contrast']>=7 and result['theme']['schemaVersion']==2
    assert result['theme']['motion']['cutPace']=='fast' and 'fast pacing' in result['theme']['videoPromptPrefix']
    assert abs(result['theme']['metrics']['faceRatio']-1/9)<1e-4
    assert [s['sourceShot'] for s in shots]==list(range(9))
    assert len(list(dest.iterdir()))==3
    for p in dest.glob('sheet-*.jpg'):
        pic=media.probe(p)['streams'][0]
        assert (pic['width'],pic['height'])==(1920,1080)
    for duration in (1,149,150,150.1,600,7300):
        intervals=probe.windows(duration)
        assert sum(b-a for a,b in intervals)<=150.00001
        assert intervals[0][0]==0 and intervals[-1][1]==duration
        if duration>150:assert len(intervals)==5 and intervals[0][1]==30 and intervals[-1][0]==duration-15
    assert probe.windows(650,110,130)==[(110,130)]
    for x,y in [(-1,60),(1,1),(2,1),(1,9999),(2,float('nan'))]:
        try:probe.windows(135,x,y)
        except ValueError:pass
        else:raise AssertionError()
    assert probe._scan(source,out,(2,4),True)[0]==[3]
    subtitle=out/'selected.vtt'
    subtitle.write_text('WEBVTT\n\n00:01.200 --> 00:04.531 align:start\nhello')
    assert probe._subtitles(subtitle,[(0,9)])[0]==[(1.2,4.531,'hello')]
    subtitle=out/'selected.txt'
    subtitle.write_text('abc\ndef')
    assert probe._subtitles(subtitle,[(5,9)])[0]==[(5.,7.,'abc'),(7.,9.,'def')]
    captions,preview=probe._preview_text([(2,3,'later'),(.5,4,'whole'),(4,6,'gap'),(7,8,'final')],
                                         [(0,1),(1,3),(3,4),(6,9)])
    assert [row['chars'] for row in captions]==[5,10,5,5] and 'gap' not in preview
    assert captions[1]['start']==1 and captions[1]['end']==3 and 'whole later' in preview
    assert probe._motion([dict(camera='pan'),dict(camera='tilt')])==('unknown',0,None)
    # Exercise the same Swift type with accurate recognition disabled.
    # Only the synthetic raster and detector are compiled into this test fixture.
    swift=Path(__file__).resolve().parents[1]/'src/MediaProbeHelper.swift'
    temp=out/'fallback.swift'
    temp.write_text(swift.read_text().split('@main private struct Probe')[0]+"""
private var detector=TextProbe(accurate:false)
private let (rows,partial)=detector.measure(try frame(0))
precondition(partial && rows != nil)
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:rows!))
#endif
""")
    run('-i',source,'-frames:v','1','-q:v','1',out/'f000.jpg')
    subprocess.run(['/usr/bin/swiftc','-module-cache-path',out/'cache','-D','ORYN_MEDIA_PROBE',temp,'-o',out/'fallback'],check=True,env=box.env)
    detected=json.loads(subprocess.check_output([out/'fallback'],cwd=out,env=box.env))
    assert max(iou(textBounds,x['box']) for x in detected)>.75
    assert 'TEST' not in str(detected)
    from unittest.mock import patch
    from types import SimpleNamespace
    mixed=dict(shots=[dict(observations=[dict(text=detected,partialText=True,faces=[])]*4,motion=[])])
    with patch.object(probe,'_run',return_value=SimpleNamespace(stdout=json.dumps(mixed))):
        details,unknown=probe._observe(out,[(0,1)],[[0,.25,.5,.75]])
        assert 'text' in unknown and details[0]['observations'][0]['partialText']
    print('PASS injected fallback text geometry, marked partial')
    print('PASS bounded windows, SRT/VTT/TXT, aligned speech stats, silence, OCR, face, 4 camera classes, three 1920x1080 anonymous sheets')


if __name__=='__main__':execute()

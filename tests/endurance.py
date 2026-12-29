"""Fresh offline channel, five consecutive batches against one warm collection."""
from pathlib import Path
import json, time, sys, os, subprocess as sp, sqlite3, hashlib
from unittest.mock import patch
app, dest = (Path(p).resolve() for p in sys.argv[1:3])
assert app.name=='Oryn.app' and 'Applications' not in app.parts and 'Hourglass Studio' not in dest.parts
dest.mkdir(parents=True,exist_ok=True)
home=dest/'home'
home.mkdir()
root=dest/'channel'
env=dict(ORYN_ISOLATED_PATH='1',HOME=str(home),CFFIXED_USER_HOME=str(home),TMPDIR=str(home),LANG='en_US.UTF-8',PATH='/usr/bin:/bin:/usr/sbin:/sbin')
topics=[
 '芯片为什么需要散热？|芯片工作时会产生热量。散热片把热传给空气。',
 '光为什么在水面转弯？|光斜着进入另一种介质时，方向可能改变。这种现象叫折射。',
 '齿轮能改变转速吗？|两个齿轮互相啮合。小齿轮带动大齿轮时，大齿轮转得更慢。',
 '数据为什么要备份？|同一份文件存放在多个地方，可以降低丢失的风险。',
 '电池怎样存储能量？|充电时，电能转化为化学能。',
 '相机为什么需要对焦？|镜头移动，清晰成像的位置就会变化。',
 '光纤怎样传递信号？|光在纤芯里传播。另一端的探测器把它转成电信号。',
 '扬声器是怎么发声的？|振膜前后运动，带动周围的空气振动。',
 '热量传递有多快？|材料和温差都会影响热量的传递。',
 '无人机怎么悬停？|向上的推力与重力平衡，飞行器就能保持高度。',
 '处理器的缓存有什么用？|常用数据可以就近读取。',
 '风扇为什么能帮助散热？|加快空气流动，可以带走更多热量。',
 '地球上的一年有多长？|地球绕太阳公转一周，大约需要一年。',
 '冰为什么浮在水面？|冰的密度比液态水小。',
 '白光只有一种颜色吗？|棱镜能把白光分散成不同颜色的光。',
 '芯片电路怎样传递信息？|不同的电压范围可以表示不同的状态。',
 '麦克风为什么能记录声音？|声音让振膜运动。麦克风把这种运动变成电信号。',
 '屏幕怎样显示画面？|屏幕由许多像素组成。颜色和亮度一起构成图像。',
 '图像压缩能节省多少空间？|这取决于图像内容和采用的压缩方式。',
 '电流通过导线会发生什么？|电阻会让部分电能变成热量。']
def run(q):
 p=sp.run([app/'Contents/MacOS/Oryn','--job',root],env=env,input=json.dumps(q)+'\n',text=True,capture_output=True,timeout=420,check=True)
 reply=json.loads(p.stdout)
 assert reply['ok'], reply
 return reply['value']
assert run({'op':'readiness'})['ready']
pool=[dict(zip(["title","summary"],x.split("|"))) for x in topics]
pack=run(dict(op='styleClone',action='save',theme=dict(schemaVersion=2,id='style_endurance',name='夜间图解',
 baseWorld='apple_white_lab',
 palette=dict(base='#F4F2FF',surfaceDark='#8899BB',ink='#222539',accent='#EE5871',aux='#456493',warn='#CA3840',mint='#2FA192'),
 director=dict(videoPromptPrefix='soft studio',codeSceneHint='说明主体与过程'))))
assert pack['schemaVersion']==2
rows=[]
scene_count=first_pass=final_pass=substitutions=total_shots=0
digests=set()
baseline=124.777  # Build 143, same 20 topics under the parallel recheck runner.
for index in range(5):
 group=[dict(zip(['title','summary'],x.split('|'))) for x in topics[index*4:index*4+4]]
 start=time.monotonic()
 result=run(dict(op='automate',autoTarget=4,autoPullMonitor=False,topics=[{},pool[0],*pool,'超出目标不应启动'],recipe=dict(styleId=pack['id'],engine='local',voice='Tingting',world='apple_white_lab',rate=230)))
 elapsed=time.monotonic()-start
 assert result['alreadyMade']==4*index,result
 assert result['complete']==4 and result['reason']=='已达上限' and not result['skipped']
 assert [r['title'] for r in result['films']]==[r['title'] for r in group]
 assert len(run(dict(op='list')))==4*(index+1)
 items=[]
 for f in result['films']:
  assert f['state']=='awaiting_human'
  file=Path(f['path'])
  plan=json.loads((file.parent/'clock.json').read_bytes())
  snap=plan['customTheme']
  assert snap['id']==pack['id'] and snap['revision']==1 and len(snap['digest'])==64
  digests.add(snap['digest'])
  shots=plan['shots']
  assert all(a['layoutMode']!=b['layoutMode'] for a,b in zip(shots,shots[1:]))
  assert all(len({x['track'] for x in shots[i:i+3]})>1 for i in range(len(shots)-2))
  assert f['fallback']==sum(bool(x['substituted']) for x in shots)
  for shot in shots:
   assert shot['track'] in ('code','card') and shot['attempts']<=2
   total_shots+=1
   substitutions+=shot['substituted']
   if shot['track']=='code':
    scene_count+=1
    successful=shot['mode']=='code' and 'kit.semantic(' in shot.get('code','')
    first_pass+=successful and shot['attempts']==1
    final_pass+=successful and shot['attempts']<=2
  x=plan['physical']
  assert x['fps']==60 and x['resolution']=='1920x1080' and x['moving']>0 and x['audioSeconds']>0
  assert plan['voice']=='Tingting' and plan['world']=='apple_white_lab'
  sp.run([app/'Contents/Helpers/ffmpeg','-loglevel','error','-xerror','-i',file,'-f','null','-'],env=env,check=True)
  items.append(dict(title=f['title'],shots=f['total'],fallback=f['fallback'],duration=f['duration'],sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
 rows.append(dict(batch=index+1,alreadyMade=result['alreadyMade'],count=len(items),seconds=round(elapsed,3),items=items))
 print('PASS',index+1,len(items),round(elapsed,3),flush=True)
 db=root/'VidMuse/Production/control/jobs.sqlite3'
 with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
  assert c.execute('pragma integrity_check').fetchone()==('ok',)
  assert c.execute('select count(*) from films').fetchone()[0]==4*(index+1)
 (dest/'runs.json').write_text(json.dumps(dict(offline=True,engine='local',voice='Tingting',world='apple_white_lab',resolution='1920x1080',fps=60,fullDecode=len(rows)*4,dbBytes=db.stat().st_size,batches=rows),ensure_ascii=False,indent=2))

assert len(digests)==1 and not (root/'Styles/Analysis').exists()
assert scene_count>=20
seconds=round(sum(x['seconds'] for x in rows),3)
metrics=dict(clockDigest=next(iter(digests)),method='local deterministic scene via JSCore AST + WebKit, no remote models',
             totalShots=total_shots,codeShots=scene_count,firstPass=first_pass,afterOneRepair=final_pass,
             substitutions=substitutions,seconds=seconds,baseline143Seconds=baseline,
             deltaPercent=round((seconds/baseline-1)*100,3))
(dest/'ast144.json').write_text(json.dumps(metrics,indent=2))
print('OFFLINE',metrics)
assert first_pass/scene_count>=.90 and final_pass/scene_count>=.98 and substitutions/total_shots<=.10
assert seconds<=1.15*baseline,'Offline throughput regressed by more than 15%'

# Additional plate conversion/decoding is outside the 20-film timer. The only
# simulated step is the paid image response. There is no fallback to the CLI.
os.environ.clear()
os.environ.update(env)
os.environ['PATH']=str(app/'Contents/Helpers')+':'+env['PATH']
sys.path.insert(0,str(app/'Contents/Resources'))
import conductor, providers, media
plates=dest/'overlay'
plates.mkdir()
recipe=dict(imageModel='fixture',world=pack['baseWorld'],customTheme=pack)
png=media.ff('-f','lavfi','-i','testsrc2=size=640x360:rate=12','-frames:v','1','-f','image2pipe','-vcodec','png','-')
def fake(params,raw,*_):
 assert params['generation_type']=='text_to_image' and '无字概念底图' in params['prompt']
 raw.write_bytes(png)
with patch.object(providers,'_render_vm',side_effect=fake) as task,patch.object(providers,'_vm',side_effect=AssertionError):
 for i,track in enumerate(('card','code')):
  shot=dict(line='光线穿过玻璃。',title='光线折射',track=track,layoutMode='media_overlay',component='layered_cutaway',
            fallbackLayout='split_left',fallbackComponent='dual_compare',frames=60,start=0)
  media.cue_shot(shot)
  result=conductor.shot_clip(plates,i,shot,recipe,f'clip-{i}.mp4')
  assert not result['substituted'] and result['layoutMode']=='media_overlay'
  assert (plates/f'overlay-{i:03}.jpg').read_bytes().startswith(b'\xff\xd8\xff')
  print('PASS plate',track,media.visual(plates/f'clip-{i}.mp4',60))
 assert task.call_count==2

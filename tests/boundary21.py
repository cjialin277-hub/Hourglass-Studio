"""Reviewable static inventory. This cannot prove the behavior of third-party servers or tools."""
from pathlib import Path
import ast,re,json,sys
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base/'executor'))
import monitor
scanned=[]
for parent in ('src','executor'):
    for file in sorted((base/parent).rglob('*')):
        if file.suffix not in ('.py','.swift','.mjs','.cjs','.json'):continue
        text=file.read_text()
        name=str(file.relative_to(base))
        scanned.append(name)
        for token in ('cloud_receipts','.ack-v1','tier2_blind_eval','HG_PLAN.json','WaitingForShotDecision',
                      '开启 4 条连产','一键连产','youtube.upload','videos.insert','upload/youtube','/media/upload',
                      'video/create/','/video/publish','/content_posting','/publish_video','/video/upload','open.douyin.com',
                      'open.kuaishou.com','upload.twitter.com','api.x.com/2/tweets','/content/publish/'):
            assert token not in text,(name,token)
        if file.suffix=='.py':
            for node in ast.walk(ast.parse(text)):
                if isinstance(node,ast.Call):
                    op=ast.unparse(node.func)
                    assert not re.search(r'(^|\.)(publish|publish_video|post_video|upload_video|videos_insert)$',op,re.I),(name,node.lineno)
                    if op in ('_http','_request','conn.request','urllib.request.Request','_api_json','_render_vm'):
                        print(name,node.lineno,op)
        if file.suffix=='.swift':
            assert not re.search(r'\b(?:uploadTask|publishVideo|sendVideo|uploadVideo)\(',text),name
routes=json.loads((base/'executor/tikhub_catalog.json').read_bytes())['routes']
for row in routes:
    monitor._guard(row['path'],row['method'])
    if 'resolver' in row:monitor._guard(row['resolver']['path'],row['resolver']['method'])
for op in ('upload_video','publish','send','create_post','increase_post_view_count','delete_video','post_video'):
    try:monitor._guard('/api/v1/newplat/'+op,'POST')
    except ValueError:continue
    raise AssertionError(op)
print('PASS',len(scanned),'runtime source files and',len(routes),'TikHub descriptors. No matching social platform publishing call.')
print('Explicit user-selected generation input (presenter image + speech) remains in the ElevenLabs avatar path.')

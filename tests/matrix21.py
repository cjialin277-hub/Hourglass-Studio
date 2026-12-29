"""Exercise the full preset monitor matrix against a local HTTP wire fixture.
No provider credentials, DNS or public service calls. Optional arg is a packaged Resources path."""
import sys, os, json, tempfile, threading, contextlib, hashlib
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,sys.argv[1] if len(sys.argv)>1 else str(base/'executor'))
os.environ['ORYN_TEST_LOOPBACK']='1'
import monitor,route_adapter
from conductor import prepare_topics
contracts=json.loads((base/'tests/openapi21.json').read_bytes())
fields=contracts['contracts']
required={'douyin','xiaohongshu','bilibili','kuaishou','weibo','wechat_channels','wechat_mp','zhihu',
          'toutiao','xigua','tiktok','youtube','twitter','instagram','threads','reddit','linkedin','lemon8'}
aliases={'douyin':'www.douyin.com/user/abc123','xiaohongshu':'www.xiaohongshu.com/user/profile/abc123',
         'bilibili':'space.bilibili.com/123','kuaishou':'www.kuaishou.com/profile/123','weibo':'weibo.com/u/123',
         'wechat_channels':'channels.weixin.qq.com/profile/sph123','wechat_mp':'mp.weixin.qq.com/?username=gh_123',
         'zhihu':'www.zhihu.com/people/abc','toutiao':'www.toutiao.com/c/user/token/abc','xigua':'www.ixigua.com/home/123',
         'pipixia':'h5.pipix.com/user/123','tiktok':'www.tiktok.com/@abc','youtube':'youtube.com/@abc',
         'twitter':'x.com/abc','instagram':'instagram.com/abc','threads':'www.threads.net/@abc','reddit':'www.reddit.com/user/abc',
         'linkedin':'www.linkedin.com/in/abc/','lemon8':'www.lemon8-app.com/@abc','telegram':'t.me/abc'}
test_key='only-local-fixture'
calls=[]
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):self.do_GET()
    def do_GET(self):
        parsed=urlsplit(self.path)
        assert self.headers.get('Authorization')=='Bearer '+test_key
        entry=fields[parsed.path]
        assert self.command==entry['method']
        args=json.loads(self.rfile.read(int(self.headers['Content-Length']))) if self.command=='POST' else parse_qs(parsed.query)
        assert set(entry['required'])<=set(args)<=set(entry['fields']),(parsed.path,args)
        calls.append((parsed.path,args))
        if parsed.path in resolvers:
            info={k:'12345' for k in resolvers[parsed.path]}
        else:
            uid=hashlib.sha256(self.path.encode()+json.dumps(args,sort_keys=True).encode()).hexdigest()[:12]
            info={'items':[{'id':uid,'title':'原理 '+uid,'description':'物理\r\n多段\u2028简介','views':3456}]}
        body=json.dumps({'code':200,'data':info}).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
with tempfile.TemporaryDirectory() as td,ThreadingHTTPServer(('127.0.0.1',0), Handler) as server:
    root=Path(td)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    monitor._GATEWAY='http://127.0.0.1:'+str(server.server_port)
    def invoke(action,**q):
        return monitor.execute(root,dict(channelId='ch_default',action=action,_tikhubKey=test_key,**q))
    presets=[r for r in invoke('status')['routes'] if r['provider']=='tikhub']
    platforms={r['platform'] for r in presets}
    assert required<=platforms
    resolvers={r['resolver']['path']:r['resolver']['keys'] for r in presets if 'resolver' in r}
    for platform in platforms:
        assert {'account','search','trend'}<={r['mode'] for r in presets if r['platform']==platform}
    assert len({r['routeId'] for r in presets})==len(presets)
    invoke('caps',dailyCap=500,channelCap=500)
    tested=0
    for r in presets:
        schema=fields[r['path']]
        assert r['method']==schema['method'] and (not r['queryParam'] or r['queryParam'] in schema['fields'])
        if r['mode']=='detail':continue
        query='https://'+aliases[r['platform']] if r['mode']=='account' else r['routeId'] if r['queryParam'] else ''
        # Deliberately use a distinct numeric Xigua author, so its results do not collide
        # with the same author reached via a Toutiao alias.
        rec=dict(id='src_'+str(tested),routeId=r['routeId'],enabled=True,autoEnqueue=True,query=query)
        invoke('save',source=rec)
        result=invoke('poll',id=rec['id'],force=True)
        src=next(x for x in result['sources'] if x['id']==rec['id'])
        assert calls and calls[-1][0]==r['path'],(r['routeId'],src,calls[-1:])
        assert any(x['sourceId']==rec['id'] and x['enqueued'] and x['summary']=='物理 多段 简介' for x in result['items']), (r['routeId'],src)
        print('PASS',r['routeId'],r['method'],r['path'],r['queryParam'],r['modeLabel'])
        tested+=1
    again=invoke('poll',force=True)
    assert len(again['items'])==len(monitor.queued_topics(root,'ch_default'))==tested
    assert again['dailyUsed']==len(calls)==again['channelUsed']
    for r in presets:
        if r['mode']=='detail':
            sample=monitor.detail(root,'ch_default',test_key,r['routeId'],'123456')
            assert sample['views']==3456
            print('PASS',r['routeId'],r['method'],r['path'],r['queryParam'],'public stats')
    assert invoke('status')['dailyUsed']==len(calls)
    assert len((root/'Topics.txt').read_text().splitlines())==tested
    assert test_key not in ''.join(p.read_text() for p in root.rglob('*.json'))
    assert not monitor.queued_topics(root,'ch_other')
    print('PASS',len(platforms),'platforms',tested,'subscription modes,',len(presets)-tested,'detail descriptors,',len(calls),'HTTP requests including aliases and repeats; repeated poll yielded no duplicates')
    server.shutdown()

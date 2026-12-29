"""Stage 21C. All data, requests (including redirects) and tokens are local fixtures."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'executor'))
import monitor as mon
import pipeline

KEY = 'not-a-real-fixture-key'
ATOM = '''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="urn:yt" xmlns:media="urn:media">
<entry><yt:videoId>abc11</yt:videoId><title>AI | 光子</title><author><name>作者</name></author>
<link href="https://example.org/video"/><published>2026-03-20T01:23:45Z</published>
<media:group><media:description>第一段\r\n第二段\u2028第三段</media:description></media:group></entry>
</feed>'''
RSS = '''<rss version="2.0"><channel>
<item><guid>001</guid><title>芯片成本</title><description><![CDATA[<p>方向</p>和\r\n新工艺]]></description>
<pubDate>Mon, 02 Jun 2025 08:00:00 GMT</pubDate></item>
<item><guid>002</guid><title>芯片招聘</title></item>
<item><guid>003</guid><title>美食</title></item>
<item><guid>004</guid><title>已做芯片</title></item>
<item><guid>005</guid><title>待审芯片</title></item>
<item><guid>006</guid><title>芯片！成本</title></item>
<item><guid>001</guid><title>改名芯片</title></item>
</channel></rss>'''


class Feed(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.server.calls.append((self.path, self.headers.get('Authorization'), body))
        status, headers, data = self.server.replies.get(path, (404, {}, ''))
        if path == '/slow':
            time.sleep(.4)
        if not isinstance(data, (str, bytes)):
            data = json.dumps(data, ensure_ascii=False)
        if isinstance(data, str):
            data = data.encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    do_POST = do_GET

    def log_message(self, *args):
        pass


class Monitor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Feed)
        cls.url = 'http://127.0.0.1:%d' % cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.server.replies = {'/rss': (200, {}, RSS), '/atom': (200, {}, ATOM)}
        self.server.calls = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for p in (patch.dict(os.environ, ORYN_TEST_LOOPBACK='1'),
                  patch.object(mon, '_GATEWAY', self.url),
                  patch.object(mon, '_YOUTUBE', self.url + '/atom?channel_id=')):
            p.start()
            self.addCleanup(p.stop)
        self.routes = {r['routeId']: r for r in mon.routes(self.root)}

    def call(self, action='status', channel='ch_default', **kw):
        return mon.execute(self.root, dict(action=action, channelId=channel, _tikhubKey=KEY, **kw))

    def add(self, route_id='rss.atom', query=None, channel='ch_default', **kw):
        src = dict(routeId=route_id, query=self.url + '/rss' if query is None else query, **kw)
        return self.call('save', channel, source=src)['sources'][-1]

    def feed(self, route, obj):
        self.server.replies[self.routes[route]['path']] = (200, {}, dict(code=200, data=obj))

    def test_matrix_and_unseen_platform_in_custom_file(self):
        fixtures = {
            'douyin.search': dict(data=[dict(aweme_info=dict(aweme_id='01', desc='抖音讲解'))]),
            'xiaohongshu.search': dict(notes=[dict(note_id='02', note_card=dict(display_title='小红书', desc='笔记正文'))]),
            'bilibili.account': dict(list=dict(vlist=[dict(bvid='03', title='B站', description='介绍')])),
            'tiktok.account': dict(itemList=[dict(id='04', desc='短视频')]),
            'instagram.search': dict(edges=[dict(node=dict(shortcode='05', caption=dict(text='光影'))) ]),
            'reddit.search': dict(children=[dict(data=dict(post_id='06', title='论坛', selftext='讨论正文'))]),
        }
        path = self.root / 'Monitor' / 'custom_routes.json'
        path.write_text(json.dumps(dict(schema=1, routes=[dict(routeId='newplat.search', platform='newplat',
                           method='GET', queryParam='tag', path='/api/v1/newplat/feed')])))
        for rid, obj in fixtures.items():
            self.feed(rid, obj)
            self.add(rid, 'https://space.bilibili.com/12345' if rid == 'bilibili.account' else 'demo')
        self.server.replies['/api/v1/newplat/feed'] = (200, {}, dict(data=dict(unseen=dict(levels=[
            dict(thread_id='07', title='新平台', raw_text='多段\r\n描述\u2028一行')]))))
        self.add('newplat.search', 'data', extraOverrides=dict(page=3))
        rows = self.call('poll')
        self.assertEqual(rows['dailyUsed'], 7)
        self.assertEqual(rows['today'], 7, rows['sources'])
        self.assertEqual({x['title'] for x in rows['items']}, {'抖音讲解', '小红书', 'B站', '短视频', '光影', '论坛', '新平台'})
        data = {x['id']: x['summary'] for x in rows['items']}
        self.assertEqual(data['newplat:07'], '多段 描述 一行')
        self.assertEqual(data['xiaohongshu:02'], '笔记正文')
        self.assertEqual(data['reddit:06'], '讨论正文')
        self.assertTrue(any('uid=12345' in url for url, _, _ in self.server.calls))
        self.assertTrue(any('page=3' in url for url, _, _ in self.server.calls))
        self.assertTrue(any(body and json.loads(body)['keyword'] == 'demo' for _, _, body in self.server.calls))
        self.assertTrue(all(auth == 'Bearer ' + KEY for _, auth, _ in self.server.calls))
        self.assertEqual(len(self.call('poll', force=True)['items']), 7)
        self.assertEqual(len((self.root / 'Topics.txt').read_text().splitlines()), 7)
        for path in (self.root / 'Monitor').glob('*.json'):
            self.assertNotIn(KEY, path.read_text())

    def test_free_xml_json_filters_pool_and_finished(self):
        pipeline.init(self.root)
        for title, state in [('已做芯片', 'approved'), ('待审芯片', 'awaiting_human')]:
            pipeline.save(self.root, dict(id=title, title=title, state=state))
        (self.root / 'Topics.txt').write_text('手工题 | 保留我')
        self.add(includeKeywords=['芯片', 'Unrelated'], excludeKeywords=['招聘'])
        self.add('youtube.rss', 'https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw/videos')
        self.server.replies['/json'] = (200, {}, dict(items=[
            dict(id='A', title='新闻', content_text='工程\u2029进展', authors=[{'name': '匿名'}]),
            dict(id='B', title='设备', content_text='新闻待审')]))
        src = self.add(query=self.url + '/json', autoEnqueue=False)
        rows = self.call('poll')
        self.assertEqual(rows['today'], 2, rows['sources'])
        self.assertEqual(rows['dailyUsed'], 0)
        self.assertEqual(set(x['title'] for x in rows['items']), {'芯片成本', 'AI 光子', '新闻', '设备'})
        youtube = next(x for x in rows['items'] if x['platform'] == 'youtube')
        self.assertEqual(youtube['summary'], '第一段 第二段 第三段')
        self.assertTrue(youtube['publishedAt'] > 0)
        self.assertEqual(youtube['id'], 'youtube:abc11')
        self.assertEqual(youtube['author'], '作者')
        self.assertTrue(all(auth is None for _, auth, _ in self.server.calls))
        self.call('enqueue', id='rss:A')
        self.call('enqueue', id='rss:A')
        self.call('poll')
        self.assertEqual(len(self.server.calls), 3)
        saved = (self.root / 'Topics.txt').read_text().splitlines()
        self.assertEqual(len(saved), 4)
        self.assertEqual(saved[0], '手工题 | 保留我')
        self.assertIn('新闻 | 工程 进展', saved)
        rows = mon.queued_topics(self.root, 'ch_default')
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1]['sourceId'], src['id'])
        (self.root / 'Topics.txt').write_text('新闻 | 手工改稿\n')
        self.assertEqual(mon.queued_topics(self.root, 'ch_default'),
                         [dict(title='新闻', summary='手工改稿', sourceId=src['id'])])
        self.call('remove', id=src['id'])
        self.assertEqual(len(self.call()['sources']), 2)
        self.assertEqual(len(self.call(channel='ch_b')['sources']), 0)
        self.add(channel='ch_b', includeKeywords=['已做芯片'])
        self.assertEqual(self.call('poll', 'ch_b')['today'], 1)
        self.assertTrue((self.root / 'Topics-ch_b.txt').read_text().startswith('已做芯片'))

    def test_guard_external_addresses_entities_and_redirects(self):
        with patch.dict(os.environ, ORYN_TEST_LOOPBACK='0'):
            for url in ('http://127.0.0.1:80/', 'https://[::1]', 'https://192.168.1.1/abc',
                        'https://169.254.169.254/', 'https://10.1.2.3:443', 'https://127.0.0.1',
                        'https://[::ffff:192.168.1.1]', 'https://224.0.0.1', 'https://a.internal/',
                        'https://demo.local./', 'https://guest:pass@example.com/', 'https://example.com:8443'):
                with self.assertRaises(ValueError, msg=url):
                    self.add(query=url)
            # Explicit direct mode. An unrelated host proxy must not hide the DNS case.
            addresses = [(2, 1, 6, '', ('1.1.1.1', 443)), (2, 1, 6, '', ('10.0.0.1', 443))]
            with patch('urllib.request.getproxies', return_value={}), \
                 patch.object(socket, 'getaddrinfo', return_value=addresses) as lookup:
                with self.assertRaises(ValueError):
                    self.add(query='https://example.invalid/')
                lookup.assert_called_once_with('example.invalid', 443, type=socket.SOCK_STREAM)
        for url in ('https://bad.invalid/abc', '/outside/feed', '/api/v1/a/../b', '/api/v1/ok//feed',
                    '/api/v1/demo/feed?x=7', '/api/v1/demo/upload_video', '/api/v1/demo/action_send_private_message',
                    '/api/v1/demo/fetch_increase_post_view_count'):
            with self.assertRaises(ValueError, msg=url):
                self.call('route', route=dict(routeId='bad', path=url))
        with self.assertRaises(ValueError):
            self.call('route', route=dict(routeId='demo', path='/api/v1/abc/feed', extra={'cookie': 'noop'}))
        for data in ('<!DOCTYPE rss><rss/>', '<!ENTITY xx "demo"><rss/>', '<!doctype rss><rss/>'):
            with self.assertRaises(ValueError):
                list(mon._feed(data.encode()))
            with self.assertRaises(ValueError):
                list(mon._feed(data.encode('utf-16')))
        with self.assertRaises(ValueError):
            list(mon._feed(b' ' * (mon._LIMIT + 1)))
        for a, b in (('/a', '/b'), ('/b', '/rss'), ('/c', '/a')):
            self.server.replies[a] = (302, {'Location': b}, '')
        self.server.replies['/internal'] = (302, {'Location': 'https://192.168.1.1/'}, '')
        self.assertEqual(mon._request(self.url + '/a', free=True), RSS.encode())
        for source in ('/c', '/internal'):
            with self.assertRaises(ValueError):
                mon._request(self.url + source, free=True)
        before = len(self.server.calls)
        with self.assertRaises(ValueError):
            mon._request(self.url + '/a', key=KEY)
        self.assertEqual(len(self.server.calls), before + 1)

    def test_cooldown_pause_timeout_and_reenable(self):
        for path, response in [('/problem', (500, {}, '')), ('/slow', (200, {}, RSS)),
                               ('/limited', (429, {'Retry-After': '120'}, 'untrusted'))]:
            self.server.replies[path] = response
            self.add(query=self.url + path)
        self.add(includeKeywords=['芯片成本'])
        with patch.object(mon, '_TIMEOUT', .15):
            for i in range(3):
                report = self.call('poll', force=True)
        one, two, three, good = report['sources']
        self.assertTrue(good['enabled'])
        self.assertEqual(report['today'], 1)
        self.assertEqual(one['failures'], 3)
        self.assertFalse(one['enabled'])
        self.assertFalse(two['enabled'])
        self.assertEqual(three['failures'], 1)
        self.assertGreater(three['cooldownUntil'], time.time())
        self.assertEqual(sum(path == '/limited' for path, _, _ in self.server.calls), 1)
        self.call('save', source=dict(one, enabled=True))
        self.assertEqual(self.call()['sources'][0]['failures'], 0)

    def test_budget_charge_per_hop_detail_and_date_reset(self):
        self.feed('bilibili.detail', dict(stat=dict(view=1000, likes=80, comments=15, shares=5)))
        self.call('caps', dailyCap=3, channelCap=2)
        self.add('youtube.account', 'demo')
        self.feed('youtube.account', dict(videos=[dict(videoId='01', title='频道')]))
        resolver = self.routes['youtube.account']['resolver']
        self.server.replies[resolver['path']] = (200, {}, dict(data={'channel_id': 'UC123'}))
        report = self.call('poll')
        self.assertEqual(report['dailyUsed'], 2)
        self.assertEqual(report['today'], 1)
        with self.assertRaises(ValueError):
            mon.detail(self.root, 'ch_default', KEY, 'bilibili.detail', '123')
        stats = mon.detail(self.root, 'ch_b', KEY, 'bilibili.detail', '123')
        self.assertEqual(stats['views'], 1000)
        self.assertAlmostEqual(stats['engagementRate'], .1)
        with self.assertRaises(ValueError):
            mon.detail(self.root, 'ch_c', KEY, 'bilibili.detail', '123')
        self.assertEqual(len(self.server.calls), 3)
        path = self.root / 'Monitor' / 'sources.json'
        state = json.loads(path.read_text())
        state['usageDay'] = '2001-04-30'
        path.write_text(json.dumps(state))
        self.assertEqual(self.call()['dailyUsed'], 0)
        self.assertEqual(self.call()['channelUsed'], 0)

    def test_budget_simultaneous_and_rank(self):
        self.call('caps', dailyCap=1, channelCap=1)
        self.feed('douyin.trend', dict(word_list=[dict(word='低', play_count=2), dict(word='高', play_count=5)]))
        for _ in range(4):
            self.add('douyin.trend', '')
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: self.call('poll', force=True), range(2)))
        self.assertEqual(len(self.server.calls), 1)
        self.assertEqual(self.call()['dailyUsed'], 1)
        self.assertEqual([r['title'] for r in self.call()['items']], ['高', '低'])

    def test_changed_schema_discards_wrapper_and_profile(self):
        routes = self.routes['douyin.search']
        payload = dict(data=dict(title='包装层', fresh=[dict(
            thread_id='work', title='真正的作品', author=dict(id=9, name='用户资料'))]))
        items = mon.UniversalItemExtractor(routes).extract(payload)
        self.assertEqual([r['title'] for r in items], ['真正的作品'])
        path = self.root / 'Monitor' / 'custom_routes.json'
        path.write_text('{')
        self.add(includeKeywords=['芯片成本'])
        self.assertEqual(self.call('poll')['today'], 1)
        self.assertEqual(path.read_text(), '{')

    def test_cached_openapi_and_custom_mapping(self):
        path = '/api/v1/newplat/feed'
        spec = dict(paths={path: dict(get=dict(summary='自定义热门', parameters=[
            dict(name='topic', required=True, **{'in': 'query'})])),
            '/api/v1/newplat/upload': dict(get={})})
        self.server.replies['/openapi.json'] = (200, {}, spec)
        rows = self.call('sync')['synced']
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.call('sync', cached=True, query='热门')['synced'], rows)
        self.assertEqual(self.call('sync', cached=True, query='unknown')['synced'], [])
        self.assertEqual(len(self.server.calls), 1)
        self.assertIsNone(self.server.calls[0][1])
        self.assertEqual(rows[0]['queryParam'], 'topic')
        route = dict(rows[0], mapping=dict(listPaths=['data.blocks[].edges[].node'], idKeys=['opaque'],
                                            titleKeys=['answer'], bodyKeys=['content.excerpt']))
        self.call('route', route=route)
        self.server.replies[path] = (200, {}, dict(data=dict(blocks=[dict(edges=[
            dict(node=dict(opaque='123', answer='首题', content=dict(excerpt='第一段')))])])))
        self.add(route['routeId'], '关键词')
        res = self.call('poll')
        self.assertEqual(res['items'][0]['summary'], '第一段')
        self.assertEqual(res['items'][0]['id'], 'newplat:123')


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""Offline work-link, public metric, route label and migration regressions."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

# Optional path points to the extracted candidate's Resources directory.
sys.path.insert(0, sys.argv.pop(1) if len(sys.argv)>1 and Path(sys.argv[1]).is_dir()
                else str(Path(__file__).resolve().parents[1]/'executor'))
import conductor
import feedback
import monitor
import pipeline


class WorkLinks(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.file=self.root/'Feedback'/'records.json'
        pipeline.init(self.root)
        for i in range(3):
            folder=self.root/'Films'/f'f{i}'
            folder.mkdir(parents=True)
            pipeline.save(self.root,dict(id=folder.name,folder=str(folder),title='主题'+str(i),
                                        state='awaiting_human',channelId='ch_test'))
        # Keep the real routing, binding, accounting and GET/POST serialization.
        boundary=patch.object(monitor,'_request',return_value=b'{"data":{"views":100,"likes":5}}')
        self.request=boundary.start()
        self.addCleanup(boundary.stop)

    def run_action(self,action,**fields):
        return conductor.execute(self.root,dict(op='feedback',channelId='ch_test',action=action,**fields))

    def save(self,platform,value,film='',**extra):
        result=self.run_action('save',record=dict(platform=platform,externalId=value,filmId=film,**extra))
        return next(r for r in result['records'] if r['id']==result['savedId'])

    def sync(self,row,route,argument,expected):
        self.request.reset_mock()
        result=self.run_action('sync',recordId=row['id'],routeId=route,_monitorKey='offline-example',
                               externalId='caller-override-ignored')
        self.assertEqual(result['savedId'],row['id'])
        refreshed=next(r for r in result['records'] if r['id']==row['id'])
        self.assertEqual(refreshed['views'],100)
        self.assertEqual(self.request.call_count,1)
        req=self.request.call_args
        target=urlsplit(req.args[0])
        self.assertEqual(target.hostname,'api.tikhub.io')
        config=next(r for r in monitor.routes(self.root) if r['routeId']==route)
        self.assertEqual(target.path,config['path'])
        if config['method']=='POST':
            self.assertEqual(json.loads(req.kwargs['body']),{argument:expected})
        else:
            self.assertIsNone(req.kwargs['body'])
            self.assertEqual(parse_qs(target.query),{argument:[expected]})
        self.assertNotIn('offline-example',self.file.read_text())
        return refreshed

    def test_wechat_long_unique_short_and_sanitized_post(self):
        base='https://mp.weixin.qq.com/s?__biz=MzA4&mid=2650111111&idx='
        first,second=base+'1&sn=aaaa1111',base+'2&sn=bbbb2222'
        r1=self.save('wechat_mp',first+'&scene=2&token=DROP#rd','f0')
        r2=self.save('微信公众号',second+'&utm_source=DROP','f1')
        self.assertNotEqual(r1['id'],r2['id'])
        self.assertEqual([r1['externalId'],r2['externalId']],[first,second])
        short='https://mp.weixin.qq.com/s/AbCdEfGh123'
        r3=self.save('公众号',short+'?chksm=DROP','f2')
        for row,expected in zip([r1,r2,r3],[first,second,short]):
            self.sync(row,'wechat_mp.detail','url',expected)
        with self.assertRaisesRegex(ValueError,'已绑定其他成片'):
            self.save('公众号','https://mp.weixin.qq.com/s?idx=1&mid=2650111111&__biz=MzA4&sn=aaaa1111','f1')
        self.assertEqual(len(self.run_action('list')['records']),3)
        self.assertNotIn('DROP',self.file.read_text())

    def test_linkedin_and_instagram_full_urls_without_tracking(self):
        linkedin='https://www.linkedin.com/posts/sample_ai-activity-7199999999-AbCd/'
        row=self.save('领英',linkedin+'?utm_source=DROP&trk=DROP#DROP','f0')
        self.sync(row,'linkedin.detail','url',linkedin)
        insta='https://www.instagram.com/reel/AbC-d_1/'
        row=self.save('instagram',insta+'?igsh=DROP&access_token=DROP','f1')
        self.sync(row,'instagram.detail','code_or_url',insta)
        self.assertEqual(self.save('Instagram','AbC-d_1','f1')['id'],row['id'])
        self.assertNotIn('DROP',self.file.read_text())

    def test_reddit_title_path_and_path_suffix(self):
        for title in ['why_chips_get_hot','芯片','%E8%8A%AF%E7%89%87','different_title/xyz']:
            row=self.save('reddit','https://www.reddit.com/r/ML/comments/1abcde9/'+title+'/?id=DROP','f1')
            self.assertEqual(row['externalId'],'1abcde9')
            self.sync(row,'reddit.detail','post_id','1abcde9')
        self.assertEqual(len(self.run_action('list')['records']),1)
        self.sync(self.save('X','https://x.com/post/status/1492/photo/1'),'twitter.detail','tweet_id','1492')

    def test_all_query_aliases_are_saved_and_sent_to_correct_route(self):
        for slug,host,param,aliases in [
            ('bilibili','player.bilibili.com','bv_id',['bvid','bv_id']),
            ('xiaohongshu','www.xiaohongshu.com','note_id',['note_id']),
            ('tiktok','www.tiktok.com','itemId',['item_id','itemId']),
            ('xigua','www.ixigua.com','item_id',['itemId','item_id']),
            ('toutiao','www.toutiao.com','group_id',['group_id']),
            ('threads','www.threads.net','post_id',['post_id']),
            ('twitter','x.com','tweet_id',['tweet_id']),
            ('kuaishou','www.kuaishou.com','photo_id',['photo_id','photoId']),
            ('wechat_channels','channels.weixin.qq.com','object_id',['object_id']),
            ('zhihu','www.zhihu.com','answer_id',['answer_id']),
            ('youtube','www.youtube.com','video_id',['v','video_id']),
            ('douyin','www.douyin.com','aweme_id',['aweme_id','modal_id']),
            ('weibo','weibo.com','id',['id']),
            ('lemon8','www.lemon8-app.com','item_id',['item_id'])]:
            for name in aliases:
                with self.subTest(platform=slug,name=name):
                    value='BV1xx411c7mD' if slug=='bilibili' else '139004'
                    link=f'https://{host}/player.html?{name}={value}&spm_id_from=DROP&xsec_token=DROP'
                    row=self.save(slug,link)
                    self.assertEqual(row['externalId'],value)
                    self.sync(row,slug+'.detail',param,value)
        self.assertNotIn('DROP',self.file.read_text())

    def test_custom_url_route_label_long_link_and_limits(self):
        route=dict(platform='newplat',platformLabel='实验平台',mode='detail',queryParam='url',
                   method='GET',routeId='newplat.metrics',path='/api/v1/newplat/read_metrics')
        monitor.execute(self.root,dict(channelId='ch_test',action='route',route=route))
        value='https://service.example/content/'+'a'*1200+'?id=17'
        row=self.save('newplat',value+'&tracking=DROP#DROP','f0')
        self.assertEqual(row['platform'],'实验平台')
        self.sync(row,'newplat.metrics','url',value)
        self.assertNotIn('DROP',self.file.read_text())
        before=self.file.read_bytes()
        for bad in ('https://user:password@service.example/p/7','https://localhost/p/7',
                    'https://127.0.0.1/item/8','https://ads.example/'+'a'*2048):
            with self.assertRaises(ValueError):
                self.save('实验平台',bad)
        self.assertEqual(self.file.read_bytes(),before)

    def test_same_platform_can_use_url_and_id_routes(self):
        route=dict(platform='reddit',platformLabel='Reddit',mode='detail',queryParam='url',
                   method='GET',routeId='reddit.metrics',path='/api/v1/reddit/read_metrics')
        monitor.execute(self.root,dict(channelId='ch_test',action='route',route=route))
        link='https://www.reddit.com/r/ML/comments/1abcde9/title/'
        row=self.save('reddit',link+'?utm_source=DROP','f0')
        self.sync(row,'reddit.detail','post_id','1abcde9')
        self.sync(row,'reddit.metrics','url',link)
        self.assertEqual(len(self.run_action('list')['records']),1)

    def test_catalog_labels_and_legacy_slug_roundtrip(self):
        data=self.run_action('list')
        self.assertGreaterEqual(len(data['detailRoutes']),18)
        self.assertGreaterEqual(len(set(data['platformLabels'])),20)
        for r in data['detailRoutes']:
            self.assertIn(r['label'],data['platformLabels'])
            self.assertNotEqual(r['label'],r['slug'])
            self.assertEqual(r['label'],r['platform'])
            for name in (r['slug'],r['label']):
                self.assertIn(name.casefold(),r['aliases'])
                self.assertEqual(feedback._platform(name),r['label'])
        row=self.save('zhihu','1704','f2')
        self.file.write_text(json.dumps([dict(row,platform='zhihu')]))
        before=self.file.read_bytes()
        loaded=self.run_action('list')['records'][0]
        self.assertEqual(loaded['platform'],'知乎')
        self.assertEqual(self.file.read_bytes(),before)
        self.sync(loaded,'zhihu.detail','answer_id','1704')
        self.assertEqual(self.save('知乎','1704','f2')['id'],row['id'])

    def test_bad_legacy_id_requires_confirmed_correction(self):
        legacy=self.save('wechat_mp','s','f0',views=11)
        with self.assertRaisesRegex(ValueError,'重新粘贴'):
            self.run_action('sync',routeId='wechat_mp.detail',recordId=legacy['id'],_monitorKey='offline-example')
        self.request.assert_not_called()
        valid='https://mp.weixin.qq.com/s?__biz=MzA4&mid=123&idx=1&sn=88'
        with self.assertRaises(ValueError):
            self.save('微信公众号',valid,'f0')
        row=self.save('微信公众号',valid,'f0',recordId=legacy['id'])
        self.assertEqual(row['id'],legacy['id'])
        self.assertEqual(row['views'],11)
        self.sync(row,'wechat_mp.detail','url',valid)

    def test_batch_import_merges_link_variants_and_rejects_invalid_input(self):
        csv='平台,作品链接,播放次数\nreddit,https://www.reddit.com/r/ML/comments/1abcde9/芯片/,10'
        before=self.run_action('import',format='csv',text=csv)['records'][0]
        rows=[dict(platform='Reddit',externalId='1abcde9',views=20)]
        result=self.run_action('import',format='json',text=json.dumps(rows))
        self.assertEqual(result['savedId'],before['id'])
        self.assertEqual(result['records'][0]['views'],20)
        self.assertEqual(len(result['records']),1)
        for bad in ('https://mp.weixin.qq.com/s?mid=1','https://other.example/s/post',
                    'https://mp.weixin.qq.com/s?__biz=a&mid=1&idx=1&sn=xx&mid=2'):
            with self.assertRaises(ValueError):
                self.save('微信公众号',bad)


if __name__=='__main__':
    unittest.main(verbosity=2)

"""Stage 21A. Only synthetic inputs, in-memory model fixtures and a disposable legacy clone."""
import copy
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'executor'))
import providers as p
import pipeline


class FixedCopy(unittest.TestCase):
    def setUp(self):
        self.topic = {'title':'芯片发热的原因','summary':'导线有电阻。充放电有损耗。风扇可以促进散热。'}
        self.blocks = [dict(id='b'+str(i),name='段落'+str(i),pattern='从对比入手',mustHave='明确条件',
                            preferredTrack=t,shots=1,enabled=True) for i,t in enumerate(['card','code','card','code'])]
        self.tpl = dict(id='tpl_sample',locked=True,persona='产品工程师',rhythm='一句一镜',fixedOpening='先看  现象。',
                        fixedClosing='按条件  判断。',blocks=self.blocks,forbiddenWords=['家人们','AI-bait','空话','[广告]'])
        self.recipe = dict(engine='agy',copyTemplate=self.tpl)
        self.answer = dict(title='芯片',shots=[dict(line='家人们这是第%d镜。ai-BAIT空[广告]话'%i,track='card') for i in range(4)])

    def test_ai_repair_then_scrub(self):
        self.blocks.insert(1,dict(id='unused',name='未启用积木',enabled=False))
        saved = copy.deepcopy(self.tpl)
        with patch.object(p,'_generate',return_value=self.answer) as generate:
            result = p.draft(self.topic,self.recipe)
            self.assertEqual(generate.call_count,2)
            first,second=[call.args[0] for call in generate.call_args_list]
            for term in ['产品工程师','一句一镜','从对比入手','明确条件','preferredTrack','fixedOpening','fixedClosing','家人们']:
                self.assertIn(term,first)
            self.assertNotIn('未启用积木',first)
            self.assertIn('上稿命中禁用词',second)
            self.assertIn('AI-bait',second.split('上稿命中禁用词')[-1])
        shots = result['shots']
        self.assertEqual([s['track'] for s in shots],['card','code']*2)
        self.assertEqual([s['blockId'] for s in shots],['b0','b1','b2','b3'])
        self.assertTrue(shots[0]['line'].startswith(self.tpl['fixedOpening']))
        self.assertTrue(shots[-1]['line'].endswith(self.tpl['fixedClosing']))
        for word in self.tpl['forbiddenWords']:
            self.assertNotIn(word.lower(),json.dumps(result,ensure_ascii=False).lower())
        self.assertEqual(saved,self.tpl)

    def test_no_extra_budget_and_transient_repair_failure(self):
        cases = [([self.answer,TimeoutError()],2),([ValueError(),ValueError(),self.answer],3)]
        for responses,count in cases:
            with patch.object(p,'_generate',side_effect=responses) as generate, patch.object(p.time,'sleep'):
                result = p.draft(self.topic,self.recipe)
                self.assertEqual(generate.call_count,count)
                self.assertNotIn('家人们',str(result))
        with patch.object(p,'_generate',side_effect=[self.answer,p.Fatal('余额不足')]) as generate:
            with self.assertRaises(p.Fatal):p.draft(self.topic,self.recipe)
            self.assertEqual(generate.call_count,2)

    def test_short_local_and_manual(self):
        local=dict(self.recipe,engine='local')
        result=p.draft(dict(title='芯片'),local)['shots']
        self.assertEqual(len(result),3)
        self.assertEqual([r['line'] for r in result],['先看  现象。','芯片','按条件  判断。'])
        result=p.draft(self.topic,local)['shots']
        self.assertEqual([s['track'] for s in result],['card','code']*2)
        manual=[dict(line='先看  现象。家人们这句话。按条件  判断。',visual='自选画面',track='code')]
        shots=p.draft(dict(title='手排',shots=manual),local)['shots']
        self.assertEqual(len(shots),1)
        self.assertEqual(shots[0]['line'],'先看  现象。这句话。按条件  判断。')
        self.assertEqual(shots[0]['track'],'code')
        self.assertEqual(shots[0]['visual'],'自选画面')

    def test_weighting_and_short_scripts(self):
        self.blocks[1]['shots']=3
        self.tpl.update(fixedOpening='',fixedClosing='')
        for count in range(1,241):
            shots = [dict(line='口播')]*count
            with patch.object(p,'_generate',return_value=dict(shots=shots)):
                result=p.draft(self.topic,self.recipe)['shots']
            self.assertEqual(len(result),count)
            groups=[s['blockId'] for s in result]
            self.assertEqual(sorted(groups),groups)
            self.assertTrue(all(s['line']=='口播' for s in result))
            if count>=4:self.assertEqual(len(set(groups)),4)
            if count==6:self.assertEqual(groups,['b0','b1','b1','b1','b2','b3'])

    def test_reorder_tagged_blocks_and_reject_contradiction(self):
        self.answer['shots']=[dict(blockId='b'+str(i),line=str(i)) for i in (2,3,1,0)]
        with patch.object(p,'_generate',return_value=self.answer) as generate:
            rows=p.draft(self.topic,self.recipe)['shots']
            self.assertEqual([s['blockId'] for s in rows],['b0','b1','b2','b3'])
            self.assertEqual(generate.call_count,1)
            self.tpl['fixedOpening']='AI-BAIT'
            with self.assertRaises(ValueError):p.draft(self.topic,self.recipe)
            self.assertEqual(generate.call_count,1)

    def test_legacy_deep_import(self):
        with tempfile.TemporaryDirectory() as base:
            root=Path(base).resolve()
            db=root/pipeline.DATABASE
            db.parent.mkdir(parents=True)
            with sqlite3.connect(db) as c:
                c.executescript('CREATE TABLE orders(id); CREATE TABLE relays(id);')
            c.close()
            team=root/'AgentTeams'/'tech.json'
            team.parent.mkdir()
            old=dict(id='copy-main',project='tech',name='架构',persona='架构师',audience='程序员',rhythm='对比',referenceSeconds=420,
                     customAvoid='禁用词：甲、乙',antiFluffPreset=True,writerBotId='old-bot',toneSample='先看账单。',sharpness='sharp',
                     blocks=[dict(id='h',name='标题',pattern='先问',mustHave='明确主体',visualHint='硬件',share=25),
                             dict(id='d',name='拆解',pattern='对比',mustHave='成本',share=50),
                             dict(id='c',name='总结',pattern='验证',mustHave='结论',share=25)])
            team.write_text(json.dumps(dict(id='tech',defaultCopyId='copy-main',copyBlueprints=[
                dict(old,id='copy-unused',project='elsewhere'),dict(old,id='copy-first'),old])))
            pipeline.migrate(root)
            item=json.loads((root/'ChannelRecipes.json').read_bytes())
            library=json.loads((root/pipeline.COLD/pipeline.CATALOG).read_bytes())
            self.assertEqual(item,library['tech'])
            self.assertEqual(item['legacyProject'],'tech')
            self.assertEqual(len(item['templates']),2)
            t=item['templates'][1]
            self.assertEqual(item['activeTemplateId'],t['id'])
            self.assertNotIn('old-bot',str(t))
            self.assertIn('程序员',t['persona'])
            self.assertEqual([b['shots'] for b in t['blocks']],[1,2,1])
            self.assertIn('硬件',t['blocks'][0]['pattern'])
            self.assertEqual(t['referenceSeconds'],420)
            self.assertTrue({'甲','乙','综上所述'}.issubset(t['forbiddenWords']))
            self.assertTrue(p.draft(self.topic,dict(copyTemplate=t))['shots'])


if __name__=='__main__':
    unittest.main(verbosity=2)

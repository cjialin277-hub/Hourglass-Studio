"""Local library never mutates in response to observations, a preview or a stale confirmation."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import json
import sys
import tempfile
import time
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_pack143 import fixture
import pipeline,style_clone
import style_library as lib


class Revisions(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir='/private/tmp')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        pipeline.init(self.root)
        self.theme=fixture()
        self.id=self.theme['id']
        self.live=self.root/'Styles'/(self.id+'.json')
        self.call('save',theme=self.theme)
        self.before=self.live.read_bytes()
        def render(directory,name,pack,aspect,slot):
            (directory/name).write_bytes(lib.digest(pack).encode()+name.encode())
        mocked=patch.object(lib,'_proof',render)
        mocked.start();self.addCleanup(mocked.stop)
    def call(self,action,**q):
        q.setdefault('styleId',self.id)
        return style_clone.execute(self.root,dict(action=action,**q))
    def film(self,state='approved',role='mechanism',sub=False):
        ident='f'*32
        folder=self.root/'Films'/ident
        folder.mkdir(parents=True,exist_ok=True)
        file=folder/'film.mp4'
        file.write_bytes(b'unit fixture')
        shot=dict(role=role,track='code',layoutMode='full_stage',component='flow_journey',substituted=sub,
                  line='不要保存这段台词',code='export function createScene(kit,spec){return (f,t,p)=>kit.semantic(f,t,p)}')
        (folder/'clock.json').write_text(json.dumps(dict(shots=[shot])))
        pipeline.save(self.root,dict(id=ident,state=state,folder=str(folder),path=str(file)))
        return dict(id=ident,index=0)
    def changed(self):
        pack=self.call('libraryInfo')['theme']
        return dict(pack,name='新草案'+str(pack['revision']))
    def proof(self):
        return self.call('compare',theme=self.changed())
    def publish(self,proof):
        return self.call('publish',previewDigest=proof['previewDigest'],confirmed=True)
    def test_collect(self):
        for wrong in [self.film('awaiting_human')]:
            with self.assertRaises(ValueError):self.call('collect',**wrong)
        for bad in [True,None]:
            with self.assertRaises(ValueError):self.call('collect',**self.film(sub=bad))
        for role in (*lib._ROLES,'data'):
            r=self.call('collect',**self.film(role=role))
        rows=r['draft']['exemplars']
        self.assertEqual(len(rows),8)
        self.assertEqual(rows[-1]['role'],'data')
        self.assertNotIn('不要保存',str(rows))
        self.assertNotIn('f'*32,str(rows))
        self.assertIn('code',rows[0])
        self.assertEqual(self.before,self.live.read_bytes())
        with self.assertRaises(ValueError):self.proof()
        copy=self.call('save',theme=r['draft'],copy=True)
        self.assertEqual(copy['exemplars'],rows)
        self.assertNotEqual(copy['id'],self.id)
        ok=self.publish(self.call('compare',theme=r['draft']))
        self.assertEqual(ok['theme']['exemplars'],rows)
        self.assertNotIn('draft',ok)
    def test_compare_collect_race(self):
        res=self.proof()
        self.call('collect',**self.film())
        with self.assertRaises(ValueError):self.publish(res)
        self.assertEqual(self.before,self.live.read_bytes())
    def test_review_required_and_proof_verified(self):
        proof=self.proof()
        with self.assertRaises(ValueError):self.call('publish',previewDigest=proof['previewDigest'])
        with self.assertRaises(ValueError):self.publish(dict(previewDigest='old'))
        Path(proof['pairs'][0]['candidate']).write_bytes(b'swapped')
        with self.assertRaises(ValueError):self.publish(proof)
        self.assertEqual(self.live.read_bytes(),self.before)
    def test_concurrent_publish_once(self):
        proof=self.proof()
        def publish(_):
            try:return self.publish(proof)['theme']['revision']
            except ValueError:return 0
        with ThreadPoolExecutor(2) as p:self.assertEqual(sorted(p.map(publish,[1,2])),[0,2])
    def test_atomic_failure(self):
        proof=self.proof()
        write=lib.atomic
        def stop(path,data):
            if path==self.live:raise OSError('test disk limit')
            write(path,data)
        with patch.object(lib,'atomic',stop),self.assertRaises(OSError):self.publish(proof)
        self.assertEqual(self.live.read_bytes(),self.before)
        self.publish(proof)
    def test_five_history(self):
        versions={}
        for i in range(1,9):
            versions[i]=self.call('libraryInfo')['theme']
            self.publish(self.proof())
        revs=self.live.parent/self.id/'revisions'
        self.assertEqual(len(list(revs.glob('*.json'))),5)
        self.assertEqual(len(list(revs.parent.glob('proof-*'))),2)
        self.assertEqual(self.call('libraryInfo')['revisions'],[8,7,6,5,4])
        with self.assertRaises(ValueError):self.call('rollback',revision=3,confirmed=True)
        start=time.monotonic()
        result=self.call('rollback',revision=4,confirmed=True)
        dt=time.monotonic()-start
        self.assertLess(dt,1)
        self.assertEqual(result['theme'],dict(versions[4],revision=10))
        self.assertEqual(result['revisions'],[9,8,7,6,5])
        print('rollback seconds',round(dt,4))
    def test_feedback_distinct(self):
        before=dict(track='card',layoutMode='full_stage')
        after=dict(track='code',layoutMode='full_stage')
        def send(i,sub=False,rev=1):
            lib.record(self.root,'%032x'%i,0,dict(channelId='ch_a',customTheme=dict(self.theme,revision=rev)),
                       dict(before,substituted=sub),after,False,True)
        for i in range(30):send(i,True)
        send(1);send(2);send(2);send(3,False,4)
        self.assertFalse(self.call('libraryInfo')['hints'])
        send(3)
        self.assertEqual(len(self.call('libraryInfo')['hints']),1)
        self.assertEqual(self.before,self.live.read_bytes())
    def test_copy_and_export(self):
        clone=self.call('save',theme=self.changed())
        self.assertNotEqual(clone['id'],self.id)
        prior=self.call('save',theme=dict(self.theme,schemaVersion=1))
        self.assertNotEqual(prior['id'],self.id)
        doc=Path(self.call('export')['path'])
        for x in ['codeSceneHint',self.id,self.theme['name'],str(self.root),'sourceFilmId']:
            self.assertNotIn(x,doc.read_text())
        doc.write_text('edited')
        self.assertEqual(self.before,self.live.read_bytes())
        with self.assertRaises(ValueError):self.call('export',styleId='../other')
    def test_no_forged_examples(self):
        sample=dict(role='hook',id='ex_1',layout='full_stage',summary='不要采信',approved=True)
        altered=dict(self.theme,exemplars=[sample])
        for action in ('save','compare'):
            with self.assertRaises(ValueError):self.call(action,theme=altered)
    def test_fixed_roles(self):
        import style_preview
        rows=[s for i in range(3) for s in style_preview.trial(self.theme,'16:9',slot=i,proof=True)]
        self.assertEqual({r['role'] for r in rows},set(lib._ROLES))
        alt=dict(self.theme,exemplars=[dict(id='ex_1',role='comparison',layout='split_left',summary='横向比较',approved=True)])
        self.assertEqual(style_preview.trial(alt,'16:9',slot=1,proof=True)[0]['layoutMode'],'split_left')

    def test_render_failure(self):
        with patch.object(lib,'_proof',side_effect=RuntimeError('failure')),self.assertRaises(RuntimeError):self.proof()
        self.assertEqual(self.before,self.live.read_bytes())
        self.assertFalse((self.live.parent/self.id/'comparison.json').exists())

if __name__=='__main__':unittest.main(verbosity=2)

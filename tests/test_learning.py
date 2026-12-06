import json,tempfile,unittest
from pathlib import Path
import learn
class PreferenceLearning(unittest.TestCase):
    def test_repeated_clicks_and_revisions_do_not_fake_training_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);features={'words':.8,'motion':.2}
            for rating in (1,2,3,4,5,1,2,5):result=learn.record(data,'original',rating,features)
            self.assertEqual(result['ratings'],1);self.assertFalse(result['fitted'])
            (data/'revision.json').write_text(json.dumps({'settings':{'revision_of':'original'}}))
            result=learn.record(data,'revision',1,features)
            self.assertEqual(result['ratings'],1)
            self.assertEqual(learn.ratings(data)[0]['rating'],1)
            self.assertEqual(len((data/'feedback.jsonl').read_text().splitlines()),9)
    def test_real_regression_fit_uses_varied_distinct_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)
            for i in range(8):result=learn.record(data,'clip'+str(i),1 if i<4 else 5,{'words':i/7,'motion':1-i/7,'chat':None})
            self.assertTrue(result['fitted']);self.assertEqual(result['ratings'],8)
            weights=learn.load_weights(data)
            self.assertAlmostEqual(sum(weights.values()),1,places=3)
            self.assertGreater(weights['words']/weights['motion'],learn.DEFAULT['words']/learn.DEFAULT['motion'])
    def test_constant_labels_and_corrupt_records_do_not_claim_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)
            for i in range(8):result=learn.record(data,'clip'+str(i),5,{'words':i/7})
            self.assertFalse(result['fitted']);self.assertIn('mix',result['message'])
            with (data/'feedback.jsonl').open('a') as f:f.write('bad json\nnull\n'+json.dumps({'file':'bad','rating':5,'features':{'words':float('nan')}})+'\n')
            self.assertEqual(len(learn.ratings(data)),8)
            (data/'weights.json').write_text('[1,2]')
            self.assertEqual(learn.load_weights(data),learn.DEFAULT)
    def test_live_prefix_never_touches_vod_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)
            for i in range(8):learn.record(data,'clip'+str(i),1 if i<4 else 5,{'words':i/7,'motion':1-i/7},prefix='live_')
            self.assertFalse((data/'weights.json').exists());self.assertFalse((data/'feedback.jsonl').exists())
            self.assertTrue((data/'live_weights.json').exists());self.assertTrue((data/'live_feedback.jsonl').exists())
            self.assertEqual(len(learn.ratings(data,prefix='live_')),8);self.assertEqual(learn.ratings(data),[])
    def test_live_weights_ignore_vod_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);vod={**learn.DEFAULT,'words':.9}
            (data/'weights.json').write_text(json.dumps(vod))
            self.assertEqual(learn.load_weights(data,prefix='live_'),learn.DEFAULT)
            self.assertEqual(learn.load_weights(data)['words'],.9)
    def test_withdraw_removes_a_clip_from_the_fit(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);features={'words':.8,'motion':.2}
            learn.record(data,'clipa',5,features,prefix='live_');learn.record(data,'clipb',1,features,prefix='live_')
            self.assertEqual(sorted(r['file'] for r in learn.ratings(data,prefix='live_')),['clipa','clipb'])
            result=learn.withdraw(data,'clipa',prefix='live_')
            self.assertEqual([r['file'] for r in learn.ratings(data,prefix='live_')],['clipb']);self.assertEqual(result['ratings'],1)
            learn.record(data,'clipa',5,features,prefix='live_')      # rated again after the withdrawal
            self.assertEqual(sorted(r['file'] for r in learn.ratings(data,prefix='live_')),['clipa','clipb'])
            with self.assertRaises(ValueError):learn.withdraw(data,'../x',prefix='live_')
    def test_vod_ratings_unchanged_with_invalid_later_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)
            good={'file':'a','rating':4,'features':{'words':.5},'moment_id':'a'}
            bad={'file':'a','rating':9,'features':{'words':.5},'moment_id':'a'}
            other={'file':'b','rating':2,'features':{'words':.1}}
            (data/'feedback.jsonl').write_text('\n'.join(json.dumps(r) for r in (good,bad,other))+'\n')
            self.assertEqual(learn.ratings(data),[good,other])
if __name__=='__main__':unittest.main()

import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import captions,subtitles

class FakeModel:
    def __init__(self,words):self.words=words;self.calls=0;self.holders=[]
    def transcribe(self,*a,**k):
        self.calls+=1;self.holders.append(captions.GATE.holder)
        seg=NS(end=30,words=[NS(start=s,end=e,word=t) for s,e,t in self.words])
        return [seg],NS(language='es')

class Transcribe(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        self.fake=FakeModel([(29.5,30.4,'hola'),(30.1,30.6,'chao')])
        for p in (mock.patch.dict(captions.MODELS,{'fake':self.fake}),
                  mock.patch.dict('os.environ',{'FACECAM_ASR_MODEL':''}),
                  mock.patch.object(captions,'_turbo_spec',return_value='fake'),
                  mock.patch.object(captions.subprocess,'run'),
                  mock.patch.object(captions,'_load_audio',return_value=[])):
            p.start();self.addCleanup(p.stop)
    def run_one(self,source):
        return captions.transcribe(Path(source),0,30,self.data)
    def test_tail_word_is_clamped_not_broken(self):
        result=self.run_one('data/abc.mp4')
        self.assertEqual([(w['start'],w['end'],w['text']) for w in result['words']],[(29.5,30.0,'hola')])
        self.assertTrue(all(w['end']>w['start'] for w in result['words']))
        subtitles.validate_words(result['words'],30)
    def test_clip_captions_wait_for_the_gate_under_their_own_label(self):
        self.run_one('data/abc.mp4')
        captions.transcribe(Path('data/live_a/recording.ts'),0,30,self.data,label='live clip')
        self.assertEqual(self.fake.holders,['video','live clip'])
    def test_live_recordings_do_not_share_cache(self):
        self.run_one('data/live_a/recording.ts');self.run_one('data/live_b/recording.ts')
        self.assertEqual(self.fake.calls,2)
        self.assertEqual(len(list(self.data.glob('*.words.json'))),2)
    def test_vod_cache_key_unchanged(self):
        self.run_one('data/abc.mp4')
        self.assertEqual([p.name for p in self.data.glob('*.words.json')],['abc-0.00-30.00-auto-fake-v3.words.json'])
    def test_vod_key_ignores_a_data_folder_named_live(self):
        self.run_one('/x/live_data/abc.mp4')
        self.assertEqual([p.name for p in self.data.glob('*.words.json')],['abc-0.00-30.00-auto-fake-v3.words.json'])
    def test_cached_words_with_broken_times_are_dropped(self):
        old={'words':[{'start':29.5,'end':30.0,'text':'hola'},{'start':30.1,'end':30.0,'text':'chao'}],'language':'es','duration':30,'model':'fake'}
        (self.data/'abc-0.00-30.00-auto-fake-v3.words.json').write_text(json.dumps(old),encoding='utf-8')
        result=self.run_one('data/abc.mp4')
        self.assertEqual(self.fake.calls,0)
        subtitles.validate_words(result['words'],30)
        self.assertEqual([w['text'] for w in result['words']],['hola'])

class Fallback(unittest.TestCase):
    def setUp(self):
        self.addCleanup(captions.FALLBACK.clear);captions.FALLBACK.clear()
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
    def test_small_fallback_is_recorded(self):
        with mock.patch('pathlib.Path.home',return_value=Path(self.tmp.name)), \
             mock.patch.object(captions,'internet_ok',return_value=True), \
             mock.patch.dict(sys.modules,{'huggingface_hub':NS(snapshot_download=mock.Mock(side_effect=OSError('blocked '+self.tmp.name)))}):
            self.assertEqual(captions._turbo_spec(),'small')
        self.assertEqual(captions.FALLBACK['model'],'small')
        self.assertTrue(captions.FALLBACK['reason'])
        self.assertNotIn(self.tmp.name,captions.FALLBACK['reason'])
        self.assertIn('at',captions.FALLBACK)
    def test_fallback_clears_once_snapshot_is_complete(self):
        captions.FALLBACK.update(model='small',reason='x',at=1)
        snap=Path(self.tmp.name)/'.cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/abc'
        snap.mkdir(parents=True)
        for f in captions.TURBO_FILES:(snap/f).write_text('x')
        with mock.patch('pathlib.Path.home',return_value=Path(self.tmp.name)):
            self.assertEqual(captions._turbo_spec(),str(snap))
        self.assertEqual(captions.FALLBACK,{})

if __name__=='__main__':unittest.main()

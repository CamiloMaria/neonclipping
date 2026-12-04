import json,sys,tempfile,threading,time,unittest,wave
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import captions

def until(predicate,timeout=5):
    end=time.time()+timeout
    while time.time()<end:
        if predicate():return True
        time.sleep(0.001)
    return predicate()

class Gate(unittest.TestCase):
    def spawn(self,gate,target):
        """A daemon thread, and at cleanup the gate is opened and its waiters woken, so a gate bug fails the test instead of hanging the run."""
        t=threading.Thread(target=target,daemon=True);t.start()
        def free():
            with gate.cond:
                gate.holder=None;gate.waiting_clips=0;gate.cond.notify_all()
            t.join(2)
        self.addCleanup(free)
        return t
    def test_chunk_does_not_enter_while_a_clip_waits(self):
        gate=captions.WhisperGate();gate.waiting_clips=1
        entered=threading.Event()
        def chunk():
            with gate.chunk():entered.set()
        t=self.spawn(gate,chunk)
        self.assertFalse(entered.wait(0.3))
        with gate.cond:
            gate.waiting_clips=0;gate.cond.notify_all()
        self.assertTrue(entered.wait(2));t.join(2)
    def test_clip_goes_before_a_chunk_that_asked_first(self):
        for run in range(50):
            gate=captions.WhisperGate();order=[];inside=threading.Event();release=threading.Event()
            def first():
                with gate.chunk():
                    order.append('chunk1');inside.set();release.wait(5)
            def second():
                with gate.chunk():order.append('chunk2')
            def clip():
                with gate.clip():order.append('clip')
            threads=[self.spawn(gate,first)]
            self.assertTrue(inside.wait(2))
            threads.append(self.spawn(gate,second))
            self.assertTrue(until(lambda:gate.blocked==1),f'run {run}: chunk2 never blocked')
            threads.append(self.spawn(gate,clip))
            self.assertTrue(until(lambda:gate.blocked==2),f'run {run}: clip never blocked')
            release.set()
            for t in threads:t.join(5)
            self.assertFalse([t for t in threads if t.is_alive()],f'run {run}: a thread is stuck in the gate')
            self.assertEqual(order,['chunk1','clip','chunk2'],f'run {run}')
    def test_holder_label_shows_a_video_transcription(self):
        gate=captions.WhisperGate()
        self.assertIsNone(gate.holder)
        with gate.clip():self.assertEqual(gate.holder,'video')
        with gate.clip('live clip'):self.assertEqual(gate.holder,'live clip')
        with gate.chunk():self.assertEqual(gate.holder,'chunk')
        self.assertIsNone(gate.holder)
        self.assertEqual(gate.waiting_clips,0)

class FakeModel:
    def __init__(self,spec,**kwargs):
        self.kwargs=kwargs
        FakeModel.made.append(self)
    made=[]
    def transcribe(self,*a,**k):
        seg=NS(end=30,words=[NS(start=29.5,end=30.4,word='hola')])
        return [seg],NS(language='es')

class Whisper(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        FakeModel.made=[]
        for p in (mock.patch.dict(captions.MODELS,clear=True),
                  mock.patch('faster_whisper.WhisperModel',FakeModel),
                  mock.patch.dict('os.environ',{'FACECAM_ASR_MODEL':'','NEONCLIPPING_CPU':'1'}),
                  mock.patch.object(captions,'_turbo_spec',return_value='fixed-key')):
            p.start();self.addCleanup(p.stop)
    def test_transcribe_cache_hit_skips_the_gate(self):
        (self.data/'abc-0.00-30.00-auto-fixed-key-v3.words.json').write_text(json.dumps({'words':[{'start':1,'end':2,'text':'hola'}],'language':'es','duration':30,'model':'fixed-key'}),encoding='utf-8')
        with mock.patch.object(captions.GATE,'clip') as clip:
            result=captions.transcribe(Path('data/abc.mp4'),0,30,self.data)
        clip.assert_not_called()
        self.assertEqual(result['words'][0]['text'],'hola')
    def test_run_whisper_writes_no_cache_and_loads_with_or_without_data(self):
        wav=self.data/'tiny.wav'
        with wave.open(str(wav),'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b'\0\0'*16000)
        for data in (self.data,None):
            result=captions.run_whisper(wav,data=data,duration=30)
            self.assertEqual([(w['start'],w['end'],w['text']) for w in result['words']],[(29.5,30.0,'hola')])
            self.assertEqual(result['duration'],30)
            captions.MODELS.clear()
        self.assertEqual([m.kwargs['download_root'] for m in FakeModel.made],[str(self.data/'models'),None])
        self.assertEqual(list(self.data.glob('*.words.json')),[])
        # no duration given: the WAV's own length (1 s) clamps the tail word away
        self.assertEqual(captions.run_whisper(wav)['words'],[])

if __name__=='__main__':unittest.main()

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live_moments
import live_transcript
import llm
import report
import wholepass
from live_moments import Board, Cap, Moments

T0 = 1_000_000.0
WORDS = ('Eso', 'fue', 'una', 'locura.')


def speech(a, b, extra=None):
    """Words of four-word sentences, one every two seconds from second a to b, as the transcriber keeps them."""
    out = []
    for i in range(int(a // 2), int(b // 2)):
        for k, text in enumerate(WORDS):
            s = i * 2.0 + 0.5 * k
            out.append({'s': s, 'e': s + 0.4, 'w': (extra or {}).get(s, text)})
    return out


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class StepClock:
    """A clock that moves on every read, so a wait that is bounded by it ends."""

    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


class Handle:
    """One render the finder started; the test ends it with finish()."""

    def __init__(self, sess, start, dur, why, feature, meta, done):
        self.sess, self.start, self.dur, self.why, self.feature, self.meta, self.done = sess, start, dur, why, feature, meta, done
        self.at = sess.now()
        self.covered = sess.transcriber.covered_until if sess.transcriber is not None else None

    def finish(self, result):
        if result:
            with self.sess.lock:
                self.sess.state['clips'].append(result)
        self.done(result)


class FakeSession:
    id = 'abcdef1234567890'

    def __init__(self, clock, folder):
        self.clock, self.dir, self.t0 = clock, Path(folder), T0
        self.before, self.after = 20.0, 10.0
        self.transcriber = None
        self.state = {'clips': [], 'held': 0}
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.launches, self.auto, self.count = [], False, 0

    def now(self):
        return self.clock.now

    def _set(self, **kw):
        self.state.update(kw)

    def launch(self, start, dur, why, feature, meta=None, done=None):
        handle = Handle(self, start, dur, why, feature, meta, done)
        self.launches.append(handle)
        if self.auto:
            self.count += 1
            handle.finish({'clip_id': f'auto{self.count}', 'file': f'auto{self.count}.mp4'})
        return handle


class Rig:
    def __init__(self, folder, words=None, covered=0.0, holes=(), wholepass=False, model=lambda: None, keywords=None, detectors=None,
                 auto=False, every=1e9, moments_clock=None):
        self.clock = Clock()
        self.sess = FakeSession(self.clock, folder)
        self.sess.auto = auto
        if words is not None:
            tr = live_transcript.Transcriber(self.sess, folder, 'es')
            tr.buf, tr.covered_until, tr.holes = words, float(covered), list(holes)
            self.sess.transcriber = tr
        self.tr = self.sess.transcriber
        self.superseded = []
        self.settings = {'wholepass': wholepass, 'detectors': dict(live_moments.DEFAULT_DETECTORS, **(detectors or {})),
                         'keywords': live_moments.DEFAULT_KEYWORDS if keywords is None else keywords, 'language': 'es',
                         'clip_every': 0, 'supersede': lambda clip_id: self.superseded.append(clip_id) or True}
        self.cap = Cap(clock=self.clock)
        self.board = Board(self.cap, clock=lambda: T0 + self.clock.now)
        self.m = Moments(self.sess, self.settings, self.board, model=model, clock=moments_clock or self.clock,
                         wall=lambda: T0 + self.clock.now, every=every, tick=0.01)

    @property
    def state(self):
        return self.sess.state['moments']

    def run(self, start, end, covered=True, step=1):
        for t in range(start, end + 1, step):
            self.clock.now = float(t)
            if covered and self.tr is not None:
                self.tr.covered_until = float(t)
            self.m._tick()


def clips_answer(*clips):
    return json.dumps({'clips': [{'start': s, 'end': e, 'why': w, 'category': c} for s, e, w, c in clips]})


class MomentsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patch = mock.patch.object(report, 'log_error')
        self.log_error = patch.start()
        self.addCleanup(patch.stop)

    def rig(self, **kw):
        return Rig(self.folder.name, **kw)

    def test_whole_pass_every_ten_minutes_reads_new_words_and_launches_snapped_clips(self):
        timed = self.rig(words=speech(0, 600), covered=599, wholepass=True, model=lambda: 'cloud:x', every=600.0)
        calls = []
        timed.m._pass = lambda wait=0.0: calls.append(1)
        timed.clock.now = 599.0
        timed.m._tick()
        self.assertEqual(calls, [])
        timed.clock.now = 600.0
        timed.m._tick()
        timed.m._pass_thread.join(5)
        self.assertEqual(calls, [1])
        self.assertEqual(timed.state['next_pass'], T0 + 1200.0)

        r = self.rig(words=speech(0, 600), covered=600, wholepass=True, model=lambda: 'cloud:x', every=600.0)
        r.clock.now = 600.0
        answer = clips_answer((100.0, 140.0, 'uno', 'gracioso'), (300.0, 340.0, 'dos', 'morbo'))
        held = []

        def reply(model, payload):
            r.m._publish()
            held.append(r.sess.state['held'])      # nothing is pending or queued: only the running pass holds the finder
            return answer
        with mock.patch.object(llm, 'complete', side_effect=reply) as complete:
            r.m._pass()
        self.assertEqual(held, [1])
        self.assertIn('in Spanish', complete.call_args[0][1]['prompt'])
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 2)
        self.assertEqual([h.meta['origin'] for h in r.sess.launches], ['whole', 'whole'])
        self.assertEqual(sorted(h.meta['category'] for h in r.sess.launches), ['gracioso', 'morbo'])
        for h in r.sess.launches:
            self.assertEqual(h.start % 2, 0.0)
        self.assertEqual(r.state['windows']['ok'], 1)
        self.assertEqual(r.state['unsnapped'], 0)
        rows = [json.loads(x) for x in (Path(self.folder.name) / 'moments.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual([(x['status'], x['proposals'], x['kept'], x['dropped']) for x in rows], [('ok', 2, 2, 0)])
        self.assertEqual(sorted(rows[0]), ['a', 'at', 'b', 'dropped', 'error', 'kept', 'proposals', 'status', 'words'])

    def test_window_is_split_at_a_hole(self):
        r = self.rig(words=speech(0, 200) + speech(260, 600), covered=600, holes=[(200, 260)], wholepass=True, model=lambda: 'cloud:x')
        r.clock.now = 600.0
        r.tr.loud = {s: 0.2 for s in range(260, 600)}
        r.tr.loud[300] = 0.9
        for k in range(60):
            r.m.note_bucket(k * 10.0, 40 if k == 40 else 10, 5, 0)
        answers = [clips_answer((50.0, 90.0, 'uno', 'gracioso')), clips_answer((140.0, 180.0, 'dos', 'acción'))]
        with mock.patch.object(wholepass, 'proposals', wraps=wholepass.proposals) as spy, \
                mock.patch.object(llm, 'complete', side_effect=answers):
            r.m._pass()
        self.assertEqual([c.args[2] for c in spy.call_args_list], [200, 340])
        loud, chat = spy.call_args_list[1].kwargs['loud'], spy.call_args_list[1].kwargs['chat']      # shifted to the span's start at 260
        self.assertEqual((len(loud), loud[39], loud[40], loud[41]), (340, 0.0, 1.0, 0.0))
        self.assertEqual((chat[139], chat[140:150], chat[150]), (0.0, [1.0] * 10, 0.0))

        # a session that does not start on a multiple of 10 s keeps its buckets where they were noted
        g = self.rig()
        for k in range(15):
            if k != 5:      # a quiet bucket the session never reported
                g.m.note_bucket(3.0 + k * 10, 40 if k == 9 else 10, 5, 0)
        series = g.m._buckets(0.0, 200.0)
        self.assertEqual((series[0], series[5], len(series)), ((3.0, 10), (53.0, 0), 15))
        heat = live_moments.chat_heat(series, 200)
        self.assertEqual((heat[92], heat[93:103], heat[103]), (0.0, [1.0] * 10, 0.0))
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 2)
        for h in r.sess.launches:
            self.assertTrue(h.start + h.dur <= 200 or h.start >= 260, (h.start, h.dur))
        self.assertEqual(r.state['windows']['ok'], 2)

        # the transcriber forgets the start of the second stretch while the first is being read
        r = self.rig(words=speech(0, 200) + speech(260, 600), covered=600, holes=[(200, 260)], wholepass=True, model=lambda: 'cloud:x')
        r.clock.now = 600.0

        def forget(model, payload):
            r.tr.floor = 400.0
            return '{"clips": []}'
        with mock.patch.object(wholepass, 'proposals', wraps=wholepass.proposals) as spy, mock.patch.object(llm, 'complete', side_effect=forget):
            r.m._pass()
        self.assertEqual([c.args[2] for c in spy.call_args_list], [200, 200])

    def test_two_failed_passes_turn_on_fallback_and_a_good_one_turns_it_off(self):
        r = self.rig(words=speech(0, 600), covered=600, wholepass=True, model=lambda: 'cloud:x')
        r.clock.now = 600.0
        with mock.patch.object(llm, 'complete', side_effect=RuntimeError('down')):
            r.m._pass()
            r.m._tick()
            self.assertFalse(r.state['fallback'])
            self.assertEqual(r.state['failed_streak'], 1)
            r.m._pass()
            r.m._tick()
        self.assertTrue(r.state['fallback'])
        self.assertEqual(r.state['fallback_reason'], 'fallos')
        self.assertEqual(r.state['windows']['failed'], 2)
        with mock.patch.object(r.m, 'offer', wraps=r.m.offer) as offers:
            r.run(601, 840, covered=False)
        self.assertEqual([c.args[0] for c in offers.call_args_list], ['fallback', 'fallback'])
        with mock.patch.object(llm, 'complete', return_value='{"clips": []}'):
            r.m._pass()
        r.m._tick()
        self.assertFalse(r.state['fallback'])
        self.assertEqual(r.state['failed_streak'], 0)
        self.assertEqual(r.state['fallback_reason'], '')

    def test_quiet_windows_never_start_the_fallback(self):
        words = speech(0, 560) + [{'s': s, 'e': s + 0.4, 'w': 'hola'} for s in (700.0, 1000.0, 1500.0)] + speech(1800, 2360)
        r = self.rig(words=words, wholepass=True, model=lambda: 'cloud:x')
        r.sess.dir = Path(self.folder.name) / 'missing'
        with mock.patch.object(llm, 'complete', return_value='{"clips": []}') as complete:
            for covered in (600, 1200, 1800, 2400, 3000):
                r.clock.now = float(covered)
                r.tr.covered_until = float(covered)
                r.m._pass()
                r.m._tick()
                self.assertFalse(r.state['fallback'], covered)
                self.assertEqual(r.state['failed_streak'], 0)
        self.assertEqual(complete.call_count, 2)
        self.assertEqual(r.state['windows'], {'ok': 0, 'empty': 5, 'failed': 0, 'skipped': 0})
        self.assertEqual(r.state['log_failed'], 5)

    def test_no_provider_runs_the_fallback(self):
        r = self.rig(words=speech(0, 600), covered=600, wholepass=True, model=lambda: None)
        r.clock.now = 600.0
        r.m._pass()
        r.m._tick()
        self.assertTrue(r.state['fallback'])
        self.assertEqual(r.state['fallback_reason'], 'sin proveedor')
        with mock.patch.object(r.m, 'offer', wraps=r.m.offer) as offers:
            r.run(601, 900, covered=False)
        self.assertEqual([c.args[0] for c in offers.call_args_list], ['fallback', 'fallback'])
        self.assertGreaterEqual(len(r.sess.launches), 1)
        self.assertEqual(r.sess.launches[0].meta['origin'], 'fallback')

    def test_without_a_provider_or_a_transcript_the_fallback_starts_with_the_recording(self):
        asked = []
        r = self.rig(words=speech(0, 600), wholepass=True, model=lambda: asked.append(1), every=600.0, auto=True)
        with mock.patch.object(r.m, 'offer', wraps=r.m.offer) as offers:
            r.run(0, 121)
        self.assertEqual(len(asked), 1)      # the provider is asked on the first tick only
        self.assertEqual((r.state['fallback'], r.state['fallback_reason']), (True, 'sin proveedor'))
        self.assertEqual([c.args[0] for c in offers.call_args_list], ['fallback'])
        r = self.rig(wholepass=True, model=lambda: 'cloud:x', every=600.0, auto=True)      # no transcriber, as when the speed test turned it off
        r.run(0, 121)
        self.assertEqual((r.state['fallback'], r.state['fallback_reason']), (True, 'sin transcripción'))
        self.assertEqual([h.meta['origin'] for h in r.sess.launches], ['fallback'])
        r = self.rig(words=speech(0, 600), wholepass=True, model=lambda: 'cloud:x', every=600.0, auto=True)      # both fine: wait for the first pass
        r.run(0, 121)
        self.assertEqual((r.state['fallback'], r.sess.launches), (False, []))
        r = self.rig(wholepass=False, model=lambda: None, every=600.0, auto=True)      # the finder is switched off
        r.run(0, 121)
        self.assertEqual((r.state['fallback'], r.sess.launches), (False, []))

    def test_a_finder_that_takes_over_keeps_the_fallback_until_a_pass_works(self):
        old = self.rig(words=speech(0, 600), wholepass=True, model=lambda: 'cloud:x')
        old.m._fallback_on('fallos')
        old.m._streak = 1
        r = self.rig(words=speech(0, 1200), wholepass=True, model=lambda: 'cloud:x', every=600.0, auto=True)
        r.m.inherit(old.m)
        r.m.inherit(None)      # a session with no earlier finder
        with mock.patch.object(r.m, 'offer', wraps=r.m.offer) as offers:
            r.run(0, 121)
        self.assertEqual((r.state['fallback'], r.state['fallback_reason'], r.state['failed_streak']), (True, 'fallos', 1))
        self.assertEqual([c.args[0] for c in offers.call_args_list], ['fallback'])
        r.run(122, 599)
        r.clock.now = 600.0
        with mock.patch.object(llm, 'complete', return_value='{"clips": []}'):
            r.m._pass()
        r.m._tick()
        self.assertEqual((r.state['fallback'], r.state['failed_streak']), (False, 0))
        fresh = self.rig(words=speech(0, 600), wholepass=True, model=lambda: 'cloud:x', every=600.0)
        fresh.m.inherit(self.rig(wholepass=True).m)      # the earlier finder was not in fallback
        fresh.run(0, 121)
        self.assertFalse(fresh.state['fallback'])

    def test_keyword_clip_waits_for_the_edge_and_respects_cooldown(self):
        words = speech(0, 600, {300.0: 'gala', 360.0: 'gala', 380.0: 'Nominación'})
        r = self.rig(words=words, auto=True)
        with mock.patch.object(r.m, 'offer', wraps=r.m.offer) as offers:
            r.run(290, 420)
        self.assertEqual([(c.args[1], c.args[3]) for c in offers.call_args_list],
                         [(280.0, 'Palabra clave: gala'), (360.0, 'Palabra clave: nominación')])
        self.assertEqual([h.covered for h in r.sess.launches], [319.0, 399.0])
        self.assertEqual([h.meta['origin'] for h in r.sess.launches], ['keyword', 'keyword'])
        self.assertEqual(r.state['unsnapped'], 0)

    def test_flood_respects_cap_and_in_flight(self):
        r = self.rig()
        for i in range(60):
            r.clock.now = 10.0 * i + 10
            r.m.offer('keyword', 10.0 * i, 8, 'Palabra clave: gala')
            r.m._tick()
        self.assertEqual(len(r.sess.launches), 2)
        self.assertEqual((r.state['running'], r.state['queued'], r.cap.queued), (2, 58, 58))
        first, second = r.sess.launches
        first.finish({'clip_id': 'x'})
        first.done({'clip_id': 'x'})      # a render that reports twice gives its slot back once
        self.assertEqual(r.cap.running, 1)
        second.finish({'clip_id': 'y'})
        self.assertEqual(r.cap.running, 0)
        r.clock.now = 600.0 + 901
        r.m._tick()
        self.assertEqual(r.state['dropped']['cap'], 58)
        self.assertEqual((len(r.sess.launches), r.state['queued'], r.cap.queued), (2, 0, 0))
        for i in range(3):
            r.m.offer('keyword', 1600.0 + 20 * i, 8, 'Palabra clave: gala')
        r.m._tick()
        self.assertEqual((len(r.sess.launches), r.cap.queued), (4, 1))
        r.m.stop()
        self.assertEqual((r.cap.queued, r.state['queued']), (0, 0))
        self.assertEqual([e['state'] for e in r.m.made()][-1], 'dropped')

    def test_whole_pass_supersedes_new_timer_clip_after_its_own_render(self):
        r = self.rig()
        r.m.offer('timer', 100, 30, 'timer')
        r.m._tick()
        r.sess.launches[0].finish({'clip_id': 'T', 'file': 'T.mp4'})
        r.m.offer('whole', 106, 30, 'cut', meta={'category': 'gracioso', 'why': 'cut'})
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 2)
        self.assertEqual(r.superseded, [])
        r.sess.launches[1].finish({'clip_id': 'W', 'file': 'W.mp4'})
        self.assertEqual(r.superseded, ['T'])
        self.assertEqual([c.get('superseded') for c in r.sess.state['clips']], [True, None])
        r.m._tick()
        self.assertEqual(r.state['superseded'], 1)

        # two clips that overlap one timer clip replace it once
        r = self.rig()
        r.m.offer('timer', 100, 30, 'timer')
        r.m._tick()
        r.sess.launches[0].finish({'clip_id': 'T', 'file': 'T.mp4'})
        r.m.offer('whole', 90, 30, 'one', meta={'category': 'otro', 'why': 'one'})
        r.m.offer('whole', 112, 30, 'two', meta={'category': 'otro', 'why': 'two'})
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 3)
        r.sess.launches[1].finish({'clip_id': 'W1', 'file': 'W1.mp4'})
        r.sess.launches[2].finish({'clip_id': 'W2', 'file': 'W2.mp4'})
        self.assertEqual(r.superseded, ['T'])

        # a timer clip still waiting in the cap is taken out of it when the whole clip lands
        r = self.rig()
        r.m.offer('keyword', 1000, 8, 'a')
        r.m.offer('keyword', 2000, 8, 'b')
        r.m._tick()
        r.m.offer('timer', 100, 30, 'timer')
        r.m.offer('whole', 106, 30, 'cut', meta={'category': 'otro', 'why': 'cut'})
        r.m._tick()
        self.assertEqual(r.cap.queued, 2)
        r.sess.launches[0].finish({'clip_id': 'f'})
        r.m._tick()
        self.assertEqual((r.sess.launches[-1].meta['origin'], r.cap.queued), ('whole', 1))
        r.sess.launches[-1].finish({'clip_id': 'W', 'file': 'W.mp4'})
        r.m._tick()
        self.assertEqual((r.cap.queued, r.superseded, r.state['dropped']['dedupe']), (0, [], 1))
        self.assertEqual([e['state'] for e in r.m.made() if e['origin'] == 'timer'], ['dropped'])

    def test_supersede_never_happens_without_the_replacement(self):
        # the cap drops the whole clip after the wait
        r = self.rig()
        r.m.offer('timer', 100, 30, 'timer')
        r.m._tick()
        r.sess.launches[0].finish({'clip_id': 'T', 'file': 'T.mp4'})
        r.m.offer('keyword', 1000, 8, 'a')
        r.m.offer('keyword', 2000, 8, 'b')
        r.m._tick()
        self.assertEqual(r.cap.running, 2)
        r.m.offer('whole', 106, 30, 'cut', meta={'category': 'otro', 'why': 'cut'})
        r.m._tick()
        self.assertEqual(r.state['queued'], 1)
        r.clock.now = 901.0
        r.m._tick()
        self.assertEqual(r.superseded, [])
        self.assertEqual(r.state['dropped']['cap'], 1)
        self.assertEqual([e['state'] for e in r.m.made() if e['origin'] == 'whole'], ['dropped'])
        r.m.offer('whole', 106, 30, 'again', meta={'category': 'otro', 'why': 'again'})
        r.m._tick()
        self.assertEqual(r.state['dropped']['dedupe'], 0)
        self.assertEqual([e['state'] for e in r.m.made() if e['origin'] == 'whole'], ['dropped', 'queued'])

        # the whole render fails
        r = self.rig()
        r.m.offer('timer', 100, 30, 'timer')
        r.m._tick()
        r.sess.launches[0].finish({'clip_id': 'T', 'file': 'T.mp4'})
        r.m.offer('whole', 106, 30, 'cut', meta={'category': 'otro', 'why': 'cut'})
        r.m._tick()
        r.sess.launches[1].finish(None)
        self.assertEqual(r.superseded, [])
        self.assertEqual([e['state'] for e in r.m.made()], ['done', 'failed'])
        self.assertNotIn('superseded', r.sess.state['clips'][0])

        # the timer clip is still rendering when the whole clip lands
        r = self.rig()
        r.m.offer('timer', 100, 30, 'timer')
        r.m.offer('whole', 106, 30, 'cut', meta={'category': 'otro', 'why': 'cut'})
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 2)
        whole, timer = sorted(r.sess.launches, key=lambda h: h.meta['origin'] != 'whole')      # the cap launches the whole clip first
        whole.finish({'clip_id': 'W', 'file': 'W.mp4'})
        self.assertEqual(r.superseded, [])
        timer.finish({'clip_id': 'T', 'file': 'T.mp4'})
        self.assertEqual(r.superseded, ['T'])
        self.assertTrue(next(c for c in r.sess.state['clips'] if c['file'] == 'T.mp4')['superseded'])

    def test_manual_clip_is_never_deduped_or_queued(self):
        r = self.rig(words=speech(0, 600), covered=600)
        r.clock.now = 600.0
        r.m.offer('whole', 100, 30, 'cut', meta={'category': 'otro', 'why': 'cut'})
        r.m.offer('keyword', 400, 8, 'a')
        r.m._tick()
        self.assertEqual((len(r.sess.launches), r.cap.running), (2, 2))
        r.m.offer('manual', 105, 20, 'manual')
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 3)
        self.assertEqual(r.sess.launches[2].meta['origin'], 'manual')
        self.assertEqual(r.cap.queued, 0)
        r.sess.launches[2].finish({'clip_id': 'M'})
        self.assertEqual(r.cap.running, 2)
        self.assertEqual(r.state['dropped']['dedupe'], 0)

    def test_detectors_off_by_default_drop_chat_spikes(self):
        r = self.rig()
        for i in range(10):
            r.m.note_bucket(i * 10.0, 10, 5, 0)
        r.m.note_bucket(100.0, 60, 20, 0)
        r.clock.now = 120.0
        r.m._tick()
        self.assertEqual(r.sess.launches, [])
        self.assertEqual(r.state['dropped']['detector_off'], 1)
        r.settings['detectors']['chat'] = True
        r.m.note_bucket(110.0, 70, 25, 0)
        r.m._tick()
        self.assertEqual([(h.meta['origin'], h.start, h.dur) for h in r.sess.launches], [('spike', 90.0, 30.0)])
        self.assertEqual(r.state['dropped']['detector_off'], 1)

    def test_state_tells_the_timer_and_the_keywords_that_run_beside_the_producer(self):
        r = self.rig(words=speech(0, 60), covered=60, wholepass=True)
        r.m._tick()
        self.assertEqual((r.state['clip_every'], r.state['keywords']), (0, True))
        r.settings['clip_every'] = 5
        r.settings['detectors']['keywords'] = False
        r.m._tick()
        self.assertEqual((r.state['clip_every'], r.state['keywords']), (5, False))
        r.settings.update(keywords=[])
        r.settings['detectors']['keywords'] = True
        r.m._tick()
        self.assertEqual(r.state['keywords'], False)

    def test_keywords_are_only_claimed_while_a_transcriber_is_reading(self):
        none = self.rig(wholepass=True)
        none.m._tick()
        self.assertEqual(none.state['keywords'], False)       # keywords are on in the settings, but nothing reads the stream
        reading = self.rig(words=speech(0, 60), covered=60, wholepass=True)
        reading.m._tick()
        self.assertEqual(reading.state['keywords'], True)
        reading.tr.paused = True                              # behind the lag limit or crashed: the transcriber stops for good
        reading.m._tick()
        self.assertEqual(reading.state['keywords'], False)
        reading.tr.paused = False
        reading.m._tick()
        self.assertEqual(reading.state['keywords'], True)

    def test_drain_reads_the_last_stretch(self):
        r = self.rig(words=speech(0, 600, {380.0: 'gala'}), covered=100, wholepass=True, model=lambda: 'cloud:x', auto=True,
                     moments_clock=StepClock(1.0))
        r.clock.now = 400.0
        seen = {}

        def joined(timeout=None):
            seen.setdefault('join', r.sess.state['held'])
            r.tr.covered_until = 400.0      # the last chunk lands while the drain waits for the transcriber
        r.tr.join = joined

        def answer(model, payload):
            r.m._publish()
            seen['pass'] = r.sess.state['held']
            return clips_answer((100.0, 140.0, 'uno', 'gracioso'))
        r.m.offer('timer', 395, 30, 'late')      # its edge is never covered: the drain does not wait for it
        with mock.patch.object(llm, 'complete', side_effect=answer), mock.patch.object(r.m, 'offer', wraps=r.m.offer) as offers:
            r.m.drain(timeout=60.0)
        self.assertGreaterEqual(seen['join'], 1)
        self.assertGreaterEqual(seen['pass'], 1)
        self.assertEqual(r.state['windows']['ok'], 1)
        self.assertIn('keyword', [c.args[0] for c in offers.call_args_list])      # a keyword said in the last stretch is still found
        self.assertEqual(sorted(h.meta['origin'] for h in r.sess.launches), ['keyword', 'timer', 'whole'])
        self.assertEqual([h.start for h in r.sess.launches if h.meta['origin'] == 'timer'], [395.0])
        self.assertEqual(r.state['unsnapped'], 1)
        self.assertEqual(r.sess.state['held'], 0)

        # a stream that never started has nothing to read: no pass, no model call, no fallback mode
        asked = []
        r = self.rig(wholepass=True, model=lambda: asked.append(1) or 'cloud:x')
        r.sess.t0 = None
        r.m.drain(timeout=60.0)
        self.assertEqual((asked, r.state['producer'], r.state['fallback']), ([], 'whole', False))

        # no time left for the last pass: it would call the model for proposals the drain then discards
        asked = []
        r = self.rig(wholepass=True, model=lambda: asked.append(1) or 'cloud:x', moments_clock=StepClock(100.0))
        r.m.drain(timeout=50.0)
        self.assertEqual(asked, [])

        # renders that never end hold the drain until its timeout, then nothing stays in the cap and the thread is gone
        r = self.rig(moments_clock=StepClock(100.0))
        r.m.start()
        for i in range(3):
            r.m.offer('keyword', 1000.0 * i, 8, 'a')
        r.clock.now = 10.0
        r.m.drain(timeout=300.0)
        self.assertFalse(r.m._thread.is_alive())
        self.assertEqual((len(r.sess.launches), r.cap.queued, r.sess.state['held']), (2, 0, 0))
        self.assertEqual(sorted(e['state'] for e in r.m.made()), ['dropped', 'running', 'running'])
        r.m._tick()
        self.assertEqual(r.sess.state['held'], 0)

    def test_a_hole_in_the_words_launches_unsnapped(self):
        r = self.rig(words=speech(0, 200) + speech(260, 600), covered=600, holes=[(200, 260)], auto=True)
        r.clock.now = 600.0
        r.m.offer('timer', 190, 30, 'timer')
        r.m._tick()
        self.assertEqual([(h.start, h.dur) for h in r.sess.launches], [(190.0, 30.0)])
        self.assertEqual(r.state['unsnapped'], 1)
        r.m.offer('timer', 5, 30, 'early')
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 2)
        self.assertEqual(r.state['unsnapped'], 1)
        self.assertEqual(r.state['errors'], 0)

    def test_only_a_whole_pass_clip_carries_its_own_reason_to_the_render(self):
        r = self.rig(words=speech(0, 600), covered=600, auto=True)
        r.clock.now = 600.0
        r.m.offer('fallback', 100, 30, 'Modo respaldo')
        r.m.offer('timer', 200, 30, 'Automatic clip every 5 min')
        r.m.offer('keyword', 300, 30, 'Palabra clave: gala')
        r.m.offer('manual', 400, 30, 'You pressed Clip now')
        r.m.offer('whole', 500, 30, 'Se pelean por una arepa', meta={'category': 'morbo', 'why': 'Se pelean por una arepa'})
        r.m._tick()
        r.m._tick()
        got = {h.meta['origin']: (h.why, h.meta['why']) for h in r.sess.launches}
        self.assertEqual(got, {'fallback': ('Modo respaldo', ''), 'timer': ('Automatic clip every 5 min', ''),
                               'keyword': ('Palabra clave: gala', ''), 'manual': ('You pressed Clip now', ''),
                               'whole': ('Se pelean por una arepa', 'Se pelean por una arepa')})

    def test_a_stalled_transcript_still_gives_timer_and_fallback_clips(self):
        r = self.rig(words=speech(0, 600), covered=300, wholepass=True, model=lambda: None)
        r.clock.now = 300.0
        r.m._pass()
        r.run(301, 569, covered=False)
        self.assertEqual(r.sess.launches, [])
        r.run(570, 570, covered=False)
        self.assertEqual([(h.start, h.dur, h.meta['origin']) for h in r.sess.launches], [(386.0, 30.0, 'fallback')])
        self.assertEqual(r.state['unsnapped'], 1)

        # chunks of 60 s that each wait 20 s for the gate still arrive well inside the wait
        r = self.rig(words=speech(0, 600), covered=480, auto=True)
        r.clock.now = 500.0
        r.m.offer('timer', 467.3, 30, 'timer')
        for t in range(500, 561):
            r.clock.now = float(t)
            r.tr.covered_until = 60.0 * ((t - 20) // 60)
            r.m._tick()
        self.assertEqual(len(r.sess.launches), 1)
        self.assertEqual(r.sess.launches[0].at, 560.0)
        self.assertEqual(r.sess.launches[0].start % 2, 0.0)
        self.assertNotEqual(r.sess.launches[0].start, 467.3)
        self.assertEqual(r.state['unsnapped'], 0)

    def test_one_failing_tick_does_not_stop_the_finder(self):
        r = self.rig(words=speech(0, 600), covered=600)
        r.clock.now = 600.0
        real, calls = r.tr.spans, []

        def flaky(a, b):
            if not calls:
                calls.append(1)
                raise RuntimeError('boom')
            return real(a, b)
        r.tr.spans = flaky
        r.m._tick()
        self.assertEqual(r.state['errors'], 1)
        r.m.offer('manual', 100, 30, 'manual')
        r.m._tick()
        self.assertEqual(len(r.sess.launches), 1)
        self.assertEqual(r.state['errors'], 1)
        self.log_error.assert_called_once_with('live moments', 'RuntimeError')

    def test_no_transcriber_runs_the_fallback_unsnapped(self):
        r = self.rig(wholepass=True, model=lambda: 'cloud:x')
        r.clock.now = 600.0
        r.m._pass()
        r.m._tick()
        self.assertTrue(r.state['fallback'])
        self.assertEqual(r.state['fallback_reason'], 'sin transcripción')
        r.run(601, 721, covered=False)
        self.assertEqual([(h.start, h.dur, h.meta['origin']) for h in r.sess.launches], [(686.0, 30.0, 'fallback')])
        self.assertEqual(r.state['unsnapped'], 1)


if __name__ == '__main__':
    unittest.main()

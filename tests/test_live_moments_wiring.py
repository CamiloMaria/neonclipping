"""A live session sends every clip candidate to the clip finder, feeds it the chat buckets and the Spanish reactions, drains it before the
session ends, and the app stays busy while the finder still holds clips."""
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))      # the wiring modules are imported by name, also when this one runs as tests.test_live_moments_wiring

import chat_replay
import live_moments
import live_session
import test_live_reconnect as reconnect
import test_live_store_wiring as wiring

T0 = 1_700_000_003.0
BUCKET = live_session.BUCKET


def until(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def session(render=None):
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = live_session.LiveSession(wiring.TARGET, Path(tmp.name), render or (lambda *a: None))
    s._tmp = tmp
    return s


class Buckets(unittest.TestCase):
    def setUp(self):
        self.s = session()
        self.addCleanup(self.s._tmp.cleanup)
        self.s.t0 = T0
        self.done = int(T0 // BUCKET) + 10
        for b in range(self.done - 8, self.done):          # eight steady buckets of 20 messages
            self.s.counts[b] = 20

    def spike(self):
        self.s.counts[self.done] = 80
        self.s.authors[self.done] = {f'a{i}' for i in range(40)}

    def test_without_a_finder_the_session_behaves_as_before(self):
        s = self.s
        self.spike()
        with patch.object(s, '_schedule_cut') as cut:
            last = s._bucket(self.done, -1e9)
        at = self.done * BUCKET + BUCKET / 2 - T0
        self.assertEqual(last, at)
        cut.assert_called_once()
        self.assertEqual(cut.call_args.args[4], s.after + 4)
        self.assertEqual(cut.call_args.args[:2], (at - s.before, s.before + s.after))
        self.assertEqual(s.state['spikes'], 1)

    def test_buckets_reach_the_finder_with_paid_counts(self):
        s = self.s
        s.moments = Mock()
        s.counts[self.done] = 7
        s.authors[self.done] = {'a', 'b', 'c'}
        s.paid[self.done] = 2
        old = self.done - live_session.HISTORY - 5
        s.counts[old] = s.paid[old] = 1
        with patch.object(s, '_schedule_cut') as cut:
            s._bucket(self.done, -1e9)
        s.moments.note_bucket.assert_called_once_with(self.done * BUCKET - T0, 7, 3, 2)
        cut.assert_not_called()
        self.assertNotIn(old, s.paid)
        self.assertEqual(s.paid[self.done], 2)
        s.moments.reset_mock()
        self.spike()
        with patch.object(s, '_schedule_cut') as cut:
            self.assertEqual(s._bucket(self.done, -1e9), -1e9)
        self.assertEqual(s.moments.note_bucket.call_args.args[1:], (80, 40, 2))
        cut.assert_not_called()            # chat spikes now come from the finder's own detector, off unless chosen
        s.moments.note_bucket.side_effect = RuntimeError('boom')      # a failing finder never stops the bucket step
        with patch('report.log_error') as log:
            self.assertEqual(s._bucket(self.done, -1e9), -1e9)
        log.assert_called_once_with('live moments', 'RuntimeError')
        with patch('report.log_error') as log:      # the same failure on the next buckets is not logged again
            s._bucket(self.done, -1e9)
            s._bucket(self.done, -1e9)
        log.assert_not_called()

    def test_spanish_reactions_count_as_funny(self):
        s = self.s
        for text in ('jajajaja diablo', ':face_with_tears_of_joy:'):
            s.reactions.clear()
            s._note_chat('u', text)
            self.assertEqual(sum(r['funny'] for r in s.reactions.values()), 1, text)
        self.assertIsNone(chat_replay.KINDS['funny'].search('jajajaja diablo'))
        for text, kind in (('js', 'funny'), ('jss', 'funny'), ('jajsjs', 'funny'), ('jajajaja', 'funny'), ('💀', 'funny'), (':skull:', 'funny'),
                           ('woooow', 'hype'), ('waooo', 'hype'), ('wow', 'hype'), ('diablos', 'hype'), ('qué lo qué', 'hype'), ('se armó', 'hype')):
            s.reactions.clear()
            s._note_chat('u', text)
            self.assertEqual(sum(r[kind] for r in s.reactions.values()), 1, text)
        for text in ('trabajaja', 'node js', 'ja'):
            s.reactions.clear()
            s._note_chat('u', text)
            self.assertEqual(sum(sum(r.values()) for r in s.reactions.values()), 0, text)
        s.reactions.clear()
        s.reactions.clear()
        s._note_chat('u', 'diablo')
        self.assertEqual(sum(r['hype'] for r in s.reactions.values()), 1)
        self.assertEqual((sum(s.paid.values()), s.chat_at > 0), (0, True))      # plain text is not paid, and every message stamps the chat clock
        s._note_chat('v', 'gracias', 'superchat', '$5')
        s._note_chat('w', 'welcome', 'member')
        self.assertEqual(sum(s.paid.values()), 2)

class Launch(unittest.TestCase):
    def test_clip_now_goes_through_the_finder_as_manual(self):
        s = session()
        self.addCleanup(s._tmp.cleanup)
        s.moments = Mock()
        s.t0 = time.time() - 100
        s.clip_now(30)
        s.moments.offer.assert_called_once()
        args = s.moments.offer.call_args.args
        self.assertEqual((args[0], round(args[2])), ('manual', 30))
        self.assertAlmostEqual(args[1], 70, delta=2)

    def test_render_receives_meta_and_done_gets_the_result(self):
        broken = Mock(side_effect=RuntimeError('render broke'))
        seen = []
        for n, render in enumerate((Mock(return_value={'file': 'x'}), broken), 1):
            s = session(render)
            self.addCleanup(s._tmp.cleanup)
            ended = threading.Event()

            def done(got, s=s, ended=ended):
                free = s.lock.acquire(False)      # the finder takes this lock to flag an earlier clip
                if free:
                    s.lock.release()
                seen.append((got, list(s.state['clips']), free))
                ended.set()
            s.launch(5, 20, 'why', 0.5, meta={'origin': 'keyword'}, done=done)
            self.assertTrue(ended.wait(5))
            self.assertTrue(until(lambda: s.state['pending'] == 0))
            self.assertEqual(render.call_args.args[1:], (5, 20, 'why', 0.5, {'origin': 'keyword'}))
            self.assertEqual(len(seen), n)      # done is called once per cut
        self.assertEqual(seen[0], ({'file': 'x'}, [{'file': 'x'}], True))      # already in the list, lock free
        self.assertIsNone(seen[1][0])
        self.assertEqual((seen[1][1][0]['title'], seen[1][2]), ('Clip failed', True))
        s = session(lambda *a: {'file': 'y'})      # a done that raises is logged and never changes the cut
        self.addCleanup(s._tmp.cleanup)
        with patch('report.log_error') as log:
            s.launch(0, 10, 'why', None, done=Mock(side_effect=ValueError('x')))
            self.assertTrue(until(lambda: s.state['pending'] == 0))
        self.assertEqual(s.state['clips'], [{'file': 'y'}])
        log.assert_called_once_with('live moments', 'ValueError')


class RealCut(wiring.LiveRender):
    def test_the_real_cut_hands_the_reserved_id_to_the_finder(self):
        A = self.A
        s = live_session.LiveSession(wiring.TARGET, self.data, A.live_render)
        s.opts = {'language': 'es', 'cam': {}, 'game': {}, 'captions': True}
        s.transcriber, s.t0 = None, time.time() - 100
        handed = []

        def supersede(clip_id):
            handed.append(clip_id)
            return self.store.mark_superseded(clip_id)
        m = s.moments = live_moments.Moments(s, {'wholepass': False, 'supersede': supersede}, live_moments.Board())

        def settled(n):
            m._tick()
            return [e['state'] for e in m.made()] == ['done'] * n
        s.offer('timer', 10, 20, 'timer clip')
        self.assertTrue(until(lambda: settled(1)))
        timer_id = m.made()[0]['clip_id']
        self.assertEqual(self.store.clip(timer_id)['status'], 'done')
        self.assertEqual(self.store.clip(timer_id)['origin'], 'timer')
        self.assertEqual(self.store.clip(timer_id)['key_line'], self.A.key_line(self.words, '', 'es'))      # from its words, not the timer's label
        s.offer('whole', 12, 20, 'whole clip')
        self.assertTrue(until(lambda: settled(2)))
        self.assertEqual(handed, [timer_id])
        self.assertEqual(self.store.clip(timer_id)['superseded'], 1)
        self.assertEqual([c.get('superseded', False) for c in s.state['clips']], [True, False])


for _name in [n for n in dir(wiring.LiveRender) if n.startswith('test_')]:
    setattr(RealCut, _name, None)      # only the set-up is borrowed; the render tests run in their own module


class Running(wiring.Wired):
    def setUp(self):
        super().setUp()
        p = patch.object(live_session.LiveSession, 'start', lambda self: None)      # the recorder runs only where a test drives it
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: [s.moments.stop() for s in list(self.A.LIVE.values()) if getattr(s, 'moments', None)])
        self.store.set_setting('live_transcript', 'off')

    def test_start_live_attaches_a_clip_finder_with_stored_settings(self):
        A = self.A
        self.store.set_setting('live_keywords', '["boda"]')
        self.store.set_setting('live_detectors', '{"keywords": true, "chat": true}')
        with patch('llm.model_name', return_value='cloud:x'):
            sess = A.LIVE[A.start_live(wiring.TARGET, {})]
            self.assertEqual(sess.moments.model(), 'cloud:x')
        settings = sess.moments.settings
        self.assertEqual(settings['keywords'], ['boda'])
        self.assertEqual(settings['detectors'], {**live_moments.DEFAULT_DETECTORS, 'chat': True})
        self.assertIs(settings['wholepass'], True)
        self.assertEqual(settings['clip_every'], 0)
        self.assertIs(sess.moments.board, A.MOMENTS_BOARD)
        cid = 'c' * 32      # a finder replacing an earlier clip flags the store row that was reserved for it
        self.store.reserve_clip(cid, sess.id, None, 'live_x/recording.ts', 0, 20, 'd' * 32)
        self.assertTrue(settings['supersede'](cid))
        self.assertEqual(self.store.clip(cid)['superseded'], 1)
        sess.moments.stop()
        for key, value, detectors in (('live_detectors', '[1]', live_moments.DEFAULT_DETECTORS),      # unusable values fall back
                                      ('live_detectors', '{"keywords": "false", "paid": 1}', {**live_moments.DEFAULT_DETECTORS, 'keywords': False})):
            A.LIVE.clear()
            for k, v in (('live_keywords', 'not json'), ('live_wholepass', 'off'), (key, value)):
                self.store.set_setting(k, v)
            sess = A.LIVE[A.start_live(wiring.TARGET, {'clip_every': 5})]
            settings = sess.moments.settings
            self.assertEqual((settings['keywords'], settings['detectors'], settings['wholepass'], settings['clip_every']),
                             (live_moments.DEFAULT_KEYWORDS, detectors, False, 5))
            sess.moments.stop()

    def test_finder_runs_without_store_or_transcription(self):
        A = self.A
        for label, store in (('transcription off', nullcontext()), ('store down', patch.object(A, 'live_store_handle', return_value=None))):
            with self.subTest(label), store:
                A.LIVE.clear()
                sess = A.LIVE[A.start_live(wiring.TARGET, {})]
                self.addCleanup(sess.moments.stop)
                self.assertIsNone(sess.transcriber)
                name = 'live-moments-' + sess.id[:8]
                self.assertTrue([t for t in threading.enumerate() if t.name == name and t.is_alive()])
                sess.t0 = time.time() - 100
                sess.launch = Mock()
                sess.clip_now(30)
                sess.moments._tick()
                sess.launch.assert_called_once()
                self.assertEqual(sess.launch.call_args.kwargs['meta']['origin'], 'manual')

    def test_session_end_drains_the_finder_before_on_end(self):
        A = self.A
        for label, error in (('drain ends', None), ('drain raises', RuntimeError('boom'))):
            with self.subTest(label):
                A.LIVE.clear()
                tmp = Path(tempfile.mkdtemp())
                self.addCleanup(shutil.rmtree, tmp, True)
                script = tmp / 'streamlink.py'
                script.write_text(reconnect.FAKE)
                sess = A.LIVE[A.start_live(wiring.TARGET, {})]
                sess.moments.stop()
                order = []

                def drain(*a, **k):
                    order.append('drain')
                    if error:
                        raise error
                sess.moments = Mock(drain=drain)
                real_end = sess.on_end

                def on_end(s_):
                    order.append('on_end')
                    real_end(s_)
                sess.on_end = on_end
                sess._youtube_chat = sess._fetch_title = lambda: None
                with patch.object(live_session, 'recorder_cmd', lambda url: [sys.executable, str(script), str(tmp / 'runs'), 'end']):
                    sess._run()
                self.assertEqual(order, ['drain', 'on_end'])
                self.assertIsNotNone(next(r for r in self.store.sessions() if r['id'] == sess.id)['ended_at'])
                if error:
                    A.report.log_error.assert_any_call('live moments', 'RuntimeError')

    def test_draining_session_keeps_the_app_busy(self):
        A = self.A
        A.LIVE['h'] = types.SimpleNamespace(state={'status': 'ended', 'pending': 0, 'held': 2})
        A.LIVE['x'] = types.SimpleNamespace(state={'status': 'ended', 'pending': 0, 'held': 0})
        self.assertTrue(A.live_busy())
        A.prune_live(0)
        self.assertEqual(set(A.LIVE), {'h'})
        A.LIVE['h'].state['held'] = 0
        self.assertFalse(A.live_busy())


if __name__ == '__main__':
    unittest.main()

"""A watcher session that reaches its length limit hands over to a new one ten seconds early: both record for a moment,
share the app-wide board (dedupe and the cap), and the creator row and /live-active follow the new session."""
import importlib
import json
import os
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

import creators
import live_moments
import live_session
import live_transcript
import report
from test_live_moments_runtime import speech

PC = 'http://127.0.0.1:8770'
TARGET = ('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')
LIMIT = 60

# One step per recorder start: 'run' records at once, 'waitN' records after N seconds, 'hang' never produces a byte.
FAKE = textwrap.dedent('''
    import os, sys, time
    counter, plan = sys.argv[1], sys.argv[2].split(',')
    n = 0
    while True:      # claim the first free start number; a read-then-write counter shows an empty file to a recorder that starts at the same moment
        try:
            os.close(os.open('%s.%d' % (counter, n), os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            n += 1
    step = plan[min(n, len(plan) - 1)]
    if step == 'hang':
        time.sleep(120)
    if step.startswith('wait'):
        time.sleep(float(step[4:]))
    out = sys.stdout.buffer
    while True:
        out.write(b'AGAIN' * 400); out.flush(); time.sleep(0.2)
''')


def until(cond, secs=20):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def skewed_now(self):
    """Session time with a test-set offset, so a three-hour limit is reached in a second while the recorders run in real time."""
    return (time.time() - self.t0 + getattr(self, 'skew', 0.0)) if self.t0 else 0.0


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Rollover(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        import app as A
        importlib.reload(A)
        cls.A = A
        from fastapi.testclient import TestClient
        cls.pc = TestClient(A.app, client=('127.0.0.1', 40003), base_url=PC)
        cls.baseline = set(threading.enumerate())      # the app's own long-lived threads, started when the module was loaded

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def setUp(self):
        A = self.A
        A.LIVE.clear()
        A.MOMENTS_BOARD = None
        self.script = Path(self.tmp.name) / 'fake_recorder.py'
        self.script.write_text(FAKE)
        self.counter = Path(self.tmp.name) / 'runs'
        self.reset_counter()
        self.plan = 'run'
        self.terminated = {}
        real_terminate = live_session.LiveSession._terminate

        def terminate(sess):
            self.terminated.setdefault(sess.id, time.time())      # the first call is the one that ends the recording
            return real_terminate(sess)
        for p in (patch.object(live_session, 'recorder_cmd', lambda url: [sys.executable, str(self.script), str(self.counter), self.plan]),
                  patch.object(live_session, 'MIN_FREE_GB', 0),
                  patch.object(live_session.LiveSession, 'now', skewed_now),
                  patch.object(live_session.LiveSession, '_terminate', terminate),
                  patch.object(live_session.LiveSession, '_youtube_chat', lambda s: None),
                  patch.object(live_session.LiveSession, '_fetch_title', lambda s: None),
                  patch.object(live_moments.Moments, 'start', lambda s: s),
                  patch.object(A, 'LIVE_AUTO_HOURS', LIMIT / 3600),
                  patch.object(report, 'log_error'),
                  patch('live_health._post', side_effect=AssertionError('no alert may be sent'))):
            p.start()
            self.addCleanup(p.stop)
        self.log_error = report.log_error
        A.live_call('set_setting', 'live_transcript', 'off')
        A.live_call('set_setting', 'live_wholepass', 'off')
        self.store = Path(self.tmp.name) / 'creators.store'
        self.write_row()
        self.addCleanup(self.store.unlink, missing_ok=True)
        probe = patch.object(creators, 'live_target', return_value=None)      # the real watcher thread must not probe the network
        probe.start()
        self.addCleanup(probe.stop)
        self.addCleanup(self.settle)

    def write_row(self, auto=True, opts=None, present=True):
        rows = [{'id': 'c1', 'platform': 'youtube', 'ref': '@sample', 'name': 'sample', 'auto': auto, 'added': 1,
                 'opts': opts or {}, 'url': 'https://www.youtube.com/@sample'}] if present else []
        self.store.write_text(json.dumps(rows), encoding='utf-8')

    def reset_counter(self):
        for f in self.counter.parent.glob(self.counter.name + '.*'):
            f.unlink()

    def settle(self):
        """Stops every session and waits until the threads this test started (session loops, their drain and store writes, hand-over
        threads) are gone: one that outlives the test writes to the app's store while the next module reloads the app and patches it."""
        end = time.time() + 30
        while time.time() < end:
            self.stop_all()
            if not [t for t in threading.enumerate() if t not in self.baseline and t.is_alive()]:
                return
            time.sleep(0.05)
        self.fail('threads still running: %s' % [t.name for t in threading.enumerate() if t not in self.baseline])

    def stop_all(self):
        for s in list(self.A.LIVE.values()):
            s.stop()
        self.A.LIVE.clear()

    def begin(self, plan):
        """The first (old) session of the creator, recording, with the recorder plan for it and its successor."""
        self.plan = plan
        self.reset_counter()
        old = self.A.LIVE[self.A.start_live(TARGET, {}, 'c1')]
        self.assertTrue(until(lambda: old.state['status'] == 'recording'), old.state)
        return old

    def roll(self, old):
        """Brings the old session to the point where it asks for its successor, and returns the successor once it exists."""
        old.skew = LIMIT - live_session.ROLLOVER_LEAD
        self.assertTrue(until(lambda: old.next_session is not None), old.state)
        new = old.next_session
        self.assertTrue(until(lambda: self.A.LIVE.get(new.id) is new and new.proc is not None), new.state)      # start_live has finished
        return new

    def overlap(self, old, new):
        return self.terminated[old.id] - new.t0

    def test_next_session_records_before_the_old_one_stops(self):
        old = self.begin('run,wait3')
        fired, real = [], old.on_rollover
        old.on_rollover = lambda s: (fired.append(s.now()), real(s))
        new = self.roll(old)
        self.assertEqual(len(fired), 1)
        self.assertGreaterEqual(fired[0], LIMIT - live_session.ROLLOVER_LEAD)
        self.assertLess(fired[0], LIMIT)
        old.skew = LIMIT + 1
        self.assertTrue(until(lambda: old.state['status'] == 'ended'), old.state)
        self.assertEqual(new.state['status'], 'recording')
        self.assertGreaterEqual(self.overlap(old, new), 0)      # the new session's own first byte, not a timer
        self.assertEqual((old.state['next'], new.state['previous']), (new.id, old.id))
        self.assertIsNone(old.state['previous'])
        self.assertIsNone(new.state['next'])

    def test_old_session_waits_for_a_slow_new_recorder(self):
        old = self.begin('run,wait4')
        new = self.roll(old)
        old.skew = LIMIT + 1
        time.sleep(2.5)
        self.assertEqual((old.state['status'], new.state['status']), ('recording', 'starting'))
        self.assertIsNone(old.proc.poll())
        self.assertTrue(until(lambda: old.state['status'] == 'ended'), old.state)
        self.assertGreaterEqual(self.overlap(old, new), 0)
        self.stop_all()
        # a successor that never produces a byte costs the old session at most the grace period
        old = self.begin('run,hang')
        new = self.roll(old)
        old.skew = LIMIT + live_session.ROLLOVER_GRACE - 10
        time.sleep(2.5)
        self.assertEqual(old.state['status'], 'recording')
        old.skew = LIMIT + live_session.ROLLOVER_GRACE + 1
        self.assertTrue(until(lambda: old.state['status'] == 'ended'), old.state)
        self.assertEqual(new.state['status'], 'starting')
        self.stop_all()
        # a manual Stop during the hand-over also stops the successor that has not recorded yet, but never one that records
        old = self.begin('run,hang')
        new = self.roll(old)
        old.stop()
        self.assertEqual(new.state['status'], 'stopped')
        self.stop_all()
        old = self.begin('run,run')
        new = self.roll(old)
        self.assertTrue(until(lambda: new.state['status'] == 'recording'), new.state)
        old.stop()
        self.assertEqual(new.state['status'], 'recording')

    def test_rollover_honours_the_creator_row_as_it_is_now(self):
        old = self.begin('run,run')
        self.write_row(opts={'layout': 'split'})      # changed after the session started
        new = self.roll(old)
        self.assertEqual((old.opts['layout'], new.opts['layout']), ('blur', 'split'))
        for name, row in (('auto turned off', dict(auto=False)), ('creator removed', dict(present=False))):
            self.stop_all()
            old = self.begin('run,run')
            done, real = threading.Event(), old.on_rollover
            old.on_rollover = lambda s: (real(s), done.set())
            self.write_row(**row)
            old.skew = LIMIT - live_session.ROLLOVER_LEAD
            self.assertTrue(done.wait(10), name)
            self.assertIsNone(old.next_session, name)
            self.assertEqual(len(self.A.LIVE), 1, name)
            old.skew = LIMIT + 1
            began = time.time()
            self.assertTrue(until(lambda: old.state['status'] == 'ended', 10), (name, old.state))      # at its limit, no grace wait
            self.assertLess(time.time() - began, 10)

    def test_rollover_is_refused_for_manual_sessions(self):
        calls = {}
        for name, auto in (('manual', False), ('auto', True)):
            s = live_session.LiveSession(TARGET, self.tmp.name, lambda *a: None)
            s.auto, s.max_seconds, s.on_rollover = auto, LIMIT, Mock()
            calls[name] = s
            self.addCleanup(s.stop)
            s.start()
        for s in calls.values():
            self.assertTrue(until(lambda: s.state['status'] == 'recording'), s.state)
            s.skew = LIMIT - 5
        self.assertTrue(until(lambda: calls['auto'].on_rollover.called))
        time.sleep(2.5)
        calls['manual'].on_rollover.assert_not_called()
        calls['auto'].on_rollover.assert_called_once_with(calls['auto'])
        self.assertIsNone(self.A.LIVE[self.A.start_live(TARGET, {})].on_rollover)      # a manual session started by the app has none

    def pair(self):
        """Two sessions of the creator as the app starts them for a hand-over, without recorders: the test drives their finders."""
        with patch.object(live_session.LiveSession, 'start', lambda s: None):
            old = self.A.LIVE[self.A.start_live(TARGET, {}, 'c1')]
            old.state['status'] = 'recording'
            new = self.A.LIVE[self.A.start_live(TARGET, {}, 'c1', rollover_of=old.id)]
        return old, new

    def transcribe(self, sess, t0, gala_at, covered):
        sess.t0 = t0
        tr = live_transcript.Transcriber(sess, self.tmp.name, 'es')
        tr.buf, tr.covered_until = speech(0, covered, {float(gala_at): 'gala'}), float(covered)
        sess.transcriber = tr
        sess.launch = Mock()

    def tick(self, sess, times=3):
        for _ in range(times):
            sess.moments._tick()

    def keyword_pair(self):
        """'gala' is said once, at the same wall time, in both sessions' transcripts: second 240 of the old one, 40 of the new one."""
        old, new = self.pair()
        now = time.time()
        self.transcribe(old, now - 300, 240, 300)
        self.transcribe(new, now - 100, 40, 100)
        return old, new

    def test_overlap_is_not_clipped_twice(self):
        old, new = self.keyword_pair()
        self.assertIs(old.moments.board, new.moments.board)
        self.tick(new)
        new.launch.assert_called_once()
        old.moments.drain()      # the old finder only reads its transcript while it drains
        self.assertEqual(old.state['moments']['dropped']['dedupe'], 1)
        old.launch.assert_not_called()
        self.stop_all()
        self.A.MOMENTS_BOARD = None
        old, new = self.keyword_pair()      # the other way round: the old session cut it first
        self.tick(old)
        old.launch.assert_called_once()
        self.tick(new)
        new.launch.assert_not_called()
        self.assertEqual(new.state['moments']['dropped']['dedupe'], 1)

    def test_cap_and_in_flight_span_both_sessions(self):
        clock = Clock()
        self.A.MOMENTS_BOARD = live_moments.Board(live_moments.Cap(clock=clock))
        old, new = self.pair()
        cap = new.moments.board.cap
        self.assertIs(old.moments.board.cap, cap)
        item = lambda sess, token: cap.push({'session': sess.id, 'origin': 'keyword', 'token': token})
        item(old, 'o1'), item(old, 'o2')
        self.assertEqual(len(cap.ready(old.id)[0]), 2)      # two renders of the old session in flight
        item(new, 'n1')
        new.moments._pump()
        self.assertEqual((cap.queued, cap.running), (1, 2))
        cap.done()      # one of the old renders ends: the slot goes to the new session
        new.moments._pump()
        self.assertEqual(cap.queued, 0)
        cap.done()
        cap.done()
        for i in range(live_moments.CAP - cap.last_hour):      # the old session makes the hour's forty launches
            item(old, f'h{i}')
            self.assertEqual(len(cap.ready(old.id)[0]), 1)
            cap.done()
        self.assertEqual(cap.last_hour, live_moments.CAP)
        clock.now = 3000.0
        item(new, 'n2')
        new.moments._pump()
        self.assertEqual((cap.queued, cap.last_hour), (1, live_moments.CAP))
        clock.now = 3600.0      # the first launches leave the hour
        new.moments._pump()
        self.assertEqual(cap.queued, 0)

    def test_active_and_creator_follow_the_new_session(self):
        A = self.A
        with patch.object(live_session.LiveSession, 'start', lambda s: None):
            old = A.LIVE[A.start_live(TARGET, {}, 'c1')]
            old.state['status'] = 'recording'
            with self.assertRaises(RuntimeError):      # without the hand-over a second session is still refused
                A.start_live(TARGET, {}, 'c1')
            new = A.LIVE[A.start_live(TARGET, {}, 'c1', rollover_of=old.id)]
        row = lambda: self.pc.get('/creators').json()['creators'][0]
        # a page reloaded while the successor still starts attaches to the recording one, where Clip now works
        for new_status, old_status, active in (('starting', 'recording', old), ('recording', 'recording', new), ('starting', 'ended', new)):
            new.state['status'], old.state['status'] = new_status, old_status
            self.assertEqual(self.pc.get('/live-active').json(), {'live': active.id}, (new_status, old_status))
            self.assertEqual(row()['session'], active.id, (new_status, old_status))
        new.state['status'] = 'recording'
        self.assertEqual(self.pc.post(f'/live/{new.id}/stop').status_code, 200)
        with patch.object(A, 'start_live', Mock(return_value='x')) as start, patch.object(creators, 'live_target', return_value=TARGET):
            self.pc.post('/creators/c1/check')
        start.assert_not_called()      # the creator is auto and live, and only the cooldown holds the restart back
        self.assertAlmostEqual(row()['paused_until'], time.time() + creators.MANUAL_STOP_COOLDOWN, delta=60)

    def test_the_new_session_continues_the_fallback_of_the_old_one(self):
        A = self.A
        with patch.object(live_session.LiveSession, 'start', lambda s: None):
            old = A.LIVE[A.start_live(TARGET, {}, 'c1')]
            old.state['status'] = 'recording'
            new = A.LIVE[A.start_live(TARGET, {}, 'c1', rollover_of=old.id)]
            self.assertFalse(new.moments._fallback)      # the old finder was not in fallback
            new.state['status'] = 'ended'
            old.moments._fallback_on('fallos')
            old.moments._streak = 2
            third = A.LIVE[A.start_live(TARGET, {}, 'c1', rollover_of=old.id)]
        third.moments._publish()
        got = third.state['moments']
        self.assertEqual((got['fallback'], got['fallback_reason'], got['failed_streak']), (True, 'fallos', 2))

    def test_sessions_made_in_the_same_clock_tick_rank_by_creation_order(self):
        A = self.A
        with patch.object(live_session.LiveSession, 'start', lambda s: None):
            old = A.LIVE[A.start_live(TARGET, {}, 'c1')]
            new = A.LIVE[A.start_live(TARGET, {}, 'c1', rollover_of=old.id)]
        old.state['status'] = new.state['status'] = 'recording'
        old.created = new.created = 1000.0      # a coarse Windows clock stamps back-to-back sessions alike
        self.assertEqual(self.pc.get('/live-active').json(), {'live': new.id})
        self.assertEqual(self.pc.get('/creators').json()['creators'][0]['session'], new.id)

    def test_failed_rollover_leaves_the_old_session_ending_normally(self):
        old = self.begin('run')
        with patch.object(self.A, 'start_live', side_effect=RuntimeError('no recorder')):
            old.skew = LIMIT - live_session.ROLLOVER_LEAD
            self.assertTrue(until(lambda: self.log_error.called))
        self.log_error.assert_called_with('live rollover', 'RuntimeError')
        self.assertIsNone(old.next_session)
        old.skew = LIMIT + 1
        began = time.time()
        self.assertTrue(until(lambda: old.state['status'] == 'ended', 10), old.state)
        self.assertLess(time.time() - began, 10)      # no grace wait without a successor


if __name__ == '__main__':
    unittest.main()

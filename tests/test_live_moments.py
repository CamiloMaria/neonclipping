import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live_moments
import thought


def sentences(count, seconds=2.0):
    """Spanish sentences of four words, one every `seconds`; the last word of each carries the full stop."""
    words = []
    for i in range(count):
        for k, text in enumerate(('Esto', 'pasó', 'en', 'gala.')):
            start = i * seconds + 0.5 * k
            words.append({'start': start, 'end': start + 0.4, 'text': text})
    return words


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def drain(cap, session):
    """Launches every item the cap will release, finishing each at once. Returns the launched items."""
    out = []
    while True:
        launch, _ = cap.ready(session)
        if not launch:
            return out
        for _item in launch:
            cap.done()
        out.extend(launch)


class SnapTests(unittest.TestCase):
    def test_snap_clip_keeps_lengths_in_range(self):
        words = sentences(100)
        short = live_moments.snap_clip(words, 30.0, 38.0, 'es')
        self.assertGreaterEqual(short[1] - short[0], 15.0)
        long = live_moments.snap_clip(words, 0.0, 120.0, 'es')
        self.assertLessEqual(long[1], 90.3)
        connectors = thought.connectors('es')
        for s, e in (short, long):
            last = [w for w in words if w['end'] <= e][-1]
            self.assertNotIn(thought._bare(last['text']), connectors)
        quiet = live_moments.snap_clip(sentences(4), 0.0, 8.0, 'es')
        self.assertGreaterEqual(quiet[1] - quiet[0], 15.0)
        self.assertEqual(live_moments.snap_clip(sentences(4), 0.0, 2.0, 'es'), (0.0, 15.0))
        self.assertIsNone(live_moments.snap_clip(None, 0.0, 30.0, 'es'))
        self.assertIsNone(live_moments.snap_clip([], 0.0, 30.0, 'es'))
        self.assertIsNone(live_moments.snap_clip(sentences(4), 500.0, 530.0, 'es'))
        # The word end 90.126 plus the 0.3 tail rounds up to 90.43, which would be 90.304 s after the start.
        rounding = [{'start': 0.126, 'end': 0.5, 'text': 'Hola'}, {'start': 89.0, 'end': 0.126 + 90, 'text': 'adiós.'}]
        s, e = live_moments.snap_clip(rounding, 0.126, 200.0, 'es')
        self.assertLessEqual(e - s, live_moments.MAX_LEN + 0.3 + 1e-9)

    def test_edge_waits_for_the_next_chunk(self):
        self.assertFalse(live_moments.edge_ready(100, 108.9))
        self.assertTrue(live_moments.edge_ready(100, 109))


class MarkTests(unittest.TestCase):
    def test_marks_are_relative(self):
        buckets = [(i * 10, 18 if i % 2 == 0 else 27) for i in range(40)]
        calm = live_moments.chat_heat(buckets, 400)
        self.assertEqual(len(calm), 400)
        self.assertLess(max(calm), 0.6)
        heat = live_moments.chat_heat(buckets + [(400, 45)], 410)
        self.assertLess(max(heat[:400]), 0.6)
        self.assertTrue(all(h >= 0.6 for h in heat[400:410]))
        self.assertEqual(live_moments.chat_heat([(0, 99)], 10), [0.0] * 10)
        self.assertEqual(len(live_moments.chat_heat(buckets, 120.5)), 121)

        flat = live_moments.loud_marks([0.7] * 300)
        self.assertEqual(flat, [0.0] * 300)
        step = live_moments.loud_marks([0.3] * 200 + [1.0] * 20)
        self.assertEqual(step[199], 0.0)
        self.assertEqual(step[200], 1.0)


class BoardTests(unittest.TestCase):
    def test_board_is_shared_and_finds_overlaps(self):
        clock = Clock()
        clock.now = 100000.0
        board = live_moments.Board(live_moments.Cap(), clock=clock)
        self.assertIsInstance(board.cap, live_moments.Cap)
        first = board.add({'start_wall': 99000.0, 'end_wall': 99060.0, 'origin': 'timer', 'session': 'a', 'state': 'done'})
        board.add({'start_wall': 99010.0, 'end_wall': 99050.0, 'origin': 'whole', 'session': 'b', 'state': 'failed'})
        board.add({'start_wall': 99010.0, 'end_wall': 99050.0, 'origin': 'whole', 'session': 'b', 'state': 'dropped'})
        late = board.add({'start_wall': 99055.0, 'end_wall': 99100.0, 'origin': 'keyword', 'session': 'b', 'state': 'queued'})
        self.assertEqual((first['clip_id'], first['review'], first['victims']), (None, 'new', []))
        first['review'] = 'kept'
        self.assertEqual(board.overlapping(99000.0, 99001.0)[0]['review'], 'new')
        self.assertEqual(len({e['token'] for e in (first, late)}), 2)
        hits = board.overlapping(99020.0, 99080.0)
        self.assertEqual([h['token'] for h in hits], [first['token'], late['token']])
        self.assertEqual({h['session'] for h in hits}, {'a', 'b'})
        self.assertEqual(board.overlapping(99060.0, 99055.0), [])
        self.assertEqual(board.overlapping(98000.0, 98900.0), [])
        board.update(late['token'], state='running', clip_id=7)
        self.assertEqual(board.overlapping(99090.0, 99095.0)[0]['clip_id'], 7)
        clock.now = 99100.0 + 7200.0 + 1
        board.add({'start_wall': clock.now - 60, 'end_wall': clock.now, 'origin': 'timer', 'session': 'a'})
        self.assertEqual(board.overlapping(98000.0, 99200.0), [])


class DecideTests(unittest.TestCase):
    def test_whole_pass_supersedes_a_new_timer_clip(self):
        timer = {'start': 12.0, 'end': 38.0, 'origin': 'timer', 'clip_id': 3, 'review': 'new'}
        verdict = live_moments.decide({'start': 10.0, 'end': 40.0, 'origin': 'whole'}, [timer])
        self.assertEqual(verdict, ('keep', [timer]))

    def test_kept_timer_clip_wins(self):
        timer = {'start': 12.0, 'end': 38.0, 'origin': 'timer', 'clip_id': 3, 'review': 'kept'}
        verdict = live_moments.decide({'start': 10.0, 'end': 40.0, 'origin': 'whole'}, [timer])
        self.assertEqual(verdict, ('drop', []))

    def test_earlier_automatic_clip_wins_and_manual_is_never_dropped(self):
        whole = {'start': 0.0, 'end': 30.0, 'origin': 'whole', 'clip_id': 1}
        self.assertEqual(live_moments.decide({'start': 15.0, 'end': 45.0, 'origin': 'keyword'}, [whole]), ('drop', []))
        self.assertEqual(live_moments.decide({'start': 15.0, 'end': 45.0, 'origin': 'manual'}, [whole]), ('keep', []))
        self.assertEqual(live_moments.decide({'start': 21.0, 'end': 51.0, 'origin': 'keyword'}, [whole]), ('keep', []))
        self.assertEqual(live_moments.overlap_ratio(0, 10, 10, 20), 0.0)
        self.assertEqual(live_moments.overlap_ratio(0, 100, 40, 50), 1.0)


class CapTests(unittest.TestCase):
    def test_cap_waits_after_forty_and_drops_after_fifteen_minutes(self):
        clock = Clock()
        cap = live_moments.Cap(clock=clock)
        for n in range(41):
            cap.push({'origin': 'timer', 'session': 'a', 'token': f't{n}'})
        launched = drain(cap, 'a')
        self.assertEqual(len(launched), 40)
        self.assertEqual((cap.queued, cap.last_hour, cap.running), (1, 40, 0))
        clock.now = 901.0
        launch, expired = cap.ready('a')
        self.assertEqual(launch, [])
        self.assertEqual([e['token'] for e in expired], ['t40'])
        self.assertEqual((cap.dropped, cap.queued), (1, 0))
        clock.now = 3601.0
        cap.push({'origin': 'timer', 'session': 'a', 'token': 'late'})
        launch, _ = cap.ready('a')
        self.assertEqual([i['token'] for i in launch], ['late'])

    def test_cap_reserves_the_hourly_slot_when_it_launches(self):
        cap = live_moments.Cap(clock=Clock())
        for n in range(39):
            cap.push({'origin': 'timer', 'session': 'a', 'token': f't{n}'})
        self.assertEqual(len(drain(cap, 'a')), 39)
        cap.push({'origin': 'timer', 'session': 'a', 'token': 'x1'})
        cap.push({'origin': 'timer', 'session': 'a', 'token': 'x2'})
        launch, _ = cap.ready('a')
        self.assertEqual([i['token'] for i in launch], ['x1'])
        self.assertEqual((cap.last_hour, cap.queued, cap.running), (40, 1, 1))

    def test_cap_expires_only_the_session_that_asks(self):
        clock = Clock()
        cap = live_moments.Cap(clock=clock)
        cap.push({'origin': 'timer', 'session': 'a', 'token': 'a1'})
        clock.now = live_moments.CAP_WAIT + 1
        self.assertEqual(cap.ready('b'), ([], []))
        self.assertEqual((cap.queued, cap.dropped), (1, 0))

    def test_cap_priority_and_in_flight_bound(self):
        clock = Clock()
        cap = live_moments.Cap(clock=clock)
        for origin in ('timer', 'whole', 'keyword'):
            clock.now += 1
            cap.push({'origin': origin, 'session': 'a', 'token': origin})
        launch, expired = cap.ready('a')
        self.assertEqual([i['origin'] for i in launch], ['keyword', 'whole'])
        self.assertEqual(expired, [])
        self.assertEqual(cap.running, 2)
        self.assertEqual(cap.ready('a'), ([], []))
        cap.done()
        launch, _ = cap.ready('a')
        self.assertEqual([i['origin'] for i in launch], ['timer'])

        other = live_moments.Cap(clock=clock)
        other.push({'origin': 'keyword', 'session': 'a', 'token': 'a1'})
        other.push({'origin': 'keyword', 'session': 'a', 'token': 'a2'})
        other.push({'origin': 'keyword', 'session': 'b', 'token': 'b1'})
        other.push({'origin': 'keyword', 'session': 'b', 'token': 'b2'})
        launch, _ = other.ready('a')
        self.assertEqual([i['token'] for i in launch], ['a1', 'a2'])
        self.assertEqual(other.ready('b'), ([], []))
        self.assertEqual(other.queued, 2)
        self.assertTrue(other.cancel('b1'))
        self.assertFalse(other.cancel('b1'))
        other.done()
        other.done()
        launch, _ = other.ready('b')
        self.assertEqual([i['token'] for i in launch], ['b2'])
        clock.now += 5000
        other.push({'origin': 'keyword', 'session': 'a', 'token': 'a3'})
        launch, _ = other.ready('b')
        self.assertEqual(launch, [])
        self.assertEqual(other.queued, 1)


class DetectorTests(unittest.TestCase):
    def test_keywords_ignore_accents_and_case(self):
        pattern = live_moments.keyword_pattern(['nominación', 'gala', '.*'])
        words = [{'start': 1.0, 'end': 1.4, 'text': 'NOMINACION'}, {'start': 2.0, 'end': 2.4, 'text': 'nominación'},
                 {'start': 3.0, 'end': 3.4, 'text': 'Gala!'}, {'start': 4.0, 'end': 4.4, 'text': 'galante'},
                 {'start': 5.0, 'end': 5.4, 'text': 'hola'}, {'start': 6.0, 'end': 6.4, 'text': 'xx'}]
        hits = live_moments.keyword_hits(words, pattern)
        self.assertEqual(hits, [(1.0, 'nominacion'), (2.0, 'nominacion'), (3.0, 'gala')])
        self.assertIsNone(live_moments.keyword_pattern([]))
        self.assertIsNone(live_moments.keyword_pattern(['  ']))
        spaced = live_moments.keyword_pattern([' gala '])
        self.assertEqual(live_moments.keyword_hits(words, spaced), [(3.0, 'gala')])
        self.assertEqual(live_moments.keyword_hits(words, None), [])

    def test_spike_rule_is_quiet_on_steady_alofoke_chat(self):
        rng = random.Random(7)
        series = [rng.randint(18, 27) for _ in range(360)]
        fired = sum(live_moments.chat_spike(series[:i], series[i]) for i in range(6, 360))
        self.assertEqual(fired, 0)
        self.assertTrue(live_moments.chat_spike(series, 70))
        self.assertFalse(live_moments.chat_spike(series[:5], 70))
        self.assertFalse(live_moments.chat_spike([0] * 20 + [30] * 5, 70))

    def test_loud_jump_burst_and_paid_rules(self):
        edge = live_moments.LOUD_JUMP
        quiet = [0.0] * 20
        self.assertTrue(live_moments.loud_jump(quiet + [edge], 20))
        self.assertFalse(live_moments.loud_jump(quiet + [edge - 0.01], 20))
        self.assertFalse(live_moments.loud_jump([0.0] * 9 + [1.0], 9))
        self.assertTrue(live_moments.loud_jump([0.0] * 10 + [1.0], 10))

        def lines(count, size=1.0, first=0.0):
            return [{'s': first + n, 'e': first + n + size, 'text': 'ja'} for n in range(count)]
        self.assertTrue(live_moments.short_burst(lines(6), 5.0))
        self.assertFalse(live_moments.short_burst(lines(5), 5.0))
        self.assertFalse(live_moments.short_burst(lines(6, size=1.5), 5.0))
        self.assertTrue(live_moments.short_burst(lines(6, first=10.0), 30.0))
        self.assertFalse(live_moments.short_burst(lines(6, first=9.0), 30.0))
        self.assertFalse(live_moments.short_burst(lines(6), 4.0))
        self.assertTrue(live_moments.paid_burst(3))
        self.assertFalse(live_moments.paid_burst(2))


if __name__ == '__main__':
    unittest.main()

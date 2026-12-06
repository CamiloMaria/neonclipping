"""The review inbox routes: what each tab lists and in which order, the keep/discard rules with their refusals,
what the learning files hear, the Library hiding live clips nobody kept, and the 503 without a clip database."""
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import learn
import live_store
from fastapi.testclient import TestClient

PC = 'http://127.0.0.1:8770'
DAY = 86400


def hexid(n):
    return f'{n:032x}'


def midnight(now=None):
    lt = time.localtime(time.time() if now is None else now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


class Inbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        import app as A
        importlib.reload(A)
        cls.A = A
        cls.data = Path(cls.base.name).resolve()
        cls.client = TestClient(A.app, client=('127.0.0.1', 40001), base_url=PC)

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.base.cleanup()

    def setUp(self):
        for f in self.data.iterdir():
            if f.is_file() and not f.name.startswith('jobs'):
                f.unlink()
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)
        A = self.A
        for p in (patch.object(A, 'STORE', self.store), patch.object(A, 'STORE_TRIED', False)):
            p.start()
            self.addCleanup(p.stop)
        log = patch('report.log_error')
        self.log_error = log.start()
        self.addCleanup(log.stop)
        A.LIVE.clear()
        self.addCleanup(A.LIVE.clear)
        self.now = time.time()
        self.store.expiry_since(now=self.now)

    def clip(self, n, review='new', created=None, features=None, category=None, files=True, record=True, finish=True, superseded=False,
             at=None, text=None):
        """A store row plus its record and files; `at` is when it was reviewed."""
        cid = hexid(n)
        self.store.reserve_clip(cid, 's', 'c', 'r', 0, 10, None, now=self.now - 60 if created is None else created, origin='manual')
        if finish:
            self.store.finish_clip(cid, True)
        if category:
            self.store.set_clip_text(cid, category=category)
        if review != 'new':
            self.store.set_review(cid, review, now=self.now if at is None else at)
        if superseded:
            self.store.mark_superseded(cid)
        if record:
            settings = {'title': f'clip {n}', 'description': 'desc', 'hashtags': ['a', 'b'], 'features': features if features is not None else {'words': .5, 'loud': .5}, **(text or {})}
            (self.data / (cid + '.json')).write_text(json.dumps({'settings': settings, 'result': {'status': 'done', 'meta': {'duration': 21.5}}}), encoding='utf-8')
        if files:
            (self.data / (cid + '.mp4')).write_bytes(b'0' * 20000)
        return cid

    def inbox(self, **q):
        r = self.client.get('/live/inbox', params=q)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def review(self, cid, state):
        return self.client.post(f'/live/inbox/{cid}/review', json={'review': state})

    def feedback(self):
        return learn.ratings(self.data, prefix='live_')

    def test_new_tab_lists_done_unsuperseded_new_clips_only(self):
        keep = self.clip(1)
        self.clip(2, review='kept')
        self.clip(3, review='discarded')
        self.clip(4, superseded=True)
        self.clip(5, finish=False)
        (self.data / (hexid(6) + '.json')).write_text(json.dumps({'settings': {}, 'result': {'status': 'done'}}), encoding='utf-8')
        (self.data / (hexid(6) + '.mp4')).write_bytes(b'0' * 20000)
        j = self.inbox(tab='new')
        self.assertEqual(j['ids'], [keep])
        self.assertEqual(j['counts']['new'], 1)

    def test_order_uses_live_weights_not_default_or_vod(self):
        x = self.clip(1, features={'words': .9, 'loud': .1}, created=self.now - 100)
        y = self.clip(2, features={'words': .1, 'loud': .9}, created=self.now - 200)
        self.assertEqual(self.inbox()['ids'], [x, y])                       # default weights: X first
        (self.data / 'weights.json').write_text(json.dumps({'words': 1.0, 'loud': .01}))
        (self.data / 'live_weights.json').write_text(json.dumps({'words': .01, 'loud': 2.0}))
        self.assertEqual(self.inbox()['ids'], [y, x])

    def test_an_unchanged_record_is_parsed_once_and_a_rewritten_one_is_read_again(self):
        x = self.clip(1, features={'words': .9, 'loud': .1}, created=self.now - 100)
        y = self.clip(2, features={'words': .1, 'loud': .9}, created=self.now - 200)
        reads = []
        real = Path.read_text

        def counting(path, *a, **k):
            if path.suffix == '.json' and path.stem in (x, y):
                reads.append(path.stem)
            return real(path, *a, **k)
        with patch.object(Path, 'read_text', counting):
            self.assertEqual(self.inbox()['ids'], [x, y])
            self.assertEqual(self.inbox()['ids'], [x, y])
            self.assertEqual(sorted(reads), sorted([x, y]))          # the second call read nothing
            record = self.data / (y + '.json')
            body = json.loads(real(record, encoding='utf-8'))
            body['settings']['features'] = {'words': .99, 'loud': .99}
            record.write_text(json.dumps(body), encoding='utf-8')
            self.assertEqual(self.inbox()['ids'], [y, x])            # the rewritten record is read again
            self.assertEqual(reads.count(y), 2)
            self.assertEqual(reads.count(x), 1)

    def test_ties_are_newest_first(self):
        old = self.clip(1, created=self.now - 500)
        new = self.clip(2, created=self.now - 100)
        mid = self.clip(3, created=self.now - 300)
        self.assertEqual(self.inbox()['ids'], [new, mid, old])

    def test_category_filter_counts_and_none_tab(self):
        a = self.clip(1, category='gracioso')
        b = self.clip(2, category='morbo')
        c = self.clip(3)
        d = self.clip(4)
        j = self.inbox(category='gracioso')
        self.assertEqual(j['ids'], [a])
        self.assertEqual(j['counts']['in_filter'], 1)
        self.assertEqual(j['counts']['new'], 4)
        self.assertEqual(sorted(self.inbox(category='none')['ids']), sorted([c, d]))
        cats = j['counts']['categories']
        self.assertEqual(cats['none'], 2)
        self.assertEqual((cats['gracioso'], cats['morbo'], cats['otro']), (1, 1, 0))
        self.assertEqual(self.client.get('/live/inbox', params={'category': 'nope'}).status_code, 400)
        self.assertIn(b, self.inbox(category='')['ids'])

    def test_expiring_filter_uses_grace(self):
        keep = live_store.CLIP_DAYS * DAY
        self.store.set_setting(live_store.EXPIRY_SINCE, repr(self.now - 10 * DAY))
        soon = self.clip(1, created=self.now - keep + 3600 * 5)           # expires in 5 h
        far = self.clip(2, created=self.now - 3600)
        j = self.inbox(expiring='1')
        self.assertEqual(j['ids'], [soon])
        self.assertEqual(j['counts']['expiring'], 1)
        self.assertEqual(sorted(self.inbox()['ids']), sorted([soon, far]))
        item = self.client.get('/live/inbox/items', params={'ids': far}).json()['items'][0]
        self.assertAlmostEqual(item['expires_at'], self.now - 3600 + keep, delta=5)
        # expiry began an hour ago: a clip made long before it is counted from then, so nothing is about to go
        since = self.now - 3600
        self.store.set_setting(live_store.EXPIRY_SINCE, repr(since))
        old = self.clip(3, created=self.now - 20 * DAY)
        j = self.inbox(expiring='1')
        self.assertEqual((j['ids'], j['counts']['expiring']), ([], 0))
        items = self.client.get('/live/inbox/items', params={'ids': f'{old},{soon}'}).json()['items']
        self.assertEqual([i['expires_at'] for i in items], [since + keep, since + keep])

    def test_reading_the_inbox_does_not_write_the_expiry_start(self):
        self.store._db.execute('DELETE FROM settings WHERE key=?', (live_store.EXPIRY_SINCE,))
        self.store._db.commit()
        cid = self.clip(1)
        self.inbox()
        self.client.get('/live/inbox/items', params={'ids': cid})
        self.review(cid, 'discarded')
        self.assertIsNone(self.store.get_setting(live_store.EXPIRY_SINCE))

    def test_next_pass_only_when_valid(self):
        A = self.A
        self.assertIsNone(self.inbox()['next_pass'])
        sess = type('S', (), {})()
        sess.state = {'status': 'recording', 'moments': {'next_pass': 5.0}}
        A.LIVE['one'] = sess
        self.assertIsNone(self.inbox()['next_pass'])
        sess.state['moments']['next_pass'] = 1.9e9
        self.assertEqual(self.inbox()['next_pass'], 1.9e9)
        sess.state['status'] = 'stopped'
        self.assertIsNone(self.inbox()['next_pass'])

    def test_items_reports_missing_files(self):
        gone = self.clip(1, files=False)
        ok = self.clip(2)
        items = self.client.get('/live/inbox/items', params={'ids': f'{gone},{ok}'}).json()['items']
        self.assertEqual(items[0], {'id': gone, 'exists': False})
        self.assertEqual([i['id'] for i in items], [gone, ok])
        full = items[1]
        self.assertEqual((full['exists'], full['review'], full['title'], full['duration'], full['hashtags']), (True, 'new', 'clip 2', 21.5, ['a', 'b']))
        self.assertEqual(full['post_text'], self.A.post_text({'title': 'clip 2', 'description': 'desc', 'hashtags': ['a', 'b']}))
        self.assertIsNone(full['delete_at'])
        self.assertIsInstance(full['expires_at'], float)

    def test_items_rejects_bad_ids(self):
        for bad in ('../x', 'a' * 33, hexid(1) + ',', ','.join(hexid(i) for i in range(51))):
            self.assertEqual(self.client.get('/live/inbox/items', params={'ids': bad}).status_code, 400, bad)

    def test_review_keep_twice_is_idempotent(self):
        cid = self.clip(1)
        self.assertEqual(self.review(cid, 'kept').status_code, 200)
        r = self.review(cid, 'kept')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['review'], 'kept')
        self.assertEqual(len(self.feedback()), 1)
        self.assertEqual(self.feedback()[0]['rating'], 5)
        self.assertEqual(len((self.data / 'live_feedback.jsonl').read_text().splitlines()), 1)

    def test_review_discarded_to_kept_is_409(self):
        cid = self.clip(1)
        self.assertEqual(self.review(cid, 'discarded').status_code, 200)
        r = self.review(cid, 'kept')
        self.assertEqual((r.status_code, r.json()['detail']), (409, 'Este clip ya está descartado.'))

    def test_review_kept_to_new_is_409(self):
        cid = self.clip(1)
        self.review(cid, 'kept')
        for state in ('new', 'discarded'):
            r = self.review(cid, state)
            self.assertEqual((r.status_code, r.json()['detail']), (409, 'Este clip ya está guardado.'))
        self.assertEqual(self.store.clip(cid)['review'], 'kept')

    def test_review_after_undo_window_is_409(self):
        cid = self.clip(1, review='discarded', at=self.now - live_store.UNDO_WINDOW - 5)
        r = self.review(cid, 'new')
        self.assertEqual((r.status_code, r.json()['detail']), (409, 'Este clip ya se borró.'))

    def test_review_of_clip_with_gone_files_is_404(self):
        for n, kw in enumerate(({'files': False}, {'record': False}, {'finish': False}), 1):
            r = self.review(self.clip(n, **kw), 'kept')
            self.assertEqual((r.status_code, r.json()['detail']), (404, 'Este clip ya no existe.'), kw)

    def test_review_unknown_clip_is_404(self):
        r = self.review(hexid(99), 'kept')
        self.assertEqual((r.status_code, r.json()['detail']), (404, 'Este clip ya no existe.'))
        self.assertEqual(self.client.post('/live/inbox/zz/review', json={'review': 'kept'}).status_code, 404)

    def test_review_rejects_unknown_state(self):
        self.assertEqual(self.review(self.clip(1), 'maybe').status_code, 400)

    def test_undo_writes_withdrawal(self):
        cid = self.clip(1)
        self.assertEqual(self.review(cid, 'discarded').status_code, 200)
        self.assertEqual([r['rating'] for r in self.feedback()], [1])
        j = self.review(cid, 'new').json()
        self.assertEqual((j['review'], j['discarded_at']), ('new', None))
        self.assertEqual(self.feedback(), [])
        rows = [json.loads(line) for line in (self.data / 'live_feedback.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1]['withdrawn'])
        self.assertFalse((self.data / 'feedback.jsonl').exists())

    def test_learning_failure_does_not_fail_the_review(self):
        cid = self.clip(1, features={'words': 5.0})      # outside 0..1: the feedback file refuses it
        self.assertEqual(self.review(cid, 'kept').status_code, 200)
        self.assertEqual(self.store.clip(cid)['review'], 'kept')
        self.log_error.assert_called_once()
        self.assertIn('Invalid moment scoring features', self.log_error.call_args[0][1])
        self.assertFalse((self.data / 'live_feedback.jsonl').exists())

    def test_review_that_loses_its_files_meanwhile_still_answers(self):
        cid = self.clip(1)
        real = self.store.change_review

        def vanish(*a, **kw):
            out = real(*a, **kw)
            (self.data / (cid + '.mp4')).unlink()
            return out
        with patch.object(self.store, 'change_review', vanish):
            r = self.review(cid, 'kept')
        self.assertEqual((r.status_code, r.json()), (200, {'id': cid, 'exists': False}))

    def test_discarded_item_carries_its_delete_time(self):
        cid = self.clip(1)
        j = self.review(cid, 'discarded').json()
        self.assertAlmostEqual(j['delete_at'], j['discarded_at'] + live_store.UNDO_WINDOW)
        self.assertIsNone(j['expires_at'])

    def test_kept_tab_is_today_only(self):
        today = self.clip(1, review='kept', at=midnight() + 5)
        old = self.clip(2, review='kept', at=midnight() - 3600)
        j = self.inbox(tab='kept')
        self.assertEqual(j['ids'], [today])
        self.assertEqual((j['counts']['kept_today'], j['counts']['reviewed_today']), (1, 1))
        self.assertIsNotNone(old)

    def test_discarded_tab_lists_the_undo_window_newest_first(self):
        a = self.clip(1, review='discarded', at=self.now - 100)
        b = self.clip(2, review='discarded', at=self.now - 50)
        self.clip(3, review='discarded', at=self.now - live_store.UNDO_WINDOW - 1)
        self.assertEqual(self.inbox(tab='discarded')['ids'], [b, a])

    def test_reviewed_today_survives_deletion(self):
        cid = self.clip(1, review='discarded', at=midnight() + 5)
        self.store.mark_deleted(cid)
        self.assertEqual(self.inbox()['counts']['reviewed_today'], 1)

    def test_batch_discard_reports_each(self):
        good = self.clip(1)
        kept = self.clip(2, review='kept')
        unknown = hexid(77)
        j = self.client.post('/live/inbox/discard', json={'ids': [good, kept, unknown]}).json()
        self.assertEqual(j['done'], [good])
        self.assertEqual({f['id']: f['reason'] for f in j['failed']}, {kept: 'Este clip ya está guardado.', unknown: 'Este clip ya no existe.'})
        self.assertEqual(self.store.clip(good)['review'], 'discarded')
        self.assertEqual(self.client.post('/live/inbox/discard', json={'ids': ['../x']}).status_code, 400)
        self.assertEqual(self.client.post('/live/inbox/discard', json={'ids': [hexid(i) for i in range(501)]}).status_code, 400)

    def test_library_hides_live_clips_not_kept(self):
        new = self.clip(1)
        kept = self.clip(2, review='kept')
        gone = self.clip(4, review='discarded')
        vod = hexid(3)
        (self.data / (vod + '.json')).write_text(json.dumps({'settings': {'title': 'vod'}, 'result': {'status': 'done', 'meta': {}}}), encoding='utf-8')
        (self.data / (vod + '.mp4')).write_bytes(b'0' * 20000)
        ids = {r['id'] for r in self.client.get('/library').json()}
        self.assertNotIn(new, ids)
        self.assertNotIn(gone, ids)
        self.assertEqual(ids, {kept, vod})

    def test_library_marks_live_clips_so_the_page_skips_their_stars(self):
        kept = self.clip(2, review='kept')
        vod = hexid(3)
        (self.data / (vod + '.json')).write_text(json.dumps({'settings': {'title': 'vod', 'features': {'words': .5}}, 'result': {'status': 'done', 'meta': {}}}), encoding='utf-8')
        (self.data / (vod + '.mp4')).write_bytes(b'0' * 20000)
        flags = {r['id']: r['live'] for r in self.client.get('/library').json()}
        self.assertEqual(flags, {kept: True, vod: False})
        with patch.object(self.A, 'STORE', None), patch.object(self.A, 'STORE_TRIED', True):      # no store: nothing is a live clip, and nothing breaks
            self.assertEqual({r['id']: r['live'] for r in self.client.get('/library').json()}, {kept: False, vod: False})

    def test_inbox_without_store_is_503(self):
        with patch.object(self.A, 'STORE', None), patch.object(self.A, 'STORE_TRIED', True):
            for r in (self.client.get('/live/inbox'), self.client.get('/live/inbox/items', params={'ids': hexid(1)}), self.review(hexid(1), 'kept'),
                      self.client.post('/live/inbox/discard', json={'ids': []})):
                self.assertEqual((r.status_code, r.json()['detail']), (503, 'La Bandeja no está disponible: la base de clips no abrió.'))
            self.assertEqual(self.client.get('/library').status_code, 200)

    def test_inbox_routes_are_not_shadowed_by_session_route(self):
        r = self.client.get('/live/inbox')
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('Live session not found', r.text)

    def test_phone_page_is_404_until_the_file_exists(self):
        page = ROOT / 'bandeja-phone.html'
        self.assertEqual(self.client.get('/m/bandeja').status_code, 200 if page.exists() else 404)


if __name__ == '__main__':
    unittest.main()

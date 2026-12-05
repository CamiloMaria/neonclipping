"""The review inbox routes: the queue of new live clips, keep and discard with undo, and the phone page.
Everything the routes need from the app arrives in `ctx`; this module never imports the app."""
import json
import time

from fastapi import HTTPException
from fastapi.responses import FileResponse

import learn
import live_store
import report
import storage

TABS = ('new', 'kept', 'discarded')
NO_STORE = 'La Bandeja no está disponible: la base de clips no abrió.'
GONE = 'Este clip ya no existe.'
DELETED = 'Este clip ya se borró.'
KEPT = 'Este clip ya está guardado.'
DISCARDED = 'Este clip ya está descartado.'
MAX_ITEMS, MAX_BATCH = 50, 500
LIVE_WEIGHTS = 'live_'     # the learning files of live clips, apart from the ones of VOD clips


def midnight(now):
    lt = time.localtime(now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def refusal(was, review, row, now):
    """The Spanish reason a review change is refused, or None when it is allowed."""
    if was == review:
        return None
    if was == 'kept':
        return KEPT
    if was == 'discarded':
        return DISCARDED if review == 'kept' else DELETED if now - row['discarded_at'] >= live_store.UNDO_WINDOW else None
    return None


def register(app, ctx):
    def store_or_503():
        store = ctx.store()
        if store is None:
            raise HTTPException(503, NO_STORE)
        return store

    def record_of(clip_id):
        try:
            record = json.loads((ctx.data / (clip_id + '.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) and isinstance(record.get('settings'), dict) else None

    def listed(row, record):
        """A clip the inbox can show: finished in the store, with its record and video on disk."""
        return (row is not None and row['status'] == 'done' and record is not None
                and (ctx.data / (row['id'] + '.mp4')).exists())

    def item(row, since):
        clip_id = row['id'] if row else None
        record = record_of(clip_id) if row else None
        if not listed(row, record):
            return None
        settings = record['settings']
        meta = (record.get('result') or {}).get('meta') or {}
        discarded = row['review'] == 'discarded'
        return {'id': clip_id, 'exists': True, 'review': row['review'], 'category': row['category'], 'origin': row['origin'],
                'created_at': row['created_at'], 'duration': meta.get('duration') if isinstance(meta, dict) else None,
                'title': settings.get('title') or '', 'description': settings.get('description') or '',
                'hashtags': settings.get('hashtags') or [], 'post_text': settings.get('post_caption') or ctx.post_text(settings),
                'key_line': row['key_line'], 'provisional': bool(row['provisional']), 'judge_error': row['judge_error'],
                'discarded_at': row['discarded_at'],
                'delete_at': row['discarded_at'] + live_store.UNDO_WINDOW if discarded and row['discarded_at'] is not None else None,
                'expires_at': live_store.expires_at(row, since) if row['review'] == 'new' and live_store.CLIP_EXPIRY else None,
                'reviewed_at': row['reviewed_at']}

    def expiry_since(store, now):
        """When expiry began, read without writing it (the janitor writes it once); `now` until then."""
        try:
            return float(store.get_setting(live_store.EXPIRY_SINCE))
        except (TypeError, ValueError):
            return now

    def score(clip_id, weights):
        record = record_of(clip_id)
        try:
            return learn.score(record['settings']['features'], weights)
        except (TypeError, KeyError, ValueError, AttributeError):
            return 0.0

    def next_pass(sessions):
        for s in sessions:
            if (getattr(s, 'state', None) or {}).get('status') != 'recording':
                continue
            moments = (getattr(s, 'state', None) or {}).get('moments')
            value = moments.get('next_pass') if isinstance(moments, dict) else None
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 1e9:
                return value
        return None

    @app.get('/live/inbox')
    def inbox(tab: str = 'new', category: str = '', expiring: str = '0'):
        if tab not in TABS or expiring not in ('0', '1') or category not in ('', 'none', *live_store.CATEGORIES):
            raise HTTPException(400, 'Filtro no válido.')
        store = store_or_503()
        now = time.time()
        today = midnight(now)
        since = expiry_since(store, now)
        rows = store.clips()
        done = [r for r in rows if r['status'] == 'done']
        fresh = [r for r in done if r['review'] == 'new' and not r['superseded']]
        soon = lambda r: live_store.CLIP_EXPIRY and live_store.expires_at(r, since) <= now + 86400      # noqa: E731
        cats = {c: sum(r['category'] == c for r in fresh) for c in live_store.CATEGORIES}
        cats['none'] = sum(r['category'] is None for r in fresh)
        if tab == 'new':
            chosen = [r for r in fresh if (not category or (r['category'] is None if category == 'none' else r['category'] == category))
                      and (expiring == '0' or soon(r))]
            weights = learn.load_weights(ctx.data, LIVE_WEIGHTS)
            chosen.sort(key=lambda r: (-score(r['id'], weights), -r['created_at']))
        elif tab == 'kept':
            chosen = sorted((r for r in done if r['review'] == 'kept' and (r['reviewed_at'] or 0) >= today), key=lambda r: -r['reviewed_at'])
        else:
            chosen = sorted((r for r in done if r['review'] == 'discarded' and now - (r['discarded_at'] or 0) < live_store.UNDO_WINDOW),
                            key=lambda r: -r['discarded_at'])
        return {'ids': [r['id'] for r in chosen],
                'counts': {'new': len(fresh), 'in_filter': len(chosen), 'categories': cats,
                           'reviewed_today': sum(r['reviewed_at'] is not None and r['reviewed_at'] >= today for r in rows),
                           'kept_today': sum(r['review'] == 'kept' and (r['reviewed_at'] or 0) >= today for r in done),
                           'expiring': sum(soon(r) for r in fresh)},
                'next_pass': next_pass(ctx.sessions()), 'now': now}

    @app.get('/live/inbox/items')
    def inbox_items(ids: str = ''):
        parts = ids.split(',') if ids else []
        if len(parts) > MAX_ITEMS or not all(storage.HEX.match(i) for i in parts):
            raise HTTPException(400, 'Lista de clips no válida.')
        store = store_or_503()
        since = expiry_since(store, time.time())
        return {'items': [item(store.clip(i), since) or {'id': i, 'exists': False} for i in parts]}

    def change(store, clip_id, review):
        """Move one clip to a review state, with its learning side effect; raises the HTTP refusal."""
        row = store.clip(clip_id) if storage.HEX.match(clip_id) else None
        if not listed(row, record_of(clip_id) if row else None):
            raise HTTPException(404, GONE)
        why = refusal(row['review'], review, row, time.time())
        if why:
            raise HTTPException(409, why)
        try:
            was, after = store.change_review(clip_id, review)
        except ValueError:      # decided by another request meanwhile
            now_row = store.clip(clip_id)
            raise HTTPException(409, refusal(now_row['review'], review, now_row, time.time()) or GONE)
        if was != after['review']:
            try:
                if review == 'new':
                    learn.withdraw(ctx.data, clip_id, LIVE_WEIGHTS)
                else:
                    learn.record(ctx.data, clip_id, 5 if review == 'kept' else 1, record_of(clip_id)['settings'].get('features'),
                                 prefix=LIVE_WEIGHTS)
            except Exception as e:      # noqa: BLE001 - the learning files never decide the review
                report.log_error('live inbox', f'could not record the review of {clip_id}: {e}')
        return item(after, expiry_since(store, time.time())) or {'id': clip_id, 'exists': False}

    @app.post('/live/inbox/discard')
    def inbox_discard(b: dict):
        ids = b.get('ids')
        if not isinstance(ids, list) or len(ids) > MAX_BATCH or not all(isinstance(i, str) and storage.HEX.match(i) for i in ids):
            raise HTTPException(400, 'Lista de clips no válida.')
        store = store_or_503()
        done, failed = [], []
        for i in dict.fromkeys(ids):
            try:
                change(store, i, 'discarded')
                done.append(i)
            except HTTPException as e:
                failed.append({'id': i, 'reason': e.detail})
        return {'done': done, 'failed': failed}

    @app.post('/live/inbox/{id}/review')
    def inbox_review(id: str, b: dict):
        if b.get('review') not in live_store.REVIEWS:
            raise HTTPException(400, 'Estado no válido.')
        return change(store_or_503(), id, b['review'])

    @app.get('/m/bandeja')
    def phone_page():
        page = ctx.root / 'bandeja-phone.html'
        if not page.exists():
            raise HTTPException(404)
        return FileResponse(page, media_type='text/html')

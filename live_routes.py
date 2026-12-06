"""The review inbox routes: the queue of new live clips, keep and discard with undo, and the phone page.
Everything the routes need from the app arrives in `ctx`; this module never imports the app."""
import json
import os
import threading
import time

from fastapi import HTTPException
from fastapi.responses import FileResponse

import learn
import live_moments
import live_session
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
CAPPED = 'Llegaste al tope diario de IA; el texto anterior se queda.'
NOT_REGENERATED = 'No se pudo regenerar: '
REASONS = {'cap': 'llegaste al tope diario de IA', 'no model': 'no hay un modelo de IA configurado', 'short': 'el clip casi no tiene texto'}
UNKNOWN_REASON = 'el modelo de IA no respondió bien'
MAX_KEYWORDS, MAX_KEYWORD, MAX_CAP, MAX_INSTRUCTION, MAX_EXAMPLES, MAX_EXAMPLE = 50, 40, 100000, 500, 3, 600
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


def style_of(raw):
    """The saved post style as `{on, instruction, examples}`; anything unreadable is off and empty."""
    try:
        value = json.loads(raw or 'null')
    except (TypeError, ValueError):
        value = None
    value = value if isinstance(value, dict) else {}
    instruction, examples = value.get('instruction'), value.get('examples')
    return {'on': value.get('on') is True, 'instruction': instruction if isinstance(instruction, str) else '',
            'examples': [e for e in examples if isinstance(e, str)] if isinstance(examples, list) else []}


def saved_style(raw):
    """What the judge gets: the instruction and examples when the style is on, else None."""
    style = style_of(raw)
    return {k: style[k] for k in ('instruction', 'examples')} if style['on'] else None


def invalid(field, why):
    return HTTPException(400, f'{field}: {why}')


def storable(text):
    """False for a string the store cannot encode: a lone surrogate (a half emoji) survives JSON parsing but not UTF-8."""
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


UNSTORABLE = 'hay caracteres que no se pueden guardar.'


def valid_settings(b, current_style, models):
    """The `{setting key: stored value}` a settings body asks for, or the first 400 it earns; nothing is written here."""
    writes = {}
    if 'language' in b:
        try:
            live_session.live_language(b['language'])
        except ValueError:
            raise invalid('Idioma', 'elige Automático o un idioma de la lista.') from None
        writes['live_language_default'] = b['language'] or 'es'
    for key, setting, field in (('wholepass', 'live_wholepass', 'Pasada completa'), ('transcript', 'live_transcript', 'Transcripción continua')):
        if key in b:
            if not isinstance(b[key], bool):
                raise invalid(field, 'debe ser sí o no.')
            writes[setting] = 'on' if b[key] else 'off'
    if 'keywords' in b:
        words = b['keywords']
        if not isinstance(words, list) or len(words) > MAX_KEYWORDS or not all(isinstance(w, str) and 1 <= len(w.strip()) <= MAX_KEYWORD for w in words):
            raise invalid('Palabras clave', f'máximo {MAX_KEYWORDS}, de 1 a {MAX_KEYWORD} caracteres cada una.')
        if not all(storable(w) for w in words):
            raise invalid('Palabras clave', UNSTORABLE)
        seen, unique = set(), []
        for w in (w.strip() for w in words):
            if w.casefold() not in seen:      # the first spelling stays
                seen.add(w.casefold())
                unique.append(w)
        writes['live_keywords'] = json.dumps(unique, ensure_ascii=False)
    if 'ai_daily_cap' in b:
        cap = b['ai_daily_cap']
        if not isinstance(cap, int) or isinstance(cap, bool) or not 0 <= cap <= MAX_CAP:
            raise invalid('Tope diario de IA', f'un número entero de 0 a {MAX_CAP} (0 lo apaga).')
        writes['ai_daily_cap'] = str(cap)
    if 'model' in b:
        if b['model'] not in models:
            raise invalid('Modelo', 'elige uno de la lista.')
        writes['live_model'] = '' if b['model'] == 'default' else b['model']
    if 'post_style' in b:
        given = b['post_style']
        if not isinstance(given, dict):
            raise invalid('Estilo del post', 'debe ser un objeto.')
        style = dict(current_style)
        if 'on' in given:
            if not isinstance(given['on'], bool):
                raise invalid('Estilo del post', 'activado debe ser sí o no.')
            style['on'] = given['on']
        if 'instruction' in given:
            if not isinstance(given['instruction'], str) or len(given['instruction'].strip()) > MAX_INSTRUCTION:
                raise invalid('Instrucción del estilo', f'texto de hasta {MAX_INSTRUCTION} caracteres.')
            if not storable(given['instruction']):
                raise invalid('Instrucción del estilo', UNSTORABLE)
            style['instruction'] = given['instruction'].strip()
        if 'examples' in given:
            examples = given['examples']
            if not isinstance(examples, list) or not all(isinstance(e, str) for e in examples):
                raise invalid('Ejemplos del estilo', 'deben ser una lista de textos.')
            if not all(storable(e) for e in examples):
                raise invalid('Ejemplos del estilo', UNSTORABLE)
            examples = [e.strip() for e in examples if e.strip()]
            if len(examples) > MAX_EXAMPLES or any(len(e) > MAX_EXAMPLE for e in examples):
                raise invalid('Ejemplos del estilo', f'hasta {MAX_EXAMPLES}, de {MAX_EXAMPLE} caracteres cada uno.')
            style['examples'] = examples
        writes['post_style'] = json.dumps(style, ensure_ascii=False)
    return writes


def register(app, ctx):
    features = {}      # clip id -> (record file stamp, parsed features), so the polled inbox does not re-read every record
    regenerating = threading.Lock()      # one regeneration at a time: the cap check, the model call and the writes are one step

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

    def features_of(clip_id):
        """The clip's learning features, parsed again only when its record file changed."""
        try:
            stat = (ctx.data / (clip_id + '.json')).stat()
        except OSError:
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        hit = features.get(clip_id)
        if hit is None or hit[0] != key:
            record = record_of(clip_id)
            hit = features[clip_id] = (key, record['settings'].get('features') if record else None)
        return hit[1]

    def score(clip_id, weights):
        try:
            return learn.score(features_of(clip_id), weights)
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
        waiting = {r['id'] for r in fresh}
        for gone in [k for k in list(features) if k not in waiting]:      # only clips still waiting are scored
            features.pop(gone, None)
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

    def settings_view(store):
        def read(key, default=None):
            value = store.get_setting(key)
            return default if value is None else value

        def json_of(key, kind):
            try:
                value = json.loads(read(key, 'null'))
            except (TypeError, ValueError):
                value = None
            return value if isinstance(value, kind) else None
        language = read('live_language_default') or 'es'
        try:
            live_session.live_language(language)
        except ValueError:
            language = 'es'
        try:
            cap = max(0, int(read('ai_daily_cap', 0) or 0))
        except ValueError:
            cap = 0
        keywords = json_of('live_keywords', list)
        model = read('live_model') or 'default'
        speed = {m: r for m, r in ((m, json_of('speed_test:' + m, dict)) for m in ctx.speed_models) if r is not None}
        return {'language': language, 'wholepass': read('live_wholepass') != 'off', 'transcript': read('live_transcript') != 'off',
                'keywords': [str(k) for k in keywords] if keywords is not None else list(live_moments.DEFAULT_KEYWORDS), 'ai_daily_cap': cap,
                'model': model if model in ctx.speed_models else 'default', 'post_style': style_of(read('post_style')),
                'speed': speed, 'speed_running': bool(ctx.speed_state().get('running'))}

    @app.get('/live/settings')
    def settings_get():
        return settings_view(store_or_503())

    @app.post('/live/settings')
    def settings_set(b: dict):
        store = store_or_503()
        writes = valid_settings(b, style_of(store.get_setting('post_style')), ctx.speed_models)
        for key, value in writes.items():
            store.set_setting(key, value)
        return settings_view(store)

    @app.post('/live/inbox/{id}/regenerate')
    def inbox_regenerate(id: str, b: dict):
        store = store_or_503()
        with regenerating:
            row = store.clip(id) if storage.HEX.match(id) else None
            record = record_of(id) if row else None
            if not listed(row, record):
                raise HTTPException(404, GONE)
            allowed = ctx.ai_allowed()
            if not allowed:
                raise HTTPException(429, CAPPED)
            settings = record['settings']
            text = ' '.join(str(w.get('text', '')) for w in settings.get('words') or [] if isinstance(w, dict))
            judged = ctx.judge(text, settings.get('language'), row['key_line'] or '', allowed=allowed, style=saved_style(store.get_setting('post_style')))
            if judged['provisional']:
                raise HTTPException(502, NOT_REGENERATED + REASONS.get(judged['error'], UNKNOWN_REASON))
            row, record = store.clip(id), record_of(id)      # the model took seconds: the clip may have been deleted meanwhile
            if not listed(row, record):
                raise HTTPException(404, GONE)
            language = settings.get('language')
            fresh = {'title': ctx.normalize_text(judged['title'], language), 'description': ctx.normalize_text(judged['description'], language),
                     'hashtags': [ctx.normalize_text(t, language) for t in judged['hashtags']]}
            record['settings'] = {**record['settings'], **fresh, 'post_caption': ctx.post_text(fresh)}
            path = ctx.data / (id + '.json')
            tmp = path.with_name(path.name + '.tmp')
            try:
                tmp.write_text(json.dumps(record, indent=2), encoding='utf-8')
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            store.set_clip_text(id, category=judged['category'] if row['category'] is None else None, provisional=False, judge_error='')
            return item(store.clip(id), expiry_since(store, time.time()))

    @app.get('/m/bandeja')
    def phone_page():
        page = ctx.root / 'bandeja-phone.html'
        if not page.exists():
            raise HTTPException(404)
        return FileResponse(page, media_type='text/html')

"""Local conversation memory shared by the console, scraper and extension."""
import csv
import io
import json
import secrets
import sqlite3
import time
import hashlib
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
from flask import jsonify, request, Response

ROOT = Path(__file__).resolve().parent / 'data'
ROOT.mkdir(exist_ok=True)
DB = ROOT / 'memory.sqlite3'

@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=20)
    db.execute('CREATE TABLE IF NOT EXISTS contacts (url TEXT PRIMARY KEY, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)')
    try:
        with db:
            yield db
    finally:
        db.close()

def valid_url(url):
    p = urlparse(url)
    return p.scheme == 'https' and p.hostname in ('linkedin.com', 'www.linkedin.com') and p.path.startswith(('/in/', '/messaging/'))

def all_contacts():
    with connect() as db:
        return [json.loads(r[0]) for r in db.execute('SELECT data FROM contacts')]

def update(url, values, observation=False):
    if not valid_url(url):
        raise ValueError('Use a LinkedIn profile or conversation URL.')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data FROM contacts WHERE url=?', (url,)).fetchone()
        c = json.loads(row[0]) if row else dict(url=url, name='', status='new', messages=[], due=0)
        old_status = c['status']
        if observation and values.get('profile_url') and valid_url(values['profile_url']):
            c['profile_url'] = values['profile_url']
        if observation:
            if not c.get('manual_name'):
                c['name'] = values.get('name') or c['name']
            incoming_messages = values.get('messages', [])
            # Incremental snapshots supplement history instead of erasing older messages.
            merged = {}
            for m in c.get('messages', []) + incoming_messages:
                key = ('id', m['id']) if m.get('id') else ('body', m.get('sender', ''), m.get('text', ''), m.get('date', ''))
                merged[key] = m
            messages = list(merged.values())
            digest = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
            if messages and c.get('digest') != digest:
                c['digest'] = digest
                c['summary_pending'] = True
            if messages:
                c['messages'] = messages
                incoming = [m for m in messages if m.get('direction') == 'inbound']
                if incoming:
                    c['status'] = 'replied'
                    if any(any(x in m.get('text', '').casefold() for x in ('stop messaging', 'do not contact', "don't contact", 'not interested', 'unsubscribe', 'remove me')) for m in incoming):
                        c['status'] = 'dnc'
                elif all(m.get('direction') == 'outbound' for m in messages):
                    c['status'] = 'no_reply'
                    c['due'] = c.get('due') or time.time() + 3 * 86400
                else:
                    c['status'] = 'needs_check'
            if incoming_messages:
                c['checked'] = time.time()
            if not c.get('summary') and messages:
                c['summary'] = 'Latest captured message: ' + messages[-1].get('text', '')[:220]
            if old_status in ('dnc', 'replied'):
                c['status'] = 'dnc' if old_status == 'dnc' else c['status'] if c['status'] == 'dnc' else 'replied'
        else:
            c.update({k: v for k, v in values.items() if k in ('name', 'due', 'summary', 'action')})
            if 'name' in values:
                c['manual_name'] = True
            if values.get('status') in ('dnc', 'replied', 'no_reply', 'new'):
                c['status'] = values['status']
        c['updated'] = time.time()
        db.execute('INSERT OR REPLACE INTO contacts VALUES (?,?)', (url, json.dumps(c)))
        return c

def identity(url):
    if not url:
        return ''
    p = urlparse(url)
    query = parse_qs(p.query)
    recipient = (query.get('recipient') or query.get('profileUrn') or [''])[0]
    if recipient:
        return 'recipient:' + unquote(recipient).split(':')[-1]
    return p.path.rstrip('/').casefold()


def blocked(url):
    contacts = all_contacts()
    identifiers = {identity(url)}
    # Bridge compose links, thread links and profile links observed in the same header.
    for _ in range(3):
        for c in contacts:
            aliases = {identity(c.get(k)) for k in ('url', 'profile_url', 'previous_url')} - {''}
            if aliases & identifiers:
                identifiers |= aliases
    return any(c['status'] in ('dnc', 'replied', 'needs_check') and
               identifiers & {identity(c.get(k)) for k in ('url', 'profile_url', 'previous_url')}
               for c in contacts)


def observe(url, name, messages, profile_url=None):
    normalized = []
    for m in messages:
        direction = m.get('direction')
        if not direction:
            direction = 'inbound' if m.get('sender', '').casefold().strip() == name.casefold().strip() else 'outbound' if m.get('sender', '').strip() else 'unknown'
        normalized.append(dict(m, direction=direction))
    return update(url, dict(name=name, messages=normalized, profile_url=profile_url), True)


def remember(url, name):
    with connect() as db:
        row = db.execute('SELECT data FROM contacts WHERE url=?', (url,)).fetchone()
    if not row:
        return update(url, {'name': name})
    return json.loads(row[0])


def mark_sent(url):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data FROM contacts WHERE url=?', (url,)).fetchone()
        if row:
            c = json.loads(row[0])
            c['last_sent'] = time.time()
            c['due'] = time.time() + 3 * 86400
            if c['status'] not in ('replied', 'dnc'):
                c['status'] = 'no_reply'
            db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(c), url))

def attach(app, summarize):
    summary_lock = threading.Lock()
    def summarize_pending():
        if not summary_lock.acquire(blocking=False):
            return
        try:
            pending = [c for c in all_contacts() if c.get('summary_pending') and c.get('summary_retry_at', 0) <= time.time()]
            for c in pending[:8]:
                # Persist a cooldown before a network call so unavailable Gemini keys do not spin.
                with connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    row = db.execute('SELECT data FROM contacts WHERE url=?', (c['url'],)).fetchone()
                    if not row:
                        continue
                    latest = json.loads(row[0])
                    latest['summary_retry_at'] = time.time() + 300
                    db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(latest), c['url']))
                try:
                    note = summarize(c['name'], c['messages'])
                except Exception:
                    note = None
                if note:
                    with connect() as db:
                        db.execute('BEGIN IMMEDIATE')
                        row = db.execute('SELECT data FROM contacts WHERE url=?', (c['url'],)).fetchone()
                        if not row:
                            continue
                        current = json.loads(row[0])
                        if current.get('digest') == c.get('digest'):
                            current.update(summary=note.get('summary', ''), action=note.get('suggested_action', ''), summary_pending=False)
                            db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(current), c['url']))
        finally:
            summary_lock.release()

    with connect() as db:
        db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)', ('token', secrets.token_urlsafe(32)))

    @app.before_request
    def memory_security():
        if not request.path.startswith('/api/memory'):
            return
        origin = request.headers.get('Origin', '')
        extension = origin.startswith('chrome-extension://')
        if origin and not extension and origin not in ('http://127.0.0.1:5001', 'http://localhost:5001'):
            return jsonify(error='Origin rejected'), 403
        if (extension or request.path == '/api/memory/sync') and request.method != 'OPTIONS':
            with connect() as db:
                token = db.execute("SELECT value FROM settings WHERE key='token'").fetchone()[0]
            if not secrets.compare_digest(request.headers.get('X-Sidekick-Token', ''), token):
                return jsonify(error='Pair extension in Dashboard'), 401

    @app.after_request
    def cors(response):
        origin = request.headers.get('Origin', '')
        if request.path.startswith('/api/memory') and origin.startswith('chrome-extension://'):
            response.headers['Access-Control-Allow-Origin'] = origin
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type, X-Sidekick-Token'
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
        return response

    @app.get('/api/memory')
    def listing():
        with connect() as db:
            status = db.execute("SELECT value FROM settings WHERE key='monitor'").fetchone()
        return jsonify(contacts=all_contacts(), monitor=json.loads(status[0]) if status else {'status': 'Not paired'})

    @app.get('/api/memory/pair')
    def pairing():
        if request.headers.get('Origin', '').startswith('chrome-extension://'):
            return jsonify(error='Use the local dashboard'), 403
        with connect() as db:
            return jsonify(token=db.execute("SELECT value FROM settings WHERE key='token'").fetchone()[0])

    @app.post('/api/memory/contact')
    def edit():
        data = request.get_json()
        try:
            if data.get('new_url'):
                if not valid_url(data['new_url']):
                    raise ValueError('Use a LinkedIn URL.')
                with connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    row = db.execute('SELECT data FROM contacts WHERE url=?', (data['url'],)).fetchone()
                    if not row:
                        raise ValueError('Contact missing')
                    if db.execute('SELECT 1 FROM contacts WHERE url=?', (data['new_url'],)).fetchone():
                        raise ValueError('That URL already belongs to a saved contact.')
                    c = json.loads(row[0])
                    c['previous_url'] = data['url']
                    c['url'] = data['new_url']
                    db.execute('DELETE FROM contacts WHERE url=?', (data['url'],))
                    db.execute('INSERT INTO contacts VALUES (?,?)', (c['url'], json.dumps(c)))
                return jsonify(c)
            return jsonify(update(data['url'], data))
        except (ValueError, KeyError) as e:
            return jsonify(error=str(e)), 400

    @app.post('/api/memory/command')
    def monitor_command():
        action = request.get_json().get('action')
        if action not in ('rescan', 'pause'):
            return jsonify(error='Unsupported monitor command'), 400
        command = {'id': secrets.token_urlsafe(16), 'action': action, 'created': time.time()}
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # A more recent explicit control supersedes older queued controls.
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('commands', json.dumps([command])))
        return jsonify(status='queued', id=command['id'])

    @app.post('/api/memory/sync')
    def sync():
        data = request.get_json()
        accepted = []
        for item in data.get('items', [])[:100]:
            try:
                observe(item['url'], item.get('name', ''), item.get('messages', []), item.get('profile_url'))
                if item.get('manual_name'):
                    update(item['url'], {'name': item.get('name', '')})
                accepted.append(item['id'])
            except (ValueError, KeyError):
                continue
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('monitor', json.dumps(dict(data.get('monitor', {}), synced=time.time()))))
            row = db.execute("SELECT value FROM settings WHERE key='commands'").fetchone()
            acknowledged = set(data.get('command_acks', []))
            commands = [c for c in (json.loads(row[0]) if row else []) if c['id'] not in acknowledged and time.time() - c['created'] < 3600]
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('commands', json.dumps(commands)))
        threading.Thread(target=summarize_pending, daemon=True).start()
        return jsonify(accepted=accepted, commands=commands)

    @app.post('/api/memory/summarize')
    def summary():
        url = request.get_json()['url']
        c = next((c for c in all_contacts() if c['url'] == url), None)
        if not c:
            return jsonify(error='Contact missing'), 404
        note = summarize(c['name'], c['messages'])
        if not note:
            return jsonify(error='Summary unavailable; check Gemini configuration'), 503
        return jsonify(update(url, dict(summary=note.get('summary', ''), action=note.get('suggested_action', ''))))

    @app.post('/api/memory/targets')
    def targets():
        rows = request.get_json().get('rows', [])
        for row in rows:
            if valid_url(row.get('url', '')):
                remember(row['url'], row.get('name', ''))
        return jsonify(saved=len(rows))

    @app.post('/api/memory/import')
    def import_sheet():
        text = request.get_json().get('csv', '')
        delimiter = '\t' if '\t' in text else ','
        parsed = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        if parsed and parsed[0] and parsed[0][0].startswith('https://'):
            headers = ['profile link', 'image link', 'first name', 'second name', 'third name', 'headline', 'connected date', 'msg link', 'status', 'sending date 1']
        else:
            headers = [h.strip().casefold() for h in parsed.pop(0)] if parsed else []
        count = 0
        for values in parsed:
            row = dict(zip(headers, values))
            url = row.get('linkedin url') or row.get('msg link') or row.get('profile link')
            if not url or not valid_url(url):
                continue
            name = row.get('name') or ' '.join(row.get(k, '') for k in ('first name', 'second name', 'third name')).strip()
            c = remember(url, name)
            if row.get('profile link'):
                with connect() as db:
                    c['profile_url'] = row['profile link']
                    db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(c), url))
            status = (row.get('status') or '').casefold()
            # Imports may add protection; they never clear previously observed replies or opt-outs.
            if status in ('dnc', 'do not contact', 'unsubscribed'):
                update(url, {'status': 'dnc'})
            elif c['status'] not in ('dnc', 'replied', 'needs_check') and status in ('sent', 'no_reply'):
                update(url, {'status': 'no_reply', 'due': c.get('due') or time.time()})
            count += 1
        return jsonify(imported=count)

    @app.get('/api/memory/export')
    def export():
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['Name', 'LinkedIn URL', 'Status', 'Next follow-up', 'Summary', 'Next step'])
        for c in all_contacts():
            values = [c.get(k, '') for k in ('name', 'url', 'status', 'due', 'summary', 'action')]
            writer.writerow(["'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@')) else v for v in values])
        return Response(out.getvalue(), mimetype='text/csv', headers={'Content-Disposition': 'attachment; filename=followups.csv'})

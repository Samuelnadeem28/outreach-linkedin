"""Separate LinkedIn identities (profiles) with isolated workspaces.

Each profile owns its own SQLite file, pairing token, monitor state and
conversation history. Sending and scraping still run exactly as before; they
simply operate on the profile that started the run.
"""
import json
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from flask import g, has_request_context, jsonify, request

ROOT = Path(__file__).resolve().parent / 'data'
PROFILES_DIR = ROOT / 'profiles'
ARCHIVE_DIR = ROOT / 'archive'
REGISTRY = ROOT / 'profiles.json'
COOKIE = 'outreach_profile'
COOKIE_AGE = 400 * 86400

DEFAULTS = [
    dict(id='brian', name='Brian', role='Primary account', color='#237456', initials='B'),
    dict(id='samuel', name='Samuel', role='Second account', color='#31658f', initials='S'),
]

_lock = threading.RLock()
_tls = threading.local()
_busy_check = lambda: False
_cache = None


def _now():
    return time.time()


def _slug(value):
    safe = ''.join(ch for ch in str(value or '').lower() if ch.isalnum() or ch == '-').strip('-')
    return safe or secrets.token_hex(4)


def _read_registry():
    try:
        raw = json.loads(REGISTRY.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raw = None
    if isinstance(raw, dict):
        items = raw.get('profiles') or []
        legacy = False
    elif isinstance(raw, list):
        # Earlier builds stored a plain list of {id, name, token, ...}.
        items = raw
        legacy = True
    else:
        items = []
        legacy = True
    profiles = [dict(default) for default in DEFAULTS]
    seen = {p['id'] for p in profiles}
    added = False
    for item in items:
        if not isinstance(item, dict):
            continue
        pid = _slug(item.get('id'))
        if pid in seen:
            # Merge saved display metadata into the default entry.
            target = next(p for p in profiles if p['id'] == pid)
            target.update({k: item[k] for k in ('name', 'role', 'color', 'initials', 'last_used') if k in item})
            continue
        profiles.append(dict(id=pid, name=item.get('name') or pid.title(),
                             role=item.get('role') or 'LinkedIn account',
                             color=item.get('color') or '#31658f',
                             initials=item.get('initials') or (item.get('name') or pid)[:1].upper(),
                             last_used=item.get('last_used', 0)))
        seen.add(pid)
        added = True
    return profiles, legacy or added


def _write_registry(profiles):
    payload = dict(version=1, profiles=[{k: p.get(k) for k in ('id', 'name', 'role', 'color', 'initials', 'last_used')} for p in profiles])
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(payload, indent=2), encoding='utf-8')


def ensure():
    """Create folders, the registry and one database file per profile (once)."""
    global _cache
    if _cache is not None:
        return [dict(p) for p in _cache]
    with _lock:
        if _cache is not None:
            return [dict(p) for p in _cache]
        PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        items, dirty = _read_registry()
        if dirty:
            _write_registry(items)
        for item in items:
            db_path(item['id']).touch(exist_ok=True)
        _cache = items
        return [dict(p) for p in _cache]


def profiles():
    return ensure()


def profile(profile_id):
    return next((p for p in profiles() if p['id'] == profile_id), None)


def profile_ids():
    return [p['id'] for p in profiles()]


def default_id():
    return profiles()[0]['id']


def valid_profile(profile_id):
    return bool(profile_id) and any(p['id'] == profile_id for p in profiles())


def db_path(profile_id):
    return PROFILES_DIR / (_slug(profile_id) + '.sqlite3')


def archive_dir():
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    return ARCHIVE_DIR


def _explicit_id():
    requested = (request.args.get('profile') or request.headers.get('X-Profile') or '').strip()
    if requested and valid_profile(requested):
        return requested
    cookie = request.cookies.get(COOKIE, '')
    if cookie and valid_profile(cookie):
        return cookie
    return ''


def find_profile_by_token(token):
    if not token:
        return ''
    for item in profiles():
        path = db_path(item['id'])
        try:
            with closing(sqlite3.connect(path, timeout=2)) as db:
                row = db.execute("SELECT value FROM settings WHERE key='token'").fetchone()
        except sqlite3.Error:
            continue
        if row and secrets.compare_digest(str(row[0]), str(token)):
            return item['id']
    return ''


def current_profile_id():
    if has_request_context():
        resolved = getattr(g, 'profile_id', None)
        if resolved and valid_profile(resolved):
            return resolved
        resolved = _explicit_id()
        if resolved:
            return resolved
        return default_id()
    return getattr(_tls, 'profile_id', None) or default_id()


def current_db():
    return db_path(current_profile_id())


def touch(profile_id):
    global _cache
    with _lock:
        items = ensure()
        for item in items:
            if item['id'] == profile_id:
                item['last_used'] = _now()
        _write_registry(items)
        _cache = items


def _stats(profile_id):
    path = db_path(profile_id)
    if not path.exists():
        return dict(contacts=0, due=0, replies=0)
    try:
        with closing(sqlite3.connect(path, timeout=2)) as db:
            rows = db.execute('SELECT data FROM contacts').fetchall()
    except sqlite3.Error:
        return dict(contacts=0, due=0, replies=0)
    contacts = due = replies = 0
    now = _now()
    for (raw,) in rows:
        try:
            c = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if c.get('archived'):
            continue
        contacts += 1
        messages = c.get('messages') or []
        inbound = c.get('reply_seen') or ((messages[-1].get('direction') if messages else c.get('preview_direction')) == 'inbound')
        if c.get('status') == 'replied' or inbound:
            replies += 1
        if not c.get('preview_only') and c.get('status') == 'no_reply' and not inbound and 0 < c.get('due', 0) <= now:
            due += 1
    return dict(contacts=contacts, due=due, replies=replies)


def overview():
    has_choice = False
    if has_request_context():
        cookie = request.cookies.get(COOKIE, '')
        has_choice = bool(cookie and valid_profile(cookie))
    items = []
    for item in profiles():
        entry = dict(item)
        entry.update(_stats(item['id']))
        items.append(entry)
    return dict(profiles=items, current=current_profile_id(), has_choice=has_choice)


@contextmanager
def activate(profile_id):
    previous = getattr(_tls, 'profile_id', None)
    _tls.profile_id = profile_id if valid_profile(profile_id) else previous
    try:
        yield _tls.profile_id
    finally:
        _tls.profile_id = previous


def bind(fn):
    """Capture the request profile and run a background thread inside it."""
    probe = current_profile_id()

    def wrapper(*args, **kwargs):
        with activate(probe):
            return fn(*args, **kwargs)

    return wrapper


def bind_with(profile_id, fn):
    def wrapper(*args, **kwargs):
        with activate(profile_id):
            return fn(*args, **kwargs)

    return wrapper


def set_busy_check(check):
    global _busy_check
    _busy_check = check


def _archive_entries():
    entries = []
    for path in sorted(archive_dir().glob('*.sqlite3'), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            stat = path.stat()
            with closing(sqlite3.connect(path, timeout=2)) as db:
                count = db.execute('SELECT COUNT(*) FROM contacts').fetchone()[0]
        except (OSError, sqlite3.Error):
            count = 0
            try:
                stat = path.stat()
            except OSError:
                continue
        created = datetime.fromtimestamp(stat.st_mtime)
        entries.append(dict(
            name=path.name,
            bytes=stat.st_size,
            contacts=count,
            created=stat.st_mtime,
            created_label=created.strftime('%d %b %Y · %H:%M'),
            label=_friendly_name(path.name),
        ))
    return entries


def _friendly_name(name):
    labels = {
        'shared-workspace': 'Original shared workspace',
        'workspace-reset': 'Workspace reset',
        'before-restore': 'Safety copy before restore',
    }
    stem = name.rsplit('.', 2)[0]
    for prefix, label in labels.items():
        if not stem.startswith(prefix):
            continue
        parts = [p for p in stem[len(prefix):].split('-') if p]
        stamp = ''
        date_index = next((i for i, p in enumerate(parts) if len(p) == 8 and p.isdigit()), None)
        if date_index is not None and date_index + 1 < len(parts):
            clock = parts[date_index + 1]
            if len(clock) == 6 and clock.isdigit():
                try:
                    stamp = datetime.strptime(parts[date_index] + clock, '%Y%m%d%H%M%S').strftime('%d %b %Y · %H:%M')
                except ValueError:
                    stamp = ''
                parts = parts[:date_index] + parts[date_index + 2:]
        extra = ' · ' + ' '.join(p.title() for p in parts) if parts else ''
        return label + (f' · {stamp}' if stamp else '') + extra
    return stem.replace('-', ' ').title()


def archive_workspace(profile_id=None, name=None):
    """Copy one profile database into the recycle bin and leave the profile empty."""
    profile_id = profile_id or current_profile_id()
    source = db_path(profile_id)
    if not source.exists():
        return None
    stamp = time.strftime('%Y%m%d-%H%M%S')
    target = archive_dir() / (name or f'{profile_id}-workspace-{stamp}.sqlite3')
    with closing(sqlite3.connect(source, timeout=5)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
    return target


def migrate_legacy_workspace():
    """Move the previous single shared database into the recycle bin.

    The old file is never copied into a profile, so outreach cannot see or
    message any of it until somebody explicitly restores an archive.
    """
    legacy = ROOT / 'memory.sqlite3'
    if not legacy.exists():
        return None
    stamp = time.strftime('%Y%m%d-%H%M%S')
    target = archive_dir() / f'shared-workspace-{stamp}.sqlite3'
    try:
        with closing(sqlite3.connect(legacy, timeout=5)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
        legacy.unlink()
        for suffix in ('-wal', '-shm'):
            side = Path(str(legacy) + suffix)
            if side.exists():
                side.unlink()
        return target.name
    except (OSError, sqlite3.Error):
        return None


def attach(app):
    ensure()

    @app.before_request
    def resolve_profile():
        token = request.headers.get('X-Sidekick-Token', '')
        resolved = ''
        if token and request.path.startswith('/api/memory'):
            resolved = find_profile_by_token(token)
        if not resolved:
            resolved = _explicit_id()
        g.profile_id = resolved or default_id()

    @app.get('/api/profiles')
    def profile_overview():
        return jsonify(overview())

    @app.post('/api/profiles/select')
    def select_profile():
        data = request.get_json(silent=True) or {}
        wanted = str(data.get('profile', ''))
        if not valid_profile(wanted):
            return jsonify(error='Choose a saved account.'), 404
        touch(wanted)
        response = jsonify(ok=True, current=wanted)
        response.set_cookie(COOKIE, wanted, max_age=COOKIE_AGE, samesite='Lax')
        return response

    @app.get('/api/profiles/archives')
    def archived_workspaces():
        return jsonify(archives=_archive_entries())

    @app.post('/api/profiles/restore')
    def restore_archive():
        if _busy_check():
            return jsonify(error='Stop the running outreach or scrape before restoring an archive.'), 409
        data = request.get_json(silent=True) or {}
        name = Path(str(data.get('name', ''))).name
        source = archive_dir() / name
        if not name.endswith('.sqlite3') or not source.exists() or source.parent != archive_dir():
            return jsonify(error='Choose a saved archive from the list.'), 404
        target = current_db()
        stamp = time.strftime('%Y%m%d-%H%M%S')
        token = ''
        try:
            if target.exists():
                safety = archive_dir() / f'before-restore-{current_profile_id()}-{stamp}.sqlite3'
                with closing(sqlite3.connect(target, timeout=5)) as src:
                    row = src.execute("SELECT value FROM settings WHERE key='token'").fetchone()
                    token = row[0] if row else ''
                    with closing(sqlite3.connect(safety)) as dst:
                        src.backup(dst)
            with closing(sqlite3.connect(source, timeout=5)) as src, closing(sqlite3.connect(target, timeout=5)) as dst:
                src.backup(dst)
            for suffix in ('-wal', '-shm'):
                side = Path(str(target) + suffix)
                if side.exists():
                    side.unlink()
            # Keep this account's extension paired, and force any paired
            # extension to clear its old cache and re-sync the restored leads.
            with closing(sqlite3.connect(target, timeout=5)) as restored:
                if token:
                    restored.execute("INSERT OR REPLACE INTO settings VALUES ('token',?)", (token,))
                restored.execute("INSERT OR REPLACE INTO settings VALUES ('generation',?)", (str(secrets.randbits(31) or 1),))
                restored.commit()
        except (OSError, sqlite3.Error) as error:
            return jsonify(error=f'Could not restore this archive: {error}'), 500
        touch(current_profile_id())
        return jsonify(ok=True, restored=name, profile=current_profile_id())

    @app.post('/api/profiles/archive-current')
    def archive_current():
        if _busy_check():
            return jsonify(error='Stop the running outreach or scrape before archiving this workspace.'), 409
        data = request.get_json(silent=True) or {}
        if data.get('confirm') != 'ARCHIVE':
            return jsonify(error='Type ARCHIVE to move this workspace to the recycle bin.'), 400
        target = archive_workspace()
        if not target:
            return jsonify(error='This account has no saved workspaces to archive.'), 404
        # Start the current profile from a fresh, empty database, keeping the
        # extension paired to this account.
        db = current_db()
        token = ''
        if db.exists():
            try:
                with closing(sqlite3.connect(db, timeout=5)) as current:
                    row = current.execute("SELECT value FROM settings WHERE key='token'").fetchone()
                    token = row[0] if row else ''
            except sqlite3.Error:
                token = ''
        for suffix in ('-wal', '-shm'):
            side = Path(str(db) + suffix)
            if side.exists():
                side.unlink()
        db.unlink(missing_ok=True)
        db.touch()
        with sqlite3.connect(db, timeout=5) as fresh:
            fresh.execute('PRAGMA journal_mode=WAL')
            fresh.execute('CREATE TABLE IF NOT EXISTS contacts (url TEXT PRIMARY KEY, data TEXT NOT NULL)')
            fresh.execute('CREATE TABLE IF NOT EXISTS inbox_previews (key TEXT PRIMARY KEY, data TEXT NOT NULL)')
            fresh.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)')
            fresh.execute("INSERT OR IGNORE INTO settings VALUES ('token', ?)", (token or secrets.token_urlsafe(32),))
            fresh.execute("INSERT OR REPLACE INTO settings VALUES ('generation', ?)", (str(secrets.randbits(31) or 1),))
            fresh.commit()
        return jsonify(ok=True, archived=target.name)

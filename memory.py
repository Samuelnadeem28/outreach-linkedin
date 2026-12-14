"""Local conversation memory shared by the console, scraper and extension."""
import csv
import io
import json
import secrets
import sqlite3
import time
import hashlib
import threading
import re
import html
from datetime import datetime
from functools import wraps
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
from flask import jsonify, request, Response
import profiles

ROOT = Path(__file__).resolve().parent / 'data'
ROOT.mkdir(exist_ok=True)
_ready_databases = set()
_database_init_lock = threading.Lock()

@contextmanager
def connect():
    path = profiles.current_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=20)
    try:
        key = str(path.resolve())
        if key not in _ready_databases:
            with _database_init_lock:
                if key not in _ready_databases:
                    # Dashboard reads can continue while the extension saves a batch.
                    db.execute('PRAGMA journal_mode=WAL')
                    db.execute('CREATE TABLE IF NOT EXISTS contacts (url TEXT PRIMARY KEY, data TEXT NOT NULL)')
                    db.execute('CREATE TABLE IF NOT EXISTS inbox_previews (key TEXT PRIMARY KEY, data TEXT NOT NULL)')
                    db.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)')
                    db.commit()
                    _ready_databases.add(key)
        with db:
            yield db
    finally:
        db.close()

def valid_url(url):
    p = urlparse(url)
    return p.scheme == 'https' and p.hostname in ('linkedin.com', 'www.linkedin.com') and p.path.startswith(('/in/', '/messaging/'))

def _recipient_urns(url):
    """Every LinkedIn recipient/profile URN in a URL, in stable order."""
    parsed = urlparse(url or '')
    values = []
    for key in ('recipient', 'profileUrn', 'recipientUrns'):
        values.extend(parse_qs(parsed.query).get(key, []))
    parts = parsed.path.strip('/').split('/')
    if len(parts) >= 2 and parts[0] == 'in':
        values.append(parts[1])
    out = []
    for value in values:
        for urn in re.findall(r'ACo[\w-]+', unquote(value)):
            if urn not in out:
                out.append(urn)
    return out


def record_link(url):
    """Only individual profiles/conversations can join contact identities."""
    if not url or not valid_url(url):
        return False
    parsed = urlparse(url)
    if parsed.path.startswith('/in/'):
        return bool(parsed.path.strip('/').split('/')[1:]) and bool(identity(url))
    if parsed.path.startswith('/messaging/thread/'):
        # /messaging/thread/new/ is shared by every new conversation. Without a
        # recipient URN it is not a stable identity and must never be stored.
        return bool(identity(url))
    query = parse_qs(parsed.query)
    return parsed.path.startswith('/messaging/compose/') and bool(query.get('recipient') or query.get('profileUrn'))


def all_contacts():
    with connect() as db:
        return [json.loads(r[0]) for r in db.execute('SELECT data FROM contacts')]


def canonical_recipient(c):
    """The one LinkedIn person this record's own links establish."""
    for value in (c.get('url'), c.get('profile_url'), c.get('previous_url')):
        urns = _recipient_urns(value)
        if urns:
            return urns[0]
    for value in c.get('aliases', []):
        urns = _recipient_urns(value)
        if urns:
            return urns[0]
    return ''


def prune_aliases(c):
    """Drop links that belong to a different recipient than this record's own.

    Older builds stored every /messaging/thread/new/?recipientUrns=... URL on
    whichever contact opened first, merging unrelated people into one record.
    A record may keep a shared thread URL, but never another person's profile.
    """
    canonical = canonical_recipient(c)
    if not canonical:
        return c
    c['aliases'] = [u for u in c.get('aliases', []) if canonical in (_recipient_urns(u) or [canonical])]
    profile = c.get('profile_url')
    if profile and canonical not in (_recipient_urns(profile) or [canonical]):
        c.pop('profile_url', None)
    return c


def aliases(c):
    canonical = canonical_recipient(c)
    values = set()
    for u in [c.get('url'), c.get('profile_url'), c.get('previous_url'), *c.get('aliases', [])]:
        if not u:
            continue
        urns = _recipient_urns(u)
        if urns and canonical and canonical not in urns:
            continue
        if urns:
            values.update('recipient:' + urn for urn in urns)
        else:
            key = identity(u)
            if key:
                values.add(key)
    return values


def combine(records):
    """Merge only records whose identity was established by the caller."""
    records = sorted(records, key=lambda c: c.get('updated', 0))
    result, messages, dates, urls = {}, {}, set(), set()
    for c in records:
        result.update({k: v for k, v in c.items() if v not in (None, '', [])})
        urls.update(u for u in [c.get('url'), c.get('profile_url'), c.get('previous_url'), *c.get('aliases', [])] if u)
        dates.update(c.get('sent_dates', []))
        if c.get('last_sent'):
            dates.add(datetime.fromtimestamp(c['last_sent']).date().isoformat())
        for m in c.get('messages', []):
            k = m.get('id') or json.dumps([m.get('sender'), m.get('text'), m.get('date')])
            messages[k] = m
    rank = {'new': 0, 'no_reply': 1, 'needs_check': 2, 'replied': 3, 'dnc': 4}
    result['status'] = max(records, key=lambda c: rank.get(c.get('status'), 0)).get('status', 'new')
    manual = [c for c in records if c.get('manual_name')]
    if manual:
        result.update(name=manual[-1]['name'], manual_name=True)
    reminders = [c for c in records if c.get('manual_due')]
    if reminders:
        result.update(due=reminders[-1].get('due', 0), manual_due=True)
    result.update(messages=list(messages.values()), sent_dates=sorted(dates), aliases=sorted(urls))
    if len(records) > 1 and messages:
        result['digest'] = hashlib.sha256(json.dumps(result['messages'], sort_keys=True).encode()).hexdigest()
        result['summary_pending'] = True
    result['last_sent'] = max((c.get('last_sent', 0) for c in records), default=0)
    return result


def resolve(db, url, values=None):
    identifiers = aliases(dict(values or {}, url=url))
    remaining = [json.loads(r[0]) for r in db.execute('SELECT data FROM contacts')]
    matched = []
    while True:
        found = [c for c in remaining if aliases(c) & identifiers]
        if not found:
            break
        for c in found:
            identifiers |= aliases(c)
            remaining.remove(c)
            matched.append(c)
    if not matched:
        return None
    c = combine(matched)
    # Retain a stable primary key; every other URL remains an alias.
    c['url'] = matched[0]['url']
    c['aliases'] = sorted(set(c.get('aliases', [])) | {url})
    prune_aliases(c)
    for old in matched:
        db.execute('DELETE FROM contacts WHERE url=?', (old['url'],))
    db.execute('INSERT INTO contacts VALUES (?,?)', (c['url'], json.dumps(c)))
    return c


def consolidate(db):
    groups, owners = {}, {}
    for index, (raw,) in enumerate(db.execute('SELECT data FROM contacts').fetchall()):
        c = json.loads(raw)
        matches = {owners[a] for a in aliases(c) if a in owners}
        group = min(matches) if matches else index
        records = [c]
        for match in matches:
            records.extend(groups.pop(match))
        groups[group] = records
        for record in records:
            for a in aliases(record):
                owners[a] = group
    for records in groups.values():
        if len(records) < 2:
            continue
        merged = combine(records)
        merged['url'] = records[0]['url']
        prune_aliases(merged)
        for c in records:
            db.execute('DELETE FROM contacts WHERE url=?', (c['url'],))
        db.execute('INSERT INTO contacts VALUES (?,?)', (merged['url'], json.dumps(merged)))

def update(url, values, observation=False):
    if not valid_url(url):
        raise ValueError('Use a LinkedIn profile or conversation URL.')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        c = resolve(db, url, values if observation else None) or dict(url=url, name='', status='new', messages=[], due=0)
        url = c['url']
        old_status = c['status']
        c['archived'] = False
        if observation:
            observed_urls = [*values.get('aliases', []), values.get('profile_url')]
            c['aliases'] = sorted(set(c.get('aliases', [])) | {u for u in observed_urls if record_link(u)})
        if observation and values.get('profile_url') and valid_url(values['profile_url']):
            c['profile_url'] = values['profile_url']
        if observation:
            incoming_name = re.split(r'\s+Status is\s+', values.get('name', ''), flags=re.I)[0].strip()
            old_name = c.get('observed_name') or c.get('name', '')
            if len(incoming_name.split()) < len(old_name.split()) and old_name.casefold().startswith(incoming_name.casefold() + ' '):
                incoming_name = old_name
            c['observed_name'] = incoming_name or c.get('observed_name', '')
            for field in ('preview_keys', 'preview_names'):
                if values.get(field):
                    c[field] = sorted(set(c.get(field, [])) | set(values[field]))
            for field in ('history_coverage', 'capture_note', 'captured_at'):
                if field in values: c[field] = values[field]
            if values.get('name_source'):
                c['name_source'] = values['name_source']
            if not c.get('manual_name') or not c.get('name', '').strip():
                if not c.get('name', '').strip(): c['manual_name'] = False
                c['name'] = incoming_name or c['name']
            incoming_messages = values.get('messages', [])
            # Incremental snapshots supplement history instead of erasing older messages.
            merged = {}
            # Pre-build a set of confirmed outbound message texts to detect DOM duplicates.
            confirmed_outbound_texts = {
                ' '.join((m.get('text') or '').split())
                for m in (c.get('messages', []) + incoming_messages)
                if m.get('direction') == 'outbound' and m.get('date_source') == 'confirmed_send'
            }
            for m in c.get('messages', []) + incoming_messages:
                # If a DOM-scraped message (unknown direction) has the exact same text as
                # a confirmed outbound send, it is our own message reflected back from the DOM.
                # Treat it as outbound so it never flips the conversation to needs_check.
                if m.get('direction') == 'unknown' and confirmed_outbound_texts:
                    norm_text = ' '.join((m.get('text') or '').split())
                    if norm_text in confirmed_outbound_texts:
                        m = dict(m, direction='outbound')
                key = ('id', m['id']) if m.get('id') else ('body', m.get('sender', ''), m.get('text', ''), m.get('date', ''))
                previous = merged.get(key, {})
                if previous.get('date_source') not in (None, 'unresolved') and m.get('date_source') == 'unresolved':
                    m = dict(m, date=previous['date'], date_source=previous['date_source'], date_label=previous.get('date_label', ''))
                if previous.get('delivery') == 'seen' and m.get('delivery') != 'seen':
                    m = dict(m, delivery='seen', seen_label=previous.get('seen_label', ''))
                merged[key] = m
            messages = list(merged.values())
            digest = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
            if messages and c.get('digest') != digest:
                c['digest'] = digest
                c['summary_pending'] = True
            if messages:
                c['messages'] = messages
                outgoing = [m for m in messages if m.get('direction') == 'outbound']
                c['delivery'] = outgoing[-1].get('delivery', 'unknown') if outgoing else 'unknown'
                c['seen_label'] = outgoing[-1].get('seen_label', '') if outgoing else ''
                # Only unambiguous dates can populate historical activity.
                dates = set(c.get('sent_dates', []))
                for m in outgoing:
                    raw = m.get('date', '')
                    try:
                        parsed_date = datetime.fromisoformat(raw.replace('Z', '+00:00'))
                        day = parsed_date.date().isoformat()
                        dates.add(day)
                        c['last_sent'] = max(c.get('last_sent', 0), parsed_date.timestamp())
                    except (ValueError, TypeError):
                        pass
                c['sent_dates'] = sorted(dates)
                if dates:
                    c['last_sent'] = max(c.get('last_sent', 0), datetime.fromisoformat(max(dates)).timestamp())
                    if not c.get('manual_due'):
                        c['due'] = c['last_sent'] + 3 * 86400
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
            elif observation and not c.get('sent_dates') and not c.get('last_sent'):
                if c.get('status') not in ('dnc', 'replied'):
                    c['status'] = 'new'
            if incoming_messages:
                c['checked'] = time.time()
            if not c.get('summary') and messages:
                c['summary'] = 'Latest captured message: ' + messages[-1].get('text', '')[:220]
            if values.get('preview'):
                c.update({k: values[k] for k in ('preview', 'preview_direction', 'unread', 'preview_date', 'preview_date_label', 'inbox_rank') if k in values})
                direction = values.get('preview_direction')
                if direction == 'inbound':
                    c['status'] = 'replied'
                    c['action'] = 'Review their reply and continue personally.'
                    if not c.get('manual_due'): c['due'] = 0
                    if any(term in values['preview'].casefold() for term in ('stop messaging', 'do not contact', "don't contact", 'not interested', 'unsubscribe', 'remove me')): c['status'] = 'dnc'
                elif direction == 'outbound' and c['status'] == 'new':
                    c['status'] = 'no_reply'
                elif direction == 'unknown' and c['status'] in ('new', 'no_reply'):
                    c['status'] = 'needs_check'
                # A sidebar timestamp describes the latest message, not the first send.
                # Keep it separate from calendar history and never fabricate a send date.
                c['summary'] = 'Inbox preview: ' + values['preview'][:220]
                c['summary_pending'] = bool(incoming_messages)
                c['preview_checked'] = time.time()
            if c.get('sent_dates'):
                c['first_sent_date'] = min(c['sent_dates'])
            if old_status in ('dnc', 'replied'):
                c['status'] = 'dnc' if old_status == 'dnc' else c['status'] if c['status'] == 'dnc' else 'replied'
        else:
            c.update({k: v for k, v in values.items() if k in ('name', 'due', 'summary', 'action')})
            if 'due' in values:
                c['manual_due'] = True
            if 'name' in values:
                c['manual_name'] = True
                c['name_source'] = 'manual'
            if values.get('status') in ('dnc', 'replied', 'no_reply', 'new', 'needs_check'):
                c['status'] = values['status']
            if values.get('_import') and old_status in ('dnc', 'replied', 'needs_check'):
                if old_status == 'dnc' or c['status'] != 'dnc':
                    c['status'] = old_status
        pending = c.get('pending_delivery')
        if pending:
            normalize=lambda text: ' '.join((text or '').split())
            confirmed=observation and any(m.get('direction')=='outbound' and normalize(m.get('text'))==normalize(pending['text']) for m in values.get('messages',[]))
            if confirmed:
                c.pop('pending_delivery',None)
                c['delivery']='sent'
                if c['status'] not in ('replied','dnc'): c['status']='no_reply'
            elif c['status'] not in ('replied','dnc'):
                c['status']='needs_check'
                c['action']='Check the last send on LinkedIn before retrying; delivery was not confirmed.'
        c['updated'] = time.time()
        prune_aliases(c)
        db.execute('INSERT OR REPLACE INTO contacts VALUES (?,?)', (url, json.dumps(c)))
        return c

def identity(url):
    if not url:
        return ''
    p = urlparse(url)
    # Prefer the actual recipient URN. This also covers
    # /messaging/thread/new/?recipientUrns=List(ACo...) which LinkedIn uses
    # after a compose window opens, and which used to collapse every new
    # conversation into the same "/messaging/thread/new" identity.
    urns = _recipient_urns(url)
    if urns:
        return 'recipient:' + urns[0]
    parts = p.path.strip('/').split('/')
    if p.path.startswith('/messaging/thread/'):
        thread = parts[2] if len(parts) >= 3 else ''
        # A bare /thread/new has no recipient information. Returning a constant
        # here is what merged unrelated leads, so treat it as unidentifiable.
        if not thread or thread.casefold() == 'new':
            return ''
        return '/messaging/thread/' + thread
    return p.path.rstrip('/').casefold()


def relationship_contacts():
    """Presentation grouping only; name matches never create sending identities."""
    contacts = [dict(c) for c in all_contacts() if not c.get('archived')]
    with connect() as db:
        previews = [json.loads(r[0]) for r in db.execute('SELECT data FROM inbox_previews')]
    norm = lambda name: clean_contact_name(name).casefold()
    by_key,by_name,preview_names={},{},{}
    for c in contacts:
        by_name.setdefault(norm(c.get('name','')),[]).append(c)
        for key in c.get('preview_keys',[]): by_key.setdefault(key,[]).append(c)
    for p in previews:
        name=norm(p.get('name',''));preview_names[name]=preview_names.get(name,0)+1
    for p in previews:
        matches = by_key.get(p['key'],[])
        verified = bool(matches)
        if not matches and len(norm(p.get('name','')).split()) > 1:
            matches = by_name.get(norm(p.get('name','')),[])
            if preview_names.get(norm(p.get('name',''))) != 1: matches = []
        if len(matches) != 1:
            contacts.append(preview_contact(p)); continue
        c = matches[0]
        # Fresh inbox evidence wins over an older captured transcript in the view.
        history_day = str((c.get('messages') or [{}])[-1].get('date') or '')[:10]
        preview_day = str(p.get('date') or '')[:10]
        if p.get('observed_at',0) >= c.get('preview_checked',0) and (not history_day or not preview_day or preview_day >= history_day):
            c.update(preview=p['preview'], preview_direction=p.get('direction'), preview_date=p.get('date') or '',
                     preview_checked=max(p.get('observed_at',0),c.get('checked',0)), unread=p.get('unread',False), inbox_rank=p.get('inbox_rank'),
                     inbox_match='verified' if verified else 'Full-name match; recipient link not verified')
        if p.get('opted_out'): c['status']='dnc'
        elif (p.get('reply_seen') or p.get('direction')=='inbound') and c.get('status')!='dnc': c['status']='replied'
    return contacts


def preview_contact(p):
    return dict(url='preview:'+p['key'], name=p['name'], status='dnc' if p.get('opted_out') else 'replied' if p.get('reply_seen') or p.get('direction')=='inbound' else 'no_reply' if p.get('direction')=='outbound' else 'needs_check', inbox_rank=p.get('inbox_rank'),
                preview_only=True, preview_key=p['key'], preview=p['preview'], summary='Inbox preview: '+p['preview'],
                unread=p.get('unread', False), preview_direction=p.get('direction'), preview_date=p.get('date') or '', messages=[], message_count=0,
                updated=p.get('observed_at', 0), due=0, history_coverage='not_captured')


def clean_contact_name(value):
    return re.split(r'\s*Status is\s+', value or '', maxsplit=1, flags=re.I)[0].strip()


def assessment_index(saved, previews):
    """Build identity/name lookups once for a whole review, not once per row."""
    def norm(value):
        return ' '.join(re.findall(r'\w+', clean_contact_name(value).casefold()))
    index={k:{} for k in ('identities','names','preview_names','preview_keys','preview_prefixes')}
    for contact in saved:
        for key in aliases(contact): index['identities'].setdefault(key,[]).append(contact)
        index['names'].setdefault(norm(contact.get('name') or contact.get('observed_name')),[]).append(contact)
    for preview in previews:
        name=norm(preview.get('name',''))
        index['preview_names'].setdefault(name,[]).append(preview)
        for key in {preview.get('key'),preview.get('preview_key')} - {None,''}:
            index['preview_keys'].setdefault(key,[]).append(preview)
        words=name.split()
        for length in range(1,len(words)+1):
            index['preview_prefixes'].setdefault(' '.join(words[:length]),[]).append(preview)
    return index


def outreach_assessment(url, name='', saved=None, previews=None, index=None):
    """Prefer recipient identity over partial names; weaker evidence can protect, not erase history."""
    def norm(value):
        return ' '.join(re.findall(r'\w+', clean_contact_name(value).casefold()))
    if saved is None: saved=all_contacts()
    if previews is None:
        with connect() as db:
            previews=[json.loads(r[0]) for r in db.execute('SELECT data FROM inbox_previews')]
    identifiers={i for i in (identity(url),) if i}
    records=[]
    while True:
        candidates=saved if index is None else {c['url']:c for key in identifiers for c in index['identities'].get(key,[])}.values()
        found=[c for c in candidates if c not in records and aliases(c) & identifiers]
        if not found: break
        records.extend(found)
        for c in found: identifiers |= aliases(c)
    verified_names={norm(c.get(field,'')) for c in records for field in ('name','observed_name')}
    verified_names.discard('')
    full_names={n for n in verified_names if len(n.split())>1}
    keys={key for c in records for key in (c.get('preview_keys') or [])}
    target=norm(name)
    cleaned_statuses = set()
    for c in records:
        st = c.get('status', 'new')
        if st == 'needs_check' and not c.get('messages') and not c.get('sent_dates') and not c.get('last_sent'):
            st = 'new'
        cleaned_statuses.add(st)
    statuses = cleaned_statuses
    sources=[]
    matched_name=next((clean_contact_name(c.get('name') or c.get('observed_name')) for c in records if c.get('name') or c.get('observed_name')), '')
    if records:
        sources.append('Saved recipient link and conversation history')
        # First-name input is fine when it agrees with the verified full name.
        if target and verified_names and not any(target==n or n.startswith(target+' ') or target.startswith(n+' ') for n in verified_names):
            statuses.add('needs_check')
            sources.append('The entered name differs from the saved recipient')
        matched_previews=previews if index is None else {id(p):p for p in [*[p for key in keys for p in index['preview_keys'].get(key,[])], *[p for full_name in full_names for p in index['preview_names'].get(full_name,[])]]}.values()
        for preview in matched_previews:
            candidate=norm(preview.get('name',''))
            linked=preview.get('key') in keys or preview.get('preview_key') in keys
            if not linked and candidate not in full_names: continue
            if preview.get('opted_out'):
                statuses.add('dnc');sources.append('Saved opt-out preview')
            elif preview.get('reply_seen') or preview.get('direction')=='inbound':
                statuses.add('replied');sources.append('Saved incoming reply preview')
            elif preview.get('direction')=='unknown':
                statuses.add('needs_check');sources.append('The latest matched preview has an unknown sender')
            elif preview.get('direction')=='outbound':
                statuses.add('no_reply');sources.append('Matching outbound preview')
        # An unrelated Matthew/James must not shadow a verified recipient.
        if not full_names:
            for preview in (previews if index is None else index['preview_prefixes'].get(target,[])):
                candidate=norm(preview.get('name',''))
                if target and (candidate==target or candidate.startswith(target+' ')) and (preview.get('reply_seen') or preview.get('direction') in ('inbound','unknown') or preview.get('opted_out')):
                    statuses.add('needs_check');sources.append('Only a first name is verified and another preview may be this person')
    else:
        for contact in (saved if index is None else index['names'].get(target,[])):
            candidate=norm(contact.get('name') or contact.get('observed_name'))
            if target and target==candidate:
                status=contact.get('status')
                if status in ('replied','dnc'): statuses.add(status)
                elif status in ('no_reply','needs_check'): statuses.add('needs_check')
                if status!='new': sources.append('Same saved name, but the supplied link is not verified')
        candidate_previews=previews if index is None else {id(p):p for p in [*index['preview_prefixes'].get(target,[]), *[p for length in range(1,len(target.split())+1) for p in index['preview_names'].get(' '.join(target.split()[:length]),[])]]}.values()
        for preview in candidate_previews:
            candidate=norm(preview.get('name',''))
            if not target or not candidate: continue
            if target==candidate:
                statuses.add('dnc' if preview.get('opted_out') else 'replied' if preview.get('reply_seen') or preview.get('direction')=='inbound' else 'needs_check')
                sources.append('Saved inbox preview; recipient link is not established')
            elif candidate.startswith(target+' ') or target.startswith(candidate+' '):
                statuses.add('needs_check');sources.append('Partial-name preview match; recipient link is not established')
    status=next((v for v in ('dnc','replied','needs_check','no_reply') if v in statuses),'new')
    reasons={
        'new':'No previous contact is recorded. The live conversation will be checked before sending.',
        'no_reply':'Matched the saved recipient. Previous outreach is recorded, with no recorded reply. Follow-up only; the live conversation is checked again.',
        'replied':'A reply is recorded for this recipient or matching full name. Automatic outreach is blocked.',
        'dnc':'An opt-out is recorded. Sending is blocked.',
        'needs_check':'Recipient identity or sender is unresolved. '+('; '.join(dict.fromkeys(sources)) or 'Check the conversation before sending.')
    }
    return dict(status=status,reason=reasons[status],matched_name=matched_name,evidence=list(dict.fromkeys(sources)),identity_verified=bool(records))


def outreach_state(url, name=''):
    return outreach_assessment(url,name)['status']


def blocked(url):
    contacts = all_contacts()
    identifiers = {i for i in (identity(url),) if i}
    # Bridge compose links, thread links and profile links observed in the same header.
    for _ in range(3):
        for c in contacts:
            contact_aliases = aliases(c)
            if contact_aliases & identifiers:
                identifiers |= contact_aliases
    return any(c['status'] in ('dnc', 'replied', 'needs_check') and
               identifiers & aliases(c)
               for c in contacts)


def _consistent_observation_urls(url, profile_url, source_url, message_url):
    """Never attach a different recipient's profile/compose link to this record.

    A stale browser URL used to put every thread/new recipient URN onto one
    contact, which merged unrelated conversations and made new leads look
    'replied'. Only keep evidence whose recipient identity agrees with the row
    being observed.
    """
    base = {i for i in (identity(url),) if i}
    base_recipients = {i for i in base if i.startswith(('recipient:', 'recipients:'))}
    profile_id = identity(profile_url) if profile_url else ''
    if profile_id.startswith(('recipient:', 'recipients:')) and base_recipients and profile_id not in base_recipients:
        profile_url, profile_id = None, ''
    known = set(base)
    if profile_id:
        known.add(profile_id)
    known_recipients = {i for i in known if i.startswith(('recipient:', 'recipients:'))}
    kept = []
    for candidate in (source_url, message_url):
        if not record_link(candidate):
            continue
        candidate_id = identity(candidate)
        if candidate_id.startswith(('recipient:', 'recipients:')) and known_recipients and candidate_id not in known_recipients:
            continue
        kept.append(candidate)
    return profile_url, kept


def observe(url, name, messages, profile_url=None, source_url=None, message_url=None, preview=None):
    normalized = []
    with connect() as db:
        monitor=db.execute("SELECT value FROM settings WHERE key='monitor'").fetchone()
        own_saved=db.execute("SELECT value FROM settings WHERE key='own_name'").fetchone()
    own_name=((json.loads(monitor[0]).get('own_name','') if monitor else '') or (own_saved[0] if own_saved else '')).casefold().strip()
    for m in messages:
        direction = m.get('direction')
        if not direction:
            sender=m.get('sender','').casefold().strip()
            lead=name.casefold().strip()
            direction='outbound' if sender and (sender in ('you','me') or sender==own_name) else 'inbound' if sender and (sender==lead or lead.startswith(sender+' ')) else 'unknown'
        normalized.append(dict(m, direction=direction))
    profile_url, observed_links = _consistent_observation_urls(url, profile_url, source_url, message_url)
    return update(url, dict(name=name, messages=normalized, profile_url=profile_url, aliases=observed_links, **(preview or {})), True)


def remember(url, name):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        c = resolve(db, url)
    if not c:
        return update(url, {'name': name, 'messages': [], 'name_source': 'outreach'}, observation=True)
    return c


def repair_outreach_names():
    """Upgrade legacy first-name seeds only when an observed full name exists."""
    repaired = 0
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for url, raw in db.execute('SELECT url,data FROM contacts').fetchall():
            c = json.loads(raw)
            given = c.get('name', '').strip()
            full = re.split(r'\s+Status is\s+', c.get('observed_name', ''), flags=re.I)[0].strip()
            if c.get('last_sent') and len(given.split()) == 1 and len(full.split()) > 1 and full.casefold().startswith(given.casefold() + ' ') and not c.get('name_source'):
                c.update(name=full, manual_name=False, name_source='verified_header')
                db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(c), url))
                repaired += 1
    return repaired


def repair_shared_recipient_aliases():
    """One-time repair for records that inherited other people's links.

    Older builds treated every /messaging/thread/new/?recipientUrns=... URL as
    the same identity, so unrelated recipients were merged into one contact and
    could inherit its 'replied' status. Strip the foreign links so each person
    resolves independently again.
    """
    repaired = 0
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for key, raw in db.execute('SELECT url,data FROM contacts').fetchall():
            c = json.loads(raw)
            before = (list(c.get('aliases', [])), c.get('profile_url'))
            prune_aliases(c)
            if (list(c.get('aliases', [])), c.get('profile_url')) != before:
                c['identity_repaired'] = time.time()
                db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(c), key))
                repaired += 1
    return repaired


def confirmed_sends_today():
    day=datetime.now().date().isoformat()
    return sum(1 for c in all_contacts() for m in c.get('messages',[])
        if m.get('direction')=='outbound' and m.get('date_source')=='confirmed_send' and str(m.get('date','')).startswith(day))


def begin_send(url, text):
    """Persist the attempt before clicking Send, including across app restarts."""
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        c=resolve(db,url)
        if not c or c.get('status') in ('replied','dnc') or c.get('pending_delivery'):
            raise ValueError('This conversation requires review before another send.')
        c.update(pending_delivery={'text':text,'started_at':time.time()},status='needs_check',updated=time.time())
        db.execute('INSERT OR REPLACE INTO contacts VALUES (?,?)',(c['url'],json.dumps(c)))


def mark_sent(url, text=None, name=None, source_url=None):
    if text:
        sent_at = datetime.now().astimezone().isoformat()
        observe(url, name or '', [dict(id='outreach:'+hashlib.sha256((url+sent_at+text).encode()).hexdigest(), sender='You', text=text, direction='outbound', date=sent_at, date_source='confirmed_send', delivery='sent')], source_url=source_url)
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        c = resolve(db, url)
        if c:
            url = c['url']
            c['last_sent'] = time.time()
            c.pop('pending_delivery',None)
            c.setdefault('first_sent', c['last_sent'])
            c.setdefault('first_sent_date', datetime.now().date().isoformat())
            c['sent_dates'] = sorted(set(c.get('sent_dates', [])) | {datetime.now().date().isoformat()})
            c['due'] = time.time() + 3 * 86400
            if c['status'] not in ('replied', 'dnc'):
                c['status'] = 'no_reply'
            db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(c), url))

def attach(app, summarize):
    import workflow
    profiles.attach(app)
    workflow.attach(app)
    # The old single-workspace database is moved to the recycle bin and never
    # copied into a profile: outreach cannot see or message it until restored.
    profiles.migrate_legacy_workspace()
    workspace_lock = threading.RLock()
    def locked(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            with workspace_lock:
                return fn(*args, **kwargs)
        return wrapper

    def prepare_profile(profile_id):
        repair_outreach_names()
        # A recoverable, one-time consolidation of previously separate URL records.
        with connect() as db:
            migrated = db.execute("SELECT 1 FROM settings WHERE key='identity-v2'").fetchone()
            if not migrated:
                with sqlite3.connect(profiles.current_db().parent / ('before-identity-v2-' + str(int(time.time())) + '.sqlite3')) as backup:
                    db.backup(backup)
                db.execute('BEGIN IMMEDIATE')
                consolidate(db)
                db.execute('INSERT INTO settings VALUES (?,?)', ('identity-v2', 'done'))

        # One-time split of contacts that older builds merged through thread/new URLs.
        with connect() as db:
            repaired_identities = db.execute("SELECT 1 FROM settings WHERE key='identity-v3'").fetchone()
            if not repaired_identities:
                with sqlite3.connect(profiles.current_db().parent / ('before-identity-v3-' + str(int(time.time())) + '.sqlite3')) as backup:
                    db.backup(backup)
        if not repaired_identities:
            repair_shared_recipient_aliases()
            with connect() as db:
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('identity-v3', 'done'))
        with connect() as db:
            db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)', ('token', secrets.token_urlsafe(32)))
            # Each identity gets its own stable generation. A Chrome extension
            # paired to a different account (or to the old shared workspace)
            # must clear its cached leads before it can sync here.
            if not db.execute("SELECT 1 FROM settings WHERE key='generation'").fetchone():
                seed = int(hashlib.sha256(profile_id.encode()).hexdigest()[:7], 16) or 1
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('generation', str(seed)))

    for profile_id in profiles.profile_ids():
        with profiles.activate(profile_id):
            prepare_profile(profile_id)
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
                        if current.get('digest') == c.get('digest') and current.get('preview_checked') == c.get('preview_checked'):
                            current.update(summary=note.get('summary', ''), action=note.get('suggested_action', ''), summary_pending=False)
                            db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(current), c['url']))
        finally:
            summary_lock.release()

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
        contacts = relationship_contacts()
        workspace = {}
        if request.args.get('workspace') == '1':
            states=workflow.saved_states()
            workspace={c['url']:workflow.describe(c,states) for c in contacts}
        for c in contacts:
            c['message_count'] = len(c.pop('messages', []))
            c.pop('digest', None)
            if c.get('last_sent'):
                c['sent_dates'] = sorted(set(c.get('sent_dates', [])) | {datetime.fromtimestamp(c['last_sent']).date().isoformat()})
        with connect() as db:
            previews = [json.loads(r[0]) for r in db.execute('SELECT data FROM inbox_previews ORDER BY key')]

        payload=dict(contacts=contacts, previews=previews, monitor=json.loads(status[0]) if status else {'status': 'Not paired'})
        if request.args.get('workspace') == '1':
            payload.update(workspace=workspace, revision=workflow.digest([contacts,previews,workspace]))
        return jsonify(payload)

    @app.get('/api/memory/detail')
    def detail():
        requested=request.args.get('url','')
        if requested.startswith('preview:'):
            with connect() as db:
                row=db.execute('SELECT data FROM inbox_previews WHERE key=?',(requested[8:],)).fetchone()
            return jsonify(preview_contact(json.loads(row[0]))) if row else (jsonify(error='Preview missing'),404)
        c = next((c for c in relationship_contacts() if c['url'] == request.args.get('url')), None)
        return jsonify(c) if c else (jsonify(error='Contact missing'), 404)

    @app.post('/api/memory/reset')
    @locked
    def reset_workspace():
        if request.get_json().get('confirm') != 'RESET':
            return jsonify(error='Type RESET to archive the workspace.'), 400
        with connect() as db:
            backup_name = 'workspace-reset-' + time.strftime('%Y%m%d-%H%M%S') + '-' + profiles.current_profile_id() + '.sqlite3'
            with sqlite3.connect(profiles.archive_dir() / backup_name) as backup:
                db.backup(backup)
            db.execute('BEGIN IMMEDIATE')
            for url, raw in db.execute('SELECT url,data FROM contacts').fetchall():
                c = json.loads(raw)
                c['archived'] = True
                db.execute('UPDATE contacts SET data=? WHERE url=?', (json.dumps(c), url))
            db.execute('DELETE FROM inbox_previews')
            workflow.init(db)
            db.execute('DELETE FROM relationship_workflow')
            db.execute("DELETE FROM settings WHERE key LIKE 'review:%'")
            row = db.execute("SELECT value FROM settings WHERE key='generation'").fetchone()
            generation = int(row[0]) + 1 if row else 1
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('generation', str(generation)))
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('commands', '[]'))
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('monitor', json.dumps({'enabled': False, 'status': 'Workspace reset. Waiting for extension sync.'})))
        return jsonify(backup=backup_name, generation=generation)

    @app.post('/api/memory/merge')
    def merge_contacts():
        data = request.get_json()
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            records = [json.loads(r[0]) for r in db.execute('SELECT data FROM contacts WHERE url IN (?,?)', (data.get('url'), data.get('other')))]
            if len(records) != 2:
                return jsonify(error='Choose two different saved contacts.'), 400
            c = combine(records)
            c['url'] = data['url']
            db.execute('DELETE FROM contacts WHERE url IN (?,?)', (data['url'], data['other']))
            db.execute('INSERT INTO contacts VALUES (?,?)', (c['url'], json.dumps(c)))
        return jsonify(c)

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
        if action not in ('rescan', 'pause', 'resume', 'sheet', 'capture_replies'):
            return jsonify(error='Unsupported monitor command'), 400
        command = {'id': secrets.token_urlsafe(16), 'action': action, 'created': time.time()}
        if action=='capture_replies': command['targets']=request.get_json().get('preview_key') or None
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # A more recent explicit control supersedes older queued controls.
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('commands', json.dumps([command])))
        return jsonify(status='queued', id=command['id'])

    @app.post('/api/memory/sync')
    @locked
    def sync():
        data = request.get_json()
        with connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key='generation'").fetchone()
            generation = int(row[0]) if row else 0
        if data.get('generation', 0) != generation:
            return jsonify(accepted=[], commands=[], targets=[], generation=generation, reset_required=True)
        accepted = []
        # Return acknowledgements before Sidekick's six-second deadline. The
        # extension retains every unacknowledged item and sends it next time.
        # Large queues otherwise replay the same committed records forever.
        batch_started = time.monotonic()
        for index, item in enumerate(data.get('items', [])[:10]):
            if index and time.monotonic() - batch_started >= 1.5:
                break
            try:
                if item.get('kind') == 'inbox_preview':
                    key = str(item.get('preview_key', '')).strip()
                    if not key or not item.get('name') or not item.get('preview'):
                        raise ValueError('Preview identity and text are required')
                    preview = {k:item.get(k) for k in ('name','preview','direction','unread','date','dateLabel','inbox_rank')}
                    preview.update(key=key, observed_at=time.time(), needs_link=True)
                    with connect() as db:
                        previous=db.execute('SELECT data FROM inbox_previews WHERE key=?',(key,)).fetchone()
                        previous=json.loads(previous[0]) if previous else {}
                        preview['reply_seen']=previous.get('reply_seen',previous.get('direction')=='inbound') or item.get('direction')=='inbound'
                        preview['opted_out']=previous.get('opted_out',False) or (item.get('direction')=='inbound' and any(t in item['preview'].casefold() for t in ('stop messaging','do not contact',"don't contact",'not interested','unsubscribe','remove me')))
                        db.execute('INSERT OR REPLACE INTO inbox_previews VALUES (?,?)', (key,json.dumps(preview)))
                    accepted.append(item['id'])
                    continue
                observe(item['url'], item.get('observed_name') or item.get('name', ''), item.get('messages', []), item.get('profile_url'), item.get('source_url'), item.get('message_url'), dict({k: item[k] for k in ('preview', 'preview_direction', 'unread', 'preview_date', 'preview_date_label', 'inbox_rank', 'history_coverage', 'capture_note', 'captured_at') if k in item}, preview_keys=list(set(item.get('preview_keys', []) + ([item['preview_key']] if item.get('preview_key') else [])))))
                if item.get('preview_key'):
                    with connect() as db:
                        old_preview=db.execute('SELECT data FROM inbox_previews WHERE key=?',(item['preview_key'],)).fetchone()
                        old_preview=json.loads(old_preview[0]) if old_preview else {}
                        db.execute('DELETE FROM inbox_previews WHERE key=?', (item['preview_key'],))
                    if old_preview.get('opted_out'): update(item['url'], {'status':'dnc'})
                    elif (old_preview.get('reply_seen') or old_preview.get('direction')=='inbound') and outreach_state(item['url'])!='dnc': update(item['url'], {'status':'replied'})
                if item.get('manual_name') and item.get('name', '').strip():
                    update(item['url'], {'name': item.get('name', '')})
                accepted.append(item['id'])
            except (ValueError, KeyError):
                continue
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('monitor', json.dumps(dict(data.get('monitor', {}), pending=max(0,int(data.get('monitor', {}).get('pending',0))-len(accepted)), synced=time.time()))))
            row = db.execute("SELECT value FROM settings WHERE key='commands'").fetchone()
            acknowledged = set(data.get('command_acks', []))
            commands = [c for c in (json.loads(row[0]) if row else []) if c['id'] not in acknowledged and time.time() - c['created'] < 3600]
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('commands', json.dumps(commands)))
        if data.get('summarize'):
            threading.Thread(target=profiles.bind_with(profiles.current_profile_id(), summarize_pending), daemon=True).start()
        targets = []
        for c in (all_contacts() if data.get('include_targets', True) else []):
            if c.get('archived'):
                continue
            urls = [c['url'], *c.get('aliases', [])]
            url = next((u for u in urls if valid_url(u) and urlparse(u).path.startswith(('/messaging/thread/', '/messaging/compose/'))), None)
            if url:
                targets.append(dict(url=url, name=c.get('observed_name') or c.get('name', ''), checked=c.get('checked', 0), preview_keys=c.get('preview_keys', []), preview_names=c.get('preview_names', []), status=c.get('status')))
        payload=dict(accepted=accepted, commands=commands, generation=generation, remaining=max(0,len(data.get('items',[]))-len(accepted)))
        if data.get('include_targets', True): payload['targets']=targets
        return jsonify(payload)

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
    @locked
    def import_sheet(payload=None):
        text = (payload if payload is not None else request.get_json()).get('csv', '')
        parsed = list(csv.reader(io.StringIO(text), delimiter='\t' if '\t' in text else ','))
        parsed = [row for row in parsed if any(v.strip() for v in row)]
        has_header = bool(parsed) and any(v.strip().casefold() in {'profile link', 'msg link', 'linkedin url', 'first name', 'name', 'message url'} for v in parsed[0])
        headers = [h.strip().casefold() for h in parsed.pop(0)] if has_header else []
        report = dict(imported=0, invalid_dates=0, rejected=[], duplicates=0, message_urls=0)
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            records = {url: json.loads(raw) for url, raw in db.execute('SELECT url,data FROM contacts')}
            index = {a: c['url'] for c in records.values() for a in aliases(c)}
            touched = set()
            for number, values in enumerate(parsed, 2 if has_header else 1):
                values = [v.strip() for v in values]
                headings = headers
                if not headings and len(values) >= 8:
                    headings = ['profile link', 'image link', 'first name', 'second name', 'third name', 'headline', 'connected date', 'msg link', 'status', 'sending date 1', 'status', 'sending date 2']
                row = dict(zip(headings, values))
                links = [v for v in values if valid_url(v)]
                url = row.get('msg link') or row.get('message url') or row.get('linkedin url') or next((v for v in links if '/messaging/' in v), '') or row.get('profile link') or next(iter(links), '')
                if not url or not valid_url(url):
                    report['rejected'].append(dict(row=number, reason='Missing or invalid LinkedIn URL'))
                    continue
                profile = row.get('profile link') or next((v for v in links if '/in/' in v), '')
                name = row.get('name') or ' '.join(row.get(k, '') for k in ('first name', 'second name', 'third name')).strip()
                if not name and not headings:
                    name = ' '.join(v for v in values if v and not v.startswith(('https://', 'http://')))
                keys = {identity(u) for u in (url, profile) if u}
                matches = {index[k] for k in keys if k in index}
                old_records = [records[k] for k in matches]
                c = combine(old_records) if old_records else dict(url=url, name=name, status='new', messages=[], due=0)
                if c.get('archived'):
                    c.update(messages=[], summary='', action='', checked=0, delivery='unknown', seen_label='', summary_pending=False)
                primary = sorted(matches)[0] if matches else url
                if primary in touched:
                    report['duplicates'] += 1
                for old_key in matches:
                    records.pop(old_key, None)
                c.update(url=primary, archived=False, imported=True, updated=time.time())
                if not c.get('manual_name'):
                    c['name'] = name or c.get('name', '')
                c['aliases'] = sorted(set(c.get('aliases', [])) | {u for u in (url, profile) if u})
                if profile:
                    c['profile_url'] = profile
                c['source_rows'] = sorted(set(c.get('source_rows', [])) | {number})
                dates = set(c.get('sent_dates', []))
                for heading, value in zip(headings, values):
                    if not (heading.startswith('sending date') or heading in ('sent date', 'last sent', 'sent dates')):
                        continue
                    for raw in value.split(';'):
                        if not raw.strip():
                            continue
                        for fmt in ('%d/%m/%y', '%d/%m/%Y', '%Y-%m-%d'):
                            try:
                                dates.add(datetime.strptime(raw.strip(), fmt).date().isoformat())
                                break
                            except ValueError:
                                pass
                        else:
                            report['invalid_dates'] += 1
                c['sent_dates'] = sorted(dates)
                if dates:
                    c['last_sent'] = max(c.get('last_sent', 0), datetime.fromisoformat(max(dates)).timestamp())
                    if not c.get('manual_due'):
                        c['due'] = c['last_sent'] + 3 * 86400
                statuses = {v.casefold() for h, v in zip(headings, values) if h == 'status'}
                if statuses & {'dnc', 'do not contact', 'unsubscribed'}:
                    c['status'] = 'dnc'
                elif c['status'] != 'dnc' and 'replied' in statuses:
                    c['status'] = 'replied'
                elif c['status'] not in ('dnc', 'replied', 'needs_check') and (dates or statuses & {'sent', 'no_reply'}):
                    c['status'] = 'no_reply'
                records[primary] = c
                # Redirect every alias when two previously separate records join.
                for k, owner in list(index.items()):
                    if owner in matches:
                        index[k] = primary
                for k in aliases(c):
                    index[k] = primary
                touched.add(primary)
                report['imported'] += 1
                if '/messaging/' in url:
                    report['message_urls'] += 1
            # This transaction holds the write lock throughout import, preserving
            # concurrent reply/opt-out observations and avoiding N full DB reads.
            db.execute('DELETE FROM contacts')
            db.executemany('INSERT INTO contacts VALUES (?,?)', [(url, json.dumps(c)) for url, c in records.items()])
            report['unique_contacts'] = sum(not c.get('archived') for c in records.values())
        return jsonify(report)

    @app.post('/api/memory/message-urls')
    @locked
    def add_message_urls():
        data = request.get_json()
        text = html.unescape(re.sub(r'\\([_&])', r'\1', data.get('text', '')))
        matches = re.findall(r'https://(?:www\.)?linkedin\.com/messaging/[^\s<>"\]|]+', text)
        urls = {}
        for raw in matches:
            url = raw.rstrip(').,;')
            p = urlparse(url)
            query = parse_qs(p.query)
            if not valid_url(url):
                continue
            if not (p.path.startswith('/messaging/thread/') and p.path.rstrip('/') != '/messaging/thread' or p.path.startswith('/messaging/compose/') and (query.get('recipient') or query.get('profileUrn'))):
                continue
            # A bare /messaging/thread/new link names no recipient; importing it
            # would create a contact that every future new thread could match.
            if not identity(url):
                continue
            url = url.replace('https://linkedin.com/', 'https://www.linkedin.com/', 1)
            urls.setdefault(identity(url), url)
        if not urls:
            return jsonify(error='Paste LinkedIn message URLs, one per line. Compose links need a recipient; profile links do not belong in this box.'), 400
        sent_date = data.get('sent_date', '')
        if sent_date:
            try:
                datetime.strptime(sent_date, '%Y-%m-%d')
            except ValueError:
                return jsonify(error='Choose a valid sending date or leave it empty.'), 400
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(['LinkedIn URL', 'Sending date 1'])
        writer.writerows((url, sent_date) for url in urls.values())
        report = import_sheet({'csv': buffer.getvalue()}).get_json()
        known = {a: c for c in all_contacts() for a in aliases(c)}
        targets = []
        for key, url in urls.items():
            c = known.get(key, {})
            targets.append(dict(url=url, name=c.get('observed_name') or c.get('name', '')))
        command = dict(id=secrets.token_urlsafe(16), action='sheet', targets=targets, created=time.time())
        with connect() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', ('commands', json.dumps([command])))
        return jsonify(**report, queued=len(targets), repeated_links=len(matches)-len(targets))

    @app.get('/api/memory/export')
    def export():
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['Name', 'LinkedIn URL', 'Status', 'Next follow-up', 'Summary', 'Next step', 'Sent dates', 'Delivery', 'Seen receipt', 'Source rows'])
        for c in all_contacts():
            values = [c.get(k, '') for k in ('name', 'url', 'status', 'due', 'summary', 'action')]
            if c.get('archived'):
                continue
            values.append(';'.join(c.get('sent_dates', [])))
            values.extend([c.get('delivery', 'unknown'), c.get('seen_label', ''), ';'.join(map(str, c.get('source_rows', [])))])
            writer.writerow(["'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@')) else v for v in values])
        return Response(out.getvalue(), mimetype='text/csv', headers={'Content-Disposition': 'attachment; filename=followups.csv'})

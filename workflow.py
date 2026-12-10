"""Local relationship planning. Suggestions never authorize sending."""
import calendar
import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timedelta
from flask import jsonify, request
import memory

STAGES = ['Connected', 'Conversation started', 'Qualified', 'Call arranged', 'Opportunity', 'Nurture']


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS relationship_workflow (key TEXT PRIMARY KEY, data TEXT NOT NULL)')


def leads():
    return memory.relationship_contacts()


def saved_states():
    with memory.connect() as db:
        init(db)
        return {k:json.loads(raw) for k,raw in db.execute('SELECT key,data FROM relationship_workflow')}


def state(c, saved=None):
    keys = [c['url'], *c.get('aliases', []), *['preview:'+k for k in c.get('preview_keys', [])]]
    if saved is None: saved = saved_states()
    records = [saved[k] for k in keys if k in saved]
    result = {'promises': {}}
    for record in sorted(records, key=lambda r: r.get('updated', 0)):
        result['promises'].update(record.get('promises', {}))
        result.update({k: v for k, v in record.items() if k != 'promises'})
    return result


def evidence(c):
    items = [dict(m, source='message') for m in c.get('messages', [])]
    if c.get('preview'):
        items.append(dict(text=c['preview'], direction=c.get('preview_direction'), date=c.get('preview_date', ''), source='preview'))
    return items


def promise_suggestions(c):
    found = {}
    for m in evidence(c):
        text = m.get('text', '')
        # Deliberately narrow: concrete commitments and explicit requests only.
        if not re.search(r"\b(?:i['’]ll|i will|we['’]ll|we will)\s+(?:send|share|call|check|follow up|contact|get back)|\b(?:contact|call|message|remind) me\b|\b(?:let['’]s|let us) (?:reconnect|speak|talk)\b", text, re.I):
            continue
        when = re.search(r'\b(tomorrow|next week|next month|in (\d{1,3}) days?|\d{4}-\d{2}-\d{2})\b', text, re.I)
        due = ''
        try:
            anchor = datetime.fromisoformat(m.get('date', '').replace('Z', '+00:00'))
            if when:
                term = when[1].lower()
                if term == 'tomorrow': target = anchor + timedelta(days=1)
                elif term == 'next week': target = anchor + timedelta(days=7)
                elif term == 'next month':
                    month = anchor.month % 12 + 1
                    year = anchor.year + (anchor.month == 12)
                    target = anchor.replace(year=year, month=month, day=min(anchor.day, calendar.monthrange(year, month)[1]))
                elif when[2]: target = anchor + timedelta(days=int(when[2]))
                else: target = datetime.fromisoformat(term)
                due = target.date().isoformat()
        except (ValueError, TypeError):
            pass
        if when and re.fullmatch(r'\d{4}-\d{2}-\d{2}', when[1]):
            try: due = datetime.fromisoformat(when[1]).date().isoformat()
            except ValueError: pass
        key = digest([re.sub(r'^You:\s*', '', text, flags=re.I).strip(), m.get('date', '')[:10]])[:20]
        found[key] = dict(id=key, quote=text, direction=m.get('direction', 'unknown'), source=m['source'], source_date=m.get('date', ''), suggested_date=due, date_note='Suggested from the message date; confirm before saving.' if due else 'Choose a date. The message does not establish an exact day.')
    return list(found.values())


def event_time(value):
    if isinstance(value, (float, int)): return value if value > 0 else 0
    try: return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, OverflowError): return 0


def latest_message(c):
    message = (c.get('messages') or [{}])[-1]
    use_history = bool(message) and (not c.get('preview') or c.get('checked', 0) > c.get('preview_checked', 0))
    return message if use_history else dict(text=c.get('preview',''), date=c.get('preview_date',''), direction=c.get('preview_direction'))


def latest_event(c):
    return event_time(latest_message(c).get('date',''))


def reply_token(c):
    m = latest_message(c)
    return digest([m.get('text',''),m.get('date',''),m.get('direction')]) if m.get('direction') == 'inbound' else ''


def describe(c, states=None):
    saved = state(c, states)
    promises = []
    for suggestion in promise_suggestions(c):
        promises.append(dict(suggestion, **saved.get('promises', {}).get(suggestion['id'], {})))
    # Keep confirmed reminders when a preview or captured message changes.
    known = {p['id'] for p in promises}
    promises += [dict(p, id=k) for k, p in saved.get('promises', {}).items() if k not in known and p.get('status') in ('confirmed', 'done')]
    started = c.get('status') in ('replied', 'no_reply') or bool(c.get('messages')) or c.get('preview_direction') in ('inbound', 'outbound') or bool(c.get('first_sent') or c.get('sent_dates'))
    stage = saved.get('stage') or ('Conversation started' if started else 'Connected')
    suggested = None
    token = reply_token(c)
    pending = bool(token and c.get('status') != 'dnc' and saved.get('handled_reply') != token)
    today = datetime.now().date().isoformat()
    attention = []
    if pending: attention.append(dict(kind='reply', reason=re.sub(r'\s+', ' ', latest_message(c).get('text','')).strip()[:180] or 'Reply text not captured.', priority=0, at=latest_event(c), date=latest_message(c).get('date','')))
    if c.get('status') != 'dnc':
        for p in promises:
            if p.get('status') == 'confirmed' and p.get('due', '') and p['due'] <= today:
                attention.append(dict(kind='promise', reason=('Overdue promise' if p['due'] < today else 'Promise due today')+': '+p.get('quote', '')[:120], priority=1, at=event_time(p['due']), promise_id=p['id'], due=p['due']))
        if c.get('due', 0) and c['due'] <= time.time() and not attention:
            attention.append(dict(kind='reminder', reason='Your follow-up reminder is due.', priority=2, at=event_time(c['due'])))
    if saved.get('snoozed_until', '') > today: attention = []
    return dict(inbox_rank=c.get('inbox_rank'), latest_date=latest_message(c).get('date',''), latest_text=latest_message(c).get('text',''), latest_at=latest_event(c), stage=stage, stage_manual=bool(saved.get('stage')), stage_suggestion=suggested if suggested and stage != suggested and not saved.get('stage') else None, stage_reason='A message or reply has been recorded.', promises=promises, reply_pending=pending, reply_token=token, attention=attention, snoozed_until=saved.get('snoozed_until', ''))


def review_rows(data):
    if not isinstance(data.get('names'), str) or not isinstance(data.get('urls'), str):
        raise ValueError('Provide recipient names and links.')
    names = data.get('names', '').strip('\r\n').splitlines()
    urls = data.get('urls', '').strip('\r\n').splitlines()
    if len(names) != len(urls) or any(bool(n.strip()) != bool(u.strip()) for n,u in zip(names,urls)):
        raise ValueError('Names and links must align row by row, including blank rows.')
    pairs=[(n.strip(),u.strip()) for n,u in zip(names,urls) if u.strip()]
    if not pairs or any(not n or not memory.record_link(u) for n,u in pairs):
        raise ValueError('Provide one name and individual LinkedIn link on each matching row.')
    saved=memory.all_contacts()
    states=saved_states()
    with memory.connect() as db:
        previews=[json.loads(r[0]) for r in db.execute('SELECT data FROM inbox_previews')]
    rows = []
    seen = set()
    index=memory.assessment_index(saved,previews)
    for i, (name, url) in enumerate(pairs):
        name, url = name.strip(), url.strip()
        assessment=memory.outreach_assessment(url,name,saved,previews,index=index)
        status=assessment['status']
        matching = index['identities'].get(memory.identity(url), [])
        has_history = any(bool(c.get('messages') or c.get('sent_dates') or c.get('last_sent')) for c in matching)
        conditional = bool(data.get('fast_live_check')) and status == 'needs_check' and 'The entered name differs from the saved recipient' not in assessment['evidence']
        if status == 'new':
            kind = 'opener'
        elif status == 'no_reply':
            kind = 'follow-up'
        elif status == 'needs_check':
            if data.get('followup_only'):
                kind = 'follow-up'
            elif has_history and data.get('followups'):
                kind = 'follow-up'
            elif data.get('openers'):
                kind = 'opener'
            else:
                kind = 'follow-up' if data.get('followups') else None
        else:
            kind = None
        groups = data.get('openers' if kind == 'opener' else 'followups', []) if kind else []
        if not isinstance(groups, list): raise ValueError('Message slots must be lists of messages.')
        groups = [[m.strip() for m in group if isinstance(m, str) and m.strip()] for group in groups if isinstance(group, list)]
        groups = [g for g in groups if g]
        eligible = bool(groups) and not (data.get('followup_only') and kind == 'opener')
        if conditional:
            reason = ('Verify before follow-up: send only if the live conversation confirms previous outgoing messages and no reply. ' if kind == 'follow-up' else 'Verify live conversation before sending opener. ') + assessment['reason']
        else:
            reason = assessment['reason']
        if any(state(c,states).get('stage') == 'Nurture' for c in matching):
            eligible = False
            reason = 'Nurture lead: use a personal conversation follow-up; excluded from generic outreach.'
        if kind and not groups: reason += ' Add a message slot for this type of recipient.'
        if any(c.get('pending_delivery') for c in matching):
            eligible=False
            reason='Delivery of the previous send is unconfirmed. Check LinkedIn before retrying.'
        identities={memory.identity(url)}
        for contact in matching: identities |= memory.aliases(contact)
        if identities & seen:
            eligible = False
            reason = 'Duplicate recipient in this batch; only the first row is eligible.'
        seen.update(identities)
        chosen = groups[i % len(groups)] if eligible else []
        bubbles = chosen if data.get('sequence_mode') else chosen[:1]
        checked=max((c.get('checked',0) for c in matching),default=0)
        rows.append(dict(requires_live_check=conditional, index=i, name=name, matched_name=assessment['matched_name'], identity_verified=assessment['identity_verified'], evidence=assessment['evidence'], url=url, status=status, kind=kind, eligible=eligible, reason=reason, template=bubbles, messages=[re.sub(r'\[name\]', lambda _: name.split()[0], m, flags=re.I) for m in bubbles], checked_at=checked))
    return rows


def review_payload(data):
    return {k:data.get(k) for k in ('names','urls','openers','followups','sequence_mode','followup_only','fast_live_check')}


def validate_review(data):
    with memory.connect() as db:
        row = db.execute('SELECT value FROM settings WHERE key=?', ('review:'+str(data.get('review_id', '')),)).fetchone()
    if not row: raise ValueError('Review the recipients and messages before starting.')
    saved = json.loads(row[0])
    rows = review_rows(data)
    if saved['expires'] < time.time() or saved['digest'] != digest([review_payload(data), rows]):
        raise ValueError('The batch or contact history changed. Review it again before starting.')
    if not any(r['eligible'] for r in rows): raise ValueError('No eligible recipients in this review.')
    return rows


def attach(app):
    @app.get('/api/memory/workspace')
    def workspace():
        states=saved_states()
        return jsonify(stages=STAGES, leads={c['url']:describe(c,states) for c in leads()})

    @app.post('/api/memory/workflow')
    def edit_workflow():
        data = request.get_json() or {}
        c = next((c for c in leads() if c['url'] == data.get('url')), None)
        if not c: return jsonify(error='Saved conversation missing.'), 404
        try:
            saved = state(c)
            with memory.connect() as db:
                init(db)
                db.execute('BEGIN IMMEDIATE')
                action = data.get('action')
                if action == 'stage':
                    if data.get('stage') not in STAGES: raise ValueError('Choose a listed relationship stage.')
                    saved['stage'] = data['stage']
                elif action == 'handled': saved['handled_reply'] = reply_token(c)
                elif action == 'snooze':
                    day = datetime.fromisoformat(data.get('date','')).date().isoformat()
                    if day <= datetime.now().date().isoformat(): raise ValueError('Choose a future day.')
                    saved['snoozed_until'] = day
                elif action == 'unsnooze': saved['snoozed_until'] = ''
                elif action == 'promise':
                    p = next((p for p in describe(c)['promises'] if p['id'] == data.get('id')), None)
                    if not p: raise ValueError('Promise suggestion missing.')
                    status = data.get('status')
                    if status not in ('confirmed','dismissed','done'): raise ValueError('Unsupported promise action.')
                    if status == 'done' and p.get('status') != 'confirmed': raise ValueError('Confirm the reminder first.')
                    if status == 'confirmed': p['due'] = datetime.fromisoformat(data.get('date','')).date().isoformat()
                    p['status'] = status
                    saved.setdefault('promises', {})[p['id']] = p
                else: raise ValueError('Unsupported workflow action.')
                saved['updated'] = time.time()
                db.execute('INSERT OR REPLACE INTO relationship_workflow VALUES (?,?)', (c['url'], json.dumps(saved)))
            return jsonify(describe(c))
        except (ValueError, TypeError) as e: return jsonify(error=str(e)), 400

    @app.post('/api/memory/review')
    def review():
        try:
            data = request.get_json() or {}
            rows = review_rows(data)
            review_id = secrets.token_urlsafe(24)
            with memory.connect() as db:
                for key, raw in db.execute("SELECT key,value FROM settings WHERE key LIKE 'review:%'").fetchall():
                    if json.loads(raw).get('expires',0) < time.time(): db.execute('DELETE FROM settings WHERE key=?',(key,))
                db.execute('INSERT INTO settings VALUES (?,?)', ('review:'+review_id, json.dumps(dict(expires=time.time()+600, digest=digest([review_payload(data), rows])))))
            return jsonify(review_id=review_id, rows=rows, eligible=sum(r['eligible'] for r in rows))
        except (ValueError, TypeError) as e: return jsonify(error=str(e)), 400

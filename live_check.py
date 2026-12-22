"""Read-only verification of the exact Outreach URL list; no compose/send operations."""
import threading
import time
from urllib.parse import urlparse
import memory
import profiles
import sending_reader

# Kept as the default profile's stop event for compatibility with existing
# callers; every profile gets its own progress record and stop event below.
stop_event = threading.Event()
lock = threading.RLock()
thread = None
_states = {}


def _state(profile_id=None):
    profile_id = profile_id or profiles.current_profile_id()
    with lock:
        state = _states.get(profile_id)
        if state is None:
            state = {
                'progress': {'running': False, 'done': 0, 'total': 0, 'results': [], 'current': '', 'error': ''},
                'stop_event': stop_event if profile_id == profiles.default_id() else threading.Event(),
                'thread': None,
            }
            _states[profile_id] = state
        return state


def snapshot(after=0, run_id=None):
    state = _state()
    with lock:
        progress = state['progress']
        if run_id is not None and run_id != progress.get('run_id'):
            after = 0
        results = progress['results']
        return dict(progress, results=[dict(r) for r in results[after:]], cursor=len(results))


def set_progress(**values):
    state = _state()
    with lock:
        state['progress'].update(values)


def any_running():
    with lock:
        return any(state['progress'].get('running') for state in _states.values())


def stop(profile_id=None):
    with lock:
        _state(profile_id)['stop_event'].set()


def recipients(data):
    names=data.get('names','').strip('\r\n').splitlines()
    urls=data.get('urls','').strip('\r\n').splitlines()
    if not names or len(names)!=len(urls): raise ValueError('Names and message URLs must align row by row.')
    rows=[]
    for name,url in zip(names,urls):
        if not name.strip() or not memory.record_link(url.strip()) or not urlparse(url.strip()).path.startswith('/messaging/'):
            raise ValueError('Every row needs a name and an individual LinkedIn message URL.')
        rows.append((name.strip(),url.strip()))
    seen=set();unique=[]
    for row in rows:
        key=memory.identity(row[1])
        if key not in seen: unique.append(row);seen.add(key)
    return unique


def classify(messages,own_name,lead_name):
    def norm(value):return memory.clean_contact_name(value).casefold().strip()
    result=[]
    for m in messages:
        sender=norm(m.get('sender',''));lead=norm(lead_name)
        direction='outbound' if sender and sender in (norm(own_name),'you','me') else 'inbound' if sender and (sender==lead or lead.startswith(sender+' ')) else 'unknown'
        result.append(dict(m,direction=direction))
    return result


def inspect(driver,api,name,url,own_name,full_history=False,stop=None):
    stop=stop or _state()['stop_event']
    driver.get(url)
    expected=memory.outreach_assessment(url,name).get('matched_name') or name
    deadline=time.monotonic()+12
    header=''
    while time.monotonic()<deadline and not stop.is_set():
        if api._logged_out(driver): raise RuntimeError('LinkedIn asked for login. Your li_at cookie is missing or expired - paste a fresh li_at in Outreach \u2192 LinkedIn session and check again.')
        if hasattr(api, '_read_header_name'):
            h_val = api._read_header_name(driver)
            candidates = [h_val] if h_val else []
        else:
            candidates = sending_reader.header_candidates(driver)
            if not isinstance(candidates, (list, tuple)): candidates = [candidates] if isinstance(candidates, str) else []
        header=next((memory.clean_contact_name(value) for value in candidates if api._names_match_simple(expected,memory.clean_contact_name(value))), '')
        if header and api._names_match_simple(expected,header):
            ready=driver.execute_script("return !!document.querySelector('.msg-s-message-list-content,.msg-s-message-list,.msg-form__contenteditable');")
            if ready: break
        stop.wait(.2)
    if stop.is_set(): raise InterruptedError('Stopped before this conversation was verified.')
    if not header or not api._names_match_simple(expected,header): raise ValueError('The opened recipient could not be verified; no sending is allowed.')
    requested=urlparse(url).path
    if requested.startswith('/messaging/thread/') and urlparse(driver.current_url).path.rstrip('/')!=requested.rstrip('/'):
        raise ValueError('LinkedIn opened a different thread. Check this URL.')
    scraped = api._scrape_full_transcript(driver, header) if hasattr(api, '_scrape_full_transcript') else None
    if scraped:
        messages = classify(scraped, own_name, header)
    else:
        loaded = sending_reader.read(driver, header, stop, timeout=10)
        if loaded is None: raise ValueError('The recipient message panel did not finish loading.')
        messages = classify(loaded, own_name, header)
    if not messages:
        if memory.outreach_assessment(url,header)['status']!='new':
            raise ValueError('Saved history exists but the live panel is empty; held for review.')
        memory.observe(url,header,[],source_url=driver.current_url,preview={'history_coverage':'empty_compose','captured_at':time.time(),'capture_note':'Verified recipient editor was empty and stable.'})
        return dict(name=header,url=url,status='new',reason='Recipient verified; no messages in the loaded compose panel.',messages=0,checked_at=time.time())
    stable=0;previous=None
    merged={}
    for _ in range(16 if full_history else 1):
        if stop.is_set(): raise InterruptedError('Stopped before this conversation was verified.')
        check_candidates = [api._read_header_name(driver)] if hasattr(api, '_read_header_name') else sending_reader.header_candidates(driver)
        if header not in [memory.clean_contact_name(value) for value in check_candidates]: raise ValueError('Conversation changed while checking.')
        for m in messages: merged[(m.get('sender'),m.get('text'),m.get('time'))]=m
        if any(m['direction']=='inbound' for m in merged.values()): break
        fingerprint=tuple(merged)
        stable=stable+1 if fingerprint==previous else 0;previous=fingerprint
        if stable>=3: break
        if not full_history: break
        scrolled=driver.execute_script("const lists=[...document.querySelectorAll('.msg-s-message-list-content')].filter(e=>e.getClientRects().length&&!e.closest('[hidden],[aria-hidden=true]'));const l=lists.length===1?lists[0]:null;if(!l)return false;let e=l;while(e.parentElement&&e.scrollHeight<=e.clientHeight)e=e.parentElement;e.scrollTop=0;e.dispatchEvent(new Event('scroll',{bubbles:true}));return true;")
        if not scrolled: raise ValueError('The message history could not be isolated for scrolling. Held for review.')
        stop.wait(.6)
        messages=classify(api._scrape_full_transcript(driver,header),own_name,header)
    messages=list(merged.values())
    profile=driver.execute_script("return document.querySelector('.msg-thread__top-controls a[href*=\"/in/\"],.msg-s-profile-card a[href*=\"/in/\"]')?.href||null;")
    c=memory.observe(url,header,messages,profile_url=profile,source_url=driver.current_url,
        preview={'history_coverage':'partial','capture_note':'Live check of loaded messages. Older unavailable messages may be missing.','captured_at':time.time()})
    assessment=memory.outreach_assessment(url,header)
    return dict(name=header,url=url,status=assessment['status'],reason=assessment['reason'],messages=len(messages),checked_at=time.time())


def run(api,rows,cookie,own_name,full_history=False):
    state=_state()
    stop=state['stop_event']
    driver=None
    try:
        options=api.Options();options.add_argument('--start-maximized')
        options.page_load_strategy='eager'
        driver=api.webdriver.Chrome(options=options)
        driver.set_page_load_timeout(25)
        driver.get('https://www.linkedin.com/')
        api.set_session_cookie(driver,cookie)
        # Direct supplied URLs follow; no feed browsing or AI calls.
        for i,(name,url) in enumerate(rows):
            if stop.is_set(): break
            set_progress(current=name)
            try: result=inspect(driver,api,name,url,own_name,full_history,stop=stop)
            except InterruptedError: break
            except RuntimeError: raise
            except Exception as error:
                result=dict(name=name,url=url,status='needs_check',reason=str(error)[:240],messages=0,checked_at=time.time())
                c=memory.remember(url,name)
                if c.get('status') not in ('replied','dnc'):memory.update(c['url'],{'status':'needs_check'})
            with lock:
                state['progress']['results'].append(result);state['progress']['done']=i+1
    except Exception as error: set_progress(error=str(error)[:240])
    finally:
        if driver:
            try: driver.quit()
            except Exception: pass
        set_progress(running=False,current='',stopped=stop.is_set(),finished_at=time.time())


def start(api,data):
    global thread
    state=_state()
    rows=recipients(data)
    cookie=data.get('li_at','').strip()
    if not cookie: raise ValueError('Add your li_at session cookie in Outreach \u2192 LinkedIn session first.')
    if any(ch.isspace() for ch in cookie) or len(cookie)<20: raise ValueError('The li_at cookie looks incomplete. Paste the full li_at value as one continuous string.')
    with memory.connect() as db:
        row=db.execute("SELECT value FROM settings WHERE key='monitor'").fetchone()
        own_saved=db.execute("SELECT value FROM settings WHERE key='own_name'").fetchone()
    import json
    own_name=data.get('own_name') or (json.loads(row[0]).get('own_name') if row else '') or (own_saved[0] if own_saved else '')
    if not own_name: raise ValueError('Save your LinkedIn display name in Sidekick settings first.')
    with lock:
        if any_running(): raise ValueError('A live check is already running.')
        with memory.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('own_name',?)",(own_name,))
        state['stop_event'].clear()
        state['progress'].update(running=True,done=0,total=len(rows),results=[],current='',error='',stopped=False,started_at=time.time(),run_id=str(time.time_ns()))
        worker=threading.Thread(target=profiles.bind(run),args=(api,rows,cookie,own_name,bool(data.get('full_history'))),daemon=True)
        state['thread']=worker
        thread=worker
        worker.start()
    return snapshot()

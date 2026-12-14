"""Read-only verification of the exact Outreach URL list; no compose/send operations."""
import threading
import time
from urllib.parse import urlparse
import memory
import profiles
import sending_reader

stop_event=threading.Event()
lock=threading.Lock()
thread=None
progress={'running':False,'done':0,'total':0,'results':[],'current':'','error':''}


def snapshot(after=0, run_id=None):
    with lock:
        if run_id is not None and run_id != progress.get('run_id'): after=0
        return dict(progress,results=[dict(r) for r in progress['results'][after:]],cursor=len(progress['results']))


def set_progress(**values):
    with lock: progress.update(values)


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


def inspect(driver,api,name,url,own_name,full_history=False):
    driver.get(url)
    expected=memory.outreach_assessment(url,name).get('matched_name') or name
    deadline=time.monotonic()+12
    header=''
    while time.monotonic()<deadline and not stop_event.is_set():
        if api._logged_out(driver): raise RuntimeError('LinkedIn requested login. Check stopped; refresh your session in Outreach.')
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
        stop_event.wait(.2)
    if stop_event.is_set(): raise InterruptedError('Stopped before this conversation was verified.')
    if not header or not api._names_match_simple(expected,header): raise ValueError('The opened recipient could not be verified; no sending is allowed.')
    requested=urlparse(url).path
    if requested.startswith('/messaging/thread/') and urlparse(driver.current_url).path.rstrip('/')!=requested.rstrip('/'):
        raise ValueError('LinkedIn opened a different thread. Check this URL.')
    scraped = api._scrape_full_transcript(driver, header) if hasattr(api, '_scrape_full_transcript') else None
    if scraped:
        messages = classify(scraped, own_name, header)
    else:
        loaded = sending_reader.read(driver, header, stop_event, timeout=10)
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
        if stop_event.is_set(): raise InterruptedError('Stopped before this conversation was verified.')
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
        stop_event.wait(.6)
        messages=classify(api._scrape_full_transcript(driver,header),own_name,header)
    messages=list(merged.values())
    profile=driver.execute_script("return document.querySelector('.msg-thread__top-controls a[href*=\"/in/\"],.msg-s-profile-card a[href*=\"/in/\"]')?.href||null;")
    c=memory.observe(url,header,messages,profile_url=profile,source_url=driver.current_url,
        preview={'history_coverage':'partial','capture_note':'Live check of loaded messages. Older unavailable messages may be missing.','captured_at':time.time()})
    assessment=memory.outreach_assessment(url,header)
    return dict(name=header,url=url,status=assessment['status'],reason=assessment['reason'],messages=len(messages),checked_at=time.time())


def run(api,rows,cookie,own_name,full_history=False):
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
            if stop_event.is_set(): break
            set_progress(current=name)
            try: result=inspect(driver,api,name,url,own_name,full_history)
            except InterruptedError: break
            except RuntimeError: raise
            except Exception as error:
                result=dict(name=name,url=url,status='needs_check',reason=str(error)[:240],messages=0,checked_at=time.time())
                c=memory.remember(url,name)
                if c.get('status') not in ('replied','dnc'):memory.update(c['url'],{'status':'needs_check'})
            with lock:
                progress['results'].append(result);progress['done']=i+1
    except Exception as error: set_progress(error=str(error)[:240])
    finally:
        if driver:
            try: driver.quit()
            except Exception: pass
        set_progress(running=False,current='',stopped=stop_event.is_set(),finished_at=time.time())


def start(api,data):
    global thread
    rows=recipients(data)
    cookie=data.get('li_at','').strip()
    if not cookie: raise ValueError('Add your LinkedIn session in Outreach connection settings first.')
    with memory.connect() as db:
        row=db.execute("SELECT value FROM settings WHERE key='monitor'").fetchone()
        own_saved=db.execute("SELECT value FROM settings WHERE key='own_name'").fetchone()
    import json
    own_name=data.get('own_name') or (json.loads(row[0]).get('own_name') if row else '') or (own_saved[0] if own_saved else '')
    if not own_name: raise ValueError('Save your LinkedIn display name in Sidekick settings first.')
    with lock:
        if progress['running']: raise ValueError('A live check is already running.')
        with memory.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('own_name',?)",(own_name,))
        stop_event.clear()
        progress.update(running=True,done=0,total=len(rows),results=[],current='',error='',stopped=False,started_at=time.time(),run_id=str(time.time_ns()))
        thread=threading.Thread(target=profiles.bind(run),args=(api,rows,cookie,own_name,bool(data.get('full_history'))),daemon=True)
        thread.start()
    return snapshot()

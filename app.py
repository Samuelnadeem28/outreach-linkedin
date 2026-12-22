import sending_reader
import runtime
from flask import Flask, render_template, request, jsonify, send_file
import threading
import time
import random
import queue
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.action_chains import ActionChains
import pyperclip
import traceback
from selenium.webdriver.support.wait import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import re
import io
import os
import json
import datetime
from urllib.parse import urlparse
try:
    import requests
except ImportError:
    requests = None
try:
    import keyboard  # system-wide hotkey (global Esc to abort)
except ImportError:
    keyboard = None
try:
    import openpyxl
except ImportError:
    openpyxl = None

# ---------------------------------------------------------------------------
# LinkedIn DM Automation
# Mirrors the philosophy of the Instagram bot: full control, live logs,
# anti-detection, human-like behavior. Uses the li_at session cookie.
# ---------------------------------------------------------------------------

# API keys stay in local_settings.json (ignored by Git) or GEMINI_API_KEY.
try:
    with open(os.path.join(os.path.dirname(__file__), "local_settings.json"), encoding="utf-8") as _f:
        _local_keys = json.load(_f).get("gemini_keys", [])
except (OSError, ValueError):
    _local_keys = []
_env_key = os.environ.get("GEMINI_API_KEY")
_keys = ([_env_key] if _env_key else []) + _local_keys
GEMINI_MODELS = [("gemini-2.5-flash-lite" if i == 1 else "gemini-2.5-flash", key) for i, key in enumerate(dict.fromkeys(_keys)) if key]


def _gemini_generate(prompt, timeout=25):
    """Call Gemini, rotating configured keys/models. Returns raw text or None."""
    if requests is None:
        return None
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    for model, key in GEMINI_MODELS:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            r = requests.post(url, json=payload, timeout=timeout)
            if r.status_code != 200:
                continue
            data = r.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception:
            continue
    return None


def _names_match_simple(expected, found):
    if not expected or not found:
        return False
    exp = re.findall(r"\w+", expected.casefold())
    fnd = re.findall(r"\w+", found.casefold())
    return bool(exp) and len(exp) <= len(fnd) and exp == fnd[:len(exp)]


def _recipient_names_match(expected, found):
    """Confirm opened chat header belongs to expected recipient (supports first/last/partial entries)."""
    if _names_match_simple(expected, found):
        return True
    if not expected or not found:
        return False
    exp = re.findall(r"\w+", expected.casefold())
    fnd = re.findall(r"\w+", found.casefold())
    if not exp or not fnd or len(exp) > len(fnd):
        return False
    if all(w in fnd for w in exp):
        return True
    if len(exp) == 1 and len(exp[0]) >= 4 and any(w.startswith(exp[0]) for w in fnd):
        return True
    return False


def _message_signature(text):
    """Punctuation-insensitive signature so sent messages are matched even when
    LinkedIn re-renders quotes, dashes, emoji or paragraph breaks."""
    return re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).strip()


def _message_matches(needle_sig, haystack):
    if not needle_sig:
        return False
    return needle_sig in _message_signature(haystack)


def _speaker_role(sender, lead_name="", header_name="", own_name="", direction_hint=None):
    """Accurately identify whether a transcript message is from 'me', 'lead', or 'unknown'.
    Never mislabels an unrecognized sender or lead name as 'me'."""
    if direction_hint == "outbound":
        return "me"
    if direction_hint == "inbound":
        return "lead"
    raw = (sender or "").strip()
    if not raw:
        return "unknown"
    tokens = re.findall(r"\w+", raw.casefold())
    if not tokens:
        return "unknown"
    joined = " ".join(tokens)
    if joined in ("you", "me"):
        return "me"
    if own_name:
        own_tokens = re.findall(r"\w+", own_name.casefold())
        # Only a full own-name match identifies the account owner. A lead whose
        # name happens to be a subset of the owner's name (e.g. a contact called
        # "Samuel" while the owner is "Samuel Nadeem") used to be misread as
        # "me" and then dropped from the header candidates, so the follow-up
        # failed with "header read: nothing".
        if own_tokens and (tokens == own_tokens or (len(tokens) > len(own_tokens) and tokens[:len(own_tokens)] == own_tokens)):
            return "me"
    for ref in (header_name, lead_name):
        if not ref:
            continue
        if _recipient_names_match(ref, raw) or _recipient_names_match(raw, ref):
            return "lead"
    return "unknown"


def _detect_own_name(driver):
    """Read the logged-in user's display name from LinkedIn UI or saved settings."""
    saved = ""
    try:
        with memory.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key='own_name'").fetchone()
            mon = db.execute("SELECT value FROM settings WHERE key='monitor'").fetchone()
            saved = (row[0] if row else "") or (json.loads(mon[0]).get("own_name", "") if mon else "")
    except Exception:
        saved = ""
    detected = ""
    try:
        raw = driver.execute_script(r"""
        const selectors = [
            'img.global-nav__me-photo[alt]',
            '.global-nav__me img[alt]',
            '.feed-identity-module__actor-meta a',
            'button.global-nav__primary-link-me-menu-trigger img[alt]'
        ];
        for (const s of selectors) {
            const el = document.querySelector(s);
            if (!el) continue;
            const txt = (el.getAttribute('alt') || el.innerText || el.textContent || '').trim();
            if (txt) return txt;
        }
        return '';
        """) or ""
        raw = re.sub(r'^(?:photo of|view)\s+', '', raw.strip(), flags=re.I)
        raw = re.sub(r"['’]s\s+profile$", '', raw.strip(), flags=re.I).strip()
        if raw and raw.lower() not in ("me", "you", "linkedin", "profile", "menu"):
            detected = raw
    except Exception:
        pass
    final_name = detected or saved.strip()
    if final_name and not saved.strip():
        try:
            with memory.connect() as db:
                db.execute("INSERT OR REPLACE INTO settings VALUES ('own_name',?)", (final_name,))
        except Exception:
            pass
    return final_name


def ai_classify_state(lead_name, transcript, seen_by_lead, known_pitches=None, header_name="", own_name=""):
    """Classify the conversation strictly:
      - "new"            : No real human messages yet. Safe to send OPENER.
      - "no_reply"       : ME sent initial outreach, LEAD never replied OR reacted. Safe to send FOLLOW-UP.
      - "replied"        : LEAD replied OR reacted in any way. DO NOT send anything.
      - "existing_convo" : LEAD messaged ME first OR a conversation is already happening/finished. DO NOT send anything.
    Returns (state, reason) or (None, reason) if the AI is unavailable."""
    display_lead = header_name or lead_name
    lines = []
    for m in transcript:
        role = _speaker_role(m.get("sender", ""), lead_name, header_name, own_name, m.get("direction"))
        raw_sender = (m.get("sender") or "").strip()
        if role == "lead":
            who = f"LEAD ({raw_sender or display_lead})"
        elif role == "me":
            who = f"ME ({raw_sender or own_name or 'the outreacher'})"
        else:
            who = f"PARTICIPANT (sender='{raw_sender or 'unknown'}')"
        stamp = f"[{m['time']}] " if m.get("time") else ""
        react_str = f" [REACTIONS: {', '.join(m['reactions'])}]" if m.get("reactions") else ""
        lines.append(f"{stamp}{who}: {m.get('text','').strip()}{react_str}")
    convo = "\n".join(lines) if lines else "(no prior messages)"

    ref = ""
    if known_pitches:
        sample = "\n---\n".join(p.strip() for p in known_pitches[:8] if p and p.strip())
        if sample:
            ref = (f"\nFor reference, ME's outreach/pitch templates look like:\n<<<\n{sample}\n>>>\n")

    prompt = f"""You are a strict, clever LinkedIn outreach safety analyzer.
"ME" is the account owner ({own_name or 'the outreacher'}).
"LEAD" is the recipient ({display_lead}).

Classify the conversation into EXACTLY ONE of these four states:
1. "replied": ME sent a message AND the LEAD responded in ANY way — even a 1-word reply ("ok", "thanks"), an emoji, a thumbs-up/reaction, a question, a decline, or any [REACTIONS: ...]. Do NOT send a follow-up.
2. "existing_convo": The LEAD messaged ME FIRST (before any outreach from ME), OR there is already an ongoing or completed conversation (back-and-forth, call recap, off-platform move, friendly chat, etc.), even if ME never sent a cold pitch yet! Do NOT send an opener AND do NOT send a follow-up.
3. "no_reply": STRICTLY ONLY when ME clearly sent initial cold outreach message(s) AND the LEAD has NEVER replied, NEVER messaged before, and NEVER reacted (zero inbound messages, zero reactions). Only a seen receipt without reply/reaction counts as silence.
4. "new": STRICTLY ONLY when there are NO real human messages or reactions at all (completely empty, or only automated LinkedIn connection acceptance notices). If ANY real message exists from anyone, NEVER choose "new".

Think carefully about who wrote each message based on both sender labels and the message wording itself (e.g. if a PARTICIPANT message addresses ME by name or asks ME a question, that message is from the LEAD -> "existing_convo" or "replied"!). When in doubt between sending and skipping, ALWAYS choose "existing_convo" or "replied".
{ref}
CONVERSATION (oldest to newest):
{convo}

Lead has seen ME's last message: {seen_by_lead}

Respond ONLY with JSON: {{"state":"new|no_reply|replied|existing_convo","reason":"one short sentence"}}"""
    raw = _gemini_generate(prompt)
    if not raw:
        return None, "AI unavailable (network/quota)"
    try:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        obj = json.loads(match.group(0) if match else raw)
        state = str(obj.get("state", "")).strip().lower()
        reason = str(obj.get("reason", "")).strip()
        if state in ("new", "no_reply", "replied", "existing_convo"):
            return state, reason
    except Exception:
        pass
    return None, "AI returned an unclear answer"


# Behavior intervals (how often, in number of messages sent)
SCROLL_FEED_EVERY = 5
VISIT_SECTION_EVERY = 8
SESSION_REFRESH_EVERY = 15

automation_thread = None


class ProfileEvent:
    """Event-like proxy bound to the active account's runtime state.

    Web requests resolve the account from the browser, while background jobs
    run inside profiles.bind() so they resolve the account that started them.
    """

    def __init__(self, key):
        self.key = key

    def _event(self):
        return runtime.state()[self.key]

    def set(self):
        return self._event().set()

    def clear(self):
        return self._event().clear()

    def is_set(self):
        return self._event().is_set()

    def wait(self, timeout=None):
        return self._event().wait(timeout)


pause_event = ProfileEvent('pause_event')
stop_event = ProfileEvent('stop_event')
worker_start_lock = threading.Lock()
skip_event = ProfileEvent('skip_event')  # abort/skip the CURRENT lead during the review window
dm_status_dict = {}
run_metrics = {}


def should_log(line):
    # Filter out stacktrace and technical lines so the UI stays clean
    stacktrace_patterns = [
        r'GetHandleVerifier',
        r'BaseThreadInitThunk',
        r'RtlGetAppContainerNamedObjectPath',
        r'Stacktrace:',
        r'\(Session info:',
        r'No symbol',
        r'\(No symbol\)',
        r'\[0x[0-9a-fA-F]+\]',
        r'webdriver-manager',
        r'Traceback \(most recent call last\):',
        r'File ".*", line',
    ]
    for pat in stacktrace_patterns:
        if re.search(pat, line):
            return False
    return True


class ProfileLogQueue:
    """Log queue belonging to the active account.

    Background threads are bound to their profile by profiles.bind(), while
    web requests resolve the account from the browser cookie, so the same
    proxy keeps each account's activity separate.
    """

    def put(self, item, block=True, timeout=None):
        if should_log(str(item)):
            runtime.state()['logs'].put(item, block, timeout)

    def get_nowait(self):
        return runtime.state()['logs'].get_nowait()

    @property
    def queue(self):
        return runtime.state()['logs'].queue

    @property
    def mutex(self):
        return runtime.state()['logs'].mutex


log_queue = ProfileLogQueue()


def _running_for_current(kind):
    thread = runtime.state().get(kind)
    return bool(thread and thread.is_alive())


# System-wide abort hotkey — fires no matter which window is focused (the
# LinkedIn Chrome window, a folder, anywhere), unlike the in-page Esc listener.
GLOBAL_SKIP_HOTKEY = "esc"
_hotkey_registered = False


def register_global_hotkey():
    """Register the OS-level skip hotkey. Non-fatal if the OS blocks it —
    the in-page Esc and the red button keep working regardless."""
    global _hotkey_registered
    if keyboard is None or _hotkey_registered:
        return
    def _on_skip():
        runtime.set_all('skip_event')
        message = "[SKIP] Global Esc pressed — aborting current message."
        owner = runtime.active_profile('automation_thread')
        if owner:
            profiles.bind_with(owner, lambda: log_queue.put(message))()
        else:
            log_queue.put(message)
    try:
        keyboard.add_hotkey(GLOBAL_SKIP_HOTKEY, _on_skip, suppress=False)
        _hotkey_registered = True
    except Exception:
        pass


def human_mouse_move(driver, duration=1.5):
    try:
        actions = ActionChains(driver)
        width = driver.execute_script("return window.innerWidth;")
        height = driver.execute_script("return window.innerHeight;")
        start_x = random.randint(0, width - 1)
        start_y = random.randint(0, height - 1)
        actions.move_by_offset(start_x, start_y)
        actions.perform()
        t_end = time.time() + duration
        while time.time() < t_end:
            x = random.randint(-50, 50)
            y = random.randint(-50, 50)
            start_x = min(max(start_x + x, 0), width - 1)
            start_y = min(max(start_y + y, 0), height - 1)
            actions.move_by_offset(x, y)
            actions.perform()
            time.sleep(random.uniform(0.1, 0.3))
        actions.move_by_offset(-start_x, -start_y)
        actions.perform()
    except Exception as e:
        log_queue.put(f"[WARN] Mouse move failed: {e}")


def wait_and_find(driver, by, value, timeout=30):
    for _ in range(timeout * 2):
        try:
            el = driver.find_element(by, value)
            if el.is_displayed():
                return el
        except Exception:
            pass
        time.sleep(0.5)
    log_queue.put(f"[ERROR] Element not found: {value}")
    return None


def safe_click(element, desc, retries=3):
    for attempt in range(retries):
        try:
            element.click()
            time.sleep(1.2)
            return True
        except Exception as e:
            log_queue.put(f"[WARN] {desc} click intercepted: {e} (attempt {attempt+1})")
            time.sleep(1.5)
    log_queue.put(f"[FAIL] {desc} could not be clicked after {retries} attempts.")
    return False


def dismiss_overlays(driver):
    """Dismiss common LinkedIn popups (cookie banners, message focus prompts, etc.).
    Never clicks buttons inside messaging panes or dialogs containing a textbox."""
    dismiss_xpaths = [
        '//button[@aria-label="Dismiss" and not(ancestor::*[contains(@class,"msg") or .//*[@role="textbox"]])]',
        '//button[contains(@aria-label, "Dismiss") and not(ancestor::*[contains(@class,"msg") or .//*[@role="textbox"]])]',
        '//button[text()="Got it" and not(ancestor::*[contains(@class,"msg") or .//*[@role="textbox"]])]',
        '//button[(text()="Accept cookies" or text()="Accept") and not(ancestor::*[contains(@class,"msg") or .//*[@role="textbox"]])]',
    ]
    for xp in dismiss_xpaths:
        try:
            btns = driver.find_elements(By.XPATH, xp)
            for b in btns:
                if b.is_displayed():
                    b.click()
                    time.sleep(0.5)
        except Exception:
            pass


def set_session_cookie(driver, li_at):
    driver.delete_all_cookies()
    driver.add_cookie({
        'name': 'li_at',
        'value': li_at,
        'domain': '.linkedin.com',
        'path': '/',
        'secure': True
    })


def scroll_feed(driver, rounds=None):
    """Go to the home feed and scroll a bit to look organic."""
    try:
        log_queue.put("[INFO] Scrolling feed to look organic...")
        driver.get("https://www.linkedin.com/feed/")
        time.sleep(random.uniform(2, 4))
        rounds = rounds or random.randint(3, 6)
        for _ in range(rounds):
            if stop_event.is_set():
                break
            driver.execute_script("window.scrollBy(0, arguments[0]);", random.randint(300, 700))
            time.sleep(random.uniform(1.0, 2.5))
    except Exception as e:
        log_queue.put(f"[WARN] Feed scroll failed: {e}")


def visit_section(driver):
    """Occasionally browse a normal LinkedIn section to mimic real usage."""
    sections = [
        ("https://www.linkedin.com/feed/", "home feed"),
        ("https://www.linkedin.com/mynetwork/", "My Network"),
        ("https://www.linkedin.com/notifications/", "Notifications"),
        ("https://www.linkedin.com/in/me/", "own profile"),
    ]
    url, name = random.choice(sections)
    try:
        log_queue.put(f"[INFO] Visiting {name} to mimic browsing...")
        driver.get(url)
        time.sleep(random.uniform(2, 4))
        driver.execute_script("window.scrollBy(0, arguments[0]);", random.randint(200, 500))
        time.sleep(random.uniform(1, 2))
    except Exception as e:
        log_queue.put(f"[WARN] Visit section failed: {e}")


# ---------------------------------------------------------------------------
# SCRAPER — read the FULL history of each conversation (top to bottom),
# then let the AI write CRM notes. Runs in its own thread, separate from
# the outreach run.
# ---------------------------------------------------------------------------
scrape_thread = None
scrape_stop = threading.Event()
scrape_results = []                      # list of per-lead dicts
scrape_status = {"running": False, "done": 0, "total": 0}

_HEADER_XPATHS = [
    '//*[contains(@class, "msg") or contains(@class, "compose")]//span[contains(@class, "artdeco-pill__text") and normalize-space()]',
    '//span[contains(@class, "artdeco-pill__text") and normalize-space()]',
    '//button[starts-with(@aria-label, "Remove ") or starts-with(@aria-label, "remove ")]',
    '//*[contains(@class, "msg-s-profile-card")]//a[contains(@class, "profile-card-one-to-one__profile-link")]//span[normalize-space()]',
    '//*[contains(@class, "msg-s-profile-card")]//span[contains(@class, "truncate") and normalize-space()]',
    '//*[contains(@class, "msg-overlay-bubble-header__title")]//span[normalize-space()]',
    '//h2[contains(@class, "msg-entity-lockup__entity-title")]',
    '//a[contains(@class, "msg-thread__link-to-profile")]//span[normalize-space()]',
    '//*[contains(@class, "msg-thread") or contains(@class, "msg-overlay-conversation-bubble") or contains(@class, "msg-convo-wrapper")]//a[contains(@href, "/in/") and not(ancestor::*[contains(@class,"msg-s-message-list")])]',
    '//main//header//a[contains(@href, "/in/")] | //main//header//h2 | //*[@role="main"]//header//a[contains(@href, "/in/")] | //*[@role="main"]//header//h2',
]
_GENERIC_LABELS = {"new message", "messaging", "compose", "to", "to:", "write a message", "new group", ""}


def _clean_header_candidate(text):
    t = (text or "").replace("\r", "\n").split("\n")[0].strip()
    t = re.sub(r"^remove\s+", "", t, flags=re.I)
    t = re.sub(r"\s+from\s+recipients?$", "", t, flags=re.I)
    t = re.sub(r"^view\s+(.+?)['’]s\s+profile$", r"\1", t, flags=re.I)
    t = re.split(r"\s+\b(?:status is|mobile|active)\b", t, maxsplit=1, flags=re.I)[0].strip()
    return t


def _read_header_name(driver):
    for xp in _HEADER_XPATHS:
        try:
            for el in driver.find_elements(By.XPATH, xp):
                if el.is_displayed():
                    raw = el.text.strip() or (el.get_attribute("aria-label") or "").strip()
                    t = _clean_header_candidate(raw)
                    if t and t.lower() not in _GENERIC_LABELS and not any(x in t.casefold() for x in ("messaging overlay", "press enter", "list of conversations")):
                        return t
        except Exception:
            pass
    return None


def _logged_out(driver):
    try:
        u = driver.current_url
        return "login" in u or "authwall" in u or "checkpoint" in u
    except Exception:
        return False


def _load_full_history(driver, max_scrolls=80):
    """Scroll the message list to the very top so LinkedIn lazy-loads the
    entire conversation from the first message onward."""
    stable = 0
    prev = -1
    for _ in range(max_scrolls):
        if scrape_stop.is_set():
            break
        try:
            cnt = len(driver.find_elements(By.XPATH, '//*[contains(@class, "msg-s-event-listitem")]'))
        except Exception:
            cnt = 0
        if cnt == prev:
            stable += 1
            if stable >= 3 and cnt > 0:
                break
        else:
            stable = 0
        prev = cnt
        try:
            driver.execute_script(
                "const l=document.querySelector('.msg-s-message-list-content')||document.querySelector('.msg-s-message-list');"
                "if(l){let e=l;while(e&&e.scrollHeight<=e.clientHeight)e=e.parentElement;(e||l).scrollTop=0;}"
            )
        except Exception:
            pass
        time.sleep(1.3)


def _scrape_full_transcript(driver, expected_name=None):
    if expected_name:
        # A live check must never mix a hidden inbox or another conversation pane.
        script = r"""
        const clean=s=>(s||'').replace(/\s+/g,' ').trim().toLowerCase();
        const visible=e=>!!e.getClientRects().length&&!e.closest('[hidden],[aria-hidden="true"]');
        const lists=[...document.querySelectorAll('.msg-s-message-list-content')].filter(visible);
        const matching=lists.filter(list=>{const panel=list.closest('.msg-thread,.msg-conversation-container,.msg-overlay-conversation-bubble');return panel&&[...panel.querySelectorAll('.msg-thread__link-to-profile,.msg-entity-lockup__entity-title,.msg-overlay-bubble-header__title,.msg-thread__top-controls a[href*="/in/"]')].some(el=>visible(el)&&clean(el.textContent)===clean(arguments[0]));});
        const list=matching.length===1?matching[0]:lists.length===1?lists[0]:null;
        if(!list)return [];
        let sender='',day='',clock='';const out=[];
        for(const el of list.querySelectorAll('.msg-s-message-list__time-heading,.msg-s-event-listitem')){
          if(el.matches('.msg-s-message-list__time-heading')){day=el.innerText.trim();continue;}
          const name=el.querySelector('.msg-s-message-group__name')?.innerText.trim();if(name)sender=name;
          const stamp=el.querySelector('.msg-s-message-group__timestamp')?.innerText.trim();if(stamp)clock=stamp;
          const body=el.querySelector('.msg-s-event-listitem__body');
          if(body&&visible(body)&&body.innerText.trim())out.push({sender,text:body.innerText.trim(),time:[day,clock].join(' ').trim()});
        }return out;
        """
        return driver.execute_script(script,expected_name) or []
    js = (
        "const items=document.querySelectorAll('.msg-s-event-listitem');"
        "let sender='',day='';const out=[];"
        "document.querySelectorAll('.msg-s-message-list-content > li').forEach(li=>{"
        "  const dh=li.querySelector('.msg-s-message-list__time-heading');"
        "  if(dh&&dh.innerText.trim())day=dh.innerText.trim();"
        "  li.querySelectorAll('.msg-s-event-listitem').forEach(it=>{"
        "    const n=it.querySelector('.msg-s-message-group__name');"
        "    if(n&&n.innerText.trim())sender=n.innerText.trim();"
        "    const ts=it.querySelector('.msg-s-message-group__timestamp');"
        "    const b=it.querySelector('.msg-s-event-listitem__body');"
        "    if(b&&b.innerText.trim())out.push({sender:sender,text:b.innerText.trim(),time:(day+' '+(ts?ts.innerText.trim():'')).trim()});"
        "  });"
        "});"
        "return out;"
    )
    try:
        return driver.execute_script(js) or []
    except Exception:
        return []


def _extract_phones(transcript):
    """Pull phone numbers out of a conversation (e.g. a WhatsApp handoff)."""
    text = " ".join(m.get("text", "") for m in transcript)
    out, seen = [], set()
    for c in re.findall(r'(\+?\d[\d\s\-()]{7,}\d)', text):
        digits = re.sub(r'\D', '', c)
        # 9–15 digits, and either an international '+' or grouping separators
        # (avoids matching plain 8-digit dates / order numbers).
        if 9 <= len(digits) <= 15 and (c.strip().startswith('+') or re.search(r'[\s\-()]', c)):
            if digits not in seen:
                seen.add(digits)
                out.append(c.strip())
    return out


def ai_lead_notes(lead_name, transcript):
    """AI-written CRM notes for one conversation. Returns a dict or None."""
    lines = []
    for m in transcript:
        who = f"LEAD ({lead_name})" if _names_match_simple(lead_name, m.get("sender", "")) else "ME"
        lines.append(f"{who}: {m.get('text','').strip()}")
    convo = "\n".join(lines) if lines else "(no messages)"
    phones = _extract_phones(transcript)
    phone_hint = f"\nPhone-like numbers detected in the chat: {phones}" if phones else ""
    prompt = f"""You are a CRM assistant for a Dubai real-estate advisor (ME).
Read the conversation with LEAD ({lead_name}) and write concise, useful notes.

CONVERSATION (oldest to newest):
{convo}{phone_hint}

Follow-up rule (be strict):
- "moved": a phone number was exchanged OR the chat clearly moved to WhatsApp / phone / email. This is a GOOD, WON lead now handled OFF LinkedIn — do NOT recommend a LinkedIn follow-up. Set "state" to "converted".
- "recommended": ME reached out but the LEAD has NOT replied AT ALL — pure silence — so a nudge is worth it.
- "optional": the LEAD replied even a little, OR any real back-and-forth is underway. ME may follow up manually or skip — NOT an automated re-pitch.
- "skip": the LEAD declined, said not interested, or the matter is closed.

Return ONLY JSON:
{{"summary":"1-2 sentence relationship summary",
"state":"new|no_reply|replied|in_conversation|interested|not_interested|deal_progressing|converted",
"last_from":"me|lead|none",
"followup":"moved|recommended|optional|skip",
"channel":"linkedin|whatsapp|phone|email|other",
"phone":"the number shared if any, else empty",
"suggested_action":"one concrete next step ME should take",
"key_facts":"budget / interests / objections / timeline if mentioned, else 'none noted'"}}"""
    raw = _gemini_generate(prompt)
    if not raw:
        return None
    try:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        obj = json.loads(m.group(0) if m else raw)
        if phones and not obj.get("phone"):
            obj["phone"] = phones[0]
        return obj
    except Exception:
        return None


def run_scrape(li_at, leads, do_notes):
    global scrape_results, scrape_status, scrape_stop
    state = runtime.state()
    scrape_results = state['scrape_results']
    scrape_results.clear()
    scrape_status = state['scrape_status']
    scrape_status.clear()
    scrape_status.update(running=True, done=0, total=len(leads))
    scrape_stop = state['scrape_stop']
    scrape_stop.clear()
    driver = None
    try:
        log_queue.put(f"[SCRAPE] Starting scrape of {len(leads)} conversations...")
        options = Options()
        for a in ["--start-maximized", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
                  "--disable-extensions", "--disable-plugins"]:
            options.add_argument(a)
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option('useAutomationExtension', False)
        driver = webdriver.Chrome(options=options)
        driver.get("https://www.linkedin.com/")
        set_session_cookie(driver, li_at)
        driver.refresh()
        time.sleep(3)
        dismiss_overlays(driver)
        if _logged_out(driver):
            log_queue.put("[ERROR] Not logged in — li_at cookie invalid or expired.")
            driver.quit()
            scrape_status["running"] = False
            return
        log_queue.put("[SCRAPE] Logged in. Reading conversations...")

        for name, url in leads:
            if scrape_stop.is_set():
                log_queue.put("[SCRAPE] Stopped.")
                break
            res = {"name": name, "url": url, "header": None, "messages": [], "count": 0,
                   "note": None, "error": None, "scraped_at": datetime.datetime.now().isoformat(timespec="seconds")}
            try:
                driver.get(url)
                time.sleep(random.uniform(3, 5))
                dismiss_overlays(driver)
                if _logged_out(driver):
                    log_queue.put("[ERROR] Session logged out mid-scrape. Stopping.")
                    break
                header = _read_header_name(driver)
                res["header"] = header
                if not res["name"]:
                    res["name"] = header or "Unknown"
                _load_full_history(driver)
                msgs = _scrape_full_transcript(driver)
                res["messages"] = msgs
                res["count"] = len(msgs)
                log_queue.put(f"[SCRAPE] {res['name']}: {len(msgs)} messages captured.")
                if do_notes and msgs:
                    # AI summary only when there's an actual conversation (the lead replied).
                    # Pure no-reply outreach needs no summary — just flag it for a follow-up.
                    lead_replied = any(_names_match_simple(res["name"], m.get("sender", "")) for m in msgs)
                    if lead_replied:
                        note = ai_lead_notes(res["name"], msgs)
                        res["note"] = note
                        if note:
                            log_queue.put(f"[AI] Note · {res['name']}: {note.get('summary','')}")
                    else:
                        phones = _extract_phones(msgs)
                        if phones:
                            res["note"] = {
                                "summary": "Contact details shared — likely continuing on WhatsApp/phone.",
                                "state": "converted", "last_from": "me", "followup": "moved",
                                "channel": "whatsapp", "phone": phones[0],
                                "suggested_action": "Continue the conversation on WhatsApp.",
                                "key_facts": "phone: " + phones[0],
                            }
                            log_queue.put(f"[SCRAPE] {res['name']}: number shared — marked moved to WhatsApp.")
                        else:
                            res["note"] = {
                                "summary": "You reached out; no reply yet.",
                                "state": "no_reply", "last_from": "me", "followup": "recommended",
                                "channel": "linkedin", "phone": "",
                                "suggested_action": "Send a follow-up nudge.", "key_facts": "none noted",
                            }
                            log_queue.put(f"[SCRAPE] {res['name']}: no reply yet — follow-up recommended (no AI summary needed).")
            except Exception as e:
                res["error"] = str(e)
                log_queue.put(f"[FAIL] Scrape {res['name']}: {e}")
            if not res.get("error"):
                memory.observe(url, res["name"], res.get("messages", []))
            scrape_results.append(res)
            scrape_status["done"] += 1
            time.sleep(random.uniform(2, 4))

        log_queue.put(f"[SCRAPE] Finished — {scrape_status['done']} conversations scraped.")
        driver.quit()
    except Exception as e:
        log_queue.put(f"[ERROR] Scrape crashed: {e}")
        try:
            if driver:
                driver.quit()
        except Exception:
            pass
    finally:
        scrape_status["running"] = False


import memory
import profiles

app = Flask(__name__)
memory.attach(app, ai_lead_notes)


@app.route("/")
def index():
    accounts = profiles.overview()
    current = next((p for p in accounts["profiles"] if p["id"] == accounts["current"]), accounts["profiles"][0])
    return render_template(
        "index.html",
        profile_list=accounts["profiles"],
        current_profile=accounts["current"],
        current_name=current["name"],
        current_initials=current["initials"],
        current_color=current["color"],
        has_profile_choice=accounts["has_choice"],
    )


@app.route("/scrape", methods=["POST"])
def scrape():
    import live_check
    if live_check.any_running():
        return jsonify(status='error',message='A live recipient check is running.'), 409
    global scrape_thread
    if runtime.any_thread('scrape_thread'):
        return jsonify({"status": "already_running"})
    if runtime.any_thread('automation_thread'):
        return jsonify({"status": "error", "message": "Stop the outreach run before scraping."})
    data = request.json or {}
    li_at = data.get("li_at")
    if not li_at:
        return jsonify({"status": "error", "message": "Paste your li_at cookie in Setup first."})
    names = [n.strip() for n in data.get("names", "").split("\n") if n.strip()]
    urls = [u.strip() for u in data.get("urls", "").split("\n") if u.strip()]
    if not urls:
        return jsonify({"status": "error", "message": "Add at least one conversation URL to scrape."})
    if names and len(names) != len(urls):
        return jsonify({"status": "error", "message": f"Names ({len(names)}) and URLs ({len(urls)}) count mismatch."})
    leads = list(zip(names, urls)) if names and len(names) == len(urls) else [("", u) for u in urls]
    do_notes = data.get("ai_notes", True)
    scrape_thread = threading.Thread(target=profiles.bind(run_scrape), args=(li_at, leads, do_notes))
    runtime.state()['scrape_thread'] = scrape_thread
    scrape_thread.start()
    return jsonify({"status": "started", "total": len(leads)})


@app.route('/api/memory/live-check', methods=['GET','POST'])
def live_recipient_check():
    import live_check
    import sys
    if request.method=='GET':
        try: after=max(0,int(request.args.get('after',0)))
        except ValueError: return jsonify(error='Invalid progress cursor'),400
        return jsonify(live_check.snapshot(after,request.args.get('run_id')))
    if runtime.any_thread('automation_thread') or runtime.any_thread('scrape_thread'):
        return jsonify(error='Stop the current outreach or scrape before starting a separate live check.'),409
    try: return jsonify(live_check.start(sys.modules[__name__],request.get_json() or {}))
    except ValueError as e: return jsonify(error=str(e)),400


@app.post('/api/memory/live-check/stop')
def stop_live_recipient_check():
    import live_check
    live_check.stop()
    return jsonify(status='stopping')


@app.route("/scrape_results")
def scrape_results_route():
    state = runtime.state()
    return jsonify({"status": state['scrape_status'], "results": state['scrape_results']})


@app.route("/scrape_stop", methods=["POST"])
def scrape_stop_route():
    if not _running_for_current('scrape_thread'):
        return jsonify({"status": "not_running", "message": "This account has no scrape in progress."}), 409
    runtime.state()['scrape_stop'].set()
    log_queue.put("[SCRAPE] Stop requested.")
    return jsonify({"status": "stopping"})


@app.route("/start", methods=["POST"])
def start():
    if not worker_start_lock.acquire(blocking=False):
        return jsonify(status='error', message='A batch is already starting.'),409
    try:
        return _start_batch()
    finally:
        worker_start_lock.release()


def _start_batch():
    import live_check
    if live_check.any_running():
        return jsonify(status='error',message='Wait for the live recipient check to finish, then review the updated batch.'), 409
    global automation_thread
    if runtime.any_thread('automation_thread'):
        return jsonify({"status": "already_running"})
    if runtime.any_thread('scrape_thread'):
        return jsonify({"status": "error", "message": "A scrape is running. Let it finish or stop it first."})
    data = request.json
    if not data:
        return jsonify({"status": "error", "message": "No data provided"})

    li_at = (data.get("li_at") or "").strip()
    if not li_at:
        return jsonify({
            "status": "error",
            "message": "Add your li_at session cookie in Outreach \u2192 LinkedIn session before starting. Outreach cannot sign in without it."
        }), 400
    if re.search(r"\s", li_at):
        return jsonify({
            "status": "error",
            "message": "The li_at cookie contains spaces or line breaks. Copy the full li_at value again as one continuous string."
        }), 400
    if len(li_at) < 20:
        return jsonify({
            "status": "error",
            "message": "The li_at cookie looks incomplete. Copy the full li_at value from your browser's LinkedIn cookies."
        }), 400
    name_rows = data.get("names", "").strip("\r\n").splitlines()
    url_rows = data.get("urls", "").strip("\r\n").splitlines()
    if len(name_rows) != len(url_rows) or any(bool(n.strip()) != bool(u.strip()) for n, u in zip(name_rows, url_rows)):
        return jsonify(status="error", message="Names and URLs must align row by row. A blank name or URL must not shift the other column."), 400
    names = [n.strip() for n, u in zip(name_rows, url_rows) if u.strip()]
    urls = [u.strip() for n, u in zip(name_rows, url_rows) if u.strip()]

    if not names or len(names) != len(urls) or not all(memory.valid_url(u) for u in urls):
        return jsonify(status="error", message="Provide matching names and valid LinkedIn URLs."), 400
    try:
        for low, high in (("min_wait", "max_wait"), ("seq_gap_min", "seq_gap_max")):
            a, b = int(data.get(low, 0)), int(data.get(high, 180))
            if a < 0 or b < a:
                raise ValueError()
        if int(data.get("pre_send_wait", 10)) < 0 or int(data.get("daily_cap", 0) or 0) < 0:
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify(status="error", message="Timing values must be nonnegative and maximum must not be below minimum."), 400

    # Message SLOTS. Each slot is a list of one or more bubbles (a drip).
    # OPENERS -> sent to people never contacted.
    # FOLLOW-UPS -> sent to people ME pitched who never replied.
    def _parse_groups(raw):
        out = []
        for g in (raw or []):
            cleaned = [m.strip() for m in g if m and m.strip()]
            if cleaned:
                out.append(cleaned)
        return out

    opener_groups = _parse_groups(data.get("openers") or data.get("groups"))
    followup_groups = _parse_groups(data.get("followups"))
    if data.get("followup_only") and not followup_groups:
        return jsonify(status="error", message="Configure a follow-up message before starting this batch."), 400
    if not opener_groups and not data.get("followup_only"):  # backward-compat fallback to the old msg1/2/3 fields
        fallback = [m.strip() for m in [
            data.get("msg1", ""), data.get("msg2", ""), data.get("msg3", "")
        ] if m and m.strip()]
        opener_groups = [[m] for m in fallback]
    flat_messages = [m for g in (opener_groups + followup_groups) for m in g]

    # Previous messages you've used before (reference library for the AI).
    # Separate individual messages with a line containing only  ---
    def _split_msgs(text):
        if not text:
            return []
        return [p.strip() for p in re.split(r"\n\s*---\s*\n", text.strip()) if p.strip()]
    prev_openers = _split_msgs(data.get("prev_openers", ""))
    prev_followups = _split_msgs(data.get("prev_followups", ""))
    # Everything ME might have said before — feeds the AI's "already pitched?" judgement.
    known_pitches = flat_messages + prev_openers + prev_followups

    min_wait = int(data.get("min_wait", 60))
    max_wait = int(data.get("max_wait", 180))
    pre_send_wait = int(data.get("pre_send_wait", 10))  # review window before pressing Enter
    sequence_mode = data.get("sequence_mode", False)    # send all messages as a drip sequence
    seq_gap_min = int(data.get("seq_gap_min", 5))       # min gap between sequence bubbles
    seq_gap_max = int(data.get("seq_gap_max", 12))      # max gap between sequence bubbles
    fast_live_check = bool(data.get("fast_live_check", False))
    ai_check = data.get("ai_check", True)               # AI conversation state classifier
    daily_cap = int(data.get("daily_cap", 0) or 0)      # max sends per day (0 = unlimited)

    def _parse_hour(v):
        try:
            h = int(v)
            return h if 0 <= h <= 23 else None
        except Exception:
            return None
    active_start = _parse_hour(data.get("active_start", ""))
    active_end = _parse_hour(data.get("active_end", ""))
    random_mouse = data.get("random_mouse", False)
    do_scroll_feed = data.get("scroll_feed", False)
    do_visit_sections = data.get("visit_sections", False)
    do_session_refresh = data.get("session_refresh", False)

    if len(names) != len(urls):
        return jsonify({
            "status": "error",
            "message": f"Names ({len(names)}) and URLs ({len(urls)}) count mismatch. Each name must align with one URL."
        })
    if data.get("followup_only") and not followup_groups:
        return jsonify(status="error", message="Configure a follow-up message before starting this batch."), 400
    if not opener_groups and not data.get("followup_only"):
        return jsonify({"status": "error", "message": "Provide at least one opener message."})

    import workflow
    try:
        reviewed_rows = workflow.validate_review(data)
    except ValueError as e:
        return jsonify(status='error', message=str(e)), 409

    leads = list(zip(names, urls))

    pause_event.clear()
    stop_event.clear()
    skip_event.clear()

    def run_automation():
        global dm_status_dict, run_metrics
        runtime_state = runtime.state()
        run_metrics = runtime_state['run_metrics']
        run_metrics.clear()
        run_metrics.update(started_at=time.time(), confirmed_messages=0, total=len(leads))
        dm_status_dict = runtime_state['dm_status_dict']
        dm_status_dict.clear()
        dm_status_dict.update({str(i): {"name": n, "url": u, "status": "pending", "attempts": 0, "last_msg": "Waiting for this row"} for i, (n, u) in enumerate(leads)})
        driver = None
        try:
            log_queue.put("[INFO] Automation started.")
            options = Options()
            options.page_load_strategy = "eager"
            options.add_argument("--start-maximized")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            options.add_argument("--disable-extensions")
            options.add_argument("--disable-plugins")
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option('useAutomationExtension', False)

            def build_and_login():
                log_queue.put("[INFO] Launching browser (Selenium Manager)...")
                d = webdriver.Chrome(options=options)
                d.set_page_load_timeout(25)
                d.get("https://www.linkedin.com/")
                set_session_cookie(d, li_at)
                d.refresh()
                time.sleep(3)
                dismiss_overlays(d)
                return d

            def driver_alive(d):
                try:
                    _ = d.current_url
                    return True
                except Exception:
                    return False

            def logged_out(d):
                try:
                    u = d.current_url
                    return "login" in u or "authwall" in u or "checkpoint" in u
                except Exception:
                    return False

            def fail_pending(reason, detail):
                """Make every unfinished row explain the setup problem instead of
                leaving the table stuck on 'pending' with no visible cause."""
                for row in dm_status_dict.values():
                    if row.get('status') in (None, 'pending'):
                        row['status'] = 'failed'
                        row['last_msg'] = reason
                log_queue.put(f"[ERROR] {detail}")

            log_queue.put(f"[SETUP] li_at session cookie received ({len(li_at)} characters). Signing in...")
            driver = build_and_login()
            log_queue.put("[AUTH] Session cookie (li_at) applied. Checking the signed-in account...")

            if not wait_and_find(driver, By.TAG_NAME, 'body', timeout=10):
                fail_pending(
                    "LinkedIn did not load - check your internet connection and li_at cookie",
                    "Could not load LinkedIn. Paste a fresh li_at cookie in Outreach > LinkedIn session, then start again.",
                )
                driver.quit()
                return
            if logged_out(driver):
                fail_pending(
                    "LinkedIn rejected the li_at cookie - paste a fresh one in Outreach",
                    "LinkedIn is showing the login page, so the li_at cookie is missing, invalid or expired. "
                    "Open linkedin.com while signed in, copy the current li_at cookie, paste it in Outreach > LinkedIn session, then start again.",
                )
                driver.quit()
                return
            log_queue.put("[PASS] Logged in successfully.")
            own_name = _detect_own_name(driver)
            if own_name:
                log_queue.put(f"[INFO] Logged-in account detected as: '{own_name}'.")

            # --- 24/7 controls ---
            sent_count = 0     # leads processed (incl. skips) — drives behavior intervals
            sent_today = memory.confirmed_sends_today()  # includes earlier batches
            today = datetime.date.today()

            def within_active_hours():
                if active_start is None or active_end is None:
                    return True
                h = datetime.datetime.now().hour
                if active_start <= active_end:
                    return active_start <= h < active_end
                return h >= active_start or h < active_end   # window crosses midnight

            for lead_index, (name, url) in enumerate(leads):
                lead_key = str(lead_index)
                if lead_index >= 3:
                    previous=[dm_status_dict[str(i)] for i in range(lead_index-3,lead_index)]
                    unreadable=all(r.get('status')=='failed' and r.get('last_msg','').startswith(('Conversation did not load','Message box not found','Could not open compose URL')) for r in previous)
                    if unreadable and lead_index-run_metrics.get('last_auto_pause',-3)>=3:
                        run_metrics['last_auto_pause']=lead_index
                        pause_event.set()
                        log_queue.put('[PAUSED] Three conversations could not load. Check the browser, then Resume; remaining rows are kept.')
                if not reviewed_rows[lead_index]['eligible']:
                    dm_status_dict[lead_key].update(status='skip', last_msg=reviewed_rows[lead_index]['reason'])
                    continue
                if stop_event.is_set():
                    log_queue.put("[INFO] [STOPPED] Automation stopped.")
                    break
                while pause_event.is_set() and not stop_event.is_set():
                    time.sleep(0.5)
                if stop_event.is_set():
                    break

                # Fresh per-lead abort state: a stray global-Esc pressed between leads
                # must NOT carry over and skip this one. Only an Esc during this lead's
                # own review/gap window aborts it.
                skip_event.clear()

                # Reset the daily counter when the date rolls over.
                if datetime.date.today() != today:
                    today = datetime.date.today()
                    sent_today = 0
                    log_queue.put("[INFO] New day — daily counter reset.")

                # Active-hours gate: sleep until we're back inside the window.
                if not within_active_hours():
                    log_queue.put(f"[INFO] Outside active hours ({active_start}:00–{active_end}:00). Waiting...")
                    while not within_active_hours() and not stop_event.is_set():
                        if datetime.date.today() != today:
                            today = datetime.date.today(); sent_today = 0
                        time.sleep(20)
                    if stop_event.is_set():
                        break
                    log_queue.put("[INFO] Back inside active hours — resuming.")

                # Daily-cap gate: pause until the next day once the cap is hit.
                if daily_cap > 0 and sent_today >= daily_cap:
                    log_queue.put(f"[INFO] Daily cap of {daily_cap} reached. Pausing until tomorrow...")
                    while daily_cap > 0 and sent_today >= daily_cap and not stop_event.is_set():
                        if datetime.date.today() != today:
                            today = datetime.date.today(); sent_today = 0
                            log_queue.put("[INFO] New day — resuming outreach.")
                            break
                        time.sleep(30)
                    if stop_event.is_set():
                        break

                # Rebuild the browser if it died (crash / network drop) — 24/7 resilience.
                if not driver_alive(driver):
                    log_queue.put("[WARN] Browser lost. Attempting to restart...")
                    try:
                        driver = build_and_login()
                        if logged_out(driver):
                            fail_pending(
                                "Session expired - paste a fresh li_at cookie in Outreach",
                                "Re-login failed because the li_at cookie expired. Stopping to protect the account. "
                                "Paste a fresh li_at in Outreach > LinkedIn session, then start again.",
                            )
                            break
                        log_queue.put("[PASS] Browser restarted and logged in.")
                    except Exception as e:
                        fail_pending(
                            "Browser could not restart - check Chrome and try again",
                            f"Could not restart the browser: {e}. Stopping.",
                        )
                        break

                run_metrics["current"] = name
                first_name = name.split()[0] if name.split() else name
                log_queue.put(f"[ACTION] Starting DM to: {name}")
                dm_status_dict[lead_key].update(status="pending", attempts=1, last_msg="Opening conversation")

                # 1. Open the compose URL
                try:
                    driver.get(url)
                    log_queue.put(f"[INFO] Opened compose page for {name}.")
                    dismiss_overlays(driver)
                except Exception as e:
                    log_queue.put(f"[FAIL] Could not open compose URL for {name}: {e}")
                    dm_status_dict[lead_key]["status"] = "failed"
                    dm_status_dict[lead_key]["last_msg"] = "Could not open compose URL"
                    continue

                # Cookie expired mid-run? Stop safely instead of failing on every lead.
                if logged_out(driver):
                    fail_pending(
                        "Session expired - paste a fresh li_at cookie in Outreach",
                        "LinkedIn signed this account out (li_at expired). Stopping to protect the account. "
                        "Paste a fresh li_at in Outreach > LinkedIn session, then start again.",
                    )
                    break

                if random_mouse:
                    human_mouse_move(driver, random.uniform(1, 2))

                # 2. Read the name from the ACTIVE conversation header only (not the
                #    whole page) and require it to match. This prevents the bug where the
                #    bot opens the wrong person's chat and messages them anyway.
                # Generic UI labels that are NOT a person's name. The compose overlay
                # shows "New message" first, then the recipient name resolves into a
                # <span class="truncate">. We ignore these so we keep waiting for the
                # real name instead of falsely reading the title.
                GENERIC_LABELS = {
                    "new message", "messaging", "compose", "to", "to:",
                    "write a message", "new group", "",
                }

                expected_name = reviewed_rows[lead_index].get('matched_name') or name

                def _filter_candidates(raw_list):
                    cleaned = []
                    for text in (raw_list or []):
                        t = _clean_header_candidate(text)
                        if not t:
                            continue
                        if t.lower() in GENERIC_LABELS:
                            continue
                        if any(label in t.casefold() for label in ('messaging overlay', 'press enter', 'list of conversations')):
                            continue
                        if own_name and _speaker_role(t, name, expected_name, own_name) == 'me':
                            continue
                        cleaned.append(t)
                    return cleaned

                def get_conversation_header_name():
                    try:
                        candidates = _filter_candidates(sending_reader.header_candidates(driver))
                        if not candidates:
                            xp_name = _read_header_name(driver)
                            if xp_name:
                                candidates = _filter_candidates([xp_name])
                        if not candidates:
                            # Fallback: inspect same-origin iframes if messaging renders inside one
                            try:
                                frames = driver.find_elements(By.TAG_NAME, 'iframe')
                                for fr in frames[:4]:
                                    try:
                                        driver.switch_to.frame(fr)
                                        fc = _filter_candidates(sending_reader.header_candidates(driver))
                                        if not fc:
                                            xp_name = _read_header_name(driver)
                                            if xp_name:
                                                fc = _filter_candidates([xp_name])
                                        if fc:
                                            candidates = fc
                                            break
                                    except Exception:
                                        pass
                                    finally:
                                        try:
                                            driver.switch_to.default_content()
                                        except Exception:
                                            pass
                            except Exception:
                                pass
                        return next(
                            (text for text in candidates if _recipient_names_match(expected_name, text) or _recipient_names_match(name, text)),
                            candidates[0] if candidates else None
                        )
                    except Exception:
                        return None

                def names_match(expected, found):
                    return _recipient_names_match(expected, found)

                header_name = None
                for _ in range(50):  # wait for the page once; no reopen/retry loop
                    if stop_event.is_set():
                        break
                    header_name = get_conversation_header_name()
                    if header_name and (names_match(expected_name, header_name) or names_match(name, header_name)):
                        break
                    stop_event.wait(.25)
                if header_name:
                    log_queue.put(f"[INFO] Chat header read as: '{header_name}'.")

                # Transcript-first identity: a recipient-specific link (thread id
                # or recipient URN) plus one visible conversation editor is enough
                # to read the live thread. The transcript then decides whether to
                # send, instead of failing because a header label was slow/missing.
                recipient_specific = bool(memory._recipient_urns(url)) or (
                    urlparse(url).path.startswith('/messaging/thread/')
                    and urlparse(url).path.rstrip('/').rsplit('/', 1)[-1].casefold() != 'new'
                )
                provisional = False
                if not header_name and recipient_specific and not stop_event.is_set():
                    try:
                        provisional = bool(sending_reader.find_editor(driver, expected_name or name, allow_single=True))
                    except Exception:
                        provisional = False
                    if provisional:
                        log_queue.put(f"[INFO] Header not readable; using the recipient-specific link and live transcript for '{expected_name}'.")

                def already_in_thread(texts):
                    outgoing_texts = [
                        _message_signature(m.get('text'))
                        for m in transcript
                        if _speaker_role(m.get('sender', ''), name, header_name or '', own_name, m.get('direction')) == 'me'
                    ]
                    for text in texts:
                        sig = _message_signature(text)
                        if not sig:
                            continue
                        if any(
                            seen and (
                                sig == seen
                                or (len(sig) >= 12 and sig in seen)
                                or (len(seen) >= 12 and seen in sig)
                            )
                            for seen in outgoing_texts
                        ):
                            return True
                    return False

                # Structured transcript (who said what), read straight from the DOM,
                # for the AI gatekeeper. "sender" persists across grouped bubbles.
                reader_diagnostics = {}

                def get_transcript(final=False):
                    return sending_reader.read(
                        driver, header_name or expected_name or name, stop_event,
                        timeout=4 if final else 15,
                        diagnostics=reader_diagnostics,
                        empty_settle=0 if final else 2,
                        allow_single=provisional,
                    )

                def conversation_seen():
                    try:
                        return bool(driver.find_elements(By.XPATH, '//*[contains(@class, "msg-s-event-listitem__seen-receipts")]'))
                    except Exception:
                        return False

                # --- Name safety: confirmed header, or a recipient-specific link with one editor. ---
                name_confirmed = bool(header_name) and (names_match(expected_name, header_name) or names_match(name, header_name))
                if urlparse(url).path.startswith('/messaging/thread/') and urlparse(driver.current_url).path.rstrip('/') != urlparse(url).path.rstrip('/'):
                    dm_status_dict[lead_key].update(status='failed',last_msg='LinkedIn opened a different thread; check this recipient link')
                    continue
                if header_name and not name_confirmed:
                    log_queue.put(f"[FAIL] NAME MISMATCH for '{name}': chat opened to '{header_name}'. Skipping to avoid messaging the wrong person.")
                    dm_status_dict[lead_key]["status"] = "failed"
                    dm_status_dict[lead_key]["last_msg"] = f"Name mismatch: expected '{name}', chat shows '{header_name}'"
                    continue
                if not name_confirmed and not provisional:
                    diag = sending_reader.diagnose(driver)
                    own_hint = ''
                    if own_name and (_recipient_names_match(expected_name, own_name) or _recipient_names_match(name, own_name)):
                        own_hint = " The row name matches your logged-in account; check the link, it may be your own profile."
                    log_queue.put(f"[FAIL] Could not confirm recipient for '{name}' (header: '{header_name or 'nothing'}').{own_hint} Skipping (not sending to be safe). [DIAG: {diag}]")
                    dm_status_dict[lead_key]["status"] = "failed"
                    dm_status_dict[lead_key]["last_msg"] = f"Could not confirm recipient (saw: '{header_name or 'nothing'}'){own_hint}"
                    continue
                if not name_confirmed:
                    header_name = expected_name
                    log_queue.put(f"[VERIFY] Recipient accepted from the recipient-specific link; the live transcript will decide for '{header_name}'.")
                else:
                    log_queue.put(f"[VERIFY] Recipient confirmed: '{header_name}' matches '{name}'.")

                # --- Classify the conversation state: new / no_reply / replied / existing_convo ---
                transcript = get_transcript()
                if transcript is None:
                    log_queue.put(f"[FAIL] {name}: {reader_diagnostics.get('reason', 'Conversation did not load')}; no message sent.")
                    dm_status_dict[lead_key].update(status="failed", last_msg="Conversation did not load; check this row")
                    continue
                if not transcript and data.get("followup_only"):
                    log_queue.put(f"[SKIP] {name}: Follow-up expected, but live chat has no prior messages.")
                    dm_status_dict[lead_key].update(status="skip", last_msg="Follow-up expected, but live chat is empty")
                    continue
                try:
                    active_profile_url = driver.execute_script("return document.querySelector('.msg-thread__top-controls a[href*=\"/in/\"], .msg-s-profile-card a[href*=\"/in/\"], .msg-overlay-bubble-header__details a[href*=\"/in/\"], [id^=\"messengerheader_\"] a[href*=\"/in/\"], main header a[href*=\"/in/\"]')?.href || null")
                except Exception:
                    active_profile_url = None
                # Bind the already-open, verified recipient to its selected inbox row.
                try:
                    preview_keys = driver.execute_script(r"""
                    const rows=[...document.querySelectorAll('.msg-conversation-listitem--active,.msg-conversations-container__convo-item-link--active,[aria-current="true"]')];
                    const expected=arguments[0].trim().toLowerCase();
                    const keys=[];
                    for(const el of rows){
                      const row=el.closest('.msg-conversation-listitem,li')||el;
                      const title=row.querySelector('.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,h3');
                      const name=title?.textContent.trim().replace(/\s+/g,' ');
                      if(!name||name.toLowerCase()!==expected)continue;
                      const image=row.querySelector('img');let avatar='';try{avatar=new URL(image.src).pathname;}catch{}
                      const urn=row.getAttribute('data-conversation-urn')||row.getAttribute('data-entity-urn');
                      if(urn)keys.push(urn);if(avatar)keys.push([name,avatar].join('|'));
                    }return keys;
                    """, header_name or name)
                except Exception:
                    preview_keys = []

                # Enrich transcript directions accurately using own_name and verified header_name
                enriched_for_memory = []
                any_reactions = False
                for m in transcript:
                    role = _speaker_role(m.get('sender', ''), name, header_name or '', own_name, m.get('direction'))
                    m_dir = 'outbound' if role == 'me' else ('inbound' if role == 'lead' else 'unknown')
                    m_copy = dict(m, direction=m_dir)
                    enriched_for_memory.append(m_copy)
                    if m.get('reactions'):
                        any_reactions = True
                        enriched_for_memory.append({
                            'sender': header_name or name,
                            'text': '[Reaction: ' + ', '.join(str(x) for x in m['reactions']) + ']',
                            'direction': 'inbound',
                        })

                memory.observe(url, header_name or name, enriched_for_memory, active_profile_url, source_url=driver.current_url, preview={'preview_keys': preview_keys, 'name_source': 'verified_header'})
                live_state = memory.outreach_state(url, header_name or name)
                if live_state in ('replied', 'dnc'):
                    log_queue.put(f"[SKIP] {name}: reply, reaction, or opt-out detected — leaving it alone.")
                    dm_status_dict[lead_key]["status"] = "reply" if live_state == "replied" else "skip"
                    dm_status_dict[lead_key]["last_msg"] = "Reply, reaction, or existing conversation — not sending"
                    continue

                any_lead_msg = any(
                    _speaker_role(m.get('sender', ''), name, header_name or '', own_name, m.get('direction')) == 'lead'
                    for m in transcript
                )
                any_unknown_msg = any(
                    _speaker_role(m.get('sender', ''), name, header_name or '', own_name, m.get('direction')) == 'unknown'
                    for m in transcript
                )
                all_me_msgs = bool(transcript) and all(
                    _speaker_role(m.get('sender', ''), name, header_name or '', own_name, m.get('direction')) == 'me'
                    for m in transcript
                )

                def heuristic_state():
                    if not transcript:
                        return "new"
                    if any_reactions or any_lead_msg:
                        return "replied"
                    if any_unknown_msg:
                        return "needs_check"
                    if all_me_msgs:
                        return "no_reply"
                    return "needs_check"

                if not transcript:
                    state, reason = "new", "no prior messages"
                elif any_reactions:
                    state, reason = "replied", "lead reacted to a message — no follow-up sent"
                elif any_lead_msg:
                    state, reason = "existing_convo", "conversation already has message(s) from the lead"
                elif ai_check and GEMINI_MODELS:
                    log_queue.put(f"[AI] Reading {name}'s conversation ({len(transcript)} messages)...")
                    state, reason = ai_classify_state(
                        name, transcript, conversation_seen(), known_pitches,
                        header_name=header_name or "", own_name=own_name or ""
                    )
                    if state is None:
                        state, reason = heuristic_state(), "AI unavailable — used strict safety check"
                elif fast_live_check:
                    state, reason = memory.outreach_state(url, header_name or name), "Live conversation evidence; no AI call"
                    if state == 'needs_check':
                        state = heuristic_state()
                        reason = "needs_check resolved strictly from live transcript"
                else:
                    state, reason = heuristic_state(), "AI off — used strict safety check"

                # Hard post-AI safety guards: AI can restrict sending, never override real messages/reactions!
                if any_reactions and state not in ("replied", "dnc", "existing_convo"):
                    state, reason = "replied", "Reaction detected — automatic follow-up blocked"
                if any_lead_msg and state in ("new", "no_reply"):
                    state, reason = "existing_convo", "Lead message(s) present — automatic sending blocked"
                if transcript and state == "new":
                    state, reason = "existing_convo", "Non-empty conversation cannot be treated as new"
                protected_state = memory.outreach_state(url, header_name or name)
                if protected_state in ('replied', 'dnc'):
                    state, reason = protected_state, 'Verified opt-out or reply in local memory'
                if state not in ('new', 'no_reply', 'replied', 'existing_convo'):
                    if not transcript:
                        state, reason = 'new', 'no prior messages in live chat'
                    else:
                        log_queue.put(f"[SKIP] {name}: uncertain speaker/state ({reason}); not sending to be safe.")
                        dm_status_dict[lead_key].update(status='skip', last_msg='Conversation needs review; automatic sending blocked')
                        continue

                log_queue.put(f"[AI] {name} → {state.upper()} ({reason})")

                # --- ROUTE by state ---
                # replied / existing_convo -> leave it alone, never send opener or follow-up.
                # no_reply                 -> send the FOLLOW-UP (if configured), else skip.
                # new                      -> send the OPENER.
                if state == "replied":
                    log_queue.put(f"[REPLY] {name} already replied or reacted — leaving it alone.")
                    dm_status_dict[lead_key]["status"] = "reply"
                    dm_status_dict[lead_key]["last_msg"] = f"Replied/reacted — left alone: {reason}"
                    sent_count += 1
                    continue

                if state == "existing_convo":
                    log_queue.put(f"[SKIP] {name}: existing or inbound-first conversation ({reason}) — not sending.")
                    dm_status_dict[lead_key]["status"] = "skip"
                    dm_status_dict[lead_key]["last_msg"] = f"Existing conversation — left alone: {reason}"
                    sent_count += 1
                    continue

                if data.get("followup_only") and state != "no_reply":
                    log_queue.put(f"[SKIP] {name}: not an unanswered outreach conversation.")
                    dm_status_dict[lead_key].update(status="skip", last_msg="Follow-up batch: no unanswered outreach found")
                    continue

                if state == "no_reply":
                    if not followup_groups:
                        log_queue.put(f"[INFO] {name}: messaged before, no reply — no follow-up configured, skipping.")
                        dm_status_dict[lead_key]["status"] = "skip"
                        dm_status_dict[lead_key]["last_msg"] = "No reply, but no follow-up message set"
                        sent_count += 1
                        continue
                    kind = "follow-up"
                    chosen_group = followup_groups[lead_index % len(followup_groups)]
                else:
                    if not opener_groups:
                        log_queue.put(f"[INFO] {name}: new conversation — no opener configured, skipping.")
                        dm_status_dict[lead_key]["status"] = "skip"
                        dm_status_dict[lead_key]["last_msg"] = "New conversation, but no opener message set"
                        sent_count += 1
                        continue
                    kind = "opener"
                    chosen_group = opener_groups[lead_index % len(opener_groups)]

                bubbles = chosen_group if sequence_mode else chosen_group[:1]
                personalized_out = [re.sub(r'\[name\]', lambda _: name.split()[0], m, flags=re.I) for m in bubbles]
                outgoing = list(personalized_out)

                # Message-level double-send guard: never resend a bubble already in the thread.
                if already_in_thread(personalized_out):
                    log_queue.put(f"[INFO] This {kind} is already in {name}'s thread — skipping (no duplicate).")
                    dm_status_dict[lead_key]["status"] = "skip"
                    dm_status_dict[lead_key]["last_msg"] = f"This {kind} already sent; duplicate skipped"
                    sent_count += 1
                    continue

                log_queue.put(f"[SEND] Sending {kind} to {name}.")

                # 3. Find the message box
                def find_msg_box():
                    try:
                        ed = sending_reader.find_editor(driver, header_name or expected_name or name, allow_single=provisional)
                        if ed and ed.is_displayed():
                            return ed
                    except Exception:
                        pass
                    for xp in [
                        '//div[@role="textbox" and @contenteditable="true"]',
                        '//div[contains(@aria-label, "Write a message") and @contenteditable="true"]',
                        '//div[contains(@class, "msg-form__contenteditable")]',
                    ]:
                        box = wait_and_find(driver, By.XPATH, xp, timeout=2)
                        if box:
                            return box
                    return None

                msg_box = find_msg_box()
                if not msg_box:
                    log_queue.put(f"[FAIL] Message box not found for {name}. Skipping.")
                    dm_status_dict[lead_key]["status"] = "failed"
                    dm_status_dict[lead_key]["last_msg"] = "Message box not found"
                    continue

                def send_one_message(text, review_seconds):
                    """Paste -> optional review window -> send -> verify.
                    Returns 'sent', 'skipped' (user aborted), or 'failed'."""
                    nonlocal sent_today
                    personalized = text
                    # Punctuation-insensitive signature. LinkedIn rewrites quotes,
                    # dashes and paragraph breaks, so a raw substring check could
                    # miss a message that was actually delivered.
                    verify_sig = _message_signature(personalized)
                    verify_chunk = verify_sig[:60]

                    def message_in_thread():
                        try:
                            bubbles = driver.find_elements(
                                By.XPATH,
                                '//*[contains(@class, "msg-s-event-listitem") or contains(@class, "msg-s-message-list__event") or @data-event-urn or contains(@data-view-name, "message-item") or (@role="listitem" and ancestor::*[@role="list" and (contains(@data-testid,"MessageList") or contains(@componentkey,"MessageList"))])]'
                            )
                            for b in bubbles:
                                try:
                                    if _message_matches(verify_chunk, b.text or ''):
                                        return True
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        try:
                            # Pass allow_single so provisional / transcript-first
                            # conversations can still confirm delivery. Without it
                            # a sent message looked unconfirmed and was re-sent.
                            live_msgs = sending_reader.read(
                                driver, header_name or name, stop_event,
                                timeout=1, empty_settle=0, allow_single=provisional
                            ) or []
                            for lm in live_msgs:
                                if _message_matches(verify_chunk, lm.get('text') or ''):
                                    return True
                        except Exception:
                            pass
                        return False

                    def editor_has_text(box_el):
                        try:
                            cur = driver.execute_script("return arguments[0].innerText || arguments[0].textContent || '';", box_el) or ""
                            return _message_matches(verify_chunk[:30], cur)
                        except Exception:
                            return False

                    def editor_is_empty(box_el):
                        try:
                            cur = driver.execute_script("return arguments[0].innerText || arguments[0].textContent || '';", box_el) or ""
                            return not cur.strip()
                        except Exception:
                            return False

                    def editor_text(box_el):
                        try:
                            return driver.execute_script("return arguments[0].innerText || arguments[0].textContent || '';", box_el) or ""
                        except Exception:
                            return ""

                    def editor_has_full_text(box_el):
                        want = _message_signature(personalized)
                        return bool(want and want in _message_signature(editor_text(box_el)))

                    def send_error_text():
                        """Read the visible LinkedIn error/toast shown right after Send."""
                        try:
                            return driver.execute_script(r"""
                            const sels=['.artdeco-toast-item__message','.artdeco-inline-feedback__message','.msg-form__error','[role="alert"]','.artdeco-toast-item'];
                            for(const s of sels){
                              for(const el of document.querySelectorAll(s)){
                                const t=(el.innerText||el.textContent||'').replace(/\s+/g,' ').trim();
                                if(t) return t;
                              }
                            }
                            return '';
                            """) or ''
                        except Exception:
                            return ''

                    def type_message(box_el, text):
                        # Clipboard paste makes LinkedIn collapse blank lines, so a
                        # two-paragraph message arrives as one. Type line by line
                        # with Shift+Enter instead, which keeps the empty line.
                        lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
                        for line_index, line in enumerate(lines):
                            if line:
                                box_el.send_keys(line)
                            if line_index < len(lines) - 1:
                                box_el.send_keys(Keys.SHIFT, Keys.ENTER)

                    for attempt in range(3):
                        try:
                            # DOUBLE-SEND GUARD: if a previous attempt actually landed
                            # (verification merely lagged), never paste/send again.
                            if attempt > 0 and message_in_thread():
                                try:
                                    memory.mark_sent(url, text=personalized, name=header_name or name, source_url=driver.current_url)
                                except Exception:
                                    pass
                                sent_today += 1
                                run_metrics['confirmed_messages'] = run_metrics.get('confirmed_messages', 0) + 1
                                log_queue.put(f"[VERIFY] Message confirmed sent to {name} (already delivered, no resend).")
                                return 'sent'
                            box = find_msg_box()
                            if not box:
                                log_queue.put(f"[WARN] Message box missing for {name} (attempt {attempt+1}), retrying.")
                                time.sleep(1)
                                continue
                            if not editor_has_text(box):
                                try:
                                    box.click()
                                except Exception:
                                    driver.execute_script("arguments[0].focus(); arguments[0].click();", box)
                                time.sleep(0.4)
                                multiline = '\n' in personalized.replace('\r\n', '\n').replace('\r', '\n')
                                if multiline:
                                    # Preserve paragraph breaks exactly as written.
                                    try:
                                        type_message(box, personalized)
                                        time.sleep(0.4)
                                    except Exception:
                                        pass
                                if not editor_has_full_text(box):
                                    if multiline:
                                        try:
                                            box.send_keys(Keys.CONTROL, 'a')
                                            box.send_keys(Keys.DELETE)
                                        except Exception:
                                            pass
                                    pyperclip.copy(personalized)
                                    box.send_keys(Keys.CONTROL, 'v')
                                    time.sleep(0.4)
                                if not editor_has_full_text(box):
                                    driver.execute_script("arguments[0].focus();", box)
                                    ActionChains(driver).click(box).key_down(Keys.CONTROL).send_keys('v').key_up(Keys.CONTROL).perform()
                                    time.sleep(0.4)
                                if not editor_has_full_text(box):
                                    # Last resort: type the whole message line by line.
                                    try:
                                        box.send_keys(Keys.CONTROL, 'a')
                                        box.send_keys(Keys.DELETE)
                                    except Exception:
                                        pass
                                    type_message(box, personalized)
                                    time.sleep(0.3)
                            log_queue.put(f"[PASS] Pasted message for {name} (attempt {attempt+1})")
                            time.sleep(0.6)

                            # Review window (only on the first attempt of this message)
                            review_wait = review_seconds if attempt == 0 else 0
                            if review_wait > 0:
                                log_queue.put(f"[REVIEW] Sending to {name} in {review_wait}s - press Esc or the red Skip button to abort.")
                            waited = 0.0
                            aborted = False
                            while waited < review_wait:
                                if stop_event.is_set():
                                    break
                                if skip_event.is_set():
                                    aborted = True
                                    break
                                while pause_event.is_set() and not stop_event.is_set():
                                    time.sleep(0.5)
                                time.sleep(0.5)
                                waited += 0.5
                            if aborted:
                                skip_event.clear()
                                log_queue.put(f"[SKIP] Aborted send to {name} by user.")
                                try:
                                    box.send_keys(Keys.CONTROL, 'a')
                                    box.send_keys(Keys.DELETE)
                                except Exception:
                                    pass
                                return 'skipped'

                            # Send: try recipient-scoped Send button, then XPaths, then Enter
                            # This LinkedIn compose UI sends with Enter ("Press Enter
                            # to Send"). Its only button is the "Open send options"
                            # toggle, so never click that — it just opens a hovercard.
                            enter_to_send = False
                            try:
                                enter_to_send = bool(driver.execute_script(
                                    "return [...document.querySelectorAll('.msg-form__hint-text')]"
                                    ".some(e=>/press enter to send/i.test(e.innerText||e.textContent||''));"
                                ))
                            except Exception:
                                pass
                            send_btn = None
                            if not enter_to_send:
                                try:
                                    sb = sending_reader.find_send_button(driver, header_name or name, allow_single=provisional)
                                    if sb and sb.is_displayed() and sb.is_enabled():
                                        send_btn = sb
                                except Exception:
                                    pass
                            if not send_btn and not enter_to_send:
                                for xp in [
                                    '//button[contains(@class, "msg-form__send-button")]',
                                    '//button[@type="submit" and (normalize-space(.)="Send" or normalize-space(@aria-label)="Send")]',
                                    '//button[normalize-space(text())="Send" and not(contains(@class,"msg-form__send-toggle"))]',
                                ]:
                                    try:
                                        b = driver.find_element(By.XPATH, xp)
                                        if b.is_displayed() and b.is_enabled():
                                            send_btn = b
                                            break
                                    except Exception:
                                        pass
                            if send_btn:
                                try:
                                    send_btn.click()
                                except Exception:
                                    driver.execute_script("arguments[0].click();", send_btn)
                                log_queue.put(f"[INFO] Send button clicked for {name} (attempt {attempt+1}), verifying...")
                            else:
                                # Focus the editor first so Enter lands in the composer.
                                try:
                                    box.click()
                                except Exception:
                                    try:
                                        driver.execute_script("arguments[0].focus();", box)
                                    except Exception:
                                        pass
                                time.sleep(0.2)
                                box.send_keys(Keys.ENTER)
                                log_queue.put(f"[INFO] Pressed Enter to send to {name} (attempt {attempt+1}), verifying...")

                            confirmed = False
                            # Give LinkedIn time to render the sent bubble. Poll the
                            # transcript and composer together instead of trusting one.
                            for _ in range(16):
                                if message_in_thread():
                                    confirmed = True
                                    break
                                time.sleep(0.5)

                            if confirmed:
                                try:
                                    memory.mark_sent(url, text=personalized, name=header_name or name, source_url=driver.current_url)
                                except Exception:
                                    pass
                                sent_today += 1
                                run_metrics['confirmed_messages'] = run_metrics.get('confirmed_messages', 0) + 1
                                log_queue.put(f"[VERIFY] Message confirmed sent to {name}")
                                return 'sent'

                            # DOUBLE-SEND PROTECTION: a cleared composer means LinkedIn
                            # accepted the message. The transcript may simply lag, so
                            # never re-paste and risk a duplicate.
                            cur_box = find_msg_box()
                            composer_cleared = bool(cur_box and editor_is_empty(cur_box))
                            if not composer_cleared:
                                try:
                                    cur_text = sending_reader.editor_text(driver, header_name or name, allow_single=provisional)
                                    composer_cleared = cur_text is not None and not cur_text.strip()
                                except Exception:
                                    pass

                            if composer_cleared:
                                try:
                                    memory.mark_sent(url, text=personalized, name=header_name or name, source_url=driver.current_url)
                                except Exception:
                                    pass
                                sent_today += 1
                                run_metrics['confirmed_messages'] = run_metrics.get('confirmed_messages', 0) + 1
                                log_queue.put(f"[VERIFY] Message accepted by LinkedIn for {name} (composer cleared).")
                                return 'sent'

                            # LinkedIn sometimes shows the real reason in a toast or
                            # inline error. Surface it instead of retrying blindly.
                            err = send_error_text()
                            if err and re.search(
                                r"send|message|connect|inmail|limit|restrict|network|try again|couldn.t|could not|unable|failed",
                                err, re.I
                            ):
                                log_queue.put(f"[FAIL] LinkedIn refused the send to {name}: {err}")
                                dm_status_dict[lead_key]["last_msg"] = f"LinkedIn refused the send: {err}"
                                return 'failed'

                            log_queue.put(f"[WARN] Message NOT confirmed in thread for {name} (attempt {attempt+1}), retrying.")
                            dm_status_dict[lead_key]["attempts"] = dm_status_dict[lead_key].get("attempts", 0) + 1
                            time.sleep(1)
                        except Exception as e:
                            log_queue.put(f"[FAIL] Could not send to {name} (attempt {attempt+1}): {e}")
                            dm_status_dict[lead_key]["attempts"] = dm_status_dict[lead_key].get("attempts", 0) + 1
                            dm_status_dict[lead_key]["last_msg"] = str(e)
                            time.sleep(1)
                    if not dm_status_dict[lead_key].get("last_msg") or dm_status_dict[lead_key]["last_msg"] in ("Waiting for this row", "Opening conversation"):
                        dm_status_dict[lead_key]["last_msg"] = (
                            "Send did not complete - LinkedIn did not accept the message after 3 tries. "
                            "Open the conversation to check, then retry this row."
                        )
                    return 'failed'

                # 5. Send the message(s), with a gap between bubbles in sequence mode.
                sent_any = False
                user_skipped = False
                failed_first = False
                total_out = len(outgoing)
                for i, text in enumerate(outgoing):
                    if stop_event.is_set():
                        break
                    if daily_cap > 0 and sent_today >= daily_cap:
                        dm_status_dict[lead_key]['last_msg']='Daily message cap reached; remaining sequence messages held'
                        break
                    if total_out > 1:
                        log_queue.put(f"[INFO] Sending message {i+1}/{total_out} to {name}.")
                    # Review window only before the very first message.
                    result = send_one_message(text, pre_send_wait if i == 0 else 0)

                    if result == 'uncertain':
                        dm_status_dict[lead_key]['status'] = 'uncertain'
                        break
                    if result in ('skipped', 'protected'):
                        user_skipped = True
                        dm_status_dict[lead_key]["status"] = "skip"
                        if result == "skipped" and not dm_status_dict[lead_key].get("last_msg"):
                            dm_status_dict[lead_key]["last_msg"] = "Stopped or skipped by user during review window."
                        break
                    if result == 'failed':
                        if i == 0:
                            failed_first = True
                            break
                        dm_status_dict[lead_key]["status"] = "failed"
                        dm_status_dict[lead_key]["last_msg"] = "Sequence stopped after a message could not be prepared"
                        break
                    else:
                        sent_any = True
                        dm_status_dict[lead_key]["status"] = "sent"
                        dm_status_dict[lead_key]["last_msg"] = (
                            f"Sent message {i+1}/{total_out}" if total_out > 1 else "Message confirmed sent"
                        )

                    # Gap before the next bubble in the sequence
                    if i < total_out - 1:
                        gap = random.randint(seq_gap_min, seq_gap_max)
                        log_queue.put(f"[INFO] Next message to {name} in {gap}s...")
                        aborted_gap = False
                        for _ in range(gap):
                            if stop_event.is_set():
                                break
                            if skip_event.is_set():
                                aborted_gap = True
                                break
                            while pause_event.is_set() and not stop_event.is_set():
                                time.sleep(0.5)
                            time.sleep(1)
                        if aborted_gap:
                            skip_event.clear()
                            log_queue.put(f"[SKIP] Skipped remaining messages to {name}.")
                            break

                if failed_first:
                    dm_status_dict[lead_key]["status"] = "failed"
                    if not dm_status_dict[lead_key].get("last_msg") or dm_status_dict[lead_key]["last_msg"] in ("Waiting for this row", "Opening conversation"):
                        dm_status_dict[lead_key]["last_msg"] = (
                            "Message was not confirmed as sent - open the conversation and the detailed activity to see why"
                        )
                    log_queue.put(f"[FAIL] Message NOT sent to {name} after retries.")

                sent_count += 1
                if sent_any:
                    if daily_cap > 0:
                        log_queue.put(f"[INFO] Daily progress: {sent_today}/{daily_cap} messages sent today.")

                # --- Human-like / safety behaviors between leads ---
                if do_session_refresh and sent_count % SESSION_REFRESH_EVERY == 0:
                    log_queue.put("[INFO] Periodic session refresh...")
                    driver.get("https://www.linkedin.com/")
                    set_session_cookie(driver, li_at)
                    driver.refresh()
                    time.sleep(3)
                    dismiss_overlays(driver)
                elif do_visit_sections and sent_count % VISIT_SECTION_EVERY == 0:
                    visit_section(driver)
                elif do_scroll_feed and sent_count % SCROLL_FEED_EVERY == 0:
                    scroll_feed(driver)

                # Wait min_wait-max_wait seconds before next DM
                wait_time = random.randint(min_wait, max_wait) if sent_any and lead_index < len(leads) - 1 else 0
                log_queue.put(f"[INFO] Waiting {wait_time} seconds before next DM...")
                for _ in range(wait_time):
                    if stop_event.is_set():
                        log_queue.put("[INFO] [STOPPED] Automation stopped during wait.")
                        break
                    while pause_event.is_set() and not stop_event.is_set():
                        time.sleep(0.5)
                    time.sleep(1)

            run_metrics["finished_at"] = time.time()
            log_queue.put("[STOPPED] Outreach stopped." if stop_event.is_set() else "[DONE] All DMs processed.")
            driver.quit()
            log_queue.put("[INFO] Browser closed.")
        except Exception as e:
            run_metrics['finished_at'] = time.time()
            log_queue.put(f"[ERROR] Unhandled exception: {e}\n{traceback.format_exc()}")
            try:
                if driver:
                    driver.quit()
            except Exception:
                pass
            log_queue.put("[INFO] Browser closed due to error.")
        finally:
            run_metrics.setdefault('finished_at',time.time())

    automation_thread = threading.Thread(target=profiles.bind(run_automation))
    runtime.state()['automation_thread'] = automation_thread
    automation_thread.start()
    return jsonify({"status": "started"})


@app.route("/pause", methods=["POST"])
def pause():
    if not _running_for_current('automation_thread'):
        return jsonify({"status": "not_running", "message": "This account has no outreach run in progress."}), 409
    pause_event.set()
    log_queue.put("[PAUSED] Automation paused.")
    return jsonify({"status": "paused"})


@app.route("/resume", methods=["POST"])
def resume():
    if not _running_for_current('automation_thread'):
        return jsonify({"status": "not_running", "message": "This account has no outreach run in progress."}), 409
    pause_event.clear()
    log_queue.put("[RESUMED] Automation resumed.")
    return jsonify({"status": "resumed"})


@app.route("/skip", methods=["POST"])
def skip():
    # Abort the CURRENT message during its review window and move to the next lead.
    if not _running_for_current('automation_thread'):
        return jsonify({"status": "not_running", "message": "This account has no outreach run in progress."}), 409
    skip_event.set()
    log_queue.put("[SKIP] Skip requested - aborting current message.")
    return jsonify({"status": "skip_requested"})


@app.route("/stop", methods=["POST"])
def stop():
    if not _running_for_current('automation_thread'):
        return jsonify({"status": "not_running", "message": "This account has no outreach run in progress."}), 409
    stop_event.set()
    log_queue.put("[STOP] Automation stopping...")
    return jsonify({"status": "stopping"})


@app.route("/reset", methods=["POST"])
def reset():
    global automation_thread
    state = runtime.state()
    current_thread = state.get('automation_thread')
    legacy_thread = automation_thread
    if current_thread and current_thread.is_alive():
        live_thread, foreign = current_thread, False
    elif legacy_thread and legacy_thread.is_alive():
        owner = runtime.profile_for_thread(legacy_thread)
        foreign = bool(owner) and owner != profiles.current_profile_id()
        live_thread = None if foreign else legacy_thread
    else:
        live_thread, foreign = None, False
    if foreign:
        return jsonify({"status": "busy", "message": "The other account has an outreach run in progress."}), 409
    stop_event.set()
    pause_event.clear()
    if live_thread is not None:
        return jsonify({"status": "stopping", "message": "Wait for the worker to stop before resetting."}), 409
    skip_event.clear()
    with log_queue.mutex:
        log_queue.queue.clear()
    automation_thread = None
    state['automation_thread'] = None
    stop_event.clear()
    log_queue.put("[RESET] Automation reset. Ready to start from beginning.")
    return jsonify({"status": "reset"})


@app.get("/run_status")
def run_status():
    state = runtime.state()
    thread = state.get('automation_thread')
    running = bool(thread and thread.is_alive())
    rows = {key: dict(row) for key, row in state['dm_status_dict'].copy().items()}
    metrics = state['run_metrics']
    counts = {status: sum(r.get('status') == status for r in rows.values()) for status in ('sent','reply','skip','failed','uncertain','pending')}
    started = metrics.get('started_at', 0)
    elapsed = max(0,(metrics.get('finished_at') or time.time()) - started) if started else 0
    confirmed = metrics.get('confirmed_messages', 0)
    processed = sum(v for k,v in counts.items() if k != 'pending')
    rate = confirmed * 3600 / elapsed if elapsed >= 10 else 0
    eta = counts['pending'] * elapsed / processed if processed and running else None
    return jsonify(rows=rows, running=running, paused=running and pause_event.is_set(), counts=counts,
        metrics=dict(current=metrics.get("current", "") if running else "", elapsed_seconds=round(elapsed), confirmed_messages=confirmed, messages_per_hour=round(rate), remaining_seconds=round(eta) if eta is not None else None))


@app.route("/logs")
def logs():
    out = []
    while True:
        try: line = log_queue.get_nowait()
        except queue.Empty: break
        if should_log(str(line)):
            out.append(line)
    return jsonify(out)


@app.get('/console_state')
def console_state():
    return jsonify(logs=logs().get_json(), **run_status().get_json())


@app.route("/download_logs")
def download_logs():
    if openpyxl is None:
        return "openpyxl is not installed. Please install it with 'pip install openpyxl'", 500
    wb = openpyxl.Workbook()
    ws = wb.active
    if ws is None:
        return "Failed to create Excel worksheet.", 500
    ws.title = "Logs"
    from openpyxl.styles import PatternFill, Font, Alignment
    blue_fill = PatternFill(start_color="0A66C2", end_color="0A66C2", fill_type="solid")
    white_font = Font(color="FFFFFF", bold=True)
    ws.append(["Log Message"])
    ws["A1"].fill = blue_fill
    ws["A1"].font = white_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    for log in list(log_queue.queue):
        ws.append([str(log)])
    file_stream = io.BytesIO()
    wb.save(file_stream)
    file_stream.seek(0)
    return send_file(file_stream, as_attachment=True, download_name="logs.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/download_status")
def download_status():
    if openpyxl is None:
        return "openpyxl is not installed. Please install it with 'pip install openpyxl'", 500
    wb = openpyxl.Workbook()
    ws = wb.active
    if ws is None:
        return "Failed to create Excel worksheet.", 500
    ws.title = "DM Status"
    from openpyxl.styles import PatternFill, Font, Alignment
    blue_fill = PatternFill(start_color="0A66C2", end_color="0A66C2", fill_type="solid")
    white_font = Font(color="FFFFFF", bold=True)
    ws.append(["Name", "Status", "Attempts", "Last Message"])
    for col in range(1, 5):
        cell = ws.cell(row=1, column=col)
        cell.fill = blue_fill
        cell.font = white_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for name, info in runtime.state()['dm_status_dict'].items():
        ws.append([
            info.get("name", name),
            info.get("status", ""),
            info.get("attempts", 1),
            info.get("last_msg", "")
        ])
    file_stream = io.BytesIO()
    wb.save(file_stream)
    file_stream.seek(0)
    return send_file(file_stream, as_attachment=True, download_name="dm_status.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _profiles_busy():
    try:
        import live_check
        live = bool(live_check.any_running())
    except Exception:
        live = False
    return bool(runtime.any_thread('automation_thread') or runtime.any_thread('scrape_thread') or live)


profiles.set_busy_check(_profiles_busy)


if __name__ == "__main__":
    # System-wide Esc-to-abort, active whenever the app is running.
    register_global_hotkey()
    if keyboard is not None:
        print("[app] Global Esc hotkey active — press Esc anywhere to abort the current message.")
    else:
        print("[app] 'keyboard' not installed — global Esc off (in-page Esc still works). pip install keyboard")
    # threaded so the dashboard stays responsive while automation runs;
    # reloader OFF so a single stable process handles a 24/7 run.
    app.run(debug=False, port=5001, threaded=True, use_reloader=False)

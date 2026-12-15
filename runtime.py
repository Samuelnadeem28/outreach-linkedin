"""Per-account runtime state for the local outreach engine.

Outreach and scraping still run as one job at a time, but each account keeps
its own progress, lead table, scrape results and activity log. Switching
accounts in the web app therefore never shows another account's run.
"""
import queue
import threading

import profiles

_lock = threading.RLock()
_states = {}


def _blank():
    return {
        'automation_thread': None,
        'pause_event': threading.Event(),
        'stop_event': threading.Event(),
        'skip_event': threading.Event(),
        'scrape_thread': None,
        'scrape_stop': threading.Event(),
        'scrape_results': [],
        'scrape_status': {'running': False, 'done': 0, 'total': 0},
        'run_metrics': {},
        'dm_status_dict': {},
        'logs': queue.Queue(),
    }


def state(profile_id=None):
    """Return the mutable runtime record for a profile."""
    pid = profile_id or profiles.current_profile_id()
    with _lock:
        current = _states.get(pid)
        if current is None:
            current = _blank()
            _states[pid] = current
        return current


def any_thread(kind):
    """True when any account has a live automation/scrape thread."""
    with _lock:
        for item in _states.values():
            thread = item.get(kind)
            if thread and thread.is_alive():
                return True
    return False


def set_all(key):
    """Set one event on every account (used by the system-wide Esc hotkey)."""
    with _lock:
        items = list(_states.values())
    for item in items:
        event = item.get(key)
        if event is not None:
            event.set()


def profile_for_thread(thread):
    """Return the account that owns a registered background thread."""
    if thread is None:
        return None
    with _lock:
        for pid, item in _states.items():
            if item.get('automation_thread') is thread or item.get('scrape_thread') is thread:
                return pid
    return None


def active_profile(kind='automation_thread'):
    """Account id of a live background job, if any."""
    with _lock:
        for pid, item in _states.items():
            thread = item.get(kind)
            if thread and thread.is_alive():
                return pid
    return None

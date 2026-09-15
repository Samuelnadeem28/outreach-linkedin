# LinkedIn Outreach

Samuel's original local Flask/Selenium outreach console. The home screen includes session setup, names and LinkedIn compose URLs, opener and follow-up message slots, drip sequences, previous-message library, timing controls, conversation scraping, AI routing/notes, live logs, and Excel exports.

## Run on Windows

1. Install Python 3.12 and Google Chrome.
2. Run `python -m pip install -r requirements.txt`.
3. Configure Gemini using the `GEMINI_API_KEY` environment variable, or copy `local_settings.example.json` to `local_settings.json` and put your API keys in `gemini_keys`.
4. Run `run.bat`, or run `python app.py`.
5. Open http://127.0.0.1:5001 in the same browser/origin you previously used to retain its saved form data.

API keys are local configuration, never repository contents. AI requests only occur when using the existing AI functions. Availability and billing depend on your provider account. Without a configured/working key, outreach uses its existing local fallback.

## Original workflow

- Setup: paste the session credential, names, and matching compose URLs.
- Messages: configure opener/follow-up slots and optional multi-bubble sequences. `[Name]` inserts the first name.
- Library: retain messages used in previous campaigns for conversation classification.
- Controls: AI toggle, delays, review window, active hours, daily cap, and optional browsing behaviors.
- Start outreach launches Chrome. Pause, resume, stop, reset, and skip controls remain available.
- Scraper reads supplied conversation URLs, optionally creates AI notes, and exports/copies results.

The `original-outreach` Git tag is the restored baseline before Sidekick integration. Its original application behavior is retained; the deliberate publishing difference is that API keys are loaded from ignored local configuration instead of hardcoded source.

No real messages are sent by automated development checks. Live LinkedIn compatibility must be verified separately.


## Integrated Sidekick beta

Outreach remains the opening screen, with all original message configuration and sending controls. Dashboard and Follow-ups are sections of that console.

- Dashboard loads saved Outreach targets and shows priorities, recent contact activity, and separate discovered/captured/pending monitor counts. A successful sync is not proof of complete inbox coverage.
- Follow-ups offers search, status filters, a conversation detail panel, editable names and URLs, reminders, summaries, history, sheet CSV/TSV import (including pasted rows without headings), and export.
- A due batch is prepared in the existing sender and uses follow-up slots only. Replies, opt-outs and uncertain sender identity prevent automated follow-ups. Failed rows can be prepared for retry from Leads.
- Contacts are tracked by row in run results, so repeated first names do not overwrite one another. Generic LinkedIn overlay instructions are ignored as recipient names; missing recipient headers get one reload attempt.

### Extension setup / update

1. Close the old app terminal and relaunch `run.bat` to load the changed backend. Refresh the console in your usual browser.
2. In Chrome extensions, enable Developer mode and load the `extension` directory unpacked (or press Reload on an already installed copy).
3. In Dashboard, expand Connect extension and copy the pairing token.
4. Open Sidekick's popup, paste the token and enter your exact LinkedIn display name. Save and enable. Use Scan now for a fresh inbox scan.
5. Keep Chrome signed in. Sidekick manages separate inactive discovery and reader tabs; do not reuse these tabs for manual messaging during a scan.

The extension advances when a conversation is captured instead of waiting a minute per contact. A 30-second alarm handles reconnects and stalled pages. Offline network failures back off while local captures continue. LinkedIn DOM changes, inbox pagination, background-tab throttling, login checkpoints and unreadable sender identity can limit coverage; the extension reports incomplete checks rather than declaring success. Only exposed message history is captured incrementally; the original full-history scraper remains available.

Conversation data and pairing tokens are kept under ignored `data/`; browser observations remain in Chrome local extension storage until acknowledged. Automatic summaries use the locally configured Gemini integration when the app receives changed messages. Do not share your local settings or data directory.

### Beta handoff

The latest dashboard, follow-up, extension and duplicate-name fixes have **not been runtime-tested**, at the user's request. Earlier tests predate these revisions and are not evidence of this beta's behavior. No real outreach was sent during implementation. Restart the app and reload the extension before manual beta testing.


## Sidekick 2.0 and workspace redesign

Sidekick now uses explicit, persisted discovery/capture jobs instead of deciding its operation from the URL. LinkedIn may redirect the inbox into a selected thread; discovery still reads the conversation sidebar in that state. A separate reader tab handles queued conversations. Each job has an identifier, expected thread, deadline and one capture retry. Old callbacks are ignored, failed threads cool down for 15 minutes, and an unchanged URL is not repeatedly reloaded to wake the collector. Browser startup and service-worker wakeups resume acknowledged progress.

The popup shows the active job, queue, error history, manual Sync now, Show tab and diagnostics export. Dashboard can queue Scan inbox and Pause commands for the paired extension; these take effect after it syncs. Offline commands expire after one hour. Failed AI summaries have a retry cooldown and bounded batches.

All existing screens use the same restrained typography, compact controls, neutral surfaces and sidebar. Run activity can be opened from the toolbar and opens when outreach starts. Follow-ups uses a shared list/detail surface. Searches and contact input fields cannot accidentally submit an outreach run by pressing Enter.

Update by restarting the app, refreshing its page and reloading the unpacked extension (version 2.0.0). Existing local contacts and pending observations are retained. This revision was edited and inspected as source only: **no automated, browser or live LinkedIn tests were run**, as requested. Live selector compatibility and capture coverage remain for user beta testing.


### Sidekick 2.1: clickable inbox rows

LinkedIn's current inbox can render a conversation as a `div.msg-conversation-listitem__link`, with no `href`. Discovery now recognizes those containers, clicks each row, waits for its active state and matching profile-card name, and captures the selected message list before scrolling onward. Each successful capture is saved immediately; it does not wait for discovery to finish. Unchanged rows are cached between passes; Scan inbox requests a fresh pass.

Capture reads the profile card within `ul.msg-s-message-list-content`, extracts only actual message DIVs and their body paragraphs, and deduplicates by `data-event-urn`. It uses the supplied message-owner and author identities as an additional outbound-direction signal. If LinkedIn switches conversations without updating the address, the profile URL is used rather than assigning messages to the previous thread URL.

Version 2.1 reloads only its already-managed tabs once on update to load the new collector. The popup distinguishes connection errors from capture errors and reports HTTP/pairing failures instead of labeling every failure as app offline. Capture continues into local storage when the app is unavailable. No runtime or live tests were run for this revision, per the standing instruction.

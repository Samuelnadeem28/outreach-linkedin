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
5. Keep Chrome signed in. Sidekick manages its own inactive LinkedIn tab; do not reuse that tab for manual messaging during a scan.

The extension advances when a conversation is captured instead of waiting a minute per contact. A 30-second alarm handles reconnects and stalled pages. Offline network failures back off while local captures continue. LinkedIn DOM changes, inbox pagination, background-tab throttling, login checkpoints and unreadable sender identity can limit coverage; the extension reports incomplete checks rather than declaring success. Only exposed message history is captured incrementally; the original full-history scraper remains available.

Conversation data and pairing tokens are kept under ignored `data/`; browser observations remain in Chrome local extension storage until acknowledged. Automatic summaries use the locally configured Gemini integration when the app receives changed messages. Do not share your local settings or data directory.

### Beta handoff

The latest dashboard, follow-up, extension and duplicate-name fixes have **not been runtime-tested**, at the user's request. Earlier tests predate these revisions and are not evidence of this beta's behavior. No real outreach was sent during implementation. Restart the app and reload the extension before manual beta testing.

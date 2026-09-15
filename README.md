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

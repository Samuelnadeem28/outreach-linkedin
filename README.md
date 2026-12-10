### Sidekick 2.7.0 — previews after a reset

Loaded inbox rows without reliable message links are now saved and shown in Follow-ups, with full names, preview text, direction, unread state and the displayed date. These previews are excluded from sending batches and do not invent first-send dates or full history. Linked observations replace their matching standalone preview. Blank manual names cannot override detected names. Restart the app and reload the unpacked extension, then run one inbox check.

## Sidekick 2.6: complete Outreach lead records

Outreach names are seeded as observations, not manual corrections. Verified full names can replace first names. Legacy sent leads with a stored full name are upgraded once, while explicit corrections made with the new editor are retained. Confirmed sends now store the exact sent text, timestamp, outbound direction, delivery state, and an individual conversation URL when available. Generic inbox URLs are never used to merge people.

Selected inbox rows observed during an authorized Outreach send provide stable row identifiers (or name plus avatar path) for later preview matching. The local app shares those bindings with Sidekick. A user-confirmed name-to-profile binding can also resolve an otherwise unlinked preview; ambiguous bindings remain unlinked. Inbound previews clear automatic unanswered reminders and use a personal reply next step. Old outbound-only AI summaries cannot overwrite a newer preview. Preview text remains labelled as a preview, not a full transcript.

This run backed up the database and repaired 71 legacy names using already-recorded full names. Mikey Odoi Mensah's saved compose URL was explicitly linked to the supplied sender label and updated to replied/unread from the user's supplied preview. The first send time was retained; missing historical outbound text was not fabricated. The full backup is in `data/before-lead-repair-1789567065.sqlite3`.

Restart the app and reload Sidekick to **2.6.0**, then sync. The popup displays its version; old-version errors are retained in storage but excluded from current check activity. Validation: 22 backend tests, controller tests, browser preview fixtures including shortened sender names and ambiguous bindings, and the rendered Mikey detail panel. No live LinkedIn read or send was performed to validate this release.

## Sidekick 2.5.1: inbox layout and unread badges

Preview detection searches rendered rows across the document instead of only the first messaging container, which may be hidden. It supports plain conversation DIVs as well as clickable rows, ignores hidden copies and message-history panels, and waits briefly for delayed inbox rendering. Unread state uses the snippet class, row marker, numeric notification badge, or accessible unread label. Badge numbers and accessibility text are not double-counted. Unread previews are listed first in the popup and remain unopened.

Reload the unpacked extension to 2.5.1. Local browser fixtures cover hidden-first containers, non-clickable rows, a one-message unread badge, delayed rendering, and preservation of the badge with zero conversation clicks. The live browser connection was unavailable during this fix, so the exact current LinkedIn DOM still needs live verification.

## Sidekick 2.5: clear results and reader recovery

The popup has one **Check inbox previews** action. **Checked**, **Updated**, and **Unread** describe the latest check; saved contacts and uploads waiting to sync are shown separately. Old failures clear when a new check starts. Unlinked previews appear in a review section and are never assigned by name alone.

Each request checks for the current preview reader and, if needed, loads it into the existing inbox using Chrome's scripting permission. It never reloads or navigates that page. The selected inbox in the current window is preferred; a single open inbox can also be checked from the dashboard. Multiple ambiguous inbox tabs produce a selection instruction. Delivery failures surface promptly with a recovery step. Identical previews are not uploaded again.

Reload the unpacked extension to **2.5.0** (which adds the scripting permission), restart the local app, then refresh the app page. LinkedIn pages normally receive the new reader on the next requested check. If Chrome refuses access, the popup will ask you to refresh that LinkedIn tab manually.

The rest of Outreach now shares the dashboard's calm visual style, with recipient → message → settings navigation. No sending behavior is enabled by these navigation controls. Automated coverage includes controller recovery/deduplication/tab selection, local browser fixtures for unread previews and popup state, all eight app screens at desktop and phone widths, and the backend suite. Live LinkedIn validation remains outstanding; no LinkedIn messages were sent during this work.

## Sidekick 2.4: manual preview checks

This replaces the older automatic monitoring behavior described below. Saving settings, startup, and periodic sync do not start scans. Open LinkedIn messaging yourself and choose **Check visible previews**. Each request checks the visible rows once, without clicking conversations, scrolling the inbox, creating tabs, or navigating an existing tab. Unread previews remain unopened by the extension. Closing the inbox or a failed check stops the request.

Preview text, direction, unread state, and displayed date are stored separately from captured transcripts. Incoming previews protect a contact from further outreach. Rows without a conversation URL or an existing exact row mapping are counted as skipped; names alone are not used to assign messages. Sheet conversations remain manual. Existing scan tabs from older versions may be closed manually.

Outreach sends continue recording sending days in the calendar and reminders three days after sending. The first recorded send is retained. A greeting alone cannot prove that a preview is the first message, and a latest-message sidebar date is never presented as the initial send date. Historical sending dates require dated history or a sheet import.

After updating, reload the unpacked extension, restart the local app, and refresh an already-open LinkedIn inbox manually to load the new collector. No live LinkedIn validation was performed as part of this change. Automated checks: `python -m unittest discover -s tests -v` and `node tests/extension-controller.cjs`.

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

### Sidekick 2.2: bounded monitoring and outreach batches

- Restart `run.bat`, refresh the app, and reload the unpacked extension to load version **2.2.0**. Resume starts retained work; Pause retains the queue and captured data.
- Recent inbox discovery stops at 60 rows or three minutes. Each later discovery uses a fresh managed tab; the reader tab is recycled after 20 checks. This limits accumulated LinkedIn page memory. It is intentionally a recent-inbox pass, not a claim of complete historical coverage.
- Import your sheet in Follow-ups, including names, Profile LINK, MSG LINK and SENDING DATE columns. **Check sheet URLs** visits saved thread/compose links directly. Paired targets are cached for offline checks. Known message URLs are also revisited in rotation when their last check is over six hours old; inbox passes are scheduled five minutes apart, subject to active jobs and browser throttling. No messages are sent by the extension.
- Incoming replies update local memory on the next successful capture and sync. Monitoring must be resumed and Chrome authenticated. Changes outside the recent inbox are not guaranteed immediate detection. The original sender's pre-send checks remain in place.
- URL aliases consolidate contacts with shared LinkedIn identifiers. On the first app restart, existing records are consolidated after a SQLite backup is saved under ignored `data/before-identity-v2-*.sqlite3`. Same-name records without shared identifiers are offered for explicit merging in the contact detail. Merges preserve messages, sending dates, corrected names, reminders and the strongest reply/opt-out protection.
- The activity calendar uses **DD/MM/YY** or DD/MM/YYYY sheet dates (ISO dates are also accepted). For example, 07/08/26 is 7 August 2026. All SENDING DATE columns are retained. Dates are unique per contact: the calendar counts contacts contacted on each day, not message volume. Reply totals describe the selected cohort's current status, not the date replies arrived.
- Select a calendar day or enter **Contacted on**, then prepare that batch's due follow-ups. Search and status filters also apply. Only due, unanswered contacts enter the existing sender; saved reply and opt-out protection is retained across imports. Custom reminders take precedence over the default three-day interval.
- Dashboard refreshes omit full transcripts. Details are fetched on selection, contact rows load 80 at a time, sync sends ten observations per request, and transcript fingerprints use SHA-256 instead of storing another full transcript.

Design notes (source review only): the web interface applies the foundations from [Apple's design reference](https://github.com/dickwu/apple-design-skill), especially layout, typography, lists and accessibility, with Emil's guidance to avoid motion on frequent actions.

| Before | After | Why |
| --- | --- | --- |
| Totals without a route into past batches | Date-labelled activity calendar and cohort filter | Makes past outreach actionable |
| Small, dense conversation records | Clearer type, selection marker and shared list/detail surface | Keeps names, status and next steps readable |
| Connected could also mean paused | Distinct monitoring state and Resume control | Shows whether checks are actually enabled |

This revision is local source work. **No automated, browser, startup or live LinkedIn tests were run**, as requested. Runtime behaviour, memory use and visual layouts remain for your beta testing. The original sender and scraper are retained.

### Sidekick 2.3: sheet batches, reset and receipts

Restart the app and reload the unpacked extension to version **2.3.0**. Popup responses are validated before use; an old worker response now asks you to reload instead of crashing on an undefined array. Persisted arrays are normalized when the worker starts.

For a fresh workspace, choose **Reset workspace…** in Follow-ups and type RESET. This archives the visible records and creates an ignored SQLite backup. Reply and opt-out protections survive. The extension receives a workspace generation change on sync, backs up its prior local contacts/outbox and clears the old queue. Old-generation observations are rejected by the app. Nothing is reset merely by installing the update.

Then import complete sheet rows (including MSG LINK and SENDING DATE), sync Sidekick and choose **Check sheet URLs**. Imports are processed in one database transaction, report rejected row numbers, retain source row references and show imported contacts immediately as uncaptured. Names and message URL pairs without headers also work. The sheet queue takes priority over inbox discovery, persists across Pause/Resume and worker restarts, and shows captured/total plus failures. It visits each valid unique message URL, with bounded retries; successful capture of every LinkedIn page is not guaranteed.

Read receipts use the supplied seen-receipt image title/alt; sent indicators use the supplied SVG attribute. The last captured outgoing message determines the displayed delivery state. Seen is distinct from replied, and absent receipts mean unknown, not unread. Follow-ups can filter Seen, Sent with no seen receipt, and Not captured; transcripts and CSV exports include receipt details. Previously observed seen receipts are retained when an older snapshot omits them.

The calendar counts known sending dates from sheet imports and unambiguous ISO dates in captured outbound messages. Relative or missing dates are not invented. Its empty state explains how many contacts lack dates. Dashboard contact count is unique saved records, independent of sheet row position; captured and uncaptured counts are shown separately.

No tests, live scans, resets or real sends were performed for this update. Changes are local and await user beta testing.

### Paste URLs directly (2.3.1)

Open Follow-ups → **Paste message URLs**, paste one compose/thread URL per line (a copied URL column or Markdown link table also works), then click **Add and check URLs**. Names and a sheet file are not required. Repeated recipient links are deduplicated. The queued batch contains the pasted links, rather than restarting checks of every saved contact. Sidekick discovers names from readable conversation headers and syncs captures back to the dashboard.

An optional sending date applies to this entire pasted batch and populates outreach history; leave it empty if the date is unknown. The button saves and queues work, notifies you to keep Chrome and the paired extension available, and does not send messages. Reload the app and extension to use the new controls. No tests or live scans were run for this revision.

### Message dates (2.3.2)

The collector now reads day separators in DOM order, including separators in their own rows. It combines them with the message-group time: Today, Yesterday and weekday names resolve against the scan's local date; explicit English month/day/year headings and ISO dates are also supported. Month/day headings without a year use the most recent occurrence. The raw label and resolution source are retained, and timestamps include the browser's local UTC offset. Unrecognized or future message times remain unresolved. Missing day headings are never replaced with the scan date.

Reload the extension and restart the app, then recheck saved message URLs to capture dates for existing conversations. Previously stored ambiguous weekday labels are not reinterpreted using today's date. Only captured outbound messages populate sending activity and last-sent/reminder dates. No tests or live scans were run for this change.


### Sidekick 2.8: replied conversations and deterministic sending protection

Reload the unpacked extension (2.8.0), restart the local app, and refresh Dashboard/Follow-ups. Reply previews now appear as selectable conversations even when LinkedIn exposes no message link. Outbound-only previews remain separately searchable below the conversation detail.

Select a replied conversation and choose **Capture this replied conversation**, or use **Manage contacts → Capture replied conversations (marks read)**. Keep its row loaded in the already-open LinkedIn inbox and save your own LinkedIn display name in extension settings. This explicit action opens replied rows, verifies the header, captures dated text messages and scrolls backward, up to ten conversations per batch. Opening can mark them read. Repeat the batch for additional uncaptured replies; individual capture can refresh a previously captured conversation. Unknown headers, missing rows, and incomplete history produce explicit results. “Loaded history” is not a guarantee of the entire conversation. Routine preview checks never open rows.

Recorded replies (including emoji acknowledgements), opt-outs and uncertain identities block automatic outreach before routing and again before Send. Name-based preview evidence can suppress sending but never merges identities. Recorded previous outbound messages cannot be reset to “new” by AI. New-contact messages and unanswered-only follow-ups have separate slots; an empty follow-up slot means skip, never fall back to an opener.

Verification: backend tests plus browser fixtures cover the 38-row missing-link regression, selectable replies, capture identity, sender direction, retained protections, desktop/mobile rendering and explicit capture commands. Live LinkedIn capture still requires verification with the installed extension.


### Daily workspace, review and full-list live checks

Dashboard now ranks unanswered latest replies, confirmed promises and due reminders. Mark a reply handled or snooze attention without changing its outreach protection. Relationship stages are manually editable; suggested stages and promise dates require review. Promise suggestions quote their source and use the message date, never today's date as a substitute for unknown history.

Outreach now opens a pre-send review showing the exact selected message per row. Review is required at the server, expires after ten minutes, and becomes invalid when the batch or recorded classification changes. A verified recipient link takes precedence over weak first-name preview matches. Incoming replies and opt-outs still block outreach; unresolved rows explain why.

Choose **Check all recipients on LinkedIn** in Outreach or the review dialog to check every aligned name/message URL row in that list, without a ten-row cap. It uses the configured Outreach session in a separate Chrome window, visits each URL directly, reads the history, and scrolls when needed. Incoming replies short-circuit further scrolling; no AI calls or sends occur. Progress includes every result, and Stop preserves completed checks. Failed or unreadable conversations remain held. When complete, choose **Review updated list**. Sending and standalone scraping cannot run concurrently with a live check. This feature opens conversations and can mark them read. Live LinkedIn compatibility still needs confirmation on the user's current account/layout.

### Fast check before sending
Controls includes an enabled-by-default **Fast check before sending** switch. It uses the already-open, recipient-matched conversation and avoids the AI classification call. The batch review still previews the exact opener or follow-up; if live history changes the route, that row is held for another review rather than switching messages silently. Unresolved rows can be selected conditionally for follow-up verification, but only pass after live evidence resolves their identity and sender state. Saved replies and opt-outs remain protected with the switch off.

Fast mode holds empty/unreadable follow-up history. A new empty chat must show an explicit empty-conversation state; a blank loading panel is not proof of no previous contact. Nurture-stage leads are excluded from generic outreach and need personal review. The optional full-list LinkedIn check remains available. These checks have local fixture coverage; live LinkedIn rendering and sending have not been validated by the development tests.


### Focused workflow (Sidekick 2.9.0)

Restart the local app and reload the installed extension from Chrome Extensions after updating these files. Refresh the console. Existing paired settings and queued observations are retained.

- **Focused mode** in Set your pace enables deterministic live checks and removes added review/inter-recipient pauses, AI routing, mouse movement and feed/section detours. Daily cap, active hours and sequence gaps remain explicit controls. Actual throughput depends on LinkedIn page loading and account limits; the console reports confirmed messages, observed hourly pace and an approximate remaining time.
- **Batch review** searches and pages recipients in groups of 40. Message copies expand on demand. Check unresolved recipients directly, or choose the optional whole-list check; returning updates the same batch review. Sending still verifies each recipient and checks for new replies.
- **Live list checks** reuse one browser, deduplicate identical recipient links and inspect loaded messages by default. Enable Also load older history when needed. Loaded/stable history is recorded as partial, not proof of complete history.
- **Extension sync** drains acknowledged batches immediately, automatically backs off and reconnects, retains unacknowledged updates, and refreshes recipient mappings periodically. Opening the popup no longer waits behind network/capture work. Sync does not request AI summaries automatically; summaries remain available on request.
- **Dashboard and follow-ups** share one data response and bulk relationship-state lookup. Due-batch preparation excludes nurture and unconfirmed-delivery records. Lists render bounded groups instead of thousands of cards at once.
- **Outreach** waits for readiness, checks pasted text against the reviewed copy, respects existing drafts and uses the Send button from the matched panel. An attempt is saved before clicking Send. Unconfirmed delivery is held across restarts and excluded from automatic retry until the captured outgoing message confirms it. Three consecutive unreadable conversations pause the batch.

### Live action queue and Sidekick 2.10.0

- **Today** is one live action queue. It groups replies to answer, due follow-ups and inbox previews that still need a message link. Every row has one next action, its reason and date, plus **Open** and **LinkedIn ↗** shortcuts. The six counters filter Follow-ups directly. The sidebar shows the live due count.
- **Follow-ups** opens with live summary chips (Replies, Due now, Awaiting reply, Needs a link, All). Each row carries a next-action badge, and a stale unanswered record whose latest live message is inbound is shown as a reply instead of a due follow-up, so it cannot enter a due batch.
- **Transcript first sending**: when a row has a recipient-specific thread link, one visible conversation editor is enough to read the live transcript. The transcript decides whether to send an opener, send a follow-up, or leave the conversation alone. The old header reopen/retry loop is gone; a bare `/messaging/thread/new/` link still stops safely.
- **Sidekick 2.10.0** adds optional **Live previews**: an opt-in interval that re-reads the already-loaded inbox list only. It never opens a conversation, scrolls, clicks or focuses a tab. Reload the unpacked extension after updating so its 2.10.0 reader is installed.

This update was made without running tests or live outreach at the user's request.

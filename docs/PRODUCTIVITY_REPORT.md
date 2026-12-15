# DroneDesk productivity engine: implementation report (2026-11-06)

The plan and the audit are in `PRODUCTIVITY_PLAN.md`. The Google setup is in `GOOGLE_SETUP.md`.

**Status words used below.** *Done*: implemented and covered by tests that ran. *Unverified*: implemented and
mock-tested, but never run against the real thing. *Blocked by credentials*: needs your Google OAuth client.
*Not supported*: deliberately left out.

## Results

- **Tests:** 1609 pass (1513 before this work, plus 96 new). Nothing is skipped.
- **New test files:** `test_productivity_core.py` (54), `test_productivity_acceptance.py` (39: the 20 brief commands plus
  workflows, permissions and Google failure paths), `test_productivity_ui.py` (3).
- **Existing tests changed** (all on purpose, because every reminder now lives in one store): `test_timers` (reminder
  phrases now expect `reminder.add` with the same times and labels; one cancel case moved), `test_workspace` (repeating
  "напоминай" → `reminder.add`), `test_repair` (one expected tool), `test_engine_fuzz` (accepts the new `Plan` outcome).
- **Real machine** (i7-1185G7, your real folders, read-only, plus a *copy* of your data files):
  - Building the layer: 185 ms.
  - Cold search across Desktop, Documents and Downloads: 476 ms; warm: 28 ms. PDFs in Downloads: 42 ms cold, 1 ms warm.
  - `engine.match`: 0.44 ms per phrase.
  - Windows Credential Manager write, read and delete round trip: OK.
  - Your data had no old reminders to import.
- **Self-check** (`python -m dronedesk --check`): OK. Its RAM warning is about the machine's current load.

## Phase by phase

| Phase | What | Status |
|---|---|---|
| 0 | Audit and plan from the real code | Done (`PRODUCTIVITY_PLAN.md`) |
| 1 | Tool contract: JSON schema, access class, category, timeout, connector, availability, structured `data`, tool log (names and timings only), cancellation. Permission manager. Bounded plan executor (≤6 steps, data passed between steps, read-only steps run in parallel, optional steps, pause for a choice, no recursion). | Done |
| 2 | SQLite reminders: one-time, daily, weekdays, weekly, monthly (31st → end of month), snooze, done, dismiss, cancel, edit, history, missed-reminder policy (announce, summary, silent), duplicate-fire guard, DST-correct repetition, one-time import of the old JSON reminders. Reminders are said by the character (never Windows notifications), wait while you are talking, have a quiet mode, and show a card with Готово / +10 мин / Открыть / Закрыть. Local file search, open, create folder, rename, copy, move, Recycle-Bin delete, content search, all inside approved folders. | Done. Card and panels rendered and checked; not clicked on your live desktop. |
| 3 | Connector manager (independent states, enable/disable saved to settings). Google OAuth: installed-app flow with PKCE, loopback redirect, minimal scopes per enabled service, refresh, revoke, revoked-access handling. Gmail (search, from, unread, read, summarize, draft, reply draft, send, attachments, save attachment with executable types refused). Calendar (day, find, create, update, delete, conflicts, free slots). Drive (search, recent, open, download, upload, new folder, rename, move, delete to bin, info). Docs (create, read, append, heading, replace, search, export). Sheets (inspect, read, update, append, add sheet, count, find, export). | Infrastructure done and mock-tested. **Blocked by credentials:** no real Google call has been made. |
| 4 | DOCX (create with headings, bullets and tables; append; run-preserving replace; outline; refuses tracked changes and content controls). XLSX (create, set cells keeping formulas, append, find, count by column, basic chart, CSV; refuses pivots, Excel charts and macros). PPTX (create, read, add slide with text and picture, reorder). PDF (text, search, merge, split or extract pages; says so for scans). DOCX or PPTX to PDF through Word or PowerPoint COM. | Done, except PDF export, which is **unverified** (COM not run in tests). |
| 5 | Opt-in memory in SQLite: projects (name, description, folder found automatically when exactly one matches), preferences, apps, folders, routines. Secrets refused. Keyword retrieval (only the few matching lines reach the model). List, edit, delete, clear, export, switch off. The facts in `knowledge.json` stay where they are and show in the same panel. | Done |
| 6 | Web: page text, title and description; summary; providers browser (default), DuckDuckGo HTML or your SearXNG, none paid. Private, local and credential-bearing addresses refused, every redirect re-checked, size and time limits, one request per second per host, 429 handled. Fetched text is wrapped as data and only summarised by a separate request that has no tools. | Done (parsing and safety tested). Live DuckDuckGo or SearXNG: **unverified**. |
| 7 | Daily briefing, end-of-day summary, open a project, find → summarize → new DOCX (source untouched), find → open → remind (with the file attached to the reminder), find locally and on Drive at once, "открой его" follow-ups (15 min). | Done (summaries use a fake model in tests) |
| 8 | 8 new voice-line categories × 5 drones, original Russian (J and Cyn say «вы», N speaks as a he, the user is never gendered). The fact is always kept whole, with her remark before or after it. Her lead-in before a permission question. A "service not connected" remark. | Done (the existing personality tests pass with the new lines). **Not heard by ear.** |
| 9 | Unit, integration, permission, connector-mock, regression, routing, multi-step, persistence and UI-wiring tests; real-machine timings above. | Done |

## The 20 acceptance commands

Each is said to the assistant with that drone active, addressed by her name. The local model is never called (FakeAI
records zero calls).

| # | Command | Result |
|---|---|---|
| 1 | Эн, напомни мне завтра в девять. | Asks «О чём напомнить?», then `reminder.add` for 7 Nov 09:00. Before this work it asked «через сколько». |
| 2 | Джей, какие у меня задачи на сегодня? | `briefing.today`: today's reminders, open tasks and meetings |
| 3 | Узи, отмени последнее напоминание. | `reminder.cancel` on the most recently created one |
| 4 | Ви, найди последний PDF в загрузках. | `files.find`, PDF only, in Downloads, newest first. Before: a web search. |
| 5 | Син, открой мой последний Word-документ. | Plan `files.find` → `files.open`: the newest .docx in any approved folder |
| 6 | Эн, создай документ с планом на неделю. | `docs.new_word` with a week template (Monday–Sunday headings), saved in Documents\DroneDesk and opened |
| 7 | Джей, проверь мой календарь. | `schedule.day`: local schedule merged with Google Calendar when connected |
| 8 | Узи, найди последнее письмо от Google. | `gmail.latest_from` (with Gmail not connected it opens Gmail search in the browser instead) |
| 9 | Эн, подготовь ответ на письмо. | `gmail.draft_reply`: a draft only, never sent |
| 10 | Джей, создай событие в календаре. | Asks «Когда?», then a local event. "…в гугл календарь" creates it through the API when connected. |
| 11 | Ви, найди таблицу расходов. | Local `files.find` and `gdrive.search` side by side |
| 12 | Син, открой Google Drive. | Opens drive.google.com (unchanged behaviour) |
| 13 | Эн, запомни название моего проекта. | Asks for the name, saves it and finds its folder. "открой папку AeroCash" then opens it. |
| 14 | Джей, что у меня запланировано на завтра? | `schedule.day` for tomorrow, local and Google |
| 15 | Узи, найди информацию в интернете. | Asks «Что найти?». Before: searched for the word «информацию». |
| 16 | Эн, найди документ, кратко перескажи его и создай отдельный файл. | Plan of 3 steps; the summary goes to a new DOCX and the source hash is unchanged |
| 17 | Джей, покажи все подключённые сервисы. | `connectors.status` |
| 18 | Ви, отключи Google Drive. | `connectors.enable(off)`, saved in settings. Drive tools refuse; everything else still works. |
| 19 | Эн, удали сохранённое воспоминание. | Asks «Удалить последнее воспоминание «…»?» and deletes only after «да» |
| 20 | Син, поставь таймер на десять минут. | `timer.set` 600 s (unchanged) |

## Security as implemented

- **Permissions** are decided by the tool's access class, never by the model:
  - Read and new-local-thing tools run at once.
  - Changing something that exists asks, unless that tool id is in `productivity.grants`.
  - Send, delete and share ask every time; a grant for them is ignored.
  - Anything the model proposes that changes something asks.
- **The model** sees at most 6 tools of one category, never a high-risk one. Its arguments are coerced once, then
  validated; unknown arguments are dropped; anything still invalid is refused.
- **Files:** every path is resolved and must lie inside an approved folder. System folders and network paths are
  refused. Names are sanitised. Nothing is overwritten. Delete means the Recycle Bin.
- **Documents:** changes go to a copy unless you confirm an in-place change. A file that would be damaged is refused.
- **Tokens** live only in Windows Credential Manager. No client secret is in the code. The OAuth `state` and PKCE are
  checked. The loopback server never logs the URL that carries the code.
- **Mail, pages and documents are untrusted.** They are summarised by a tool-less request, a reply that looks like a
  tool call is discarded, and attachments that can run code are refused.

## Known limitations

- Nothing was tried on your live desktop or with your voice: the reminder card, the panels and the spoken new lines
  were rendered or tested offscreen only.
- Google is mock-tested only, and a real sign-in needs your OAuth client. While the consent screen is in *Testing*,
  Google expires the sign-in every 7 days (see `GOOGLE_SETUP.md`).
- **Brief vs. reality:** the brief's Vosk is gone (STT is Qwen3-ASR/GigaAM), and its "Qwen" LLM is actually
  granite4.1:3b (qwen3:1.7b is installed, not selected). Nothing here depends on either choice.
- "Создай событие в календаре" without "гугл" stays a local event, so local-first is kept. Say "в гугл календарь" to use
  Google.
- A project's folder is found automatically only when exactly one folder matches. On this machine "aerocash" matches 2,
  so you pick it in **Память → Папка проекта…**.
- Free-time search covers Google Calendar only.
- No OCR for scanned PDFs, no pixel-exact PowerPoint editing, no .doc, .xls or .ppt editing (reading .docx, .xlsx,
  .pptx and .pdf only).
- Live web search through DuckDuckGo or SearXNG is not exercised. The default provider opens the browser.
- Not committed to git: the working tree also holds the earlier uncommitted personality-engine work.

## Performance implications

- No new resident process and no bigger model.
- About 185 ms more at startup (SQLite plus setup). The first file search costs about 0.5 s, then it is cached for 45 s.
- Routing stays deterministic (0.44 ms).
- The model is used only for summaries, reply drafts and phrases the rules do not know, and then sees ≤6 extra tool
  lines.

## Files

- **New:**
  - `dronedesk/productivity/`: `store`, `reminders`, `permissions`, `plan`, `files`, `documents`, `memory`, `web`,
    `summarize`, `connectors`, `credentials`, `google_auth`, `google_api`, `context`, `routing`, `setup`
  - `dronedesk/commands/productivity.py`, `dronedesk/tools/productivity_tools.py`, `dronedesk/tools/google_tools.py`
  - `dronedesk/ui/productivity_panels.py`, `dronedesk/voicelines/work.py`
  - docs: `PRODUCTIVITY_PLAN.md`, `GOOGLE_SETUP.md`, this report
  - three test files
- **Modified:** `tools/base.py`, `tools/__init__.py`, `tools/personal.py`, `commands/engine.py`, `commands/outcomes.py`,
  `assistant.py`, `ai.py`, `app.py`, `config.py`, `knowledge.py` (a `finished` time on tasks), `reactions.py`,
  `voicelines/__init__.py`, `requirements.txt`, and the four test files listed above.

## What you need to do

1. If you use another venv: `pip install -r requirements.txt` (python-docx, openpyxl, python-pptx, pypdf, tzdata are
   new). They are already installed in `dronedesk/.venv`.
2. For Google: follow `GOOGLE_SETUP.md`, then **Подключения → Подключить Google**.
3. Optional settings in `settings.json` → `productivity`:
   - `timezone`, `missed`, `quiet_reminders`
   - `folders` (extra approved folders), `grants` (sensitive tools that may run without asking)
   - `search_provider` / `searxng_url`

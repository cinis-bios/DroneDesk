# DroneDesk productivity engine: audit and plan (2026-11-06)

## Phase 0: what the repository actually has

| Brief assumes | Reality in `dronedesk/` |
|---|---|
| Vosk streaming STT | **Removed 2026-10-28.** `speech/stt.py` runs GigaAM-Multilingual, or Qwen3-ASR-1.7B (`stt.backend="qwen"`, the live setting). |
| Piper TTS | Piper is the base voice. The live backend is XTTS-v2 (`voice.backend="xtts"`), and RVC is the other option. |
| Local Qwen LLM + Granite fallback | The live model is **granite4.1:3b** through Ollama (`ai.py`). qwen3:1.7b is installed but not selected. There is no fallback chain. "Qwen" elsewhere in the code means the Qwen3-ASR recogniser. |
| Command router | `commands/engine.py`: about 50 deterministic regex rules in a fixed priority order, plus `workspace.py`, `intent.py` (strips polite and address frames), `repair.py`, and `Compound` (split at "и/потом"). |
| Tool calling | `tools/base.py` `Registry`/`Tool`/`Param`/`Result`/`Risk` (LOW/MEDIUM/HIGH). It validates params and turns exceptions into a Russian `Result`. The assistant asks "да/нет" for HIGH. The LLM can propose one of 11 allowlisted tools (`ai.AI_TOOLS`). |
| Personality engine | `profiles.py`, `voicelines/<id>.py` (39 categories), `reactions.py` (`present()` frames a result and keeps the fact verbatim). |
| SQLite | None. Everything is JSON in `%APPDATA%\NORI2`: `timers.json` (TimerBook: timer/reminder/alarm ≤ 48 h), `schedule.json` (meetings + daily/weekly/weekdays reminders + read-only iCal), `knowledge.json` (facts, tasks, notes), `aliases.json`. |
| Office | `tools/office.py`: stdlib zip+XML DOCX/XLSX create/append/read in Documents. No PDF or PPTX. |
| Google | Opens pages only (docs.new, calendar template URL, Gmail compose). No API and no OAuth. |
| UI | PySide6 avatar window, speech bubble, tray menu, a few QDialogs. Timers are announced from `Assistant.tick` → `_announce`. |
| Tests | 1513 pytest tests, all green before this work (42 s). |

Measured routing of the acceptance phrases before this work (`scratchpad/probe.py`):
- "напомни мне завтра в девять" asks "через сколько" (a bug: the absolute time is ignored).
- "найди последний PDF в загрузках", "найди таблицу расходов" and "найди последнее письмо от Google" all become a **web search**.
- "какие у меня задачи на сегодня", "отмени последнее напоминание", "проверь мой календарь", "подведи итоги дня", "покажи подключённые сервисы", "отключи Google Drive" and "удали воспоминание" match nothing.

## Decisions

1. **Extend, don't replace.** `Registry`/`Tool` gain metadata with defaults (access class, category, timeout, connector, structured `data`), so every existing tool and test keeps working.
2. **One SQLite file** (`productivity.db`, WAL) for the new reminders with history, memory/projects and the tool log. TimerBook keeps timers and alarms (it drives the avatar chip). Schedule keeps meetings and iCal. *Reminders* move to SQLite, because snooze, complete, history, monthly repeat and duplicate-fire protection need it. Old JSON reminders are imported once.
3. **Deterministic first.** New rules live in `commands/productivity.py` (a mixin like `WorkspaceRules`) and sit before web search and open. The LLM sees only the tools of one category (two-stage routing), and its arguments are validated, coerced once, then refused.
4. **Personality is presentation only.** New voice-line categories go through the existing `Reactions`. Facts, times, paths and recipients never pass through it.
5. **Google uses official REST APIs over urllib** (no new SDK). The user supplies the OAuth client file. Tokens go to Windows Credential Manager. Without credentials, everything is mock-tested and reported as *blocked by credentials*.
6. Libraries added: python-docx, openpyxl, python-pptx, pypdf, tzdata. Nothing heavier.

## Phases

Phases 0–9 follow the brief. Status is in `docs/PRODUCTIVITY_REPORT.md`, which is updated after each phase.

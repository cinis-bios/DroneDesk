# DroneDesk

**A local-first AI desktop companion for Windows.** A small animated character lives on your desktop, wakes up when you call it by
name, understands spoken commands, answers in its own voice, and talks through a language model that runs on your own computer.
Speech recognition, speech synthesis and the language model all run locally. No cloud service or API key is needed; the two features
that can use the internet for more (a cloud model for the agent, answers from your phone) are off until you switch them on.

> **DroneDesk is an unofficial fan project inspired by the animated series *Murder Drones*. It is not affiliated with, authorized
> by, or endorsed by GLITCH Productions.** The characters belong to their owners. The character artwork by
> **MegBanned** comes with the [release download](https://github.com/cinis-bios/DroneDesk/releases/latest), with the artist's permission. The drones' own voices are
> **not** included (see [What is not included](#what-is-not-included)).

**English is the default.** A fresh install starts in English: the interface, the voice commands, the drones' lines and their
English voices are all ready to use. **Russian is fully supported too**, with its own commands, lines and voices; switch with
*Settings, General, Language* (it applies right after saving). The documentation in `docs/` also exists in
Russian: [docs/README.ru.md](docs/README.ru.md).

## Contents

[Features](#features) ·
[What's new in V3](#whats-new-in-v3) ·
[Supported systems](#supported-systems) ·
[Requirements](#requirements) ·
[Installation](#installation) ·
[Running](#running) ·
[Characters](#character-system) ·
[Voice commands](#voice-commands) ·
[Local AI architecture](#local-ai-architecture) ·
[Project structure](#project-structure) ·
[Known limitations](#known-limitations) ·
[Contributing](#contributing) ·
[License](#license) ·
[Third-party credits](#third-party-credits)

## Features

- **Five characters** (Uzi, V, N, J, Cyn), each with its own wake name, personality, lines, movements, easter eggs and voice. The
  drone can be switched by voice or from the tray menu.
- **Wake by name, by hotkey (`Ctrl+Alt+N`) or by clicking the character.** Voice wake can be switched off, and it is switched off
  automatically on a low battery (only a click or the hotkey opens the microphone).
- **Deterministic command engine** for everyday actions: apps, websites, folders, media, volume, brightness, keys, windows,
  screenshots, system information. Ordinary commands never wait for a language model.
- **Timers, reminders, alarms, a stopwatch, a schedule** with meetings, repeating reminders and read-only calendars (iCal).
- **Notes, tasks and memory**: things you ask it to remember are kept in plain JSON files on your computer.
- **Word and Excel files** created, appended to and read without Office being started, and **Google Docs / Sheets / Calendar /
  Gmail pages** opened in your browser with the fields filled in.
- **Local language model** (through [Ollama](https://ollama.com)) for open questions, with a short context (date and time, your
  tasks, what you asked it to remember) and a conversation memory. It may only propose a short list of safe actions.
- **Speech synthesis:** Piper by default; optionally XTTS-v2 or RVC for a separate voice per character.
- **Safety:** dangerous commands (shutting down, sending a Telegram message, deleting notes) always ask for a spoken "yes" first,
  and the question expires.
- **Name calibration** that learns how the recognizer writes a short drone name on your voice, a **battery saver**, a **quiet
  mode** (answers only in the bubble), a **hearing check** mode and a **readiness report** (`python -m dronedesk --check`).
- **Privacy:** audio is never saved, and what is said is not written to the log (only in the hearing-check mode, which is off by
  default).

## What's new in V3

> **V3 is a beta.** It passes its automated tests, but several of the newest features (dictation, answers from the phone, watches,
> working on the screen) have had little or no live use yet. Please report what breaks.

The whole program takes the colour of the active drone: the windows, the tray popup and the player. Character art by
[MegBanned](https://instagram.com/megbanned).

![Home, the tray popup and the player with Uzi and with V](docs/images/v3-overview.png)

**A first start that asks first.** A few questions and a look at your PC, then only the models you need are downloaded. Three levels:
*Light*, *Medium* and *High*.

![Welcome setup: your package](docs/images/v3-welcome.png)

**An agent for tasks of several steps.** "Turn it down and remind me in an hour to call Dad." It runs on the local model. Every
action follows the rule you set: *Allow*, *Ask* or *Never*. What can't be undone always asks, and the Activity page shows what was done.

![Permissions](docs/images/v3-permissions.png)

![Local conversation and the agent](docs/images/v3-conversation.png)

**More that is new:**

- **Dictation anywhere:** hold `Ctrl+Alt+D` and speak; the words are typed where the cursor is.
- **Type to her:** `Ctrl+Alt+C` opens a small field beside her, and she answers in her bubble.
- **She sees and works on the screen:** "what's on the screen", "show me the Save button", "click Save". Your own mouse or keys pause
  her, and Esc twice stops her.
- **Watches and repeats:** "tell me when the download is done", "every 10 minutes take a screenshot".
- **Focus mode,** summaries and translation of copied text, a morning brief, and dates she remembers from a conversation.
- **Music:** "play something calm" from your own folders, "what was that song?", a player with lyrics and its own settings page.
- **Answers from your phone** (off by default): her questions go to your own Telegram bot when nobody answers at the PC.
- **She repairs herself:** a voice or hearing error restarts that part, and the readiness check has buttons that fix what they find.
- **Less memory:** the recogniser takes about 1 GB less, and voice engines unload when they are not used.

![Commands](docs/images/v3-commands.png)

V2 is still available: [release v2.0.1](https://github.com/cinis-bios/DroneDesk/releases/tag/v2.0.1).

## Supported systems

**Windows 10 and 11, 64-bit.** DroneDesk uses Windows APIs (input, windows, tray, audio sessions, registry, battery), so it does not
run on Linux or macOS. It was developed and tested on one laptop (Windows 11, Intel Core i7-1185G7, 16 GB RAM); other hardware is
untested.

## Requirements

| | |
|---|---|
| Python | **3.12** (added to PATH) |
| Microphone and speakers | required |
| Memory | 16 GB recommended. About 8 GB is enough with GigaAM and Piper; Qwen3-ASR needs about 3 GB, the optional XTTS-v2 voice about 3.5 GB more |
| Disk | about 1 GB (GigaAM + Piper) to 6 GB (Qwen3-ASR + Piper); about 4 GB more for XTTS-v2 |
| Processor | any modern x64 processor; a graphics card is not needed. Qwen3-ASR takes about 2 s per phrase on a laptop processor |
| Optional | [Ollama](https://ollama.com/download) with `granite4.1:3b` (about 2.5 GB) for conversation |
| NVIDIA card (optional, **not yet tested on a real card**) | from 4 GB of video memory the drones' voices run on it; from 8 GB conversation also uses `granite4.1:8b` (about 5.4 GB). The setup looks and asks before downloading; without a card nothing changes. Speech recognition stays on the processor |

## Installation

**The easy way:** download `DroneDesk-...-full.zip` from the [latest release](https://github.com/cinis-bios/DroneDesk/releases/latest), unpack
it and run `setup.bat`. It includes the characters.

**From the source:**

```bat
git clone https://github.com/cinis-bios/DroneDesk.git
cd DroneDesk
setup.bat
```

`setup.bat` does the following:

1. creates the Python environment `.venv` and installs `requirements.txt`;
2. installs the character artwork, if the `artwork` folder is there (it is in the full download);
3. looks for an NVIDIA card;
4. creates a **DroneDesk** shortcut on the desktop and in the Start menu;
5. opens DroneDesk. The welcome window asks a few questions and downloads the speech recognizer (**GigaAM**, 0.6 GB, or the more
   accurate **Qwen3-ASR**, 3.9 GB), a base voice (63 MB) and, if you want conversation, a model through Ollama. It shows every
   size before you press Install.

To change your answers later: tray menu, *More → Advanced → Set up again…*. Without the window:
`.venv\Scripts\python.exe scripts\setup_models.py --stt qwen|gigaam|both`.

Optional parts:

- **Conversation:** install [Ollama](https://ollama.com/download); the welcome setup then downloads `granite4.1:3b`. Without it every command still
  works.
- **Cloud model for the agent** (off by default): `.venv\Scripts\python.exe -m pip install anthropic`, then your own API key in
  *Local conversation*. The task and the results of its steps are then sent to Anthropic.
- **Per-character voices (XTTS-v2):** `setup_voices.bat` creates a second environment and downloads the model (about 4 GB). The
  model is licensed **for non-commercial use only** (Coqui Public Model License); the script shows this and asks for agreement.
  It needs a voice sample per character, which this repository does not contain (see below).
- **Character artwork without the full download:** `DroneDesk-artwork.zip` in the same release, with instructions inside.

Check the installation at any time with `.venv\Scripts\python.exe -m dronedesk --check` or in the tray menu, *Ещё → Дополнительно →
Проверка готовности*.

### What is not included

- **The drones' own voices.** The voice models and the lines recorded with them imitate the characters' voice performers, and their
  authors and terms are not known, so they are not published. Without them DroneDesk speaks with the plain Piper voice. If you
  have voice models you may use, the welcome setup can import them.
- **Speech and language models** are not in the download itself: the welcome setup gets them from Hugging Face and Ollama.
- **Character artwork** is in the release download, not among the source files. It was drawn by **MegBanned**
  ([@megbanned](https://instagram.com/megbanned)) and is shared with the artist's permission; keep the credit. The DroneDesk
  license does not cover it. Without it a built-in placeholder portrait is drawn.

Details and licenses: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Running

Double-click the **DroneDesk** shortcut (or run `run.bat`). The character appears in the lower right corner and an icon appears in
the tray. The first start shows an intro and a choice of drone; loading the models takes about a minute.

- **Call it:** say the drone's name ("Узи", "Ви", "Эн", "Джей", "Син"), press `Ctrl+Alt+N`, or click the character.
- After an answer it keeps listening for about 8 seconds without the name.
- **Interrupt:** say "стоп" while it is speaking. **Put it to sleep:** "спи", or the tray menu; sleeping closes the microphone and
  cancels any task that is being dictated or run.
- **Menu:** right-click the character or the tray icon (drone, view, settings, my names, tools, "what it can do", quit).
- Settings, logs and data live in `%APPDATA%\NORI2` (the old internal name of the project; the program is DroneDesk).

## Character system

Each character (`dronedesk/characters.py`) is a plain data record:

| Part | What it holds |
|---|---|
| Wake names | the names it answers to, plus spellings that speech recognizers produce for short names (`weak` ones count only in front of a real command) |
| Personality | traits and manner of speech, which are also given to the language model as a persona |
| Lines | short original lines for greeting, listening, failure, sleep, timers, battery, quiet mode and easter eggs (`dronedesk/eggs.py`) |
| Motion | blinking, breathing, glances, hops, an idle "act" and expression changes; `dronedesk/ui/avatar.py` plays them |
| Voice | an optional RVC model and an optional XTTS-v2 voice sample |
| Avatar | a layered PNGTuber model imported from a `.pngRemix` file (`dronedesk/avatar/`); a built-in drawn portrait if none is imported |

The lines are original text written for this project in each character's manner; they are not quotes from the series. A sixth
character (Nori) is defined but cannot be selected until her artwork exists.

## Voice commands

Every phrase works in English and in Russian; the language is the one chosen in Settings. A short sample in each (the full list is in the tray menu, *What she can do…*):

English:

| Area | Examples |
|---|---|
| Apps and web | "open youtube", "open the downloads folder", "open telegram" |
| Media | "pause the music", "next track", "play imagine dragons" |
| Time | "set a timer for 5 minutes", "remind me in an hour to call mom", "set an alarm for 7:30 am" |
| Schedule | "add a meeting tomorrow at 3 pm with Pete" |
| Notes and documents | "take a note buy milk", "add a task write the report", "create a document called report" |
| Computer | "take a screenshot", "set the volume to 50", "lock the computer" |
| The assistant | "switch to V", "switch character" |

Russian:

| Area | Examples |
|---|---|
| Apps and web | "открой ютуб", "запусти браузер", "закрой дискорд", "найди рецепт борща" |
| Media | "поставь на паузу", "следующий трек", "поставь на 3:14", "включи imagine dragons" |
| Time | "поставь таймер на 5 минут", "напомни через час позвонить маме", "будильник на 7:30", "запусти секундомер" |
| Schedule | "добавь встречу завтра в 15:00 с Петей", "что у меня завтра", "каждый день в 9:00 напоминай пить таблетки" |
| Notes and memory | "запиши заметку купить молоко", "добавь задачу написать отчёт", "запомни, что я люблю кофе" |
| Documents | "создай документ отчёт", "допиши в документ …", "создай таблицу расходы", "создай гугл таблицу" |
| Computer | "сделай скриншот", "сколько заряда", "заблокируй компьютер", "выключи компьютер" (asks "да" first) |
| The assistant | "переключись на Ви", "тихий режим", "повтори", "спи" |

## Local AI architecture

```
microphone → noise gate → phrase cutter ─→ Qwen3-ASR (or GigaAM) ─→ wake-word logic
                                                                         │
            command engine (rules, no model) ←── repair of garbled readings
              │ understood                         │ not understood
              ▼                                    ▼
       tool registry ──────────────→     local LLM (Ollama) ── may only propose a few tools
       (validates parameters,                      │             (web.search, timer.set, notes.add, …)
        asks "да" for risky ones)                  │
              │                                    │
              └────────────→ reply text ←──────────┘
                                 │
                   voice: Piper, or XTTS-v2 / RVC per character → speakers
```

- **Everything runs on your computer** unless you switch on the agent's cloud model or the answers from your phone. The speech models,
  the voice, and Ollama on `127.0.0.1`. No audio leaves the machine and none is saved.
- **The command engine decides first.** `dronedesk/commands/` turns Russian phrases into tool calls with rules; the language model is
  asked only about what the rules do not understand.
- **The model never executes anything.** It can only propose an action from a list, one step at a time for the agent; the assistant validates the parameters like
  any other call, and the model may not open the browser unless the user asked for it. Dangerous tools are not on its list.
- **Memory is plain files** in `%APPDATA%\NORI2`: `settings.json`, `knowledge.json` (facts, tasks, notes), `chat.json` (last
  exchanges), `timers.json`, `schedule.json`. You can read, edit or delete them.
- **Where the internet is used:** downloading models at setup; opening websites and Google pages in your browser; looking up the
  first YouTube result for "play …"; looking up song lyrics at lrclib.net (title and artist only) while the player is on
  screen: for your files, Yandex Music and Spotify, for browser videos only when you press "Find online"
  (Settings → Player → "Find lyrics online" switches it off); the agent's cloud model (Anthropic) and the answers from your phone
  (Telegram), both only after you switch them on; and reading a calendar address only if you enter one in the settings.

## Project structure

```
DroneDesk/
├── README.md, LICENSE, THIRD_PARTY_NOTICES.md, CONTRIBUTING.md, SECURITY.md
├── setup.bat, setup_voices.bat, run.bat, start_dronedesk.pyw   installation and launch
├── requirements.txt, requirements-rvc.txt, requirements-xtts.txt, requirements-dev.txt
├── dronedesk/                      the Python package
│   ├── app.py                 Qt application, tray, windows
│   ├── assistant.py           the state machine: waiting, listening, working, speaking, sleeping
│   ├── agent/                 tasks of several steps, activity log, local or cloud model
│   ├── setup/                 the welcome setup: what this PC needs, downloads
│   ├── commands/              Russian phrase → tool call (rules, no model)
│   ├── tools/                 what actually touches Windows (with risk levels)
│   ├── speech/                recognition (Qwen3-ASR, GigaAM), synthesis (Piper, RVC, XTTS-v2)
│   ├── ai.py                  the local language model through Ollama
│   ├── avatar/                PNGTuber (.pngRemix) importer and layered rig
│   ├── ui/                    the character window, bubble, settings and other dialogs
│   └── characters.py, eggs.py, timers.py, schedule.py, knowledge.py, power.py, selfcheck.py, …
├── scripts/                   setup, import, measurement and voice-preparation scripts
├── tests/                     about 3400 tests (no microphone, models or internet needed)
└── docs/                      Russian README, notes on recognition, roadmap
```

## Known limitations

- **V3 is a beta:** the newest features are covered by tests but have had little live use.
- **Windows only**, and tested on a single machine.
- **Two languages only,** English and Russian. English is the default; the voices for each were prepared separately, and the Russian
  set is the older one.
- **Short names are the weak spot of recognition.** The names of V, N and Cyn are often written wrongly; the name calibration and
  the click or hotkey are the reliable ways to call them.
- **The XTTS-v2 voice is slow on a processor**: about twice slower than real time, so a new sentence starts after 2 to 5 seconds
  (common phrases can be pre-rendered). It needs several gigabytes of free memory.
- **Google:** it opens the right pages and fills in the fields, and you save or send yourself. It cannot read or edit your Google
  documents (that needs an OAuth login to your account, which is not implemented). Outlook is not supported.
- **Calendars** are read-only iCal; only daily and weekly repetition is understood.
- The local language model is small (a 3-billion-parameter model on a processor) and sometimes gives weak answers.
- A clean-machine installation from scratch and the quality of the voices on a user's own hardware have not been verified by the
  author at the time of writing.
- Not included: the drones' own voices (see above).

## Contributing

Pull Requests are welcome; the maintainer reviews and decides what is merged. Read [CONTRIBUTING.md](CONTRIBUTING.md) first, and
[SECURITY.md](SECURITY.md) for vulnerabilities. To run the tests:

```bat
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest tests
```

## License

The original DroneDesk code and documents are under the **DroneDesk Source License 1.0 (DDSL-1.0)**, see [LICENSE](LICENSE). It is
a custom **source-available** license, **not** an open-source license and not an official standard license. In short, you may read
the code, run it for personal non-commercial use, modify your own copy, and send Pull Requests. You may not sell it, use it
commercially, redistribute modified copies except as the license says, claim you wrote it, or remove the notices. The license
covers only what the project owner has the right to license and does not override GitHub's Terms of Service. Read the full text:
it is the authority, this paragraph is only a summary.

## Third-party credits

- Character artwork: **MegBanned** ([@megbanned](https://instagram.com/megbanned)), shared in the release
  download with the artist's permission.
- *Murder Drones* (c) GLITCH Productions. The characters and the series belong to their owners.
- Speech models: Qwen3-ASR (Alibaba Qwen team, ONNX export by andrewleech), GigaAM (SberDevices, ONNX export by istupakov), Piper
  voices (Rhasspy), XTTS-v2 (Coqui, non-commercial license).
- Libraries: PySide6, onnxruntime, onnx-asr, sounddevice, numpy, piper-tts (GPL-3.0-or-later), pycaw, comtypes, psutil, pillow,
  winrt and others.
- Ideas from the project *Capricorn* by kystt29 (MIT), reimplemented from scratch.

Full list with licenses and the status of each asset: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Fan-project disclaimer

DroneDesk is an unofficial, non-commercial fan project. It is **not affiliated with, authorized, sponsored or endorsed by GLITCH
Productions** or any other owner of the characters or models it refers to. All trademarks and characters are the property of
their respective owners. No series material is included, and the characters' lines in the program are original text.

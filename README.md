# DroneDesk

[![DroneDesk V2: the ad](docs/media/dronedesk_ad.png)](docs/media/dronedesk_ad.mp4)

*Watch the ad (30 s): click the picture; GitHub plays the video on its own page.*

**A local-first AI desktop companion for Windows.** A small animated character lives on your desktop, wakes up when you call it by
name, understands spoken commands, answers in its own voice, and talks through a language model that runs on your own computer.
Speech recognition, speech synthesis and the language model all run locally: there is no cloud service and no API key.

> **DroneDesk is an unofficial fan project inspired by the animated series *Murder Drones*. It is not affiliated with, authorized
> by, or endorsed by GLITCH Productions.** The characters belong to their owners. The character artwork and the fan-made voice
> models are **not** part of this repository (see [What is not included](#what-is-not-included)).

**English is the default.** A fresh install starts in English: the interface, the voice commands, the drones' lines and their
English voices are all ready to use. **Russian is fully supported too**, with its own commands, lines and voices; switch with
*Settings, General, Language* (it applies right after saving). The documentation in `docs/` also exists in
Russian: [docs/README.ru.md](docs/README.ru.md).

## Contents

[Features](#features) ·
[What's new in V2](#whats-new-in-v2) ·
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

## What's new in V2

DroneDesk V2 has a new interface, built from scratch around one dark look that takes the colour of the active drone. It is one
window with a side bar instead of a pile of separate dialogs. The screenshots are of the English interface, taken from the
program itself with the character pictures by [MegBanned](https://instagram.com/megbanned) loaded (credit shown in the program).
The pictures themselves are not in this repository: see [What is not included](#what-is-not-included).

**Tray popup.** One click on the tray icon: listen, type a command, quiet mode, hide the player, wake up, switch the drone.

![Tray popup](docs/images/v2-tray.png)

**Home: choose your drone.** Five drones, a preview of the voice, "Use" to switch.

![Home](docs/images/v2-home.png)

**Voice setup.** Microphone and sensitivity with a live level, the wake word, the keyboard shortcut, "Tune to my voice".

![Voice setup](docs/images/v2-voice-setup.png)

**Commands.** Everything she can do, in groups, with search (`Ctrl+K`); every phrase can be copied or run from the page.

![Commands](docs/images/v2-commands.png)

**Connections.** What is connected (reminders, files, documents, memory, internet, the local model) and the Google account.

![Connections](docs/images/v2-connections.png)

**Local conversation** and **General** settings: plain explanations under every option, a search box ("Find a setting..."),
"Restore defaults" on every page. The other pages are Voice, Manner, Player, Schedule and Battery.

![Local conversation](docs/images/v2-conversation.png)

![General](docs/images/v2-general.png)

Also new: a short intro, English as the default language next to Russian, hidden events, heads, arms, tails and ears that move, dancing to the beat,
a personality setting, a media player with playlists and lyrics, and a hardware check at setup that uses an NVIDIA card for the
voices and a bigger local model when there is one (not yet tried on a real card).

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
| NVIDIA card (optional, **not yet tested on a real card**) | from 4 GB of video memory the drones' voices run on it; from 8 GB conversation also uses `granite4.1:8b` (about 5.4 GB). `setup.bat` looks and asks before downloading; without a card nothing changes. Speech recognition stays on the processor |

## Installation

```bat
git clone https://github.com/cinis-bios/DroneDesk.git
cd DroneDesk
setup.bat
```

`setup.bat` does the following and prints what it is about to download and from where:

1. creates the Python environment `.venv` and installs `requirements.txt`;
2. asks which speech recognizer to install: **Qwen3-ASR** (more accurate, 3.9 GB) or **GigaAM** (faster, 0.6 GB), or both
   (`scripts/setup_models.py --stt qwen|gigaam|both` does the same without questions);
3. downloads the Piper voice (63 MB);
4. prints a readiness report;
5. creates a **DroneDesk** shortcut on the desktop and in the Start menu.

Optional parts:

- **Conversation:** install Ollama and run `ollama pull granite4.1:3b`. Without it every command still works.
- **Per-character voices (XTTS-v2):** `setup_voices.bat` creates a second environment and downloads the model (about 4 GB). The
  model is licensed **for non-commercial use only** (Coqui Public Model License); the script shows this and asks for agreement.
  It needs a voice sample per character, which this repository does not contain (see below).
- **Character artwork:** see [What is not included](#what-is-not-included).

Check the installation at any time with `.venv\Scripts\python.exe -m dronedesk --check` or in the tray menu, *Ещё → Дополнительно →
Проверка готовности*.

### What is not included

Some parts cannot legally be published here, so they are installed separately:

- **Character artwork.** The mini PNGTuber pictures were drawn by **MegBanned** ([@megbanned](https://instagram.com/megbanned)),
  who allowed their use in the application with credit; redistribution is not covered, so they are not in this repository. Without
  them a built-in placeholder portrait is drawn. If you have the artist's pack, import it with
  `.venv\Scripts\python.exe scripts\import_mini_pack.py <path>`.
- **Per-character voice models.** They are fan-made RVC models without stated authors or terms, so they are not published, and the
  voice samples derived from them are not either. Without them DroneDesk speaks with the plain Piper voice.
- **Speech models** are downloaded by the setup scripts from Hugging Face.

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

- **Everything runs on your computer.** The speech models, the voice, and Ollama on `127.0.0.1`. No audio leaves the machine and
  none is saved.
- **The command engine decides first.** `dronedesk/commands/` turns Russian phrases into tool calls with rules; the language model is
  asked only about what the rules do not understand.
- **The model never executes anything.** It can only name a tool from a short list, the assistant validates the parameters like
  any other call, and the model may not open the browser unless the user asked for it. Dangerous tools are not on its list.
- **Memory is plain files** in `%APPDATA%\NORI2`: `settings.json`, `knowledge.json` (facts, tasks, notes), `chat.json` (last
  exchanges), `timers.json`, `schedule.json`. You can read, edit or delete them.
- **Where the internet is used:** downloading models at setup; opening websites and Google pages in your browser; looking up the
  first YouTube result for "play …"; looking up song lyrics at lrclib.net (title and artist only) while the player is on
  screen: for your files, Yandex Music and Spotify, for browser videos only when you press "Find online", and once for the six
  soundtrack songs that have words (Settings → Player → "Find lyrics online" switches it off); and reading a calendar address only if you enter one in the settings.

## Project structure

```
DroneDesk/
├── README.md, LICENSE, THIRD_PARTY_NOTICES.md, CONTRIBUTING.md, SECURITY.md
├── setup.bat, setup_voices.bat, run.bat, start_dronedesk.pyw   installation and launch
├── requirements.txt, requirements-xtts.txt, requirements-dev.txt
├── dronedesk/                      the Python package
│   ├── app.py                 Qt application, tray, windows
│   ├── assistant.py           the state machine: waiting, listening, working, speaking, sleeping
│   ├── commands/              Russian phrase → tool call (rules, no model)
│   ├── tools/                 what actually touches Windows (with risk levels)
│   ├── speech/                recognition (Qwen3-ASR, GigaAM), synthesis (Piper, RVC, XTTS-v2)
│   ├── ai.py                  the local language model through Ollama
│   ├── avatar/                PNGTuber (.pngRemix) importer and layered rig
│   ├── ui/                    the character window, bubble, settings and other dialogs
│   └── characters.py, eggs.py, timers.py, schedule.py, knowledge.py, power.py, selfcheck.py, …
├── scripts/                   setup, import, measurement and voice-preparation scripts
├── tests/                     about 1400 tests (no microphone, models or internet needed)
└── docs/                      Russian README, notes on recognition, roadmap
```

## Known limitations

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
- Not included: the artwork and the per-character voice models (see above).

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

- Character artwork: **MegBanned** ([@megbanned](https://instagram.com/megbanned)), used with the artist's permission and credit;
  not distributed here.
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

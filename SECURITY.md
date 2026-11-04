# Security policy

## Reporting a vulnerability

Please **do not** describe a vulnerability in a public issue or Pull Request. Use GitHub's private reporting instead: on the
repository page open **Security → Report a vulnerability** (if it is not shown, the maintainer has not enabled it yet; then open
an issue that says only that you have a security report, without details, and wait for the maintainer to reply).

Include the version, what an attacker can do, and steps to reproduce. You will get an answer as soon as the maintainer can; this is
a hobby project and there is no fixed response time.

## Supported versions

Only the latest commit on the `main` branch is maintained. Pre-release versions (for example `2.0.0-rc1`) get no separate fixes.

## What DroneDesk does that matters for security

DroneDesk is a program that runs on your own computer and can act on it. Know what it does:

- **It controls your computer.** It can open and close programs, press keys, type text into the active window, take screenshots, lock
  the computer and shut it down. Anything that could do harm (shutting down, restarting, sending a Telegram message, deleting notes,
  forgetting everything) first asks for a spoken "да", and the question expires after a short time.
- **The language model cannot run anything on its own.** It can only propose a short list of safe actions; the assistant validates
  them like any other call. It may not open the browser unless the user asked for it.
- **The microphone is open while it waits for its name** (it is closed when it sleeps or when the battery is low). Audio is processed
  in memory and discarded; it is never written to disk. What is said is not written to the log, except in the "hearing check" mode,
  which is off by default.
- **Data on disk** is kept in `%APPDATA%\NORI2` as plain files: `settings.json`, `knowledge.json` (facts, tasks, notes you asked it to
  keep), `chat.json` (last exchanges with the language model), `timers.json`, `schedule.json`, `aliases.json`, logs and a cache of
  synthesized phrases. Delete the folder to remove everything. Nothing is sent anywhere.
- **Secrets:** the program needs no accounts, passwords or API keys. The one secret you may enter is the **private iCal address** of
  a calendar in the settings; it is stored in `settings.json` in plain text and is requested only when the calendar is refreshed. Do
  not share your `settings.json`.
- **Network use:** model downloads at setup (Hugging Face), opening websites in your browser, looking up the first YouTube result,
  reading the calendar address you entered, and a local connection to Ollama on `127.0.0.1`.
- **Models and libraries** are downloaded from Hugging Face and PyPI; check the versions pinned in `requirements*.txt` and the
  licenses in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## What is not covered

The security of Windows, of your browser, of Ollama and of the third-party models and libraries is outside this project's control;
report problems in them to their authors.

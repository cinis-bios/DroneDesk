# Contributing to DroneDesk

Thank you for wanting to help. DroneDesk is a source-available project under the
[DroneDesk Source License 1.0](LICENSE): the repository stays under the owner's control, Pull Requests are welcome, and the
maintainer reviews every contribution and decides what is merged. Please read the license first, in particular section 6
(Contributions) and section 7 (GitHub).

## Ways to help

- **Report a bug:** open an issue with the Windows version, the DroneDesk version (the first line of `python -m dronedesk --check` shows it), what you said or did, what you expected, and what happened. Attach the relevant lines of
  `%APPDATA%\NORI2\logs\nori.log` **after reading them**: the log does not contain what was said (unless you switched the hearing
  check on), but check that it holds nothing private.
- **Suggest an idea:** open an issue describing the problem first, not only the solution.
- **Send a Pull Request:** see below.

## Before you send a Pull Request

1. Fork the repository on GitHub (subject to GitHub's Terms of Service and the license) and create a branch.
2. Keep the change focused: one fix or feature per Pull Request. Please do not reformat or restructure code you are not changing.
3. Run the tests and add tests for what you change:
   ```bat
   .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
   .venv\Scripts\python.exe -m pytest tests
   ```
   The tests need no microphone, no models and no internet. A change that cannot be tested without them should say so in the
   description.
4. Follow the style of the surrounding code: comments and docstrings in English, user-visible text in Russian, small functions,
   comments that say why rather than what.
5. **Keep the rules of the project:**
   - everything stays local: no cloud speech or language services, no telemetry, no API keys;
   - audio is never written to disk, and what the user says is not written to the log;
   - a tool that can do harm (shutting down, sending messages, deleting) must be a high-risk tool that asks for confirmation;
   - the language model may not run anything by itself.
6. **Do not add third-party material** (artwork, fonts, voices, models, copied code or text) unless you wrote it or its license
   clearly allows redistribution under these terms; say where it comes from. Murder Drones artwork, voice models and recordings
   are never accepted.
7. In the Pull Request description say what changed and why, how you tested it, and confirm that you wrote the contribution.

By submitting a Pull Request you agree to the contribution terms in section 6 of the [LICENSE](LICENSE): you keep your copyright
and give the owner the right to use, modify and distribute your contribution as part of DroneDesk, including under other terms.

## What happens next

The maintainer reads it when there is time, may ask for changes, and may decline a contribution for any reason, including that it
does not fit the project. Being declined is not a judgement of the work.

## Security problems

Do not open a public issue for a vulnerability: see [SECURITY.md](SECURITY.md).

## Conduct

Be polite and specific. Harassment, and anything aimed at the artists or the voice actors whose work inspired the project, is
not welcome here.

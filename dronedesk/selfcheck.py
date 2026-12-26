"""Is this installation ready? What is missing, and what to do about it, in words.

A fresh install fails in quiet ways: a model that was not downloaded makes her mute or deaf, and the only trace is one
line in a log. This looks at everything the program needs and says which of it is there. It records no sound, plays none,
downloads nothing and does not start a model: it only looks at files, at the list of microphones, and at the local
neural network's port.

    .venv\\Scripts\\python.exe -m dronedesk --check        the same report in the console; the exit code is 1 on an error
    tray -> Ещё -> Дополнительно -> Проверка готовности   the same report in a window
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__
from .brand import PRODUCT
from .config import MODELS_DIR, Settings, data_dir

OK, WARN, FAIL = "ok", "warn", "fail"
LABEL = {OK: "OK", WARN: "ВНИМАНИЕ", FAIL: "ОШИБКА"}
LABEL_EN = {OK: "OK", WARN: "WARNING", FAIL: "ERROR"}


def labels() -> dict[str, str]:
    from . import i18n

    return LABEL_EN if i18n.en() else LABEL


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # ok | warn | fail
    detail: str
    fix: str = ""
    action: str = ""  # a one-click fix in the readiness window (IDEAS_PLAN item 19): see FIXES and run_fix()


# The one-click fixes: the words on the button. "setup", "mic_default" and the two restarts need the running app
# (app.py: fix); the rest is done here (run_fix).
def fix_label(action: str) -> str:
    from .i18n import T

    return {
        "setup": T("Настроить заново…", "Set up again…"),
        "mic_privacy": T("Открыть настройки микрофона", "Open microphone settings"),
        "mic_default": T("Взять микрофон по умолчанию", "Use the default microphone"),
        "ollama_start": T("Запустить Ollama", "Start Ollama"),
        "ollama_pull": T("Скачать модель", "Download the model"),
        "ollama_download": T("Открыть страницу Ollama", "Open the Ollama page"),
        "restart_voice": T("Перезапустить голос", "Restart the voice"),
        "restart_hearing": T("Перезапустить слух", "Restart hearing"),
    }.get(action, "")


def _recogniser(settings: Settings) -> Check:
    from .speech.stt import SttError, check_model

    kind = {"qwen": "Qwen3-ASR", "gigaam": "GigaAM"}.get(settings.stt.backend, settings.stt.backend)
    try:
        check_model(settings.stt)
    except SttError as error:  # the message already names the model
        return Check("Распознавание речи", FAIL, str(error),
                     "Меню трея → «Дополнительно» → «Настроить заново…»: поставит модель слуха под этот компьютер. Без неё она ничего не слышит.",
                     "setup")
    return Check("Распознавание речи", OK, kind)


def _voice(settings: Settings, character) -> Check:
    from .speech.tts import VoiceError, check_voice

    from .characters import voice_for

    rvc = character is not None and bool(character.rvc)
    folder = voice_for(character, settings.voice, MODELS_DIR)[0] if rvc else None  # the model of the current language
    try:
        check_voice(settings.voice, folder)
    except VoiceError as error:
        fix = ("Меню трея → «Дополнительно» → «Настроить заново…»: поставит голос Piper." if not Path(settings.voice.model_path).is_file()
               else "Выключите «Голос дрона (преобразование RVC)» в меню трея: тогда говорит обычный Piper. "
                    "Пока голос не загрузился, она отвечает только текстом в пузыре.")
        return Check("Голос", FAIL, str(error), fix, "setup")
    if settings.voice.backend == "xtts":
        ref = MODELS_DIR / "voices" / (character.id if character is not None else "") / "ref.wav"
        if not ref.is_file():
            return Check("Голос", WARN, f"XTTS-v2: у дрона {character.display_name if character else 'Нори'} нет образца голоса, говорит базовый голос",
                         "scripts\\make_voice_refs.py делает образцы из голосов RVC.")
        return Check("Голос", OK, f"XTTS-v2, голос дрона {character.display_name}")
    if settings.voice.backend == "rvc":
        if rvc:
            return Check("Голос", OK, f"Piper + голос дрона {character.display_name} (RVC)")
        return Check("Голос", OK, f"Piper: у дрона {character.display_name if character else 'Нори'} своей модели RVC нет, говорит базовый голос")
    return Check("Голос", OK, "Piper (обычный голос; голоса дронов выключены)")


def _microphone(settings: Settings, devices: Callable[[], list[str]]) -> Check:
    try:
        names = devices()
    except Exception as error:  # noqa: BLE001 - a broken audio stack is exactly what this is here to say
        return Check("Микрофон", FAIL, f"не удалось получить список устройств ({type(error).__name__})",
                     "Проверьте звук Windows и перезапустите программу.")
    if not names:
        return Check("Микрофон", FAIL, "ни одного микрофона не найдено",
                     "Подключите микрофон и разрешите его классическим приложениям: "
                     "Параметры Windows → Конфиденциальность → Микрофон.", "mic_privacy")
    wanted = settings.stt.input_device
    if wanted and not any(wanted.lower() in n.lower() for n in names):
        return Check("Микрофон", WARN, f"выбранный «{wanted}» не найден (есть: {', '.join(names[:3])})",
                     "Настройки → Микрофон: выберите другой или «по умолчанию».", "mic_default")
    return Check("Микрофон", OK, f"{wanted or 'по умолчанию'} (устройств: {len(names)})")


def _assistant_ai(settings: Settings, status: Callable[[], str]) -> Check:
    if not settings.ai.enabled:
        return Check("Нейросеть для разговоров", OK, "выключена в настройках (команды работают без неё)")
    state = status()
    if state == "ready":
        return Check("Нейросеть для разговоров", OK, f"Ollama, модель {settings.ai.model}")
    if state == "not_installed":
        return Check("Нейросеть для разговоров", WARN, f"Ollama запущена, но модели {settings.ai.model} нет",
                     f"ollama pull {settings.ai.model}. Без неё разговоры не работают, команды работают.",
                     "ollama_pull" if _MODEL_NAME.fullmatch(settings.ai.model or "") else "")
    return Check("Нейросеть для разговоров", WARN, "Ollama не запущена или не установлена",
                 "Необязательно: https://ollama.com/download. Без неё разговоры не работают, команды работают.",
                 "ollama_start" if ollama_program() else "ollama_download")


def _at_work(health) -> list[Check]:
    """Her voice and her hearing as they run now (the crash catcher's record, health.py): a part that failed lately, or
    that she stopped restarting, with a button that starts it again."""
    from .i18n import T

    rows = []
    for part, name, noun, action in (("voice", "Сбои голоса", T("голос", "the voice"), "restart_voice"),
                                     ("hearing", "Сбои слуха", T("слух", "hearing"), "restart_hearing")):
        state, error = health.state(part)
        if state == "ok":
            rows.append(Check(name, OK, T("нет", "none")))
        elif state == "warn":
            rows.append(Check(name, WARN, T(f"недавно был сбой, {noun} перезапустился сам: {error}",
                                            f"a recent failure, {noun} restarted by itself: {error}"), "", action))
        else:
            rows.append(Check(name, FAIL, T(f"{noun} остановлен после нескольких сбоев подряд: {error}",
                                            f"{noun} stopped after failing several times in a row: {error}"),
                              T("Кнопка справа запускает его снова.", "The button on the right starts it again."), action))
    return rows


def _memory(settings: Settings, available_gb: Callable[[], float]) -> Check:
    """XTTS 3.4 GB + the recogniser 3 GB (+ the local AI 3 GB when asked), measured. Short of that, Windows swaps and she crawls."""
    free = available_gb()
    needed = 4.0 if settings.voice.backend == "xtts" else 1.0
    if free < needed:
        return Check("Память", WARN, f"свободно {free:.1f} ГБ, для голоса и слуха нужно ещё около {needed:.0f} ГБ",
                     "Закройте лишние вкладки браузера или выберите в трее Голос: RVC или Обычный: они намного легче.")
    return Check("Память", OK, f"свободно {free:.1f} ГБ")


def _available_gb() -> float:
    import psutil

    return psutil.virtual_memory().available / 1024 ** 3


def _character(character, data: Path) -> Check:
    if character is None or not character.avatar:
        return Check("Персонаж", OK, "встроенный портрет")
    if (data / "avatar" / character.avatar / "avatar.json").is_file():
        return Check("Персонаж", OK, f"{character.display_name}: картинки на месте")
    return Check("Персонаж", WARN, f"{character.display_name}: картинки не импортированы, рисуется запасной портрет",
                 "scripts\\import_mini_pack.py <набор .pngRemix>. Сам арт в программу не входит (см. THIRD_PARTY_NOTICES.md).")


def _battery(settings: Settings, power) -> Check:
    if power.percent is None:
        return Check("Батарея", OK, "нет батареи (или Windows её не показывает): экономия заряда не нужна")
    where = "от батареи" if power.discharging else "от сети"
    saver = f", экономия слуха при {settings.power.below_percent}% и ниже" if settings.power.saver else ", экономия слуха выключена"
    return Check("Батарея", OK, f"{power.percent}%, питание {where}{saver}")


def _autostart(settings: Settings, reader: Callable[[], str | None]) -> Check | None:
    if not settings.start_with_windows:
        return None
    command = reader()
    here = str(Path(__file__).resolve().parents[1] / "start_dronedesk.pyw")
    if command is None:
        return Check("Автозапуск", WARN, "включён в настройках, но записи в Windows нет", "Выключите и снова включите в Настройках.")
    if here.lower() not in command.lower():
        return Check("Автозапуск", WARN, "запись ведёт в другую папку (программу переносили?)",
                     "Выключите и снова включите «Запускать вместе с Windows» в Настройках.")
    return Check("Автозапуск", OK, "включён")


def _read_run_key() -> str | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            return str(winreg.QueryValueEx(key, "DroneDesk")[0])
    except (ImportError, OSError):
        return None


def run_checks(settings: Settings, *, character=None, devices: Callable[[], list[str]] | None = None,
               ai_status: Callable[[], str] | None = None, power=None, data: Path | None = None,
               autostart: Callable[[], str | None] = _read_run_key, available_gb: Callable[[], float] = _available_gb,
               health=None) -> list[Check]:
    """Every probe is injectable (tests); the defaults look at this computer."""
    from .power import read_power

    data = data or data_dir()
    if devices is None:
        from .speech.stt import input_devices as devices
    if ai_status is None:
        from .ai import LocalAI

        ai_status = LocalAI(settings.ai).check
    if character is None:
        from .characters import current

        character = current(settings.ui.character, settings.ui.avatar)

    version = sys.version_info
    checks = [
        Check("Программа", OK if sys.platform == "win32" else FAIL, f"{PRODUCT} {__version__}, Windows" if sys.platform == "win32"
              else f"{PRODUCT} работает только в Windows", "" if sys.platform == "win32" else "Нужна Windows 10 или 11."),
        Check("Python", OK if version[:2] == (3, 12) else WARN, f"{version[0]}.{version[1]}.{version[2]}",
              "" if version[:2] == (3, 12) else "Проверено на 3.12; другая версия может не поставить библиотеки."),
        Check("Папка данных", OK if os.access(data, os.W_OK) else FAIL, str(data),
              "" if os.access(data, os.W_OK) else "Нет права записи: настройки и таймеры сохраняться не будут."),
        _recogniser(settings),
        _voice(settings, character),
        _microphone(settings, devices),
        _memory(settings, available_gb),
        _assistant_ai(settings, ai_status),
        _character(character, data),
        _battery(settings, power if power is not None else read_power()),
    ]
    auto = _autostart(settings, autostart)
    checks = checks + ([auto] if auto else []) + (_at_work(health) if health is not None else [])
    from . import i18n

    return [english(c) for c in checks] if i18n.en() else checks


# ------------------------------------------------------------------ the same report in English (ui.language = "en")

_NAMES_EN = {"Программа": "Program", "Python": "Python", "Папка данных": "Data folder", "Распознавание речи": "Speech recognition",
             "Голос": "Voice", "Микрофон": "Microphone", "Память": "Memory", "Нейросеть для разговоров": "Language model",
             "Персонаж": "Character", "Батарея": "Battery", "Автозапуск": "Start with Windows",
             "Сбои голоса": "Voice failures", "Сбои слуха": "Hearing failures"}
_TEXT_EN: tuple[tuple[str, object], ...] = (
    (r"(.+) работает только в Windows", r"\1 runs on Windows only"), (r"Нужна Windows 10 или 11\.", "Windows 10 or 11 is needed."),
    (r"Проверено на 3\.12; другая версия может не поставить библиотеки\.", "Tested on 3.12; another version may fail to install the libraries."),
    (r"Нет права записи: настройки и таймеры сохраняться не будут\.", "No write access: settings and timers won't be saved."),
    (r"Меню трея → «Дополнительно» → «Настроить заново…»: поставит модель слуха под этот компьютер\. Без неё она ничего не слышит\.",
     "Tray menu → Advanced → \"Set up again…\": it installs a hearing model that suits this PC. Without one she hears nothing."),
    (r"Меню трея → «Дополнительно» → «Настроить заново…»: поставит голос Piper\.", "Tray menu → Advanced → \"Set up again…\": it installs the Piper voice."),
    (r"Выключите «Голос дрона \(преобразование RVC\)» в меню трея: тогда говорит обычный Piper\. "
     r"Пока голос не загрузился, она отвечает только текстом в пузыре\.",
     "Switch the voice to Plain (Piper) in the tray menu. Until a voice loads, she answers in the bubble only."),
    (r"XTTS-v2: у дрона (.+) нет образца голоса, говорит базовый голос", r"XTTS-v2: the drone \1 has no voice sample, the base voice speaks"),
    (r"scripts\\make_voice_refs\.py делает образцы из голосов RVC\.", r"scripts\\make_voice_refs.py makes samples from the RVC voices."),
    (r"XTTS-v2, голос дрона (.+)", r"XTTS-v2, the drone voice of \1"),
    (r"Piper \+ голос дрона (.+) \(RVC\)", r"Piper + the drone voice of \1 (RVC)"),
    (r"Piper: у дрона (.+) своей модели RVC нет, говорит базовый голос", r"Piper: the drone \1 has no RVC model of her own, the base voice speaks"),
    (r"Piper \(обычный голос; голоса дронов выключены\)", "Piper (plain voice; drone voices are off)"),
    (r"не удалось получить список устройств \((.+)\)", r"couldn't list the devices (\1)"),
    (r"Проверьте звук Windows и перезапустите программу\.", "Check the Windows sound settings and restart the program."),
    (r"ни одного микрофона не найдено", "no microphone found"),
    (r"Подключите микрофон и разрешите его классическим приложениям: Параметры Windows → Конфиденциальность → Микрофон\.",
     "Connect a microphone and allow it for desktop apps: Windows Settings → Privacy → Microphone."),
    (r"выбранный «(.+)» не найден \(есть: (.+)\)", r"the chosen “\1” wasn't found (available: \2)"),
    (r"Настройки → Микрофон: выберите другой или «по умолчанию»\.", "Settings → Microphone: choose another one or “Windows default”."),
    (r"по умолчанию \(устройств: (\d+)\)", r"default (devices: \1)"), (r"(.+) \(устройств: (\d+)\)", r"\1 (devices: \2)"),
    (r"выключена в настройках \(команды работают без неё\)", "off in the settings (commands work without it)"),
    (r"Ollama, модель (.+)", r"Ollama, model \1"),
    (r"Ollama запущена, но модели (.+) нет", r"Ollama is running, but the model \1 is missing"),
    (r"ollama pull (.+)\. Без неё разговоры не работают, команды работают\.", r"ollama pull \1. Without it there's no conversation; commands work."),
    (r"Ollama не запущена или не установлена", "Ollama isn't running or isn't installed"),
    (r"Необязательно: https://ollama\.com/download\. Без неё разговоры не работают, команды работают\.",
     "Optional: https://ollama.com/download. Without it there's no conversation; commands work."),
    (r"свободно ([\d.]+) ГБ, для голоса и слуха нужно ещё около (\d+) ГБ", r"\1 GB free; the voice and hearing need about \2 GB more"),
    (r"Закройте лишние вкладки браузера или выберите в трее Голос: RVC или Обычный: они намного легче\.",
     "Close extra browser tabs or pick Voice: RVC or Plain in the tray: they are much lighter."),
    (r"свободно ([\d.]+) ГБ", r"\1 GB free"), (r"встроенный портрет", "built-in portrait"),
    (r"(.+): картинки на месте", r"\1: pictures in place"),
    (r"(.+): картинки не импортированы, рисуется запасной портрет", r"\1: pictures not imported, a fallback portrait is drawn"),
    (r"scripts\\import_mini_pack\.py <набор \.pngRemix>\. Сам арт в программу не входит \(см\. THIRD_PARTY_NOTICES\.md\)\.",
     r"scripts\\import_mini_pack.py <.pngRemix pack>. The art itself is not part of the program (see THIRD_PARTY_NOTICES.md)."),
    (r"нет батареи \(или Windows её не показывает\): экономия заряда не нужна", "no battery (or Windows doesn't show it): no saving needed"),
    (r"(\d+)%, питание от батареи, экономия слуха при (\d+)% и ниже", r"\1%, on battery, hearing saver at \2% and below"),
    (r"(\d+)%, питание от сети, экономия слуха при (\d+)% и ниже", r"\1%, plugged in, hearing saver at \2% and below"),
    (r"(\d+)%, питание от батареи, экономия слуха выключена", r"\1%, on battery, hearing saver off"),
    (r"(\d+)%, питание от сети, экономия слуха выключена", r"\1%, plugged in, hearing saver off"),
    (r"включён в настройках, но записи в Windows нет", "on in the settings, but Windows has no entry"),
    (r"Выключите и снова включите в Настройках\.", "Switch it off and on again in the Settings."),
    (r"запись ведёт в другую папку \(программу переносили\?\)", "the entry points to another folder (was the program moved?)"),
    (r"Выключите и снова включите «Запускать вместе с Windows» в Настройках\.", "Switch “Start with Windows” off and on again in the Settings."),
    (r"включён", "on"),
)


def _english_text(text: str) -> str:
    if not text:
        return text
    for pattern, english in _TEXT_EN:
        if re.fullmatch(pattern, text):
            return re.sub(pattern, english, text) if isinstance(english, str) else english(text)
    if any("а" <= ch.lower() <= "я" for ch in text):
        from .i18n_en import translate_sentence  # an error message of the voice or the recogniser

        out = " ".join(filter(None, (translate_sentence(s) for s in re.split(r"(?<=[.!?])\s+", text))))
        return out or text
    return text


def english(check: Check) -> Check:
    """A check worded in English (the probes themselves are the same)."""
    return Check(_NAMES_EN.get(check.name, check.name), check.status, _english_text(check.detail), _english_text(check.fix),
                 check.action)


def verdict(checks: list[Check]) -> str:
    fails = [c for c in checks if c.status == FAIL]
    warns = [c for c in checks if c.status == WARN]
    from . import i18n

    if i18n.en():
        if fails:
            return f"Not ready: {', '.join(c.name.lower() for c in fails)}. The rest works."
        if warns:
            return f"Ready, with notes: {', '.join(c.name.lower() for c in warns)}."
        return "All ready."
    if fails:
        return f"Не готово: {', '.join(c.name.lower() for c in fails)}. Остальное работает."
    if warns:
        return f"Готово, есть замечания: {', '.join(c.name.lower() for c in warns)}."
    return "Всё готово."


def report(checks: list[Check], redact: bool = True) -> str:
    """Plain text, the same for the console, the window and a message to whoever helps. `redact`: the user's own
    folder name is replaced by "~" (a report is something people send)."""
    from . import i18n

    lines = [f"{PRODUCT} {__version__}: " + ("readiness check" if i18n.en() else "проверка готовности")]
    for c in checks:
        lines.append(f"[{labels()[c.status]}] {c.name}: {c.detail}")
        if c.fix:
            lines.append(f"    → {c.fix}")
    lines.append(verdict(checks))
    text = "\n".join(lines)
    if redact:
        home = str(Path.home())
        text = text.replace(home, "~").replace(home.replace("\\", "/"), "~")
    return text


# ------------------------------------------------------------------ the fixes that need no running app

_MODEL_NAME = re.compile(r"[\w.\-]+(?::[\w.\-]+)?(?:/[\w.\-]+(?::[\w.\-]+)?)?")  # "granite3.3:2b": never a shell's words
OLLAMA_PAGE = "https://ollama.com/download"


def _start_detached(args: list[str], console: bool = False) -> None:
    import subprocess

    flags = (subprocess.CREATE_NEW_CONSOLE if console else subprocess.CREATE_NO_WINDOW) if sys.platform == "win32" else 0
    subprocess.Popen(args, creationflags=flags, close_fds=True)


def _open_target(target: str) -> None:
    if target.startswith("http"):
        import webbrowser

        webbrowser.open(target)
    else:
        os.startfile(target)  # noqa: S606 - "ms-settings:" pages: Windows opens its own settings


launch: Callable[[list[str], bool], None] = _start_detached  # tests put fakes here: no program is ever started by them
open_target: Callable[[str], None] = _open_target


def ollama_program() -> str:
    """Ollama's own program (its tray app starts the server), or its command; "" when it is not installed."""
    local = os.environ.get("LOCALAPPDATA", "")
    for candidate in (Path(local) / "Programs" / "Ollama" / "ollama app.exe", Path(local) / "Programs" / "Ollama" / "ollama.exe"):
        if local and candidate.is_file():
            return str(candidate)
    import shutil

    return shutil.which("ollama") or ""


def run_fix(action: str, settings: Settings) -> str:
    """A one-click fix of the readiness window that needs no running app. The words of the result."""
    from .i18n import T

    if action == "mic_privacy":
        open_target("ms-settings:privacy-microphone")
        return T("Открыла настройки микрофона Windows: разрешите его классическим приложениям.",
                 "Opened the Windows microphone settings: allow it for desktop apps.")
    if action == "ollama_download":
        open_target(OLLAMA_PAGE)
        return T("Открыла страницу загрузки Ollama.", "Opened the Ollama download page.")
    if action == "ollama_start":
        program = ollama_program()
        if not program:
            open_target(OLLAMA_PAGE)
            return T("Ollama не найдена: открыла страницу загрузки.", "Ollama is not installed: opened its download page.")
        launch([program] if program.lower().endswith("app.exe") else [program, "serve"], False)
        return T("Запускаю Ollama: через несколько секунд нажмите «Проверить снова».",
                 "Starting Ollama: press “Check again” in a few seconds.")
    if action == "ollama_pull":
        model, program = settings.ai.model or "", ollama_program()
        if not _MODEL_NAME.fullmatch(model) or not program:
            return T("Не получилось: проверьте название модели в настройках.", "Could not: check the model's name in the settings.")
        command = str(Path(program).with_name("ollama.exe")) if program.lower().endswith("app.exe") else program
        launch(["cmd", "/k", command, "pull", model], True)  # a console window: the user sees the download and can close it
        return T(f"Открыла окно загрузки модели {model}: там видно, сколько осталось.",
                 f"Opened a window downloading {model}: it shows how much is left.")
    return ""


def cli() -> int:
    """`python -m dronedesk --check`. Exit code 0: nothing failed (warnings are fine)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    checks = run_checks(Settings.load())
    print(report(checks, redact=False))
    return 1 if any(c.status == FAIL for c in checks) else 0

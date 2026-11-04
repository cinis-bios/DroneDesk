"""Is this installation ready? What is missing, and what to do about it, in words.

A fresh install fails in quiet ways: a model that was not downloaded makes her mute or deaf, and the only trace is one
line in a log. This looks at everything the program needs and says which of it is there. It records no sound, plays none,
downloads nothing and does not start a model: it only looks at files, at the list of microphones, and at the local
neural network's port.

    .venv\\Scripts\\python.exe -m nori --check        the same report in the console; the exit code is 1 on an error
    tray -> Дополнительно -> Проверка готовности   the same report in a window
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__
from .brand import PRODUCT
from .config import MODELS_DIR, Settings, data_dir

OK, WARN, FAIL = "ok", "warn", "fail"
LABEL = {OK: "OK", WARN: "ВНИМАНИЕ", FAIL: "ОШИБКА"}


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # ok | warn | fail
    detail: str
    fix: str = ""


def _recogniser(settings: Settings) -> Check:
    from .speech.stt import SttError, check_model

    kind = {"qwen": "Qwen3-ASR", "gigaam": "GigaAM"}.get(settings.stt.backend, settings.stt.backend)
    try:
        check_model(settings.stt)
    except SttError as error:  # the message already names the model
        return Check("Распознавание речи", FAIL, str(error),
                     "Запустите setup.bat (или scripts\\setup_models.py --stt qwen). Без неё она ничего не слышит.")
    return Check("Распознавание речи", OK, kind)


def _voice(settings: Settings, character) -> Check:
    from .speech.tts import VoiceError, check_voice

    rvc = character is not None and bool(character.rvc)
    folder = str(MODELS_DIR / "rvc" / character.rvc) if rvc else None
    try:
        check_voice(settings.voice, folder)
    except VoiceError as error:
        fix = ("Запустите setup.bat: он ставит голос Piper." if not Path(settings.voice.model_path).is_file()
               else "Выключите «Голос дрона (преобразование RVC)» в меню трея: тогда говорит обычный Piper. "
                    "Пока голос не загрузился, она отвечает только текстом в пузыре.")
        return Check("Голос", FAIL, str(error), fix)
    if settings.voice.backend == "xtts":
        ref = MODELS_DIR / "voices" / (character.id if character is not None else "") / "ref.wav"
        if not ref.is_file():
            return Check("Голос", WARN, f"XTTS-v2: у дрона {character.name if character else 'Нори'} нет образца голоса, говорит базовый голос",
                         "scripts\\make_voice_refs.py делает образцы из голосов RVC.")
        return Check("Голос", OK, f"XTTS-v2, голос дрона {character.name}")
    if settings.voice.backend == "rvc":
        if rvc:
            return Check("Голос", OK, f"Piper + голос дрона {character.name} (RVC)")
        return Check("Голос", OK, f"Piper: у дрона {character.name if character else 'Нори'} своей модели RVC нет, говорит базовый голос")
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
                     "Параметры Windows → Конфиденциальность → Микрофон.")
    wanted = settings.stt.input_device
    if wanted and not any(wanted.lower() in n.lower() for n in names):
        return Check("Микрофон", WARN, f"выбранный «{wanted}» не найден (есть: {', '.join(names[:3])})",
                     "Настройки → Микрофон: выберите другой или «по умолчанию».")
    return Check("Микрофон", OK, f"{wanted or 'по умолчанию'} (устройств: {len(names)})")


def _assistant_ai(settings: Settings, status: Callable[[], str]) -> Check:
    if not settings.ai.enabled:
        return Check("Нейросеть для разговоров", OK, "выключена в настройках (команды работают без неё)")
    state = status()
    if state == "ready":
        return Check("Нейросеть для разговоров", OK, f"Ollama, модель {settings.ai.model}")
    if state == "not_installed":
        return Check("Нейросеть для разговоров", WARN, f"Ollama запущена, но модели {settings.ai.model} нет",
                     f"ollama pull {settings.ai.model}. Без неё разговоры не работают, команды работают.")
    return Check("Нейросеть для разговоров", WARN, "Ollama не запущена или не установлена",
                 "Необязательно: https://ollama.com/download. Без неё разговоры не работают, команды работают.")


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
        return Check("Персонаж", OK, f"{character.name}: картинки на месте")
    return Check("Персонаж", WARN, f"{character.name}: картинки не импортированы, рисуется запасной портрет",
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
    here = str(Path(__file__).resolve().parents[1] / "start_nori.pyw")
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
            return str(winreg.QueryValueEx(key, "NORI2")[0])
    except (ImportError, OSError):
        return None


def run_checks(settings: Settings, *, character=None, devices: Callable[[], list[str]] | None = None,
               ai_status: Callable[[], str] | None = None, power=None, data: Path | None = None,
               autostart: Callable[[], str | None] = _read_run_key, available_gb: Callable[[], float] = _available_gb) -> list[Check]:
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
    return checks + ([auto] if auto else [])


def verdict(checks: list[Check]) -> str:
    fails = [c for c in checks if c.status == FAIL]
    warns = [c for c in checks if c.status == WARN]
    if fails:
        return f"Не готово: {', '.join(c.name.lower() for c in fails)}. Остальное работает."
    if warns:
        return f"Готово, есть замечания: {', '.join(c.name.lower() for c in warns)}."
    return "Всё готово."


def report(checks: list[Check], redact: bool = True) -> str:
    """Plain text, the same for the console, the window and a message to whoever helps. `redact`: the user's own
    folder name is replaced by "~" (a report is something people send)."""
    lines = [f"{PRODUCT} {__version__}: проверка готовности"]
    for c in checks:
        lines.append(f"[{LABEL[c.status]}] {c.name}: {c.detail}")
        if c.fix:
            lines.append(f"    → {c.fix}")
    lines.append(verdict(checks))
    text = "\n".join(lines)
    if redact:
        home = str(Path.home())
        text = text.replace(home, "~").replace(home.replace("\\", "/"), "~")
    return text


def cli() -> int:
    """`python -m nori --check`. Exit code 0: nothing failed (warnings are fine)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    checks = run_checks(Settings.load())
    print(report(checks, redact=False))
    return 1 if any(c.status == FAIL for c in checks) else 0

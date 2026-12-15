"""Volume, brightness, screenshot, lock, time, and "what is slowing my PC down"."""

from __future__ import annotations

import datetime as dt
import logging
import subprocess
import time
from pathlib import Path

from .base import Param, Registry, Result, Risk, Tool

log = logging.getLogger("dronedesk.system")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
           "ноября", "декабря")
_WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(n % 10, many)


# ------------------------------------------------------------------ volume

def _endpoint():
    from ..media.sessions import com_ready

    com_ready()  # Yandex Music's window is read on this same thread, and that prepared it in another way
    from pycaw.pycaw import AudioUtilities

    speakers = AudioUtilities.GetSpeakers()
    volume = getattr(speakers, "EndpointVolume", None)
    if volume is None:  # older pycaw
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume

        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        volume = interface.QueryInterface(IAudioEndpointVolume)
    return volume


def get_volume() -> int:
    return round(_endpoint().GetMasterVolumeLevelScalar() * 100)


def set_volume(level: int) -> Result:
    endpoint = _endpoint()
    endpoint.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)
    if level > 0:
        endpoint.SetMute(0, None)
    actual = round(endpoint.GetMasterVolumeLevelScalar() * 100)  # read back, never assume
    return Result.done(f"Громкость {actual} {_plural(actual, 'процент', 'процента', 'процентов')}.")


def change_volume(delta: int) -> Result:
    before = get_volume()
    if delta < 0 and before == 0:
        return Result.done("Громкость уже на нуле.")
    if delta > 0 and before == 100:
        return Result.done("Громкость уже максимальная.")
    return set_volume(before + delta)


def mute(on: bool) -> Result:
    endpoint = _endpoint()
    endpoint.SetMute(1 if on else 0, None)
    return Result.done("Звук выключен." if endpoint.GetMute() else "Звук включён.")


def volume_now() -> Result:
    level = get_volume()
    return Result.done(f"Громкость {level} {_plural(level, 'процент', 'процента', 'процентов')}.")


# -------------------------------------------------------------- brightness

def _ps(script: str, timeout: float = 15) -> str:
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace")[:300])
    return out.stdout.decode("utf-8", "replace").strip()


def get_brightness() -> int:
    return int(_ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness"))


def set_brightness(level: int) -> Result:
    level = max(0, min(100, level))
    try:
        _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
            f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=0; Brightness={level}}}")
        actual = get_brightness()
    except Exception as error:  # noqa: BLE001 - desktop monitors often refuse
        return Result.fail("Этот экран не даёт менять яркость.", str(error))
    return Result.done(f"Яркость {actual} {_plural(actual, 'процент', 'процента', 'процентов')}.")


def change_brightness(delta: int) -> Result:
    try:
        before = get_brightness()
    except Exception as error:  # noqa: BLE001
        return Result.fail("Этот экран не даёт менять яркость.", str(error))
    return set_brightness(before + delta)


# ---------------------------------------------------------------- the rest

def screenshot(directory: Path) -> Result:
    from PIL import ImageGrab

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"DroneDesk-{dt.datetime.now():%Y-%m-%d_%H-%M-%S}.png"
    ImageGrab.grab(all_screens=True).save(path)
    if not path.exists() or path.stat().st_size == 0:
        return Result.fail("Скриншот не сохранился.")
    return Result.done("Скриншот сохранён.", str(path))


def lock() -> Result:
    import ctypes

    if not ctypes.windll.user32.LockWorkStation():
        return Result.fail("Windows не дал заблокировать компьютер.")
    return Result.done("Блокирую.")


def time_now() -> Result:
    now = dt.datetime.now()
    return Result.done(f"Сейчас {now.hour}:{now.minute:02d}.")


def date_now() -> Result:
    now = dt.datetime.now()
    return Result.done(f"Сегодня {_WEEKDAYS[now.weekday()]}, {now.day} {_MONTHS[now.month - 1]}.")


def battery() -> Result:
    from ..power import read_power

    power = read_power()
    if power.percent is None:
        return Result.done("Не вижу батареи: похоже, это стационарный компьютер.")
    where = "работаю от батареи" if power.discharging else "компьютер на зарядке"
    return Result.done(f"Заряд {power.percent} {_plural(power.percent, 'процент', 'процента', 'процентов')}, {where}.")


POWER_DELAY_S = 30  # long enough to say "отмени выключение"


def _shutdown(args: list[str], done: str) -> Result:
    out = subprocess.run(["shutdown", *args], capture_output=True, timeout=10, creationflags=_NO_WINDOW)
    if out.returncode != 0:
        return Result.fail("Windows не принял команду.", out.stderr.decode("oem", "replace").strip()[:200])
    return Result.done(done)


def shutdown() -> Result:
    return _shutdown(["/s", "/t", str(POWER_DELAY_S)],
                     f"Выключаю компьютер через {POWER_DELAY_S} секунд. Скажи «отмени выключение», если передумаешь.")


def restart() -> Result:
    return _shutdown(["/r", "/t", str(POWER_DELAY_S)],
                     f"Перезагружаю компьютер через {POWER_DELAY_S} секунд. Скажи «отмени перезагрузку», если передумаешь.")


def power_cancel() -> Result:
    out = subprocess.run(["shutdown", "/a"], capture_output=True, timeout=10, creationflags=_NO_WINDOW)
    if out.returncode != 0:  # error 1116: nothing was scheduled
        return Result.fail("Ничего не было назначено.")
    return Result.done("Отменила.")


def load() -> Result:
    import psutil

    processes = list(psutil.process_iter(["name"]))
    for p in processes:
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(0.6)
    usage = []
    for p in processes:
        try:
            usage.append((p.cpu_percent(None) / psutil.cpu_count(), p.info["name"]))
        except psutil.Error:
            pass
    usage = [u for u in usage if u[1] and u[1].lower() not in ("system idle process", "idle")]
    usage.sort(reverse=True)
    cpu = round(psutil.cpu_percent(interval=None))
    ram = round(psutil.virtual_memory().percent)
    top = ", ".join(name.removesuffix(".exe") for _cpu, name in usage[:3] if _cpu >= 1)
    say = f"Процессор загружен на {cpu} {_plural(cpu, 'процент', 'процента', 'процентов')}, память на {ram}."
    if top:
        say += f" Больше всего грузят: {top}."
    return Result.done(say)


def register(registry: Registry, screenshot_dir: Path) -> None:
    level = Param(int, minimum=0, maximum=100)
    delta = Param(int, minimum=-100, maximum=100)
    registry.register(Tool("volume.set", "Установить громкость в процентах", set_volume, {"level": level}))
    registry.register(Tool("volume.change", "Изменить громкость на N процентов (+/-)", change_volume, {"delta": delta}))
    registry.register(Tool("volume.mute", "Выключить (on=true) или включить звук", mute, {"on": Param(bool)}))
    registry.register(Tool("volume.get", "Сказать текущую громкость", lambda: volume_now()))
    registry.register(Tool("brightness.set", "Установить яркость экрана", set_brightness, {"level": level}))
    registry.register(Tool("brightness.change", "Изменить яркость на N процентов (+/-)", change_brightness,
                           {"delta": delta}))
    registry.register(Tool("system.screenshot", "Сделать скриншот всего экрана",
                           lambda: screenshot(screenshot_dir)))
    registry.register(Tool("system.lock", "Заблокировать компьютер", lambda: lock()))
    registry.register(Tool("system.time", "Сказать текущее время", lambda: time_now()))
    registry.register(Tool("system.date", "Сказать сегодняшнюю дату", lambda: date_now()))
    registry.register(Tool("system.load", "Сказать, что грузит компьютер", lambda: load()))
    registry.register(Tool("system.battery", "Сказать заряд батареи", lambda: battery()))
    registry.register(Tool("system.shutdown", "Выключить компьютер через 30 секунд", lambda: shutdown(), risk=Risk.HIGH,
                           confirm_text=lambda _p: "Выключить компьютер?"))
    registry.register(Tool("system.restart", "Перезагрузить компьютер через 30 секунд", lambda: restart(), risk=Risk.HIGH,
                           confirm_text=lambda _p: "Перезагрузить компьютер?"))
    registry.register(Tool("system.power_cancel", "Отменить назначенное выключение или перезагрузку", lambda: power_cancel()))

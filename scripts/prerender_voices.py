"""Renders each drone's stock phrases ahead of time, so that she says them at once instead of after several seconds.

    .venv\\Scripts\\python.exe scripts\\prerender_voices.py [uzi v n j cyn]

Her own lines (characters.py, eggs.py) and the short replies of the commands go to models/voices/<id>/lines/. What is
already there is left alone, so it can be stopped and run again. A phrase that is not here is simply synthesised when she
says it, and kept in the cache for the next time.

With --check each recording is also read back by the recogniser, and rendered again (up to MAX_TRIES) when it hears more than
was written; the best attempt is kept. That costs 3 GB more memory; the stray syllable it looks for comes mostly from a final
full stop, which is no longer sent to the model.
"""

from __future__ import annotations

import difflib
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPLIES = (
    "Готово.", "Пауза.", "Продолжаю.", "Следующий.", "Предыдущий.", "Нажимаю.", "Напечатала.", "Скриншот сохранён.", "Блокирую.",
    "Записала.", "Запомнила.", "Скопировала.", "Хорошо, не делаю.", "Не поняла команду.", "Ищу.", "Включаю.", "Ищу на YouTube.",
    "Сворачиваю.", "Разворачиваю.", "Закрываю окно.", "Переключаю.", "Листаю.", "Сворачиваю всё.", "Таймер отменён.", "Таймеров нет.",
    "Будильник отменён.", "Напоминание отменено.", "Сейчас ничего не играет.", "Перематываю вперёд.", "Перематываю назад.",
    "Скажи «да» или «нет».", "Выключить компьютер?", "Перезагрузить компьютер?", "Отменила.", "Секундомер пошёл.",
    "Секундомер не запущен.", "Задач нет.", "Заметок нет.", "Сегодня ничего нет.", "На завтра ничего нет.", "Впереди ничего нет.",
    "Снова говорю вслух.", "Хорошо, тише.", "Хорошо, громче.", "Будильник.", "Запомнила.", "Я это уже знаю.", "Локальная модель не ответила.",
    "Не поняла, что нужно сделать.", "Скажи подробнее.", "Когда?", "Во сколько?", "О чём напомнить?", "На сколько поставить таймер?",
    "Не услышала подтверждения, отменила.", "Открываю YouTube.", "Открываю Telegram.", "Открываю браузер.", "Выключаю компьютер через 30 секунд.",
    "Перезагружаю компьютер через 30 секунд.", "Скажи «отмени выключение», если передумаешь.", "Забыла наш разговор.", "Начнём сначала.",
    *(f"Таймер на {length} {verb}." for length in ("1 минута", "2 минуты", "3 минуты", "5 минут", "10 минут", "15 минут", "20 минут", "30 минут",
                                                   "1 час") for verb in ("запущен", "сработал")),
)


MAX_TRIES = 4


def words_of(text: str) -> list[str]:
    return re.sub(r"[^\w ]", " ", text.lower().replace("ё", "е")).split()


def score(phrase: str, heard: str) -> tuple[bool, float]:
    """(clean, similarity): clean when nothing more was heard than written and most of it was."""
    said, got = words_of(phrase), words_of(heard)
    ratio = difflib.SequenceMatcher(None, " ".join(said), " ".join(got)).ratio()
    return len(got) <= len(said) and ratio >= 0.8, ratio


def phrases_of(drone: str) -> list[str]:
    from dronedesk.characters import BY_ID
    from dronedesk.eggs import EGGS
    from dronedesk.speech.xtts_client import split_for_voice

    character = BY_ID[drone]
    said: list[str] = []
    for group in (*character.lines.values(), *EGGS.get(drone, {}).values(), REPLIES):
        for line in group:
            for filled in fill_slots(line):
                said += split_for_voice(filled)
    return list(dict.fromkeys(said))


COMMON_LABELS = ("YouTube", "Telegram", "браузер")  # what is opened most; other names are synthesised when said


def fill_slots(line: str) -> list[str]:
    """A library line with a placeholder (dronedesk/voicelines: {label}, {where}) as it will really be said."""
    if "{where}" in line:
        return [line.replace("{where}", ""), line.replace("{where}", " на YouTube")]
    if "{label}" in line:
        return [line.replace("{label}", label) for label in COMMON_LABELS]
    return [line]


def main(argv: list[str]) -> int:
    from dronedesk.characters import ROSTER
    from dronedesk.config import MODELS_DIR, Settings
    from dronedesk.speech.xtts_client import XttsClient, XttsError, line_key, speakable

    settings = Settings()
    client = XttsClient(settings.voice.xtts_python, settings.voice.xtts_model_dir, str(ROOT / "scripts" / "xtts_worker.py"),
                        settings.voice.xtts_threads, settings.voice.xtts_temperature, None,
                        Path(tempfile.gettempdir()) / "xtts_prerender.log")
    client.start()
    check = "--check" in argv
    argv = [a for a in argv if a != "--check"]
    asr = None
    if check:
        from dronedesk.speech.qwen_asr import QwenAsr

        asr = QwenAsr(settings.stt.qwen_model_path, language="Russian")  # no hint: it must hear what is there, not what is expected
    wanted = argv or [c.id for c in ROSTER if (MODELS_DIR / "voices" / c.id / "ref.wav").is_file()]
    for drone in wanted:
        voice = MODELS_DIR / "voices" / drone
        lines = voice / "lines"
        lines.mkdir(exist_ok=True)
        phrases = phrases_of(drone)
        started = time.perf_counter()
        made = dirty = 0
        for phrase in phrases:
            path = lines / f"{line_key(phrase, 1.0)}.npy"
            if path.exists() or not re.search(r"\w", speakable(phrase)):
                continue
            best, best_key = None, (False, -1.0)
            for _attempt in range(MAX_TRIES):
                try:
                    audio = np.concatenate(list(client.speak(phrase, str(voice), 1.0)))
                except XttsError as error:  # short of memory, say: the client starts it again for the next try
                    print(f"{drone}: {error}", flush=True)
                    continue
                if asr is None:
                    best, best_key = audio, (True, 1.0)
                    break
                down = audio[np.linspace(0, len(audio) - 1, int(len(audio) * 16000 / 24000)).astype(int)].astype(np.float32)
                key = score(speakable(phrase), asr.transcribe(down))
                if key > best_key:
                    best, best_key = audio, key
                if key[0]:
                    break
            if best is None:
                continue
            dirty += not best_key[0]
            tmp = path.with_suffix(".tmp.npy")
            np.save(tmp, best.astype(np.float16), allow_pickle=False)
            tmp.replace(path)
            made += 1
        print(f"{drone}: {made} new of {len(phrases)} in {time.perf_counter() - started:.0f} s, not clean after {MAX_TRIES} tries: {dirty}", flush=True)
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

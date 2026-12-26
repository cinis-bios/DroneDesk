"""The English for every Russian sentence the program itself says: the tools' results, the engine's questions and
replies, the assistant's own messages. Her character lines are not here (they are written in English, voicelines/en_*).

One entry = one sentence shape: a regular expression over the Russian sentence (whole), and the English made from its
parts. The parts are converted by meaning, not word by word: "1 час 30 минут" -> "1 hour 30 minutes", "завтра в 21:30"
-> "tomorrow at 9:30 PM", "3 целых 5 десятых" -> "3.5". What the user said in their own words (what to remind about, a
file name, a song) is kept as it is.

A sentence that is not here is not spoken (i18n.localize drops it and logs it); tests/test_english.py says which ones
the core commands must find here.
"""

from __future__ import annotations

import re
from typing import Callable

from . import i18n

# ---------------------------------------------------------------- the parts

_UNITS = (("час", "hour"), ("минут", "minute"), ("секунд", "second"), ("дн", "day"), ("день", "day"), ("сутк", "day"))


def dur(text: str) -> str:
    """"1 час 30 минут" -> "1 hour 30 minutes", "45 секунд" -> "45 seconds", "полчаса" -> "half an hour"."""
    t = text.strip()
    if t == "полчаса":
        return "half an hour"
    parts = re.findall(r"(\d+)\s+([а-яё]+)", t)
    out = []
    for number, word in parts:
        for stem, english in _UNITS:
            if word.startswith(stem):
                n = int(number)
                out.append(f"{n} {english}{'' if n == 1 else 's'}")
                break
    return " ".join(out) if out else t


def num(text: str) -> str:
    """"3 целых 5 десятых" -> "3.5", "минус 2" -> "minus 2", "слишком большое число" -> "too big a number"."""
    t = text.strip()
    if t == "слишком большое число":
        return "too big a number"
    sign = ""
    if t.startswith("минус "):
        sign, t = "minus ", t[6:]
    m = re.fullmatch(r"(\d+) целы[хя] (\d+) (десят|сот)\w*", t)
    if m:
        whole, frac, unit = m.group(1), int(m.group(2)), m.group(3)
        digits = f"{frac}" if unit == "десят" else f"{frac:02d}"
        return f"{sign}{whole}.{digits}"
    return f"{sign}{t}"


def clk(text: str) -> str:
    return i18n.clock_text(text)


_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
_MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
              "December")
_WEEKDAYS = {"понедельник": "Monday", "вторник": "Tuesday", "среда": "Wednesday", "среду": "Wednesday",
             "четверг": "Thursday", "пятница": "Friday", "пятницу": "Friday", "суббота": "Saturday", "субботу": "Saturday",
             "воскресенье": "Sunday"}


def day(text: str) -> str:
    """"сегодня" -> "today", "завтра" -> "tomorrow", "5 декабря" -> "December 5", "пятницу" -> "Friday"."""
    t = text.strip().lower()
    simple = {"сегодня": "today", "завтра": "tomorrow", "послезавтра": "the day after tomorrow", "вчера": "yesterday"}
    if t in simple:
        return simple[t]
    if t in _WEEKDAYS:
        return _WEEKDAYS[t]
    m = re.fullmatch(r"(\d{1,2}) ([а-я]+)", t)
    if m and m.group(2) in _MONTHS:
        return f"{_MONTHS_EN[_MONTHS.index(m.group(2))]} {int(m.group(1))}"
    return text


def when(text: str) -> str:
    """"завтра в 21:30" -> "tomorrow at 9:30 PM", "в 9:00" -> "at 9:00 AM", "5 декабря в 10:00" -> "December 5 at 10:00 AM"."""
    t = text.strip()
    m = re.fullmatch(r"(?:(.+?) )?в (\d{1,2}:\d{2})", t)
    if m:
        lead = f"{day(m.group(1))} " if m.group(1) else ""
        return f"{lead}at {clk(m.group(2))}"
    return day(t)


_LABELS = {"Википедия": "Wikipedia", "Википедию": "Wikipedia", "Загрузки": "Downloads", "Документы": "Documents", "Рабочий стол": "Desktop", "Изображения": "Pictures",
           "Музыка": "Music", "Видео": "Videos", "Проводник": "File Explorer", "Параметры": "Settings",
           "Корзина": "Recycle Bin", "Калькулятор": "Calculator", "Блокнот": "Notepad", "Диспетчер задач": "Task Manager",
           "Панель управления": "Control Panel", "Яндекс Музыка": "Yandex Music", "Яндекс Музыку": "Yandex Music",
           "Google Диск": "Google Drive", "Google Документы": "Google Docs", "Google Таблицы": "Google Sheets",
           "Google Презентации": "Google Slides", "Google Календарь": "Google Calendar", "почту Gmail": "Gmail",
           "Gmail": "Gmail", "корзину": "the Recycle Bin", "параметры": "Settings", "папку загрузок": "Downloads",
           "Напоминания": "Reminders", "Файлы на компьютере": "Files on this computer",
           "Документы Office и PDF": "Office documents and PDF", "Память": "Memory", "Интернет": "The internet",
           "Локальная модель": "The local model"}


def label(text: str) -> str:
    t = text.strip()
    if t in _LABELS:
        return _LABELS[t]
    m = re.fullmatch(r"(?:папку|папка) «?(.+?)»?", t)
    if m:
        return f"the {label(m.group(1))} folder"
    return t


def fact(text: str) -> str:
    """A fact she keeps: the ones the engine words itself ("пользователя зовут Sardor") in English; the user's own as said."""
    t = text.strip()
    m = re.fullmatch(r"пользователя зовут (.+)", t)
    if m:
        return f"your name is {m.group(1)}"
    m = re.fullmatch(r"пользователь (.+)", t)
    if m and not i18n.has_russian(m.group(1)):
        return f"you {m.group(1)}"
    return t


def title(text: str) -> str:
    """A meeting's title as the engine words it ("встреча с Pete", "созвон") in English; the user's own as said."""
    t = text.strip()
    m = re.fullmatch(r"(встреча|созвон|событие)(?: с (.+))?", t, re.IGNORECASE)
    if m:
        what = {"встреча": "meeting", "созвон": "call", "событие": "event"}[m.group(1).lower()]
        return f"{what} with {m.group(2)}" if m.group(2) else what
    return t


def plain(text: str) -> str:
    return text


def items(text: str) -> str:
    """A list of the day's meetings: "в 15:00 встреча с Pete, в 18:00 созвон"."""
    out = []
    for part in text.split(", "):
        m = re.fullmatch(r"в (\d{1,2}:\d{2}) (.+)", part.strip())
        out.append(f"at {clk(m.group(1))} {title(m.group(2))}" if m else title(part))
    return ", ".join(out)


def facts(text: str) -> str:
    return "; ".join(fact(f) for f in text.split("; "))


def count_word(n: str, one: str, many: str) -> str:
    return f"{n} {one if n.strip() == '1' else many}"


_REPEAT = {"каждый день": "every day", "по будням": "on weekdays", "каждую неделю": "every week", "каждый месяц": "every month"}

# ---------------------------------------------------------------- the sentences

Entry = tuple[re.Pattern[str], "str | Callable[[re.Match[str]], str]"]
_PCT = r"(\d+) процент(?:а|ов)?"


def _e(pattern: str, english) -> Entry:
    return re.compile(pattern), english


def G(name: str, conv: Callable[[str], str] = plain) -> Callable[[re.Match[str]], str]:
    return lambda m: conv(m.group(name))


_PERIOD_EN = {"за сегодня": "from today", "за вчера": "from yesterday", "за эту неделю": "from this week",
              "за прошлую неделю": "from last week", "за этот месяц": "from this month", "за прошлый месяц": "from last month"}


CATALOG: tuple[Entry, ...] = (
    # ------------------------------------------------ plain results
    _e(r"Готово\.", "Done."), _e(r"Сделано\.", "Done."), _e(r"Выполнено\.", "Done."), _e(r"Сделала\.", "Done."),
    _e(r"Ок\.", "Okay."), _e(r"Хорошо\.", "Okay."), _e(r"Не получилось\.", "That didn't work."),
    _e(r"Отменил(?:а)?\. Слушаю\.\.\.", "Cancelled. Listening..."), _e(r"Отменено\.", "Cancelled."), _e(r"Отменила\.", "Cancelled."),
    _e(r"Что-то пошло не так\.", "Something went wrong."),
    _e(r"Хорошо, не делаю\.", "Okay, I won't."),
    _e(r"Не поняла команду\.", "I didn't understand that command."),
    _e(r"Не поняла, что нужно сделать\.", "I didn't understand what to do."),
    _e(r"Скажи подробнее\.", "Tell me a bit more."),
    _e(r"Не поняла параметры команды\.", "I didn't understand the details of that command."),
    _e(r"Не удалось выполнить команду\.", "I couldn't run that command."),
    _e(r"Сервис не ответил вовремя\.", "The service didn't answer in time."),
    _e(r"Попробуйте позже\.", "Please try again later."),
    _e(r"Эта функция сейчас недоступна\.", "That feature isn't available right now."),
    _e(r"Эта команда пока не поддерживается\.", "That command isn't supported yet."),
    _e(r"Команда выполняется слишком долго, остановила\.", "That command took too long, so I stopped it."),
    _e(r"Не услышала подтверждения, отменила\.", "I didn't hear a yes, so I cancelled."),
    _e(r"Подожди, я ещё занята прошлой командой\.", "Hold on, I'm still busy with the last command."),
    _e(r"Не поняла, какой именно\.", "I didn't get which one."), _e(r"Отменяю\.", "Cancelling."),
    _e(r"Ты про (.+)\?", lambda m: f"Do you mean {m.group(1).replace(' или ', ' or ')}?"),
    _e(r"Одну из этих команд я пока не (?:могу выполнить|умею), поэтому не делаю ни одной\.",
       "I can't do one of those commands yet, so I'm not doing any of them."),
    _e(r"Одну из этих команд нужно подтверждать отдельно, поэтому не делаю ни одной\.",
       "One of those commands needs its own confirmation, so I'm not doing any of them."),
    _e(r"Слишком сложная просьба: разбейте её на части\.", "That's too much at once: please split it up."),
    # ------------------------------------------------ the user's own commands (commands/custom.py)
    _e(r"Один из шагов этой команды я больше не понимаю\.", "I no longer understand one of the steps of that command."),
    _e(r"Поправь её в списке своих команд\.", "Fix it in the list of your own commands."),
    _e(r"Фраза слишком короткая\.", "The phrase is too short."),
    _e(r"Фраза длиннее (\d+) знаков\.", lambda m: f"The phrase is longer than {m.group(1)} characters."),
    _e(r"Такая фраза уже есть\.", "There is already a command with that phrase."),
    _e(r"Эта фраза уже управляет самой помощницей\.", "That phrase already controls the assistant herself."),
    _e(r"Выберите другую\.", "Please choose another one."),
    _e(r"Нужен хотя бы один шаг\.", "At least one step is needed."),
    _e(r"Не больше (\d+) шагов\.", lambda m: f"No more than {m.group(1)} steps."),
    _e(r"Шаг «(.+)» — это другая своя команда\.", lambda m: f"The step “{m.group(1)}” is another command of your own."),
    _e(r"Шагом может быть только обычная команда\.", "A step can only be an ordinary command."),
    _e(r"Шаг «(.+)» я не понимаю как обычную команду\.", lambda m: f"I don't understand the step “{m.group(1)}” as an ordinary command."),
    _e(r"Подтверди: выполнить\?", "Confirm: should I do it?"),
    _e(r"В прошлый раз не получилось: (.+)", lambda m: f"Last time it didn't work: {translate_sentence(m.group(1)) or ''}".strip()
       if i18n.has_russian(m.group(1)) else f"Last time it didn't work: {m.group(1)}"),
    _e(r"Попробуй(?:те)? сказать по-другому\.", "Try saying it another way."),
    _e(r"Я пока ничего не делала?\.", "I haven't done anything yet."),
    _e(r"Скажи(?:те)?, что нужно, и я попробую\.", "Tell me what you need and I'll try."),
    _e(r"Последняя команда сработала\.", "The last command worked."),
    _e(r"Скажи(?:те)?, что именно не так, и я попробую иначе\.", "Tell me what exactly is wrong and I'll try another way."),
    _e(r"Скажи «да» или «нет»\.", "Say “yes” or “no”."), _e(r"Скажите «да» или «нет»\.", "Say “yes” or “no”."),
    _e(r"Причина: (.+)", lambda m: f"Reason: {translate_sentence(m.group(1)) or m.group(1)}"
       if i18n.has_russian(m.group(1)) else f"Reason: {m.group(1)}"),
    _e(r"Пока меня не было\.", "While I was away:"),
    _e(r"Пока меня не было, сработало\.", "While I was away, this went off:"),
    # ------------------------------------------------ the assistant
    _e(r"Слушаю\.\.\.", "Listening..."), _e(r"Слушаю\.", "Listening."), _e(r"Думаю\.\.\.", "Thinking..."),
    _e(r"Жду «(.+)»\.", lambda m: f"Waiting for “{m.group(1)}”."),
    _e(r"Слушаю только по клику\.", "I'm listening only when you click me."),
    _e(r"Мало заряда \((.+)\): слушаю только по клику или (.+)\.",
       lambda m: f"Battery is low ({translate_sentence(m.group(1)) or m.group(1)}): I listen only on a click or {m.group(2)}."),
    _e(r"Подключишь зарядку, и я снова буду слушать по имени\.", "Plug in the charger and I'll listen for my name again."),
    _e(r"Зарядка есть: снова слушаю по имени «(.+)»\.", lambda m: f"Charging: I'm listening for “{m.group(1)}” again."),
    _e(r"Сплю: тебя нет за компьютером\.", "Sleeping: you're away from the computer."),
    _e(r"Вернёшься, и я проснусь\.", "I'll wake up when you're back."),
    _e(r"Сплю\. Нажми горячую клавишу или кликни, чтобы разбудить\.", "Sleeping. Press the hotkey or click me to wake me up."),
    _e(r"Сплю\.", "Sleeping."), _e(r"Нажми горячую клавишу или кликни, чтобы разбудить\.", "Press the hotkey or click me to wake me up."),
    _e(r"Сплю\. Микрофон выключен\.", "Sleeping. The microphone is off."), _e(r"Микрофон выключен\.", "The microphone is off."),
    _e(r"Хорошо, отдыхаю\.", "Okay, resting."), _e(r"Просыпаюсь\.\.\.", "Waking up..."), _e(r"Я тут\.", "I'm here."),
    _e(r"Я здесь\.", "I'm here."), _e(r"Привет!", "Hi!"),
    _e(r"Услышала: «(.*)»", lambda m: f"Heard: “{m.group(1)}”"),
    _e(r"Мне пока нечего повторить\.", "I have nothing to repeat yet."),
    _e(r"Забыла наш разговор\.", "I've forgotten our conversation."), _e(r"Начнём сначала\.", "Let's start over."),
    _e(r"Громче уже некуда\.", "I can't get any louder."), _e(r"Тише уже некуда\.", "I can't get any quieter."),
    _e(r"Хорошо, громче\.", "Okay, louder."), _e(r"Хорошо, тише\.", "Okay, quieter."),
    _e(r"Я и так отвечаю только текстом\.", "I'm already answering in text only."),
    _e(r"Я и так говорю вслух\.", "I'm already speaking out loud."),
    _e(r"Отвечаю только текстом\.", "I'll answer in text only."),
    _e(r"Таймеры и будильник всё равно скажу вслух\.", "I'll still say timers and alarms out loud."),
    _e(r"Снова говорю вслух\.", "Speaking out loud again."),
    _e(r"Тихий режим: отвечаю только текстом\.", "Quiet mode: I answer in text only."),
    _e(r"Таймеры и будильник скажу вслух\.", "Timers and alarms I'll still say out loud."),
    _e(r"Для разговоров нужна локальная модель — она не установлена\.",
       "For conversation I need the local language model, and it isn't installed."),
    _e(r"Локальная модель сейчас недоступна\.", "The local language model isn't available right now."),
    _e(r"Локальная модель не ответила\.", "The local language model didn't answer."),
    _e(r"Не поняла, что нужно\.", "I didn't get what you need."),
    _e(r"Если надо найти, скажи: «найди …»\.", "To search for something, say “search for …”."),
    _e(r"Если надо записать, скажи: «запиши …»\.", "To write something down, say “note …”."),
    _e(r"Не знаю такого дрона\.", "I don't know that drone."),
    _e(r"Аватар (.+) ещё не готов, её пока нельзя выбрать\.", lambda m: f"{m.group(1)}'s avatar isn't ready yet, so she can't be picked."),
    _e(r"Я и так (.+)\.", lambda m: f"I'm already {_drone(m.group(1))}."),
    _e(r"Теперь я (.+)\.", lambda m: f"I'm {_drone(m.group(1))} now."),
    _e(r"Теперь это (.+)\.", lambda m: f"Now it's {_drone(m.group(1))}."),
    _e(r"Зови: «(.+)»\.", lambda m: f"Call me “{m.group(1)}”."),
    _e(r"Скажи «(.+)» или нажми (.+)\.", lambda m: f"Say “{m.group(1)}” or press {m.group(2)}."),
    _e(r"Привет! Нажми (.+) или кликни по мне\.", lambda m: f"Hi! Press {m.group(1)} or click me."),
    _e(r"Нажми (.+) или кликни по мне\.", lambda m: f"Press {m.group(1)} or click me."),
    _e(r"Проверка слуха включена\.", "Hearing check is on."),
    _e(r"Проверка слуха выключена\.", "Hearing check is off."), _e(r"Команды выполняются\.", "Commands run again."),
    _e(r"Микрофон: (.+)\.", lambda m: f"Microphone: {_mic(m.group(1))}."),
    _e(r"Не получилось загрузить этого персонажа\.", "I couldn't load that character."),
    _e(r"Не удалось загрузить голос\.", "I couldn't load the voice."), _e(r"Голос не загружен\.", "The voice isn't loaded."),
    _e(r"Загружаю голос: (.+)\.\.\.", lambda m: f"Loading the voice: {m.group(1)}..."),
    _e(r"Возвращаю обычный голос\.", "Switching back to the plain voice."),
    _e(r"Голос: обычный\.", "Voice: plain."), _e(r"Голос: (.+)\.", lambda m: f"Voice: {m.group(1)}."),
    _e(r"Голос не переключился \(причина выше\)\.", "The voice didn't switch (the reason is above)."),
    _e(r"Настройки сохранены\.", "Settings saved."),
    _e(r"Не получилось: (.+)", lambda m: f"That didn't work: {m.group(1)}"),
    _e(r"Отложила: (.+), через 10 минут\.", lambda m: f"Snoozed: {m.group(1)}, for 10 minutes."),
    _e(r"Открываю страницу входа Google в браузере…", "Opening the Google sign-in page in the browser…"),
    _e(r"Образ загружен: (.+)\.", lambda m: f"Character loaded: {m.group(1)}."),
    _e(r"Своей картинки нет — показываю встроенный портрет\.", "There's no picture of your own, so I'm showing the built-in one."),
    # ------------------------------------------------ the engine's questions and replies
    _e(r"На какое время поставить будильник\?", "What time should I set the alarm for?"),
    _e(r"Не поняла время\.", "I didn't catch the time."),
    _e(r"Так надолго я не поставлю: самое большее двое суток\.", "I can't set it that long: two days at most."),
    _e(r"На сколько поставить таймер\?", "How long should the timer be?"),
    _e(r"Не поняла срок\.", "I didn't catch how long."),
    _e(r"О чём напомнить\?", "What should I remind you about?"),
    _e(r"О чём напоминать\?", "What should I remind you about?"),
    _e(r"Через сколько напомнить: «(.+)»\?", lambda m: f"When should I remind you about “{m.group(1)}”?"),
    _e(r"Во сколько напоминать\?", "At what time should I remind you?"),
    _e(r"Когда\?", "When?"), _e(r"Во сколько\?", "At what time?"),
    _e(r"Срок получился нулевой, поставить нечего\.", "That comes to zero, so there's nothing to set."),
    _e(r"На ноль делить нельзя\.", "You can't divide by zero."),
    _e(r"((?:минус )?\d+(?: целы[хя] \d+ (?:десят|сот)\w+)?|слишком большое число)\.", lambda m: f"{num(m.group(1))}."),
    _e(r"Не поняла, какого дрона\.", "I didn't get which drone."),
    _e(r"Есть Узи, V, N, J и Cyn\.", "There's Uzi, V, N, J and Cyn."),
    _e(r"Какого дрона: Узи, V, N, J или Cyn\?", "Which drone: Uzi, V, N, J or Cyn?"),
    _e(r"Не знаю дрона «(.+)»\.", lambda m: f"I don't know a drone called “{m.group(1)}”."),
    _e(r"Не нашла «(.+)», поэтому не могу это запомнить\.", lambda m: f"I couldn't find “{m.group(1)}”, so I can't remember it."),
    _e(r"Скажи, например: «на три минуты четырнадцать секунд»\.", "Say, for example: “three minutes fourteen seconds”."),
    _e(r"Хорошо, не перематываю\.", "Okay, I won't skip."),
    _e(r"(.+) — это минуты или секунды\?", lambda m: f"Is {m.group(1)} minutes or seconds?"),
    _e(r"Не поняла, какие клавиши нажать\.", "I didn't get which keys to press."),
    _e(r"Скажи, например: «нажми контрол шифт эскейп»\.", "Say, for example: “press control shift escape”."),
    _e(r"Не нашла «(.+)» среди программ, сайтов и папок\.",
       lambda m: f"I couldn't find “{m.group(1)}” among your programs, sites and folders."),
    _e(r"Не нашла программу «(.+)»\.", lambda m: f"I couldn't find the program “{m.group(1)}”."),
    # ------------------------------------------------ names and memory
    _e(r"Память отключена в настройках\.", "Memory is turned off in the settings."),
    _e(r"Запомнила: «(.+)» — это (.+)\.", lambda m: f"Got it: “{m.group(1)}” means {label(m.group(2))}."),
    _e(r"Я не знаю названия «(.+)»\.", lambda m: f"I don't know the name “{m.group(1)}”."),
    _e(r"Забыла «(.+)»\.", lambda m: f"Forgot “{m.group(1)}”."),
    _e(r"Запомнила\.", "Got it."), _e(r"Пока ничего\.", "Nothing yet."),
    _e(r"Скажи: запомни, что…", "Say: remember that…"),
    _e(r"Я помню: (.+?)\.?", lambda m: f"I remember: {facts(m.group(1))}."),
    _e(r"Забыла: (.+)\.", lambda m: f"Forgot: {fact(m.group(1))}."),
    _e(r"Такого я не помню\.", "I don't remember that."),
    _e(r"Забыла всё, что знала: (\d+)\.", lambda m: f"Forgot everything I knew: {m.group(1)}."),
    _e(r"Добавила задачу: (.+)\.", lambda m: f"Added the task: {m.group(1)}."),
    _e(r"Задач нет\.", "No tasks."), _e(r"Задачи: (.+)", lambda m: f"Tasks: {m.group(1)}"),
    _e(r"Сейчас: (.+)\.", lambda m: f"Now: {m.group(1)}."),
    _e(r"Не нашла такой задачи\.", "I couldn't find that task."),
    _e(r"Готово: (.+)\.", lambda m: f"Done: {m.group(1)}."),
    _e(r"Записала\.", "Noted."), _e(r"Заметок нет\.", "No notes."),
    _e(r"Всего (\d+)\.", lambda m: f"{m.group(1)} in all."),
    _e(r"Удалила заметки: (\d+)\.", lambda m: f"Deleted notes: {m.group(1)}."),
    # ------------------------------------------------ programs, sites, folders, keys, windows
    _e(r"Открываю (.+)\.", lambda m: f"Opening {label(m.group(1))}."),
    _e(r"Закрываю окно\.", "Closing the window."),
    _e(r"Закрываю (.+)\.", lambda m: f"Closing {label(m.group(1))}."),
    _e(r"(.+) не запущен\.", lambda m: None if i18n.has_russian(label(m.group(1))) else f"{label(m.group(1))} isn't running."),
    _e(r"Это уже открыто\.", "That's already open."),
    _e(r"Слишком много вкладок подряд\.", "Too many tabs in a row."), _e(r"Подожди немного\.", "Wait a moment."),
    _e(r"Это не адрес сайта\.", "That isn't a website address."),
    _e(r"Ищу\.", "Searching."), _e(r"Включаю\.", "Playing."), _e(r"Ищу на YouTube\.", "Searching YouTube."),
    _e(r"Ищу на диске\.", "Searching Google Drive."), _e(r"Ищу в почте\.", "Searching your mail."),
    _e(r"Папка «(.+)» не найдена\.", lambda m: f"The folder “{label(m.group(1))}” wasn't found."),
    _e(r"Такое название папки нельзя использовать\.", "That folder name can't be used."),
    _e(r"Папка «(.+)» уже есть\.", lambda m: f"The folder “{m.group(1)}” already exists."),
    _e(r"Создала папку «(.+)» на рабочем столе\.", lambda m: f"Created the folder “{m.group(1)}” on the desktop."),
    _e(r"Это сочетание Windows не разрешает нажимать программам\.", "Windows doesn't let programs press that combination."),
    _e(r"Нажимаю\.", "Pressing."), _e(r"Напечатала\.", "Typed it."), _e(r"Листаю\.", "Scrolling."),
    _e(r"Не вижу активного окна\.", "I don't see an active window."),
    _e(r"Сворачиваю\.", "Minimizing."), _e(r"Разворачиваю\.", "Maximizing."), _e(r"Переключаю\.", "Switching."),
    _e(r"Сворачиваю всё\.", "Minimizing everything."),
    _e(r"Переношу окно\.", "Moving the window."), _e(r"Двигаю окно\.", "Moving the window."),
    _e(r"Окно поверх всех\.", "The window stays on top."), _e(r"Окно больше не поверх всех\.", "The window no longer stays on top."),
    _e(r"В буфере нет текста\.", "There's no text on the clipboard."), _e(r"Скопировала\.", "Copied."),
    _e(r"В буфере: (.+)", lambda m: f"On the clipboard: {m.group(1)}"),
    # ------------------------------------------------ system
    _e(rf"Громкость {_PCT}\.", lambda m: f"Volume {m.group(1)} percent."),
    _e(r"Громкость уже на нуле\.", "The volume is already at zero."),
    _e(r"Громкость уже максимальная\.", "The volume is already at maximum."),
    _e(r"Звук выключен\.", "Sound off."), _e(r"Звук включён\.", "Sound on."),
    _e(r"Этот экран не даёт менять яркость\.", "This screen doesn't let me change the brightness."),
    _e(rf"Яркость {_PCT}\.", lambda m: f"Brightness {m.group(1)} percent."),
    _e(r"Скриншот не сохранился\.", "The screenshot wasn't saved."), _e(r"Скриншот сохранён\.", "Screenshot saved."),
    _e(r"Windows не дал заблокировать компьютер\.", "Windows didn't let me lock the computer."),
    _e(r"Блокирую\.", "Locking."),
    _e(r"Сейчас (\d{1,2}:\d{2})\.", lambda m: f"It's {clk(m.group(1))}."),
    _e(r"Сегодня ([а-я]+), (\d{1,2}) ([а-я]+)\.",
       lambda m: f"Today is {_WEEKDAYS.get(m.group(1), m.group(1))}, {day(m.group(2) + ' ' + m.group(3))}."),
    _e(r"Не вижу батареи: похоже, это стационарный компьютер\.", "I don't see a battery: this looks like a desktop computer."),
    _e(rf"Заряд {_PCT}, работаю от батареи\.", lambda m: f"Battery at {m.group(1)} percent, running on battery."),
    _e(rf"Заряд {_PCT}, компьютер на зарядке\.", lambda m: f"Battery at {m.group(1)} percent, charging."),
    _e(r"Windows не принял команду\.", "Windows didn't accept the command."),
    _e(r"Выключаю компьютер через (\d+) секунд\.", lambda m: f"Shutting down in {m.group(1)} seconds."),
    _e(r"Перезагружаю компьютер через (\d+) секунд\.", lambda m: f"Restarting in {m.group(1)} seconds."),
    _e(r"Скажи «отмени выключение», если передумаешь\.", "Say “cancel the shutdown” if you change your mind."),
    _e(r"Скажи «отмени перезагрузку», если передумаешь\.", "Say “cancel the restart” if you change your mind."),
    _e(r"Ничего не было назначено\.", "Nothing was scheduled."),
    _e(rf"Процессор загружен на {_PCT}, память на (\d+)\.",
       lambda m: f"The processor is at {m.group(1)} percent, memory at {m.group(2)} percent."),
    _e(r"Больше всего грузят: (.+)\.", lambda m: f"Using the most: {m.group(1)}."),
    _e(r"Выключить компьютер\?", "Shut down the computer?"), _e(r"Перезагрузить компьютер\?", "Restart the computer?"),
    _e(r"Забыть всё, что я о тебе знаю\?", "Forget everything I know about you?"),
    _e(r"Удалить все заметки\?", "Delete all notes?"),
    # ------------------------------------------------ Telegram
    _e(r"Отправить в Telegram, чат «(.+?)»: «(.+)»\?", lambda m: f"Send to Telegram, chat “{m.group(1)}”: “{m.group(2)}”?"),
    _e(r"Telegram не открылся\.", "Telegram didn't open."), _e(r"Он установлен\?", "Is it installed?"),
    _e(r"Не нашла чат «(.+)»\.", lambda m: f"I couldn't find the chat “{m.group(1)}”."),
    _e(r"Открыла чат «(.+)»\.", lambda m: f"I opened the chat “{m.group(1)}”."),
    _e(r"Отправила в чат «(.+)»\.", lambda m: f"Sent to the chat “{m.group(1)}”."),
    _e(r"Отправила\.", "Sent."),
    # ------------------------------------------------ timers, alarms, reminders, stopwatch
    _e(r"Уже стоит (\d+) таймеров, больше не поставлю\.", lambda m: f"There are already {m.group(1)} timers; I won't set more."),
    _e(r"Такой срок я не поставлю: от секунды до двух суток\.", "I can't set that: from one second up to two days."),
    _e(r"Будильник на (\d{1,2}:\d{2})\.", lambda m: f"Alarm set for {clk(m.group(1))}."),
    _e(r"Будильник завтра на (\d{1,2}:\d{2})\.", lambda m: f"Alarm set for {clk(m.group(1))} tomorrow."),
    _e(r"Хорошо, напомню через (.+?): (.+)\.", lambda m: f"Okay, I'll remind you in {dur(m.group(1))}: {m.group(2)}."),
    _e(r"Хорошо, напомню (.+?): (.+)\.", lambda m: f"Okay, I'll remind you {when(m.group(1))}: {m.group(2)}."),
    _e(r"Буду напоминать (каждый день|по будням|каждую неделю|каждый месяц) в (\d{1,2}:\d{2}): (.+)\.",
       lambda m: f"I'll remind you {_REPEAT[m.group(1)]} at {clk(m.group(2))}: {m.group(3)}."),
    _e(r"Таймер на (.+) запущен\.", lambda m: f"Timer set for {dur(m.group(1))}."),
    _e(r"Таймер на (.+) сработал\.", lambda m: f"Your timer for {dur(m.group(1))} is done."),
    _e(r"Таймеров нет\.", "No timers."),
    _e(r"Не нашла такого: «(.+)»\.", lambda m: f"I couldn't find that: “{m.group(1)}”."),
    _e(r"Отменила: (\d+)\.", lambda m: f"Cancelled: {m.group(1)}."),
    _e(r"Будильник отменён\.", "Alarm cancelled."), _e(r"Напоминание отменено\.", "Reminder cancelled."),
    _e(r"Таймер отменён\.", "Timer cancelled."), _e(r"Будильник\.", "Alarm."),
    _e(r"Напоминаю: (.+)\.", lambda m: f"Reminder: {m.group(1)}."),
    _e(r"Осталось (.+?) до будильника\.", lambda m: f"{dur(m.group(1))} left until the alarm."),
    _e(r"Осталось (.+?) до напоминания «(.+)»\.", lambda m: f"{dur(m.group(1))} left until the reminder “{m.group(2)}”."),
    _e(r"Осталось (.+)\.", lambda m: f"{dur(m.group(1))} left."),
    _e(r"Ещё (\d+) таймер(?:а|ов)?\.", lambda m: f"{count_word(m.group(1), 'more timer', 'more timers')}."),
    _e(r"Это время уже прошло\.", "That time has already passed."),
    _e(r"Напоминаний слишком много: отмените ненужные\.", "There are too many reminders: cancel the ones you don't need."),
    _e(r"Не поняла, о чём напомнить\.", "I didn't get what to remind you about."),
    _e(r"Такое напоминание я не поставлю\.", "I can't set that reminder."),
    _e(r"Не нашла напоминания «(.+)»\.", lambda m: f"I couldn't find a reminder about “{m.group(1)}”."),
    _e(r"Напоминаний нет\.", "No reminders."), _e(r"На сегодня напоминаний нет\.", "No reminders for today."),
    _e(r"На завтра напоминаний нет\.", "No reminders for tomorrow."),
    _e(r"Просроченных напоминаний нет\.", "No overdue reminders."), _e(r"На этот день напоминаний нет\.", "No reminders that day."),
    _e(r"Сработавших напоминаний нет\.", "No reminders have gone off."), _e(r"Не поняла дату\.", "I didn't catch the date."),
    _e(r"Отменила напоминание: (.+), (.+)\.", lambda m: f"Cancelled the reminder: {m.group(1)}, {when(m.group(2))}."),
    _e(r"Отмечено как выполненное: (.+)\.", lambda m: f"Marked as done: {m.group(1)}."),
    _e(r"Не нашла, что отметить\.", "I couldn't find what to mark."),
    _e(r"Сейчас нет сработавшего напоминания\.", "No reminder has gone off just now."),
    _e(r"Нечего откладывать\.", "There's nothing to snooze."),
    _e(r"Отложить можно на срок от минуты до суток\.", "You can snooze for a minute up to a day."),
    _e(r"Отложила: (.+), напомню (.+)\.", lambda m: f"Snoozed: {m.group(1)}, I'll remind you {when(m.group(2))}."),
    _e(r"Не нашла, какое напоминание перенести\.", "I couldn't find which reminder to move."),
    _e(r"Перенесла: (.+), теперь (.+)\.", lambda m: f"Moved: {m.group(1)}, now {when(m.group(2))}."),
    _e(r"Секундомер уже идёт: (.+)\.", lambda m: f"The stopwatch is already running: {dur(m.group(1))}."),
    _e(r"Секундомер пошёл\.", "Stopwatch started."), _e(r"Секундомер не запущен\.", "The stopwatch isn't running."),
    _e(r"На секундомере (.+)\.", lambda m: f"{dur(m.group(1))} on the stopwatch."),
    _e(r"Стоп\.", "Stopped."),
    _e(r"(\d+ (?:час|минут|секунд)[а-я]*(?: \d+ (?:час|минут|секунд)[а-я]*)*)\.", lambda m: f"{dur(m.group(1))}."),
    # ------------------------------------------------ media
    _e(r"Сейчас ничего не играет\.", "Nothing is playing right now."),
    _e(r"Скажи, что включить, например: включи imagine dragons\.", "Tell me what to play, for example: play imagine dragons."),
    _e(r"Пауза\.", "Paused."), _e(r"Плеер не поставил на паузу\.", "The player didn't pause."),
    _e(r"Продолжаю\.", "Resuming."), _e(r"Плеер не продолжил воспроизведение\.", "The player didn't resume."),
    _e(r"Следующий\.", "Next."), _e(r"Предыдущий\.", "Previous."),
    _e(r"Плеер не переключил трек\.", "The player didn't switch the track."),
    _e(r"Этот плеер не даёт перематывать\.", "This player doesn't let me skip around."),
    _e(r"Видео короче — ставлю на (.+)\.", lambda m: f"The video is shorter, so I'm going to {m.group(1)}."),
    _e(r"Ставлю на (.+)\.", lambda m: f"Going to {m.group(1)}."),
    _e(r"Перематываю вперёд\.", "Skipping ahead."), _e(r"Перематываю назад\.", "Rewinding."),
    _e(r"Играет «(.+)», (.+)\.", lambda m: f"Playing “{m.group(1)}” by {m.group(2)}."),
    _e(r"Играет «(.+)»\.", lambda m: f"Playing “{m.group(1)}”."),
    # ------------------------------------------------ schedule
    _e(r"Хорошо, (каждый день|по будням|каждую неделю) в (\d{1,2}:\d{2}): (.+)\.",
       lambda m: f"Okay, {_REPEAT[m.group(1)]} at {clk(m.group(2))}: {title(m.group(3))}."),
    _e(r"Записала: (.+?) в (\d{1,2}:\d{2}), (.+)\.", lambda m: f"Noted: {day(m.group(1))} at {clk(m.group(2))}, {title(m.group(3))}."),
    _e(r"Напомню за (\d+) минут\w*\.", lambda m: f"I'll remind you {m.group(1)} minutes before."),
    _e(r"Впереди ничего нет\.", "Nothing coming up."),
    _e(r"Дальше: (.+?) в (\d{1,2}:\d{2}), (.+)\.", lambda m: f"Next: {day(m.group(1))} at {clk(m.group(2))}, {title(m.group(3))}."),
    _e(r"Не нашла такой встречи\.", "I couldn't find that meeting."),
    _e(r"Отменила: (.+)\.", lambda m: f"Cancelled: {title(m.group(1))}."),
    _e(r"Сегодня ничего нет\.", "Nothing today."), _e(r"На (.+) ничего нет\.", lambda m: f"Nothing on {day(m.group(1))}."),
    _e(r"(Сегодня|Завтра|Послезавтра|\d{1,2} [а-я]+): (.+)\.", lambda m: f"{day(m.group(1)).capitalize()}: {items(m.group(2))}."),
    _e(r"И ещё (\d+)\.", lambda m: f"And {m.group(1)} more."),
    _e(r"Google Календарь сейчас недоступен\.", "Google Calendar isn't available right now."),
    # ------------------------------------------------ the voice and the recogniser (what goes wrong with them)
    _e(r"Голос не сработал: (.+)", lambda m: f"The voice failed: {m.group(1)}" if not i18n.has_russian(m.group(1))
       else "The voice failed."),
    _e(r"Голосовая модель не загрузилась\.", "The voice model didn't load."),
    _e(r"Подробности (?:—\s)?в журнале ([\w.]+)\.", lambda m: f"Details are in {m.group(1)}."),
    _e(r"Голосовая модель ответила непонятно\.", "The voice model gave a strange answer."),
    _e(r"Голосовая модель перестала отвечать\.", "The voice model stopped responding."),
    _e(r"Не удалось запустить голосовую модель\.", "I couldn't start the voice model."),
    _e(r"Не удалось запустить преобразователь голоса\.", "I couldn't start the voice converter."),
    _e(r"Преобразователь голоса не загрузился\.", "The voice converter didn't load."),
    _e(r"Преобразователь голоса ответил непонятно\.", "The voice converter gave a strange answer."),
    _e(r"Преобразователь голоса перестал отвечать\.", "The voice converter stopped responding."),
    _e(r"Голос не найден: (.+)\.", lambda m: f"Voice not found: {m.group(1)}."),
    _e(r"Установите голосовую модель \(см\. README\)\.", "Install the voice model (see the README)."),
    _e(r"Нет файла настроек голоса: (.+)\.", lambda m: f"The voice's settings file is missing: {m.group(1)}."),
    _e(r"Не найдена модель голоса \(\.pth\) в (.+)\.", lambda m: f"No voice model (.pth) in {m.group(1)}."),
    _e(r"Не хватает файла (.+) для голоса дрона \(папка models/rvc\)\.",
       lambda m: f"The file {m.group(1)} is missing for the drone voice (models/rvc folder)."),
    _e(r"Нет окружения для голоса дрона \(\.venv-rvc\)\.", "The drone voice environment (.venv-rvc) is missing."),
    _e(r"Нет окружения для голосов XTTS \(\.venv-xtts\)\.", "The XTTS voice environment (.venv-xtts) is missing."),
    _e(r"См\. раздел «Голоса дронов» в README\.", "See “Drone voices” in the README."),
    _e(r"См\. раздел «Установка» в README\.", "See “Installation” in the README."),
    _e(r"Голос не загрузился: (.+)\.", lambda m: f"The voice didn't load: {m.group(1)}."),
    _e(r"Не удалось загрузить голос: (.+)", lambda m: f"I couldn't load the voice: {m.group(1)}"),
    _e(r"Не удалось загрузить модель распознавания речи\.", "I couldn't load the speech recognition model."),
    _e(r"Микрофон недоступен\.", "The microphone isn't available."),
    _e(r"Появится, снова начну слушать\.", "When it's back, I'll listen again."),
    _e(r"Модель распознавания речи \(GigaAM\) не установлена\.", "The speech recognition model (GigaAM) isn't installed."),
    _e(r"Модель Qwen3-ASR не установлена \(models/qwen3-asr-17\)\.", "The Qwen3-ASR model isn't installed (models/qwen3-asr-17)."),
    _e(r"Меню трея → «Дополнительно» → «Настроить заново…» поставит её или выберет GigaAM\.",
       "Tray menu → Advanced → \"Set up again…\" installs it or picks GigaAM."),
    # ------------------------------------------------ Word and Excel (tools/office.py)
    _e(r"Такое название файла нельзя использовать\.", "That file name can't be used."),
    _e(r"Документ «(.+)» уже есть\.", lambda m: f"The document “{m.group(1)}” already exists."),
    _e(r"Создала документ «(.+)»\.", lambda m: f"Created the document “{m.group(1)}”."),
    _e(r"Создала документ «(.+)» в папке (.+)\.", lambda m: f"Created the document “{m.group(1)}” in {label(m.group(2))}."),
    _e(r"Не нашла документ «(.+)»\.", lambda m: f"I couldn't find the document “{m.group(1)}”."),
    _e(r"Документов пока нет\.", "There are no documents yet."), _e(r"Скажи: создай документ\.", "Say: create a document."),
    _e(r"Документ «(.+)» открыт в другой программе\.", lambda m: f"The document “{m.group(1)}” is open in another program."),
    _e(r"Закрой его, и я допишу\.", "Close it and I'll add the text."),
    _e(r"Не получилось дописать в «(.+)»\.", lambda m: f"I couldn't add to “{m.group(1)}”."),
    _e(r"Дописала в «(.+)»\.", lambda m: f"Added to “{m.group(1)}”."),
    _e(r"Не получилось прочитать «(.+)»\.", lambda m: f"I couldn't read “{m.group(1)}”."),
    _e(r"Документ «(.+)» пустой\.", lambda m: f"The document “{m.group(1)}” is empty."),
    _e(r"Дальше длинно, остальное в файле\.", "It goes on; the rest is in the file."), _e(r"Дальше длинно\.", "It goes on."),
    _e(r"Таблица «(.+)» уже есть\.", lambda m: f"The spreadsheet “{m.group(1)}” already exists."),
    _e(r"Создала таблицу «(.+)»\.", lambda m: f"Created the spreadsheet “{m.group(1)}”."),
    _e(r"Не нашла таблицу «(.+)»\.", lambda m: f"I couldn't find the spreadsheet “{m.group(1)}”."),
    _e(r"Таблиц пока нет\.", "There are no spreadsheets yet."), _e(r"Скажи: создай таблицу\.", "Say: create a spreadsheet."),
    _e(r"Не поняла устройство таблицы «(.+)»\.", lambda m: f"I couldn't make sense of the spreadsheet “{m.group(1)}”."),
    _e(r"Таблица «(.+)» открыта в другой программе\.", lambda m: f"The spreadsheet “{m.group(1)}” is open in another program."),
    _e(r"Закрой её, и я добавлю строку\.", "Close it and I'll add the row."),
    _e(r"Не получилось добавить строку в «(.+)»\.", lambda m: f"I couldn't add the row to “{m.group(1)}”."),
    _e(r"Добавила строку в «(.+)»\.", lambda m: f"Added a row to “{m.group(1)}”."),
    _e(r"Таблица «(.+)» пустая\.", lambda m: f"The spreadsheet “{m.group(1)}” is empty."),
    _e(r"Строк: (\d+)\. Последние: (.+)\.?", lambda m: f"Rows: {m.group(1)}. The last ones: {m.group(2)}"),
    _e(r"Строк: (\d+)\.", lambda m: f"Rows: {m.group(1)}."), _e(r"Последние: (.+)", lambda m: f"The last ones: {m.group(1)}"),
    _e(r"Первая: (.+)", lambda m: f"The first: {m.group(1)}"),
    _e(r"Открываю «(.+)»\.", lambda m: f"Opening “{m.group(1)}”."),
    _e(r"Не нашла файл «(.+)»\.", lambda m: f"I couldn't find the file “{m.group(1)}”."),
    # ------------------------------------------------ files (tools/productivity_tools.py)
    _e(r"Не нашла подходящих (файлов|папок)(?: в папке «(.+?)»)?(?: (за сегодня|за вчера|за эту неделю|за прошлую неделю|"
       r"за этот месяц|за прошлый месяц))?\.",
       lambda m: f"I couldn't find any matching {'files' if m.group(1) == 'файлов' else 'folders'}"
                 + (f" in {label(m.group(2))}" if m.group(2) else "")
                 + (" " + _PERIOD_EN[m.group(3)] if m.group(3) else "") + "."),
    _e(r"Показываю (.+) в папке\.", lambda m: f"Showing {m.group(1)} in its folder."),
    _e(r"Не знаю, какой файл показать: сначала найдите его\.", "I don't know which file to show: find it first."),
    _e(r"Этот файл вне разрешённых папок: показывать его я не буду\.", "That file is outside the allowed folders: I won't show it."),
    _e(r"Не получилось открыть папку\.", "I couldn't open the folder."),
    _e(r"Нашла несколько: (.+)\. Какой\?", lambda m: f"I found several: {m.group(1)}. Which one?"),
    _e(r"Нашла несколько: (.+)\.", lambda m: f"I found several: {m.group(1)}."), _e(r"Какой\?", "Which one?"),
    _e(r"Нашла(?: в папке «(.+?)»)?: (.+) \(изменён (\d{1,2})\.(\d{2}) в (\d{1,2}:\d{2})\)\.",
       lambda m: f"Found{' in ' + label(m.group(1)) if m.group(1) else ''}: {m.group(2)} (changed "
                 f"{_MONTHS_EN[int(m.group(4)) - 1]} {int(m.group(3))} at {clk(m.group(5))})."),
    _e(r"Не знаю, какой файл открыть: сначала найдите его\.", "I don't know which file to open: find it first."),
    _e(r"Этот файл вне разрешённых папок: открывать его я не буду\.", "That file is outside the allowed folders: I won't open it."),
    _e(r"Этот файл вне разрешённых папок\.", "That file is outside the allowed folders."),
    _e(r"Сначала найди видео, потом попроси включить первый результат\.",
       "Search for a video first, then ask me to play the first result."),
    _e(r"Этот плеер не даёт менять перемешивание\.", "This player doesn't allow changing shuffle."),
    _e(r"Выбранный источник сейчас недоступен\.", "The selected source is currently unavailable."),
    _e(r"Повтор доступен для локальной музыки в плеере\.", "Repeat is available for local music in the player."),
    _e(r"Плейлисты \((\d+)\): (.+)\.", lambda m: f"Playlists ({m.group(1)}): {m.group(2)}."),
    _e(r"Не нашла плейлист «(.+)»\.", lambda m: f"I couldn't find the playlist “{m.group(1)}”."),
    _e(r"Включаю плейлист «(.+)»\.", lambda m: f"Playing playlist “{m.group(1)}”."),
    _e(r"Сохранила плейлист «(.+)»\.", lambda m: f"Saved playlist “{m.group(1)}”."),
    _e(r"Пропущено недоступных файлов: (\d+)\.", lambda m: f"Skipped unavailable files: {m.group(1)}."),
    _e(r"Сохранённых плейлистов пока нет\. Создай плейлист в меню плеера\.", "No saved playlists yet. Create one in the player menu."),
    _e(r"Сохранённых плейлистов пока нет\.", "No saved playlists yet."),
    _e(r"Создай плейлист в меню плеера\.", "Create one in the player menu."),
    _e(r"В плейлисте нет доступных файлов\.", "No available files in this playlist."),
    _e(r"Сначала выбери локальную музыку в плеере\.", "Select local music in the player first."),
    _e(r"Название плейлиста должно содержать от 1 до 80 символов\.", "Use 1 to 80 characters for the playlist name."),
    _e(r"Плейлист с таким названием уже есть\.", "A playlist with that name already exists."),
    _e(r"Слишком много плейлистов или песен в плейлисте\.", "Too many playlists or songs in the playlist."),
    _e(r"В плейлист можно добавить только файлы из медиатеки\.", "Only library files can be added to a playlist."),
    _e(r"Этот плейлист больше не существует\.", "This playlist no longer exists."),
    _e(r"Не удалось прочитать плейлисты\.", "Couldn't read the playlists."),
    _e(r"Файл сохранён без изменений\.", "The file has been kept unchanged."),
    _e(r"Не удалось сохранить плейлисты\.", "Couldn't save the playlists."),
    _e(r"Предыдущая версия сохранена\.", "The previous version has been kept."),
    _e(r"Не удалось изменить плейлист\.", "Couldn't change the playlist."),
    _e(r"Альбомов: (\d+)\.", lambda m: f"Albums: {m.group(1)}."),
    _e(r"И ещё (\d+)\.", lambda m: f"And {m.group(1)} more."),
    _e(r"Не нашла песню «(.+)» в твоих папках\.", lambda m: f"I couldn't find the song “{m.group(1)}” in your folders."),
    _e(r"Программы и скрипты я не запускаю: откройте этот файл сами\.",
       "I don't run programs or scripts: open that file yourself."),
    _e(r"Не получилось открыть файл: возможно, для него нет программы\.",
       "I couldn't open the file: maybe there's no program for it."),
    _e(r"Открываю папку «(.+)»\.", lambda m: f"Opening the {label(m.group(1))} folder."),
    _e(r"Не знаю такой папки\.", "I don't know that folder."), _e(r"Эта папка вне разрешённых\.", "That folder isn't allowed."),
    _e(r"Не знаю, где создать папку\.", "I don't know where to create the folder."),
    _e(r"Папка «(.+)» там уже есть\.", lambda m: f"The folder “{m.group(1)}” is already there."),
    _e(r"Такое имя папки не подходит\.", "That folder name won't work."),
    _e(r"Создала папку «(.+)» в папке «(.+)»\.", lambda m: f"Created the folder “{m.group(1)}” in {label(m.group(2))}."),
    _e(r"Файл с таким именем уже есть\.", "A file with that name already exists."),
    _e(r"Этот файл переименовать нельзя\.", "That file can't be renamed."),
    _e(r"Переименовала в «(.+)»\.", lambda m: f"Renamed to “{m.group(1)}”."),
    _e(r"Скопировать туда нельзя\.", "I can't copy it there."), _e(r"Скопировала: (.+)\.", lambda m: f"Copied: {m.group(1)}."),
    _e(r"Там уже есть файл с таким именем: ничего не трогаю\.", "There's already a file with that name there: I'm not touching anything."),
    _e(r"Переместить туда нельзя\.", "I can't move it there."), _e(r"Переместила в корзину: (.+)\.", lambda m: f"Moved to the Recycle Bin: {m.group(1)}."),
    _e(r"Переместила (.+)\.", lambda m: f"Moved {m.group(1)}."),
    _e(r"Этот файл удалять нельзя\.", "That file can't be deleted."),
    _e(r"Корзина не приняла файл: ничего не удалено\.", "The Recycle Bin didn't take the file: nothing was deleted."),
    _e(r"Не нашла документов, где есть «(.+)»\.", lambda m: f"I couldn't find documents containing “{m.group(1)}”."),
    _e(r"Нашла в документах: (.+)\.", lambda m: f"Found in documents: {m.group(1)}."),
    _e(r"(Переименовать|Переместить|Удалить в корзину|Удалить) «(.+?)»(?: в «(.+)»)?\?", lambda m: _file_question(m)),
    _e(r"Переименовать «(.+)» в «(.+)»\?", lambda m: f"Rename “{m.group(1)}” to “{m.group(2)}”?"),
    _e(r"Не знаю, какой документ: сначала найдите его\.", "I don't know which document: find it first."),
    _e(r"(.+) пустой\.", lambda m: None if i18n.has_russian(m.group(1)) else f"{m.group(1)} is empty."),
    _e(r"Кратко: (.+)", lambda m: f"In short: {m.group(1)}" if not i18n.has_russian(m.group(1)) else None),
    _e(r"Пересказала только начало: документ длинный\.", "I summarised only the beginning: the document is long."),
    _e(r"Пересказала только начало: текст длинный\.", "I summarised only the beginning: the text is long."),
    # ------------------------------------------------ focus mode (tools/focus_tools.py)
    _e(r"Фокус на (\d+) минут\w*\. Молчу и не отвлекаю\.(?: Перерыв через (\d+) минут\w*\.)?",
       lambda m: f"Focus for {m.group(1)} minutes. I'll keep quiet." + (f" A break in {m.group(2)} minutes." if m.group(2) else "")),
    _e(r"Фокус и так выключен\.", "Focus mode is already off."),
    _e(r"Тихий режим включён\.", "Quiet mode is on."),
    # ------------------------------------------------ remembers your day (days.py)
    _e(r"Я ничего не записывала только что\.", "I haven't noted anything just now."),
    # ------------------------------------------------ what was that song (tools/media.py, media/history.py)
    _e(r"Я пока не помню, что играло\.", "I don't remember anything playing yet."),
    # ------------------------------------------------ mood lists (media/moods.py)
    _e(r"Включаю спокойное из твоей музыки\.", "Playing something calm from your music."),
    _e(r"Включаю энергичное из твоей музыки\.", "Playing something energetic from your music."),
    _e(r"Подбор музыки по настроению сейчас выключен\.", "Picking music by mood is off right now."),
    _e(r"Ещё слушаю твою музыку: разобрала (\d+) из (\d+)\. Попробуй чуть позже\.",
       lambda m: f"I'm still listening through your music: {m.group(1)} of {m.group(2)} done. Try again a bit later."),
    _e(r"Мало своей музыки, чтобы выбрать по настроению: нужно хотя бы шесть песен в папках с музыкой\.",
       "Not enough of your own music to pick by mood: it takes at least six songs in your music folders."),
    _e(r"До этого играла «(.+?)»(?:, (.+?))? \(в (\d{1,2}:\d{2})\)\.",
       lambda m: f"Before that it was “{m.group(1)}”" + (f" by {m.group(2)}" if m.group(2) else "") + f" (at {clk(m.group(3))})."),
    _e(r"Недавно играли: (.+)\.", lambda m: "Recently played: " + m.group(1).replace("«", "“").replace("»", "”") + "."),
    _e(r"Фокус выключен\. Прошло (\d+) минут\w*\.", lambda m: f"Focus mode is off. {m.group(1)} min went by."),
    _e(r"Фокус сейчас выключен\.", "Focus mode is off right now."),
    _e(r"До конца фокуса (\d+) минут\w*\.", lambda m: f"{m.group(1)} min of focus left."),
    _e(r"Перевод: (.+)", lambda m: f"Translation: {m.group(1)}"),  # the user's own text, in whichever language it went
    _e(r"Перевела только начало: текст длинный\.", "I translated only the beginning: the text is long."),
    _e(r"Переводить нечего\.", "There's nothing to translate."),
    _e(r"Локальная модель недоступна: перевести не получится\.", "The local model isn't available, so I can't translate it."),
    _e(r"Модель не смогла перевести этот текст\.", "The model couldn't translate this text."),
    _e(r"Сохранила выводы в «(.+)», папка (.+)\.", lambda m: f"Saved the conclusions to “{m.group(1)}”, folder {label(m.group(2))}."),
    _e(r"Заменила (\d+) раз в самом документе\.", lambda m: f"Replaced {_times(m.group(1))} in the document itself."),
    _e(r"Заменила (\d+) раз в копии «(.+)»\.", lambda m: f"Replaced {_times(m.group(1))} in the copy “{m.group(2)}”."),
    _e(r"Заменила (\d+) раз\.", lambda m: f"Replaced {_times(m.group(1))}."),
    _e(r"«(.+)» в документе не нашлось\.", lambda m: f"“{m.group(1)}” wasn't found in the document."),
    _e(r"«(.+)» в документе нет\.", lambda m: f"“{m.group(1)}” isn't in the document."),
    _e(r"Дописывать умею только в документы Word \(\.docx\)\.", "I can only add text to Word documents (.docx)."),
    _e(r"«(.+)» в столбце «(.+)»: (\d+) из (\d+)\.", lambda m: f"“{m.group(1)}” in the column “{m.group(2)}”: {m.group(3)} of {m.group(4)}."),
    _e(r"Не поняла, какие страницы\.", "I didn't get which pages."),
    _e(r"Сохранила страницы в «(.+)»\.", lambda m: f"Saved the pages to “{m.group(1)}”."),
    _e(r"Сделала PDF: «(.+)»\.", lambda m: f"Made a PDF: “{m.group(1)}”."),
    _e(r"Создала презентацию «(.+)»\.", lambda m: f"Created the presentation “{m.group(1)}”."),
    _e(r"Заменить «(.+?)» на «(.+)» прямо в документе\?", lambda m: f"Replace “{m.group(1)}” with “{m.group(2)}” right in the document?"),
    _e(r"Заменить «(.+?)» на «(.+)» \(в копии документа\)\?", lambda m: f"Replace “{m.group(1)}” with “{m.group(2)}” (in a copy of the document)?"),
    _e(r"Дописать текст прямо в документ\?", "Add the text right into the document?"),
    _e(r"Дописать текст в копию документа\?", "Add the text to a copy of the document?"),
    _e(r"Добавить строку \((.+)\) в саму таблицу\?", lambda m: f"Add the row ({m.group(1)}) to the spreadsheet itself?"),
    _e(r"Добавить строку \((.+)\) в копию таблицы\?", lambda m: f"Add the row ({m.group(1)}) to a copy of the spreadsheet?"),
    # ------------------------------------------------ projects and memory
    _e(r"Запомнила проект (.+?)(?: — (.+?))?\.", lambda m: f"Remembered the project {m.group(1)}" + (f": {m.group(2)}" if m.group(2) else "") + "."),
    _e(r"Папка: (.+)\.", lambda m: f"Folder: {label(m.group(1))}."),
    _e(r"Папку пока не знаю: скажите «папка проекта … — это …» или добавьте в меню «Память»\.",
       "I don't know the folder yet: say “the project folder is …” or add it in the “Memory” window."),
    _e(r"Проекта «(.+)» я не знаю\.", lambda m: f"I don't know the project “{m.group(1)}”."),
    _e(r"Скажите: «запомни, что (.+) — мой проект …»\.", lambda m: f"Say: “remember that {m.group(1)} is my project …”."),
    _e(r"Не знаю, где папка проекта (.+)\.", lambda m: f"I don't know where the folder of the project {m.group(1)} is."),
    _e(r"Открываю проект (.+)\.", lambda m: f"Opening the project {m.group(1)}."),
    _e(r"Я пока ничего не запоминала\.", "I haven't remembered anything yet."),
    _e(r"Помню (\d+): (.+)\.", lambda m: f"I remember {m.group(1)}: {m.group(2).replace('проект ', 'project ')}."),
    _e(r"Сохранённых воспоминаний нет\.", "There are no saved memories."),
    _e(r"Удалила: (.+)\.", lambda m: f"Deleted: {m.group(1)}."),
    _e(r"Забыла проект (.+)\.", lambda m: f"Forgot the project {m.group(1)}."),
    _e(r"Не нашла воспоминания про «(.+)»\.", lambda m: f"I couldn't find a memory about “{m.group(1)}”."),
    _e(r"Удалить последнее воспоминание «(.+)»\?", lambda m: f"Delete the last memory “{m.group(1)}”?"),
    _e(r"Удалить последнее воспоминание\?", "Delete the last memory?"),
    _e(r"Удалить из памяти «(.+)»\?", lambda m: f"Delete “{m.group(1)}” from memory?"),
    _e(r"Запомнила: (.+) — (.+)\.", lambda m: f"Remembered: {m.group(1)}: {m.group(2)}."),
    _e(r"Сохранила память в файл (.+)\.", lambda m: f"Saved the memory to the file {m.group(1)}."),
    _e(r"Я это уже знаю\.", "I already know that."), _e(r"Отметила: (.+)\.", lambda m: f"Marked: {m.group(1)}."),
    _e(r"Заметок про «(.+)» нет\.", lambda m: f"No notes about “{m.group(1)}”."),
    _e(r"Встреч впереди нет\.", "No meetings coming up."), _e(r"Создаю (.+)\.", lambda m: f"Creating {label(m.group(1))}."),
    # ------------------------------------------------ reminders, the day
    _e(r"Подходит несколько: (.+)\.", lambda m: f"Several fit: {_when_list(m.group(1))}."),
    _e(r"Скажите, какое: «отмени напоминание про …»\.", "Say which one: “cancel the reminder about …”."),
    _e(r"За это время напоминания не срабатывали\.", "No reminders went off in that time."),
    _e(r"Сработало напоминаний: (\d+), выполнено: (\d+)\.", lambda m: f"Reminders that went off: {m.group(1)}, done: {m.group(2)}."),
    # the morning brief (briefing.morning)
    _e(r"Доброе утро\.", "Good morning."),
    _e(r"Сегодня в планах: (.+?)(?: и ещё (\d+))?\.",
       lambda m: f"Today's plan: {items(m.group(1))}" + (f", and {m.group(2)} more." if m.group(2) else ".")),
    _e(r"Открытых задач: (\d+), первая — (.+)\.", lambda m: f"Open tasks: {m.group(1)}, the first is {m.group(2)}."),
    _e(r"Одна открытая задача: (.+)\.", lambda m: f"One open task: {m.group(1)}."),
    _e(r"Просрочено напоминаний: (\d+)\.", lambda m: f"Overdue reminders: {m.group(1)}."),
    _e(r"(Сегодня|Завтра|\d{2}\.\d{2}) ничего не запланировано, открытых задач нет\.",
       lambda m: f"{_dayname(m.group(1))}: nothing planned, no open tasks."),
    _e(r"(Сегодня|Завтра|\d{2}\.\d{2}) — (.+)\.", lambda m: f"{_dayname(m.group(1))}: {_briefing(m.group(2))}."),
    _e(r"Итоги дня: (.+)\.", lambda m: f"Today's results: {_briefing(m.group(1))}."),
    _e(r"Google Календарь сейчас недоступен \((.+)\)\.", lambda m: f"Google Calendar isn't available right now ({m.group(1)})."),
    _e(r"Срок получился нулевой, напоминать нечего\.", "That comes to zero, so there's nothing to remind about."),
    _e(r"Когда напомнить\?", "When should I remind you?"), _e(r"Во сколько напомнить\?", "At what time should I remind you?"),
    _e(r"Когда напомнить: «(.+)»\?", lambda m: f"When should I remind you about “{m.group(1)}”?"),
    _e(r"Как называется проект\?", "What's the project called?"), _e(r"Что найти\?", "What should I look for?"),
    _e(r"Не поняла, о чём\.", "I didn't get what about."), _e(r"Не расслышала название\.", "I didn't catch the name."),
    _e(r"Не расслышала\.", "I didn't catch that."),
    _e(r"Не хватило данных от предыдущего шага\.", "The previous step didn't give enough to go on."),
    _e(r"Такого варианта нет\.", "There's no such option."),
    _e(r"Подтвердите: (.+)\?", lambda m: f"Confirm: {m.group(1)}?" if not i18n.has_russian(m.group(1)) else "Confirm: should I do it?"),
    _e(r"Ничего не отправила\.", "I didn't send anything."),
    # ------------------------------------------------ connections (productivity/connectors.py, setup.py)
    _e(r"Этот сервис не настроен\.", "That service isn't set up."),
    _e(r"(.+) отключён\.", lambda m: f"{label(m.group(1))} is switched off." if not i18n.has_russian(label(m.group(1))) else None),
    _e(r"Скажите «включи (.+)», чтобы снова пользоваться\.", lambda m: f"Say “turn on {label(m.group(1))}” to use it again."),
    _e(r"(.+) не подключён\.", lambda m: f"{label(m.group(1))} isn't connected." if not i18n.has_russian(label(m.group(1))) else None),
    _e(r"Подключите аккаунт в меню «Подключения»\.", "Connect the account in the “Connections” window."),
    _e(r"Нужно заново войти в аккаунт для сервиса (.+): меню «Подключения»\.",
       lambda m: f"You need to sign in again for {label(m.group(1))}: the “Connections” window."),
    _e(r"У меня нет разрешения на (.+)\.", lambda m: f"I don't have permission for {label(m.group(1))}."),
    _e(r"Выдайте его в меню «Подключения»\.", "Grant it in the “Connections” window."),
    _e(r"(.+) сейчас не работает(?:: (.+))?\.", lambda m: f"{label(m.group(1))} isn't working right now" + (f": {m.group(2)}" if m.group(2) else "") + "."
       if not i18n.has_russian(label(m.group(1))) else None),
    _e(r"Подключённых сервисов нет\.", "No services are connected."),
    _e(r"Нет соединения с интернетом\.", "There's no internet connection."),
    _e(r"Ollama не отвечает", "Ollama doesn't answer"),
    _e(r"Локальная модель недоступна: пересказать не получится\.", "The local model isn't available: I can't summarise."),
    _e(r"Локальная модель ответила непонятно\.", "The local model gave a strange answer."),
    _e(r"Не знаю такого сервиса\.", "I don't know that service."),
    _e(r"(Включила|Отключила): (.+)\.", lambda m: f"{'Turned on' if m.group(1) == 'Включила' else 'Turned off'}: {_labels(m.group(2))}."),
    _e(r"Аккаунт (.+) подключён: (.+)\.", lambda m: f"The {m.group(1)} account is connected: {_labels(m.group(2))}."),
    _e(r"Аккаунт Google отключён, доступ отозван\.", "The Google account is disconnected and access revoked."),
    _e(r"Аккаунт Google не был подключён\.", "The Google account wasn't connected."),
    # ------------------------------------------------ Yandex Music
    _e(r"Не нашла «(.+)» в Яндекс Музыке\.", lambda m: f"I couldn't find “{m.group(1)}” in Yandex Music."),
    _e(r"Не нашла Мою волну в Яндекс Музыке\.", "I couldn't find My Wave in Yandex Music."),
    _e(r"Приложение Яндекс Музыка не установлено\.", "The Yandex Music app isn't installed."),
    _e(r"Яндекс Музыка не открылась\.", "Yandex Music didn't open."),
    _e(r"Не нашла поиск в Яндекс Музыке\.", "I couldn't find the search in Yandex Music."),
    _e(r"Поле поиска в Яндекс Музыке не появилось\.", "The Yandex Music search box didn't appear."),
    _e(r"Включаю Мою волну\.", "Playing My Wave."),
    _e(r"Включаю лучшие песни\.", "Playing the best songs."), _e(r"Как скажешь\.", "As you say."),
    _e(r"Саундтрека в программе нет: его файлы не установлены\.", "The soundtrack isn't in the program: its files aren't installed."),
    _e(r"Музыки нет\. Добавь папку с музыкой в настройках\.", "There's no music. Add a music folder in the settings."),
    _e(r"Включаю (.+)\.", lambda m: f"Playing {m.group(1)}."),
    # ------------------------------------------------ Google mail
    _e(r"Таких писем не нашла\.", "I didn't find any such emails."),
    _e(r"Нашла (\d+): (.+)\.", lambda m: f"Found {m.group(1)}: {_mails(m.group(2))}."),
    _e(r"Новых писем нет\.", "No new emails."),
    _e(r"Непрочитанных: (\d+)(\+?)\. Последнее (.+)\.", lambda m: f"Unread: {m.group(1)}{m.group(2)}. The latest is {_mails(m.group(3))}."),
    _e(r"Непрочитанных: (\d+)(\+?)\.", lambda m: f"Unread: {m.group(1)}{m.group(2)}."),
    _e(r"Последнее (от .+)\.", lambda m: f"The latest is {_mails(m.group(1))}."),
    _e(r"Не знаю, какое письмо: сначала найдите его\.", "I don't know which email: find it first."),
    _e(r"Письмо (от .+?: «.*?»)\.", lambda m: f"The email {_mails(m.group(1))}."),
    _e(r"Подготовила черновик ответа для (.+)\.", lambda m: f"I've drafted a reply to {m.group(1)}."),
    _e(r"Отправлю только по вашей команде\.", "I'll send it only when you say so."),
    _e(r"Черновик для (.+) готов\.", lambda m: f"The draft to {m.group(1)} is ready."),
    _e(r"Адрес получателя выглядит неправильно\.", "The recipient's address looks wrong."),
    _e(r"Нет черновика для отправки\.", "There's no draft to send."), _e(r"Письмо отправлено\.", "Email sent."),
    _e(r"Отправить письмо на (.+) с темой «(.*)»\?", lambda m: f"Send the email to {m.group(1)} with the subject “{m.group(2)}”?"),
    _e(r"Вложений нет\.", "No attachments."), _e(r"Вложения: (.+)\.", lambda m: f"Attachments: {m.group(1)}."),
    _e(r"Такого вложения нет\.", "There's no such attachment."),
    _e(r"Сохранила вложение «(.+)» в Загрузки\.", lambda m: f"Saved the attachment “{m.group(1)}” to Downloads."),
    # ------------------------------------------------ Google Calendar
    _e(r"В Google Календаре на этот день ничего нет\.", "Nothing in Google Calendar that day."),
    _e(r"В календаре: (.+)\.", lambda m: f"In the calendar: {items(m.group(1))}."),
    _e(r"Событий «(.+)» не нашла\.", lambda m: f"I didn't find any events “{m.group(1)}”."),
    _e(r"Нашла: (.+), (.+ в \d{1,2}:\d{2})\.", lambda m: f"Found: {m.group(1)}, {when(m.group(2))}."),
    _e(r"Добавила в Google Календарь: (.+), (.+ в \d{1,2}:\d{2}), (\d+) мин\.",
       lambda m: f"Added to Google Calendar: {m.group(1)}, {when(m.group(2))}, {m.group(3)} min."),
    _e(r"Пересекается с «(.+)»\.", lambda m: f"It overlaps with “{m.group(1)}”."),
    _e(r"Не знаю, какое событие (?:изменить|отменить)\.", "I don't know which event."),
    _e(r"Изменила событие «(.+)»: (.+)\.", lambda m: f"Changed the event “{m.group(1)}”: {when(m.group(2))}."),
    _e(r"Событие удалено из календаря\.", "The event was deleted from the calendar."),
    _e(r"(Изменить|Удалить) «(.+?)»(?: на (.+ в \d{1,2}:\d{2}))?\?",
       lambda m: (f"Change “{m.group(2)}”" + (f" to {when(m.group(3))}" if m.group(3) else "") + "?") if m.group(1) == "Изменить"
       else (f"Delete “{m.group(2)}”" + (f" ({when(m.group(3))})" if m.group(3) else "") + "?")),
    _e(r"На сегодня рабочее время уже закончилось\.", "Working hours are already over for today."),
    _e(r"Свободного времени нет\.", "There's no free time."),
    _e(r"Свободно (.+)\.", lambda m: "Free " + ", ".join(
        re.sub(r"с (\d{1,2}:\d{2}) до (\d{1,2}:\d{2})", lambda t: f"from {clk(t.group(1))} to {clk(t.group(2))}", p)
        for p in m.group(1).split(", ")) + "."),
    # ------------------------------------------------ Google Drive, Docs, Sheets
    _e(r"На Google Диске не нашла «(.+)»\.", lambda m: f"I didn't find “{m.group(1)}” on Google Drive."),
    _e(r"На Google Диске нашла (\d+): (.+)\.", lambda m: f"Found {m.group(1)} on Google Drive: {m.group(2).replace(', изменён ', ', changed ')}."),
    _e(r"На Google Диске файлов нет\.", "There are no files on Google Drive."),
    _e(r"Последний изменённый файл: (.+)\.", lambda m: f"The last changed file: {m.group(1)}."),
    _e(r"Не знаю, (?:какой файл (?:открыть|скачать|переименовать|удалить)|о каком файле)\.", "I don't know which file."),
    _e(r"Скачала «(.+)» в Загрузки\.", lambda m: f"Downloaded “{m.group(1)}” to Downloads."),
    _e(r"Загрузила «(.+)» на Google Диск\.", lambda m: f"Uploaded “{m.group(1)}” to Google Drive."),
    _e(r"Создала папку «(.+)» на Google Диске\.", lambda m: f"Created the folder “{m.group(1)}” on Google Drive."),
    _e(r"Не нашла файл или папку назначения\.", "I couldn't find the file or the target folder."),
    _e(r"Переместила в папку «(.+)»\.", lambda m: f"Moved to the folder “{m.group(1)}”."),
    _e(r"«(.+)» перемещён в корзину Google Диска\.", lambda m: f"“{m.group(1)}” was moved to the Google Drive trash."),
    _e(r"(.+), изменён (\d{4}-\d{2}-\d{2})\.", lambda m: f"{m.group(1)}, changed {m.group(2)}."),
    _e(r"Загрузить «(.+)» на Google Диск\?", lambda m: f"Upload “{m.group(1)}” to Google Drive?"),
    _e(r"Переместить «(.+?)» в папку «(.+)»\?", lambda m: f"Move “{m.group(1)}” to the folder “{m.group(2)}”?"),
    _e(r"Удалить «(.+)» в корзину Google Диска\?", lambda m: f"Move “{m.group(1)}” to the Google Drive trash?"),
    _e(r"Не знаю, (?:какой документ|в какой документ дописать|в какой документ|в каком документе заменить|в каком документе искать)\.",
       "I don't know which document."),
    _e(r"Создала документ Google «(.+)»\.", lambda m: f"Created the Google document “{m.group(1)}”."),
    _e(r"Дописала в документ Google\.", "Added to the Google document."),
    _e(r"Добавила заголовок «(.+)»\.", lambda m: f"Added the heading “{m.group(1)}”."),
    _e(r"Нашла (\d+) раз\.", lambda m: f"Found {_times(m.group(1))}."), _e(r"Первое: (.+)", lambda m: f"The first: {m.group(1).replace('строка ', 'row ')}"),
    _e(r"Сохранила «(.+)» в Загрузки\.", lambda m: f"Saved “{m.group(1)}” to Downloads."),
    _e(r"Дописать текст в документ Google\?", "Add the text to the Google document?"),
    _e(r"Добавить заголовок «(.+)»\?", lambda m: f"Add the heading “{m.group(1)}”?"),
    _e(r"Заменить «(.+?)» на «(.+)» в документе Google\?", lambda m: f"Replace “{m.group(1)}” with “{m.group(2)}” in the Google document?"),
    _e(r"Не знаю, (?:какая таблица|в какую таблицу)\.", "I don't know which spreadsheet."),
    _e(r"Таблица «(.+)», листы: (.+)\.", lambda m: f"The spreadsheet “{m.group(1)}”, sheets: {m.group(2)}."),
    _e(r"В этом диапазоне пусто\.", "That range is empty."),
    _e(r"Обновила ячеек: (\d+)\.", lambda m: f"Cells updated: {m.group(1)}."),
    _e(r"Добавила строку(?: \((.+)\))?\.", lambda m: "Added a row" + (f" ({m.group(1)})" if m.group(1) else "") + "."),
    _e(r"Добавила лист «(.+)»\.", lambda m: f"Added the sheet “{m.group(1)}”."),
    _e(r"Таблица пустая\.", "The spreadsheet is empty."), _e(r"Столбца «(.+)» нет\.", lambda m: f"There's no column “{m.group(1)}”."),
    _e(r"«(.+)» в таблице нет\.", lambda m: f"“{m.group(1)}” isn't in the spreadsheet."),
    _e(r"Нашла (\d+)\.", lambda m: f"Found {m.group(1)}."),
    _e(r"Изменить ячейки (.+) на (.+)\?", lambda m: f"Change the cells {m.group(1)} to {m.group(2)}?"),
    _e(r"Добавить строку \((.+)\) в таблицу Google\?", lambda m: f"Add the row ({m.group(1)}) to the Google spreadsheet?"),
    _e(r"Добавить лист «(.+)»\?", lambda m: f"Add the sheet “{m.group(1)}”?"),
    # ------------------------------------------------ the assistant's own small ones
    _e(r"Хорошо, (громче|тише)\.", lambda m: "Okay, louder." if m.group(1) == "громче" else "Okay, quieter."),
    _e(r"Синтезатор «(.+)» не поддерживается\.", lambda m: f"The synthesizer “{m.group(1)}” isn't supported."),
    _e(r"Есть Piper, RVC и XTTS\.", "There's Piper, RVC and XTTS."),
    _e(r"Распознавание «(.+)» не поддерживается\.", lambda m: f"The recogniser “{m.group(1)}” isn't supported."),
    _e(r"Не найдена модель XTTS-v2 \(models/xtts/model\.pth\)\.", "The XTTS-v2 model wasn't found (models/xtts/model.pth)."),
    # ------------------------------------------------ Google pages in the browser
    _e(r"Открываю новую встречу в Google Meet\.", "Opening a new Google Meet."),
    _e(r"Открыла новое событие в календаре Google на (\d{1,2}:\d{2})\.",
       lambda m: f"I opened a new Google Calendar event for {clk(m.group(1))}."),
    _e(r"Проверь и нажми «Сохранить»\.", "Check it and press “Save”."),
    _e(r"Открыла черновик письма\.", "I opened a draft email."), _e(r"Отправишь сам\.", "You send it yourself."),
)


def _file_question(m: re.Match[str]) -> str:
    verb, name, where = m.group(1), m.group(2), m.group(3)
    if verb == "Удалить в корзину":
        return f"Move “{name}” to the Recycle Bin?"
    if verb == "Удалить":
        return f"Delete “{name}”?"
    english = "Rename" if verb == "Переименовать" else "Move"
    return f"{english} “{name}”" + (f" to “{where}”" if where else "") + "?"


def _times(n: str) -> str:
    n = n.strip()
    return "once" if n == "1" else "twice" if n == "2" else f"{n} times"


def _dayname(text: str) -> str:
    t = text.strip()
    if t in ("Сегодня", "Завтра"):
        return {"Сегодня": "Today", "Завтра": "Tomorrow"}[t]
    m = re.fullmatch(r"(\d{2})\.(\d{2})", t)
    return f"{_MONTHS_EN[int(m.group(2)) - 1]} {int(m.group(1))}" if m else t


def _briefing(text: str) -> str:
    """The parts of the day's summary: "напоминания: в 9:00 x", "открытые задачи (2): a, b", "просрочено: 1"..."""
    out = []
    for part in text.split("; "):
        p = part.strip()
        p = re.sub(r"в (\d{1,2}:\d{2}) ", lambda t: f"at {clk(t.group(1))} ", p)
        p = re.sub(r"^встречи: ", "meetings: ", p)
        p = re.sub(r"^напоминания: ", "reminders: ", p)
        p = re.sub(r"^открытые задачи \((\d+)\): ", lambda t: f"open tasks ({t.group(1)}): ", p)
        p = re.sub(r"^просрочено: ", "overdue: ", p)
        p = re.sub(r"^выполнено: ", "done: ", p)
        p = re.sub(r"^осталось задач: ", "tasks left: ", p)
        p = re.sub(r"^завтра: ", "tomorrow: ", p)
        out.append(title(p) if p.startswith(("встреча", "созвон")) else p)
    return "; ".join(out)


def _when_list(text: str) -> str:
    """"завтра в 9:00 — купить хлеб; 5 декабря в 10:00 — x" -> "tomorrow at 9:00 AM: купить хлеб; ..."."""
    out = []
    for part in text.split("; "):
        m = re.fullmatch(r"(.+?) — (.+)", part.strip())
        out.append(f"{when(m.group(1))}: {m.group(2)}" if m else part)
    return "; ".join(out)


def _labels(text: str) -> str:
    return ", ".join(label(p) for p in text.split(", ")).replace("ни одного сервиса", "no services")


def _mails(text: str) -> str:
    """"от Anna, 5 декабря в 10:00: «Отчёт»" -> "from Anna, December 5 at 10:00 AM: “Отчёт”"."""
    def one(m: re.Match[str]) -> str:
        date = f", {when(m.group(2))}" if m.group(2) else ""
        subject = "no subject" if m.group(3) == "без темы" else m.group(3)
        return f"from {m.group(1)}{date}: “{subject}”"
    return re.sub(r"от (.+?)(?:, (\d{1,2} [а-я]+ в \d{1,2}:\d{2}))?: «(.*?)»", one, text)


_DRONE_NAMES = {"Узи": "Uzi", "Нори": "Nori"}


def _drone(name: str) -> str:
    return _DRONE_NAMES.get(name.strip(), name.strip())


def _mic(name: str) -> str:
    return {"по умолчанию": "the default", "микрофон по умолчанию": "the default microphone"}.get(name.strip(), name.strip())


def translate_sentence(sentence: str) -> str | None:
    """The English for one of her Russian sentences; None when it is not in the catalog."""
    s = sentence.strip()
    for pattern, english in CATALOG:
        m = pattern.fullmatch(s)
        if m:
            text = english if isinstance(english, str) else english(m)
            if text is not None:  # an entry may decline ("Секундомер не запущен." is not a program that isn't running)
                return text
    return None

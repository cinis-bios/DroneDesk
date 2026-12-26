"""The list of what can be said: tray -> "Что она умеет…". Nobody remembers a voice interface's commands."""

from __future__ import annotations




COMMANDS = (
    ("Программы и сайты", "открой ютуб · запусти браузер · закрой дискорд · открой папку загрузок"),
    ("Музыка и видео", "поставь на паузу · продолжи · следующий трек · включи imagine dragons · поставь на 3:14 · что сейчас играет · что это была за песня · включи что-нибудь спокойное"),
    ("Звук и экран", "убавь громкость · громкость на 50 · выключи звук · убавь яркость · говори тише"),
    ("Таймеры", "поставь таймер на 5 минут · напомни через час позвонить маме · будильник на 7:30 · сколько осталось · отмени таймер · запусти секундомер"),
    ("Фокус", "фокус на 50 минут · сколько осталось фокуса · выключи фокус"),
    ("Расписание", "добавь встречу завтра в 15:00 с Петей · что у меня завтра · когда следующая встреча · отмени встречу · каждый день в 9:00 напоминай пить таблетки"),
    ("Файлы", "найди презентацию с прошлой недели про дроны · покажи в папке · найди последний pdf в загрузках"),
    ("Заметки и задачи", "запиши заметку купить молоко · прочитай заметки · добавь задачу написать отчёт · какие у меня задачи · задача отчёт выполнена"),
    ("Память", "запомни, что я люблю кофе · что ты обо мне знаешь · забудь про кофе · забудь это · забудь наш разговор"),
    ("Word и Excel", "создай документ отчёт · допиши в документ … · прочитай документ · создай таблицу расходы · добавь в таблицу строку хлеб и 50"),
    ("Google", "создай гугл документ · новая гугл таблица · открой гугл диск · найди на гугл диске отчёт · напиши письмо на тему отпуск · добавь встречу завтра в 15:00 в гугл календарь"),
    ("Правка и окна", "сохрани · скопируй · вставь · выдели всё · напечатай … · сверни окно · перенеси окно на другой экран · закрепи окно поверх всех · прочитай буфер обмена · перескажи что я скопировал · переведи что я скопировал"),
    ("Экран", "что на экране · покажи кнопку сохранить · нажми кнопку сохранить · напечатай привет в поле поиск · Esc два раза — стоп"),
    ("Компьютер", "сделай скриншот · который час · сколько заряда · что грузит компьютер · заблокируй компьютер · выключи компьютер (спросит «да»)"),
    ("Счёт", "сколько будет двенадцать умножить на семь · посчитай пятнадцать процентов от двух тысяч"),
    ("Сама она", "повтори · тихий режим · говори вслух · переключись на Ви · спи · стоп · проверка: кто ты, кто лучше, расскажи секрет, спой"),
    ("Разговор", "всё остальное идёт к локальной нейросети, если Ollama запущена: расскажи, что такое чёрная дыра"),
)


COMMANDS_EN = (
    ("Programs and sites", "open YouTube · launch the browser · close Discord · open the downloads folder"),
    ("Music and video", "pause · resume · next track · play imagine dragons · go to 3:14 · rewind 10 seconds · what's playing · what was that song · play something calm"),
    ("Sound and screen", "turn the volume down · set the volume to 50 · mute · make the screen darker · speak quieter"),
    ("Timers", "set a timer for 5 minutes · remind me in an hour to call mom · set an alarm for 7:30 am · how much time is left · "
               "cancel the timer · start the stopwatch"),
    ("Focus", "focus for 50 minutes · how much focus time is left · stop focus"),
    ("Schedule", "add a meeting tomorrow at 3 pm with Pete · what do I have tomorrow · when is my next meeting · "
                 "every day at 9 am remind me to take pills"),
    ("Files", "find the presentation from last week about drones · show it in the folder"),
    ("Notes and tasks", "take a note buy milk · read my notes · add a task write the report · what are my tasks · task report done"),
    ("Memory", "remember that I love coffee · my name is … · what do you know about me · forget about coffee · "
               "forget that · forget our conversation"),
    ("Word and Excel", "create a document called report · read the document · create a spreadsheet called expenses"),
    ("Google", "new google doc · new google sheet · open google drive"),
    ("Editing and windows", "save · copy · paste · select all · type … · minimize the window · "
                            "move the window to the other screen · pin the window on top · read the clipboard · "
                            "summarize what I copied · translate what I copied"),
    ("Screen", "what's on the screen · show me the save button · click the save button · type hello in the search field · Esc twice — stop"),
    ("Computer", "take a screenshot · what time is it · how much battery is left · what's slowing down my computer · "
                 "lock the computer · shut down the computer (asks “yes”)"),
    ("Sums", "what is twelve times seven · what's 15 percent of 2000 · what is five squared"),
    ("Herself", "repeat that · quiet mode · speak out loud · switch to V · go to sleep · stop · "
                "are you real, who is the best, tell me a secret, sing a song"),
    ("Conversation", "everything else goes to the local language model, if Ollama is running: tell me what a black hole is"),
)

"""The list of what can be said: tray -> "Что она умеет…". Nobody remembers a voice interface's commands."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QScrollArea, QVBoxLayout, QFrame

from .. import i18n
from ..i18n import T
from .dialogs import style

COMMANDS = (
    ("Программы и сайты", "открой ютуб · запусти браузер · закрой дискорд · открой папку загрузок"),
    ("Музыка и видео", "поставь на паузу · продолжи · следующий трек · включи imagine dragons · поставь на 3:14 · что сейчас играет"),
    ("Звук и экран", "убавь громкость · громкость на 50 · выключи звук · убавь яркость · говори тише"),
    ("Таймеры", "поставь таймер на 5 минут · напомни через час позвонить маме · будильник на 7:30 · сколько осталось · отмени таймер · запусти секундомер"),
    ("Расписание", "добавь встречу завтра в 15:00 с Петей · что у меня завтра · когда следующая встреча · отмени встречу · каждый день в 9:00 напоминай пить таблетки"),
    ("Заметки и задачи", "запиши заметку купить молоко · прочитай заметки · добавь задачу написать отчёт · какие у меня задачи · задача отчёт выполнена"),
    ("Память", "запомни, что я люблю кофе · что ты обо мне знаешь · забудь про кофе · забудь наш разговор"),
    ("Word и Excel", "создай документ отчёт · допиши в документ … · прочитай документ · создай таблицу расходы · добавь в таблицу строку хлеб и 50"),
    ("Google", "создай гугл документ · новая гугл таблица · открой гугл диск · найди на гугл диске отчёт · напиши письмо на тему отпуск · добавь встречу завтра в 15:00 в гугл календарь"),
    ("Правка и окна", "сохрани · скопируй · вставь · выдели всё · напечатай … · сверни окно · перенеси окно на другой экран · закрепи окно поверх всех · прочитай буфер обмена"),
    ("Компьютер", "сделай скриншот · который час · сколько заряда · что грузит компьютер · заблокируй компьютер · выключи компьютер (спросит «да»)"),
    ("Счёт", "сколько будет двенадцать умножить на семь · посчитай пятнадцать процентов от двух тысяч"),
    ("Сама она", "повтори · тихий режим · говори вслух · переключись на Ви · спи · стоп · проверка: кто ты, кто лучше, расскажи секрет, спой"),
    ("Разговор", "всё остальное идёт к локальной нейросети, если Ollama запущена: расскажи, что такое чёрная дыра"),
)


COMMANDS_EN = (
    ("Programs and sites", "open YouTube · launch the browser · close Discord · open the downloads folder"),
    ("Music and video", "pause · resume · next track · play imagine dragons · go to 3:14 · rewind 10 seconds · what's playing"),
    ("Sound and screen", "turn the volume down · set the volume to 50 · mute · make the screen darker · speak quieter"),
    ("Timers", "set a timer for 5 minutes · remind me in an hour to call mom · set an alarm for 7:30 am · how much time is left · "
               "cancel the timer · start the stopwatch"),
    ("Schedule", "add a meeting tomorrow at 3 pm with Pete · what do I have tomorrow · when is my next meeting · "
                 "every day at 9 am remind me to take pills"),
    ("Notes and tasks", "take a note buy milk · read my notes · add a task write the report · what are my tasks · task report done"),
    ("Memory", "remember that I love coffee · my name is … · what do you know about me · forget about coffee · "
               "forget our conversation"),
    ("Word and Excel", "create a document called report · read the document · create a spreadsheet called expenses"),
    ("Google", "new google doc · new google sheet · open google drive"),
    ("Editing and windows", "save · copy · paste · select all · type … · minimize the window · "
                            "move the window to the other screen · pin the window on top · read the clipboard"),
    ("Computer", "take a screenshot · what time is it · how much battery is left · what's slowing down my computer · "
                 "lock the computer · shut down the computer (asks “yes”)"),
    ("Sums", "what is twelve times seven · what's 15 percent of 2000 · what is five squared"),
    ("Herself", "repeat that · quiet mode · speak out loud · switch to V · go to sleep · stop · "
                "are you real, who is the best, tell me a secret, sing a song"),
    ("Conversation", "everything else goes to the local language model, if Ollama is running: tell me what a black hole is"),
)


class HelpDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Что она умеет", "What she can do"))
        self.setStyleSheet(style())
        self.resize(640, 560)
        layout = QVBoxLayout(self)
        rows = "".join(f'<p style="margin:0 0 8px 0"><b>{escape(title)}</b><br><span style="color:#cfc6ea">{escape(said)}</span></p>'
                       for title, said in (COMMANDS_EN if i18n.en() else COMMANDS))
        text = QLabel(rows)
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(text)
        layout.addWidget(scroll)
        close = QPushButton(T("Закрыть", "Close"))
        close.clicked.connect(self.accept)
        layout.addWidget(close)

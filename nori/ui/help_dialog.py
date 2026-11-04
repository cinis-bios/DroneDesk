"""The list of what can be said: tray -> "Что она умеет…". Nobody remembers a voice interface's commands."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QScrollArea, QVBoxLayout, QFrame

from .dialogs import STYLE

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


class HelpDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Что она умеет")
        self.setStyleSheet(STYLE)
        self.resize(640, 560)
        layout = QVBoxLayout(self)
        rows = "".join(f'<p style="margin:0 0 8px 0"><b>{escape(title)}</b><br><span style="color:#cfc6ea">{escape(said)}</span></p>'
                       for title, said in COMMANDS)
        text = QLabel(rows)
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(text)
        layout.addWidget(scroll)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        layout.addWidget(close)

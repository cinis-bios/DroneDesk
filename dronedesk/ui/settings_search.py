"""The settings search answers a complaint as well as a name (docs/IDEAS_PLAN.md item 17).

"Голос слишком тихий" or "she talks too fast" is not the name of any setting, so the plain search finds nothing. When the
words typed match no setting, this small table, written by hand in Russian and English, says which setting they mean:
its search words (as in the settings window, in the language shown now). Nothing is sent anywhere, no model is asked.
"""

from __future__ import annotations

import re

from ..i18n import T

# (what people type: one pattern for both languages, (the words of the setting in Russian, in English)). The first that
# matches wins, so the narrow ones come before the broad ones. The words must stay a part of that row's search words in
# dialogs.py: tests/test_settings_answers.py opens the window in both languages and checks each one still finds a row.
ANSWERS: list[tuple[str, tuple[str, str]]] = [
    # music, before the voice: "музыка заглушает её", "music is too loud when she talks"
    (r"музык\w*.*(?:заглуша|мешает|громк|не\s+слышн|перекрыва)|(?:заглуша|перекрыва)\w*.*музык"
     r"|music.*(?:drowns?|too\s+loud|louder|can'?t\s+hear|over\s+her)", ("приглушать музыку", "lower the music")),
    # her voice: too quiet, too loud
    (r"(?:голос|говорит|е[её]\s+не\s+слышн|плохо\s+слышн|не\s+слышно\s+е[её]).*(?:тих|громк|не\s+слышн)"
     r"|(?:тих|громк)\w*\s+(?:голос|говорит)|(?:слишком|очень)\s+(?:тих|громк)\w*|сделай\s+(?:громче|тише)|^(?:громче|тише)$"
     r"|не\s+слышно\s+е[её]|е[её]\s+не\s+слышно"
     r"|(?:voice|she|her|speaks?|talks?).*(?:quiet|loud|soft|can'?t\s+hear)|(?:too|very)\s+(?:quiet|loud|soft)"
     r"|can'?t\s+hear\s+her|^(?:louder|quieter|softer)$|volume", ("громкость голоса", "voice volume")),
    # her speech speed
    (r"(?:говорит|речь|тараторит|голос)\w*.*(?:быстр|медленн)|(?:быстр|медленн)\w*\s+говорит|тараторит"
     r"|(?:talks?|speaks?|speech|voice).*(?:fast|slow|quick)|(?:too\s+)?(?:fast|slow)\s+(?:talk|speech|speak)",
     ("скорость речи", "speech speed")),
    # she cuts the user off / does not wait for the end of a long command
    (r"обрыва\w*|не\s+дослушива\w*|перебива\w*|не\s+да[её]т\s+договорить|длинн\w*\s+команд"
     r"|cuts?\s+me\s+off|interrupts?|stops?\s+listening|long\s+commands?|doesn'?t\s+let\s+me\s+finish",
     ("длина команды", "command length")),
    # she does not answer to her name
    (r"(?:не\s+)?(?:откликается|отзывается|реагирует)\s+на\s+(?:имя|е[её]\s+имя)|не\s+узна[её]т\s+имя|по\s+имени\s+не"
     r"|(?:doesn'?t|does\s+not|won'?t)\s+(?:answer|respond|react)\s+to\s+(?:her\s+)?name|wake\s*word|her\s+name\s+doesn'?t",
     ("свои варианты имени", "your own forms of the name")),
    # noise wakes her / she does not hear the user
    (r"реагирует\s+на\s+(?:шум|звук|телевизор|музыку|видео)|(?:шум|телевизор)\w*.*(?:будит|включает|мешает)"
     r"|не\s+слышит\s+меня|плохо\s+слышит|не\s+распознает|не\s+понимает\s+(?:меня|что\s+я\s+говорю)|не\s+реагирует"
     r"|(?:responds?|reacts?)\s+to\s+(?:noise|sounds?|the\s+tv|music|videos?)|noise|(?:doesn'?t|does\s+not|can'?t)\s+hear\s+me"
     r"|(?:doesn'?t|does\s+not)\s+(?:understand|recogni[sz]e)\s+me|(?:doesn'?t|does\s+not)\s+(?:respond|react)",
     ("чувствительность", "sensitivity")),
    # which microphone
    (r"микрофон|не\s+тот\s+микрофон|наушник|гарнитур|\bmic\b|microphone|headset|headphones?", ("микрофон устройство", "microphone input device")),
    # she talks too much by herself
    (r"(?:много|слишком|постоянно|часто)\s+(?:болтает|говорит|разговаривает)|болтает|надоел\w*|сама\s+по\s+себе\s+говорит"
     r"|говорит\s+сама|отвлекает|замолч\w*|чтобы\s+молчала"
     r"|talks?\s+too\s+much|too\s+chatty|chatty|annoying|by\s+herself|keeps\s+talking|shut\s+up|be\s+quiet|stop\s+talking",
     ("реплики от себя", "her own remarks")),
    # the night
    (r"ночь\w*|ночью|спать\s+мешает|по\s+ночам|at\s+night|night|while\s+i\s+sleep", ("ночью говорить меньше", "say less at night")),
    # slow, heavy, memory
    (r"тормоз\w*|лага\w*|подвиса\w*|зависа\w*|памят\w*\s+(?:много|ест|занимает)|(?:много|ест|занимает)\s+памят\w*|оперативк\w*"
     r"|медленно\s+работает|грузит\s+(?:пк|компьютер|процессор)|нагрузк\w*"
     r"|\blags?\b|laggy|sluggish|freez\w*|too\s+much\s+(?:memory|ram)|(?:memory|ram)\s+usage|uses?\s+(?:a\s+lot\s+of\s+)?(?:memory|ram)"
     r"|slows?\s+(?:down\s+)?(?:my\s+)?(?:pc|computer)|\bcpu\b|performance", ("производительность", "performance")),
    # battery
    (r"батаре\w*|заряд\w*|садится|аккумулятор\w*|battery|drains?|charge", ("экономить заряд", "save battery")),
    # starting with Windows
    (r"(?:запуска|включа|открыва)\w*\s+(?:сама|сам)|при\s+(?:включении|запуске)|после\s+(?:включения|перезагрузки)"
     r"|вместе\s+с\s+windows|автозапуск|автозагрузк"
     r"|starts?\s+(?:by\s+itself|on\s+(?:its\s+)?own|with\s+windows|at\s+boot)|on\s+(?:boot|startup)|autostart|launch\s+at",
     ("запускать вместе с windows", "start with windows")),
    # size of the avatar or the player
    (r"(?:аватар|она|плеер)\w*.*(?:больш|маленьк|мелк|огромн|крупн)|(?:больш|маленьк|мелк|огромн)\w*\s+(?:аватар|плеер)"
     r"|(?:avatar|she|player).*(?:too\s+)?(?:big|small|tiny|huge|large)|(?:bigger|smaller)\s+(?:avatar|player)",
     ("размер больше меньше", "size bigger smaller")),
    # moving too much
    (r"мельтеш\w*|д[её]рга\w*|слишком\s+(?:много\s+)?(?:двигается|анимац\w*)|анимаци\w*"
     r"|(?:moves?|moving)\s+too\s+much|too\s+much\s+(?:motion|animation)|distracting\s+motion|animations?",
     ("анимация", "animation")),
    # the player
    (r"плеер\w*.*(?:мешает|закрывает|лишн)|убрать\s+плеер|скрыть\s+плеер|player.*(?:in\s+the\s+way|covers?|annoying)"
     r"|hide\s+the\s+player|remove\s+the\s+player", ("показывать плеер", "show the player")),
    # her language
    (r"по[\s-]?(?:английски|русски)|английск\w*|русск\w*|english|russian|speak\s+english", ("язык", "language")),
    # 12/24-hour clock
    (r"(?:12|24)[\s-]?час\w*|am\s*/\s*pm|(?:12|24)[\s-]?hour|\bam\b|\bpm\b", ("формат времени", "clock")),
]

_COMPILED = [(re.compile(pattern), words) for pattern, words in ANSWERS]


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower().replace("ё", "е"))


def answer(text: str) -> str | None:
    """The search words of the setting meant by these typed words (in the language shown now), or None."""
    typed = normal(text)
    if len(typed) < 3:
        return None
    for pattern, (ru, en) in _COMPILED:
        if pattern.search(typed):
            return normal(T(ru, en))
    return None

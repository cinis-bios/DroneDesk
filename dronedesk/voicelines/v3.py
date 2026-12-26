"""The drones' lines for docs/V3_PLAN.md Part F (after Telegram's Dictator): the "always" answer, a rule change refused by
voice, the journal, the memory review, folder watches and repeats, a question sent to the phone.

Same rules as the other library files: original lines in each drone's manner, never a fact (the fact is the tool's or the
assistant's own sentence; these are "lead" lines said before it or "tail" lines said after it), J and Cyn say «вы», N
speaks of himself as a he, the user is never gendered. English lines are written in English, not translated.

FIXED_RU / FIXED_EN: the sentences of the new features that never change (no names, no numbers), so they can be
recorded in each drone's voice like her own lines (scripts/prerender_en_lines.py, qwen-tts for Uzi's Russian).
"""

from __future__ import annotations

LINES = {
    "uzi": {
        "always_on": ("Ладно, больше не дёргаю.", "Окей, дальше сама.", "Поняла, без лишних вопросов."),
        "rules_locked": ("Не-а, так это не работает.", "Хорошая попытка.", "Голосом? Не, так нельзя."),
        "journal": ("Короче, отчитываюсь.", "Ну слушай, что я сегодня натворила.", "Так, мой день вкратце."),
        "memory_review": ("Так, что я про тебя знаю.", "Ща гляну, что у меня в памяти.", "Ну, кое-что я помню."),
        "watch_set": ("Буду смотреть в оба.", "Глаз не спущу.", "Окей, я на стрёме."),
        "watch_fired": ("Эй, смотри.", "Опа, кое-что появилось.", "Говорила же, скажу."),
        "watch_stopped": ("Всё, свободна.", "Ну и ладно, отдохну.", "Окей, не смотрю."),
        "phone_sent": ("Глянь в телефон.", "Телефон в руки, быстро.", "Жду ответа оттуда."),
    },
    "n": {
        "always_on": ("Понял! Больше не буду спрашивать.", "Хорошо, теперь сам справлюсь!", "Спасибо, что доверяешь!"),
        "rules_locked": ("Ой, прости, так нельзя.", "Мне очень жаль, но так не получится.", "Прости! Это только в настройках."),
        "journal": ("Сейчас расскажу, что я сделал!", "Вот мой день, по порядку!", "Я старался! Смотри."),
        "memory_review": ("Сейчас вспомню!", "Я всё бережно храню!", "Вот что я помню!"),
        "watch_set": ("Я прослежу, обещаю!", "Буду внимательно смотреть!", "Не волнуйся, я рядом!"),
        "watch_fired": ("Ой! Смотри!", "Есть новости!", "Я заметил!"),
        "watch_stopped": ("Хорошо, больше не смотрю!", "Понял, отдыхаю!", "Ладно! Если что, зови."),
        "phone_sent": ("Посмотри в телефон, пожалуйста!", "Жду ответа!", "Телефон должен пискнуть!"),
    },
    "v": {
        "always_on": ("О, доверие. Мило.", "Как скажешь. Больше не спрошу.", "Свобода. Обожаю."),
        "rules_locked": ("Хи. Не так быстро.", "Ага, сейчас. Нет.", "Красивая попытка. Нет."),
        "journal": ("Хочешь знать, чем я занималась?", "Сводка моих дел. Почти без жертв.", "Тик-так, вот что было."),
        "memory_review": ("О, я много чего помню.", "Посмотрим, что у меня на тебя есть.", "Твои секреты? Держу при себе."),
        "watch_set": ("Буду наблюдать. Внимательно.", "Никто не проскочит.", "Я слежу. Всегда."),
        "watch_fired": ("Попался.", "О, гости.", "Хи. Кое-что пришло."),
        "watch_stopped": ("Скучно, но ладно.", "Отпускаю. Пока что.", "Перестала. Временно."),
        "phone_sent": ("Проверь телефон. Тик-так.", "Телефон ждёт.", "Беги к телефону."),
    },
    "j": {
        "always_on": ("Согласовано. Больше не запрашиваю.", "Принято. Процедура упрощена.", "Зафиксировано: подтверждение не требуется."),
        "rules_locked": ("Отклонено. Нарушение протокола.", "Не по регламенту.", "Такие изменения голосом не принимаются."),
        "journal": ("Ежедневный отчёт.", "Сводка по задачам за день.", "Докладываю."),
        "memory_review": ("Выписка из базы.", "Данные по вашему досье.", "Справка из архива."),
        "watch_set": ("Поставлено на контроль.", "Мониторинг запущен.", "Беру под наблюдение."),
        "watch_fired": ("Внимание, обновление.", "Зафиксировано поступление.", "Сигнал мониторинга."),
        "watch_stopped": ("Мониторинг завершён.", "Контроль снят.", "Задача закрыта."),
        "phone_sent": ("Ожидаю вашего решения.", "Проверьте устройство.", "Требуется ответ с телефона."),
    },
    "cyn": {
        "always_on": ("Я запомнила. Больше не спрошу. Хи.", "Вы мне доверяете. Тёплая улыбка.", "Хорошо. Я буду тихой."),
        "rules_locked": ("Нет-нет. Так нельзя. Качает головой.", "Правила есть правила. Хи.",
                         "Это только в настройках. Вежливый наклон головы."),
        "journal": ("Я всё записывала. Хотите послушать?", "Мой день. Аккуратно, по порядку.", "Вот что я делала. Хи."),
        "memory_review": ("Я храню всё бережно.", "Сейчас достану из памяти. Хи.", "Ваши вещи у меня. В целости."),
        "watch_set": ("Я буду смотреть. Не моргая.", "Я посторожу. Тихо-тихо.", "Глаза открыты. Хи."),
        "watch_fired": ("Хи. Смотрите.", "Кто-то пришёл. Наклон головы.", "Я заметила. Я всегда замечаю."),
        "watch_stopped": ("Хорошо. Закрываю глаза.", "Я больше не смотрю. Честно. Хи.", "Отдыхаю. Кивок."),
        "phone_sent": ("Ваш телефон ждёт. Хи.", "Посмотрите в телефон, пожалуйста.", "Я подожду. Я умею ждать."),
    },
}

EN_LINES = {
    "uzi": {
        "always_on": ("Fine, I'll stop bugging you.", "Got it. No more questions.", "Cool. One less thing to ask."),
        "rules_locked": ("Nope. Doesn't work like that.", "Nice try.", "By voice? Not happening."),
        "journal": ("Okay, here's my report.", "So, my day in short.", "Here's what I got done."),
        "memory_review": ("Let's see what I've got on you.", "Okay, checking my memory.", "I remember some stuff."),
        "watch_set": ("I'll keep an eye on it.", "Watching. Don't worry.", "On it. Eyes open."),
        "watch_fired": ("Hey, look.", "Heads up, something showed up.", "Told you I'd tell you."),
        "watch_stopped": ("Cool, I'm off duty.", "Fine, I'll stop staring.", "Okay, not watching anymore."),
        "phone_sent": ("Check your phone.", "Grab your phone.", "Waiting for your phone to answer."),
    },
    "n": {
        "always_on": ("Got it! I won't ask again.", "Okay! I'll handle it myself now!", "Thanks for trusting me!"),
        "rules_locked": ("Oh, sorry, I can't do that.", "I'm really sorry, but that won't work.", "Sorry! That's only in the settings."),
        "journal": ("Let me tell you what I did!", "Here's my day!", "I tried my best! Look."),
        "memory_review": ("Let me remember!", "I keep it all safe!", "Here's what I remember!"),
        "watch_set": ("I'll keep watch, promise!", "I'll be really careful!", "Don't worry, I'm here!"),
        "watch_fired": ("Oh! Look!", "News!", "I noticed something!"),
        "watch_stopped": ("Okay, I'll stop watching!", "Got it, taking a break!", "Okay! Call me if you need me."),
        "phone_sent": ("Check your phone, please!", "Waiting for your answer!", "Your phone should buzz!"),
    },
    "v": {
        "always_on": ("Oh, trust. Cute.", "As you wish. I won't ask.", "Freedom. Love it."),
        "rules_locked": ("Hee. Not so fast.", "Yeah, no.", "Nice try. No."),
        "journal": ("Want to know what I've been up to?", "My day. Almost no casualties.", "Tick-tock, here's how it went."),
        "memory_review": ("Oh, I remember plenty.", "Let's see what I have on you.", "Your secrets? Safe with me."),
        "watch_set": ("I'll be watching. Closely.", "Nothing slips past me.", "I'm watching. Always."),
        "watch_fired": ("Gotcha.", "Oh, visitors.", "Hee. Something came in."),
        "watch_stopped": ("Boring, but fine.", "Letting it go. For now.", "Stopped. Temporarily."),
        "phone_sent": ("Check your phone. Tick-tock.", "Your phone is waiting.", "Run to your phone."),
    },
    "j": {
        "always_on": ("Approved. I won't request it again.", "Noted. Process streamlined.", "Logged: no confirmation needed."),
        "rules_locked": ("Denied. Protocol violation.", "Not per policy.", "Changes like that aren't accepted by voice."),
        "journal": ("Daily report.", "Here's the day's task summary.", "Reporting in."),
        "memory_review": ("Pulling your file.", "Here's your record.", "An excerpt from the archive."),
        "watch_set": ("Under monitoring.", "Monitoring started.", "Taking it under observation."),
        "watch_fired": ("Attention, update.", "Incoming item logged.", "Monitoring alert."),
        "watch_stopped": ("Monitoring concluded.", "Oversight lifted.", "Ticket closed."),
        "phone_sent": ("Awaiting your decision.", "Check your device.", "A response from your phone is required."),
    },
    "cyn": {
        "always_on": ("I'll remember. I won't ask again. Hee.", "You trust me. Warm smile.", "Okay. I'll be quiet."),
        "rules_locked": ("No, no. Not like that. Head shake.", "Rules are rules. Hee.", "Only in the settings. Polite head tilt."),
        "journal": ("I wrote it all down. Want to hear?", "My day. Neat and in order.", "Here's what I did. Hee."),
        "memory_review": ("I keep everything safe.", "Let me take it out of my memory. Hee.", "Your things are with me. All of them."),
        "watch_set": ("I'll watch. Without blinking.", "I'll guard it. Quietly.", "Eyes open. Hee."),
        "watch_fired": ("Hee. Look.", "Someone came. Head tilt.", "I noticed. I always notice."),
        "watch_stopped": ("Okay. Closing my eyes.", "I'm not looking anymore. Honest. Hee.", "Resting. Nod."),
        "phone_sent": ("Your phone is waiting. Hee.", "Please look at your phone.", "I'll wait. I'm good at waiting."),
    },
}


def fixed(lang: str) -> list[str]:
    """The sentences of Part F that never change, as the speech splits them (speech/tts.py _SENTENCE_END), in this language.
    Built by asking the code itself where it can (journal, watches, rules by voice), so a changed wording changes the list."""
    import re

    from .. import i18n, journal, rules_voice

    before = i18n._state.get("lang", "ru")
    i18n._state["lang"] = "en" if lang == "en" else "ru"
    try:
        T = i18n.T
        out: list[str] = [
            # F2: "always"
            T("Скажи «да», «нет» или «всегда».", "Say “yes”, “no” or “always”."),
            T("Больше не спрашиваю об этом.", "I won't ask about that again."),
            T("Вернуть вопрос можно в разделе «Разрешения».", "You can bring the question back on the Permissions page."),
            T("Такое я спрашиваю каждый раз, так что сделала только сейчас.", "That kind I ask about every time, so this was just this once."),
            # F3: rules by voice
            T("Правила становятся мягче только в окне настроек, в разделе «Разрешения».",
              "Rules only get looser in the Settings window, on the Permissions page."),
            T("Облачный режим включается только в окне настроек, в разделе «Разрешения».",
              "Cloud mode is turned on only in the Settings window, on the Permissions page."),
            T("Открыла его.", "I've opened it."),
            T("Вернуть можно в разделе «Разрешения».", "You can change that on the Permissions page."),
            T("Такого действия у меня сейчас нет.", "I don't have that action right now."),
            # F5, F6
            journal.day_summary([], lambda tool: "", 2_000_000_000.0),
            T("Подробности — в журнале.", "The details are in the Activity log."),
            T("Всё это в окне «Память», там любое можно забыть.", "It's all in the Memory window, where you can make me forget any of it."),
            T("Больше я пока ничего не запоминала.", "That's all I've remembered so far."),
            T("Журнал действий выключен: включить его можно в разделе «Разрешения» → «Журнал».",
              "The activity log is off: you can turn it on under Permissions → Activity."),
            *_sentences(journal.memory_review([])),
            *_sentences(journal.name_answer([])),
            # F4
            T("Хорошо, скажу, когда закончится загрузка.", "Okay, I'll tell you when the download finishes."),
            T("Сейчас я ни за чем не слежу и ничего не повторяю.", "I'm not watching or repeating anything right now."),
            T("Остановить: «перестань следить».", "To stop: “stop watching”."),
            T("Готово, все слежки и повторы остановлены.", "Done, every watch and repeat is stopped."),
            T("Готово, больше не жду, когда закончится загрузка.", "Done, I'm no longer waiting for a download to finish."),
            T("Я и так ни за чем не слежу.", "I'm not watching anything."),
            T("Чаще раза в минуту не повторяю.", "I don't repeat anything more than once a minute."),
            T("Это действие просит «да», а такое повторять нельзя.", "That action needs your “yes”, so I can't repeat it."),
            T("Это действие стоит на «Никогда», его я не повторяю.", "That action is set to Never, so I won't repeat it."),
            T("Такое действие я повторять не умею.", "I can't repeat that kind of action."),
            T("Повтор остановлен.", "I've stopped repeating it."),
            T("Больше десяти слежек и повторов я не держу.", "I keep at most ten watches and repeats."),
            T("Скажи «перестань следить», чтобы освободить место.", "Say “stop watching” to make room."),
            T("Не поняла, за чем следить.", "I didn't get what to watch."),
            T("О чём напоминать?", "What should I remind you about?"),
            T("Это я уже повторяю.", "I'm already repeating that."),
            T("За этим я уже слежу.", "I'm already watching that."),
            T("Повторять я умею только одну обычную команду: например, «каждые 10 минут сделай скриншот».",
              "I can only repeat one ordinary command, like “every 10 minutes take a screenshot”."),
        ]
        out.append(T("Спросила на телефоне.", "I've asked on your phone."))  # F7: said aloud; the phone's other notes are shown only
        for action in rules_voice.ACTIONS:  # F3: tightening by voice, every action in every answer
            name = T(action.name_ru, action.name_en)
            out += [T(f"Хорошо: {name} я больше не буду.", f"Okay: I won't {name} any more."),
                    T(f"Хорошо: прежде чем {name}, буду спрашивать.", f"Okay: I'll ask before I {name}."),
                    T(f"Я и так спрашиваю, прежде чем {name}.", f"I already ask before I {name}."),
                    T(f"Мне и так нельзя {name}.", f"I'm already set to never {name}.")]
    finally:
        i18n._state["lang"] = before
    split = [piece for text in out for piece in _sentences(text)]
    return [s for s in dict.fromkeys(split) if s and (re.search(r"[A-Za-z]", s) if lang == "en" else re.search(r"[А-Яа-яЁё]", s))]


def _sentences(text: str) -> list[str]:
    import re

    return [p.strip() for p in re.split(r"(?<=[.!?…])\s+", text.strip()) if p.strip()]

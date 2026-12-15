"""What a drone says when a song of the show's soundtrack begins: {drone: {title: (her move, (Russian, English), ...)}}.

The titles are those of dronedesk/media/ost/ost.json, with a plain apostrophe. Most lines play with the title itself; the few that
rest on the story rest on what voicelines/hidden.py already cites from the character documents (Uzi's railgun and the Solver in
her tail, her father's doors, J the boss of the squad, the gala, Cyn's core). A drone without a line for a song says nothing.

They are shown in the bubble and not spoken (nobody has recorded them), so they are kept apart from the library the voices are
made from. dronedesk/hidden.py decides when. The same rules as there: J and Cyn say «вы», N is a he, the user is never gendered."""

from __future__ import annotations

SONGS: dict[str, dict[str, tuple]] = {
    "uzi": {
        "Uzi Doesn't Read The Assignment": (
            "happy",
            ("О, это про меня! И задание я читала. По диагонали.", "Hey, that one's about me! And I did read the assignment. Sort of."),
            ("Задание? Я собрала рельсотрон. По-моему, тема раскрыта.", "The assignment? I built a railgun. I'd call that full marks.")),
        "UZI THE DRONE KILLER": (
            "happy",
            ("Вот это название мне нравится. Громче!", "Now that's a title. Turn it up!"),
            ("Большими буквами. Всё правильно.", "All caps. As it should be.")),
        "Goth Girl Anime Lover VS Wholesome Killer Boy": (
            "roll", ("Кто придумал это название? ...Ладно, всё правда.", "Who came up with that title? ...Fine, it's accurate.")),
        "Uzi Needs a Time Out": (
            "roll", ("Мне не нужен тайм-аут. Это остальным нужен.", "I don't need a time out. Everyone else does.")),
        "The Dad-ening": ("roll", ("О нет. Папина песня. Сейчас начнётся про двери.", "Oh no. Dad's song. Here come the doors.")),
        "The Dad-ening 2: It's Actually Personal": (
            "roll", ("Папина песня, часть вторая. Одной было мало.", "Dad's song, part two. Because one wasn't enough.")),
        "Get Prommed :3": ("roll", ("Выпускной. Даже не спрашивай.", "Prom. Don't even ask.")),
        "Solver Uzi": (
            "glitch", ("Это про меня и то, что живёт в хвосте. Жутко. Мне нравится.", "That's me and the thing in my tail. Creepy. I like it.")),
        "Falling... For You??": ("surprised", ("Так, эту можно переключить. Или нет. Оставь.", "Okay, skip this one. Or don't. Leave it.")),
        "Nori": ("look", ("Это мамина. Тихо, я слушаю.", "This one's Mom's. Shh, I'm listening.")),
        "YOU'RE FREAKIN' GROUNDED": ("roll", ("Под домашним арестом. У песни. Отлично.", "Grounded. By a song. Great.")),
        "Falling With You": ("look", ("Эту не переключай. Просто... не переключай.", "Don't skip this one. Just... don't.")),
        "Uzi and N: The Drone Killers": ("happy", ("Мы с N. Прямо в названии!", "Me and N. Right there in the title!")),
        "sys://cyn:callbackping:uzi": ("surprised", ("Почему там моё имя? Мне это не нравится.", "Why is my name in there? I don't like that.")),
        "BITE ME": (
            "wiggle",
            ("Это моё жизненное кредо. Делай громче.", "That's my whole life philosophy. Turn it up."),
            ("Наконец-то песня с правильным настроением.", "Finally, a song with the right attitude.")),
        "BITE ME - Nightcore'd AGAIN": ("wiggle", ("Ещё быстрее? Да!", "Even faster? Yes!")),
    },
    "n": {
        "N: Disassembly Drones' Leader": (
            "bounce",
            ("Ой, это же про меня! Лидер! Так и написано!", "Oh, that's about me! The leader! It says so!"),
            ("Не хочу хвастаться, но... там моя буква.", "I don't want to brag, but... that's my letter.")),
        "Goth Girl Anime Lover VS Wholesome Killer Boy": (
            "bounce", ("«Добрый»! Про меня сказали «добрый»!", "Wholesome! They called me wholesome!")),
        "V and J Seem Nice": ("bounce", ("Они и правда милые! Ну, иногда.", "They really are nice! Well, sometimes.")),
        "Buddies Chillin'": ("bounce", ("Друзья отдыхают! Можно с вами?", "Buddies chilling! Can I join?")),
        "Buddies Chillin', But Outside": ("bounce", ("То же самое, но на улице! Гениально!", "The same thing, but outside! Genius!")),
        "Heart Emoji": ("bounce", ("Сердечко! Это тебе.", "A heart! That one's for you.")),
        "Huggie Wuggies": ("bounce", ("Обнимашки? Я готов!", "Hugs? I'm ready!")),
        "Criss-Cross Apple Sauce": ("bounce", ("Сесть, скрестив ноги? Уже сижу!", "Criss-cross? Already sitting!")),
        "Falling With You": ("happy", ("Ой, это та самая... Я просто послушаю, ладно?", "Oh, it's that one... I'll just listen, okay?")),
        "Uzi and N: The Drone Killers": ("bounce", ("Мы с Узи! Вместе! В названии!", "Me and Uzi! Together! In a title!")),
        "FOREVER": ("happy", ("«Навсегда». Хорошее слово.", "Forever. That's a nice word.")),
    },
    "v": {
        "V and J Seem Nice": (
            "smirk",
            ("«Вроде милые». Кто-то совсем не разбирается в дронах.", "\"Seem nice\". Somebody's a terrible judge of character."),
            ("Ключевое слово тут «вроде».", "The key word here is \"seem\".")),
        "The Knife Dance": (
            "smirk",
            ("Вот. Наконец-то нормальная музыка.", "There. Finally, proper music."),
            ("Под это хорошо точить.", "Good one to sharpen things to.")),
        "Gimme a Hand": ("smirk", ("Руку? Могу достать. Чью?", "A hand? I can get you one. Whose?")),
        "Gimme an Arm": ("smirk", ("Вот это уже размах.", "Now we're thinking bigger.")),
        "Yum Yum": ("smirk", ("От этой песни я проголодалась.", "This one makes me hungry.")),
        "both = very scary": ("smirk", ("Страшно? Спасибо.", "Scary? Thanks.")),
        "Die Mad >:D": ("smirk", ("Хороший девиз.", "Solid motto.")),
        "IF U A LIL B-": ("roll", ("Название оборвалось на самом интересном.", "The title cuts off at the best part.")),
        "Magic School Bus": ("smirk", ("Автобус. Хорошие воспоминания. Не у J.", "A bus. Good memories. Not for J.")),
    },
    "j": {
        "Eldritch J XD": (
            "tie",
            ("Песня обо мне. Название неделовое, остальное одобряю.", "A song about me. Unprofessional title, otherwise approved."),
            ("«XD» в официальном документе. Я направлю жалобу.", "\"XD\" in an official document. I will be filing a complaint.")),
        "V and J Seem Nice": ("tie", ("«Милые»? Поправка: эффективные.", "\"Nice\"? Correction: efficient.")),
        "N: Disassembly Drones' Leader": ("annoyed", ("N, лидер? Опечатка. Отрядом руководила я.", "N, the leader? A typo. I ran that squad.")),
        "The Plot": ("tie", ("План. Одобряю, когда он есть.", "A plan. I approve of having one.")),
        "Dapper": ("tie", ("Вот так и следует выглядеть на работе.", "This is how one should look at work.")),
        "Math & Science": ("tie", ("Наконец-то что-то по делу.", "Finally, something relevant.")),
        "Live, Laugh, Love": ("tie", ("Подойдёт для комнаты отдыха персонала.", "Suitable for the staff break room.")),
        "Magic School Bus": ("annoyed", ("Автобус. Следующую песню, пожалуйста.", "A bus. Next song, please.")),
        "Uzi and N: The Drone Killers": ("annoyed", ("Это название со мной не согласовали.", "Nobody cleared that title with me.")),
    },
    "cyn": {
        "Absolute Solver": (
            "stare",
            ("О. Это про нас. Хи.", "Oh. This one is about us. Hee."),
            ("Хорошая песня. Она знает, кто вы. Хи.", "A good song. It knows who you are. Hee.")),
        "sys://cyn:callbackping:uzi": ("glitch", ("Я звонила. Никто не ответил. Хи.", "I called. Nobody answered. Hee.")),
        "кукла": ("stare", ("Кукла. Красивое слово. Хи.", "It means doll. A pretty word. Hee.")),
        "The HuMaN Gala": ("stare", ("Бал. Было так весело. Мне. Хи.", "The gala. It was so much fun. For me. Hee.")),
        "Spooky Flashback? ooooo": ("stare", ("Вспоминать весело. Хи.", "Remembering is fun. Hee.")),
        "Solver Uzi": ("glitch", ("Это было моё. Хи.", "That used to be mine. Hee.")),
        "Eternal DESTROYER": ("stare", ("Вечность. Мне подходит. Хи.", "Eternal. That suits me. Hee.")),
        "FOREVER": ("stare", ("Навсегда. Да. Хи.", "Forever. Yes. Hee.")),
        "Magic School Bus": ("stare", ("Автобус. Все едут. Никто не доезжает. Хи.", "A bus. Everyone rides. Nobody arrives. Hee.")),
    },
}


def plain(title: str) -> str:
    return title.replace("’", "'").replace("…", "...").strip()


def said_about(drone: str, title: str, lang: str = "ru") -> tuple[str, tuple[str, ...]]:
    """(her move, her lines) for this song; ("", ()) when it is nothing to her."""
    entry = SONGS.get(drone, {}).get(plain(title))
    return (entry[0], tuple(line[lang == "en"] for line in entry[1:])) if entry else ("", ())

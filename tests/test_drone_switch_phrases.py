"""Switching the drone by voice, in the ways people actually say it.

The log of a real evening showed four phrases in a row answered with "Не нашла «син» среди программ, сайтов и папок":
"открой син" and "запусти син" were read as opening a program, "включи узи" went to YouTube, and the names a
recogniser makes of the short ones ("сын", "вы", "н") were not understood at all.
"""

import pytest

from dronedesk.characters import ROSTER, find_character
from dronedesk.commands.engine import Ask, Call, Engine, Reply, Target
from dronedesk.commands.names import candidates


class Resolver:
    """Knows Telegram, YouTube, and (when given) a program called "ви"."""

    def __init__(self, extra=None):
        self.table = {"телеграм": Target("app", "tg", "Telegram"), "ютуб": Target("url", "https://www.youtube.com", "YouTube")}
        self.table.update(extra or {})

    def resolve(self, name):
        for c in candidates(name):
            if c in self.table:
                return self.table[c]
        return None

    def has_alias(self, name):
        return False


def drone(outcome):
    return outcome.params["id"] if isinstance(outcome, Call) and outcome.tool == "assistant.character" else None


@pytest.mark.parametrize("said,who", [
    # the phrases of the real evening
    ("открой син", "cyn"), ("запусти син", "cyn"), ("включи узи", "uzi"), ("включи персонажа син", "cyn"),
    # explicit verbs
    ("переключись на узи", "uzi"), ("переключи на джей", "j"), ("смени дрона на ви", "v"), ("смени персонажа на эн", "n"),
    ("позови син", "cyn"), ("выбери дрона джей", "j"), ("стань джей", "j"), ("будь узи", "uzi"), ("теперь ты узи", "uzi"),
    ("поставь узи", "uzi"), ("давай ви", "v"), ("режим узи", "uzi"), ("покажи эн", "n"),
    # what a recogniser makes of the names, after an explicit verb
    ("переключись на сын", "cyn"), ("переключись на вы", "v"), ("переключись на н", "n"), ("переключись на цин", "cyn"),
    ("переключись на сина", "cyn"), ("переключись на джэй", "j"), ("переключись на дже", "j"), ("переключись на джея", "j"),
    ("переключись на jay", "j"), ("переключись на cyn", "cyn"), ("переключись на v", "v"),
])
def test_the_ways_people_say_it(said, who):
    assert drone(Engine(Resolver()).match(said)) == who


@pytest.mark.parametrize("said", ["открой телеграм", "включи ютуб", "включи imagine dragons", "открой папку загрузки", "запусти браузер",
                                  "переключись на следующее окно", "переключись на вкладку", "включи музыку", "поставь на паузу",
                                  "открой вы", "включи сын", "включи джея"])
def test_ordinary_commands_are_not_taken_for_a_switch(said):
    """After "открой/включи" only the drones' own names count, not the loose forms ("вы", "сын", "джея")."""
    assert drone(Engine(Resolver()).match(said)) is None


def test_a_program_of_that_name_wins_over_a_drone_after_a_loose_verb():
    engine = Engine(Resolver({"ви": Target("app", "vi.exe", "Vi")}))
    assert drone(engine.match("открой ви")) is None  # the program
    assert drone(engine.match("переключись на ви")) == "v"  # an explicit switch is still a switch
    assert drone(engine.match("включи персонажа ви")) == "v"  # and so is one that says "персонажа"


def test_a_drone_without_a_name_asks_which():
    engine = Engine(Resolver())
    for said in ("смени персонажа", "выбери дрона", "поменяй персонажа"):
        outcome = engine.match(said)
        assert isinstance(outcome, Ask) and "Узи" in outcome.question
    answer = engine.match("смени персонажа").resume
    assert drone(answer("джей")) == "j" and drone(answer("давай син")) is None  # only a name is an answer
    assert isinstance(answer("ничего"), Reply) and not answer("ничего").ok


def test_an_unknown_drone_is_said_so_not_looked_for_as_a_program():
    outcome = Engine(Resolver()).match("включи персонажа абв")
    assert isinstance(outcome, Reply) and not outcome.ok and "абв" in outcome.text and "Cyn" in outcome.text


def test_the_name_lookup_is_exact_for_short_names_and_close_for_long_ones():
    assert find_character("вы").id == "v" and find_character("вы", loose=False) is None
    assert find_character("джея").id == "j" and find_character("джея", loose=False) is None
    assert find_character("узи", loose=False).id == "uzi"
    for word in ("сон", "вин", "нет", "эй", "окно", "дом", "джин", ""):  # nobody's name
        assert find_character(word) is None, word
    assert {c.id for c in ROSTER if find_character(c.id)} == {c.id for c in ROSTER}  # every drone finds itself by its id


from test_assistant import world  # noqa: E402,F401  (fixture)


def test_the_real_phrase_switches_the_drone_and_the_wake_word_follows(world):
    assistant, ran, *_ = world
    switched = []
    assistant.on_character = switched.append
    assistant.set_character(next(c for c in ROSTER if c.id == "uzi"))
    assistant.on_final("узи запусти син")
    assert switched == ["cyn"] and assistant.character.id == "cyn" and ran == []  # nothing was opened or searched for
    assistant.on_final("узи открой телеграм")  # the old name no longer wakes her
    assert ran == []
    assistant.on_final("син открой телеграм")
    assert ran == [("open", "tg")]

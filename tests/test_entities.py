"""Stage 4 of the pipeline: known names and the spellings a recogniser gives them, and the commands built on it.

Regression cases come from SPEECH_HANDOFF.md (the user's real failures): "эйстра"/"эстра"/"эсра" for Astra,
"имэджин драгонс", "лу ерсел", the name misheard as "Мари". The recogniser's texts are quoted from the user's
journal (real speech); everything else here is synthetic (typed text, no audio, no model).
"""

import json

import pytest

from dronedesk.assistant import Assistant
from dronedesk.commands.engine import Call, Engine, NoMatch
from dronedesk.config import Settings
from dronedesk.entities import Entity, EntityStore
from dronedesk.tools.base import Param, Registry, Result, Tool

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


@pytest.fixture
def store(tmp_path):
    return EntityStore(tmp_path / "entities.json")


# --------------------------------------------------------------- resolution


@pytest.mark.parametrize("heard", ["эйстра", "астра", "эстра", "эсра", "Эйстра", "astra", "ASTRA"])
def test_every_spelling_seen_for_astra_resolves_to_it_in_a_music_slot(store, heard):
    found = store.resolve(heard, "music.play")
    assert found.status == "exact" and found.query == "Astra"


def test_a_name_inside_a_longer_query_is_replaced_as_whole_words(store):
    assert store.resolve("эйстра live", "music.play").query == "Astra live"
    assert store.resolve("имэджин драгонс believer", "music.play").query == "Imagine Dragons Believer"


@pytest.mark.parametrize("heard", ["имэджин драгонс", "имаджин драгонс", "имэджин дрэгонс", "иэджин драгонс"])
def test_imagine_dragons_in_the_spellings_heard(store, heard):
    assert store.resolve(heard, "music.play").query == "Imagine Dragons"


def test_a_spelling_nobody_listed_is_matched_by_sound_in_a_music_slot(store):
    found = store.resolve("эйстро", "music.play")  # the same consonant skeleton as Astra, not an alias
    assert found.status == "sound" and found.query == "Astra"


def test_sound_matching_is_not_used_for_a_web_search(store):
    assert store.resolve("эйстро", "web.search").status == "none"


def test_a_russian_word_that_resembles_an_alias_is_left_alone_outside_music(store):
    # "астра" is also a flower: in a web search the seed's music alias for it is applied only to a known music name
    assert store.resolve("астра цветок", "web.search").status in ("none", "exact")
    assert "цветок" in store.resolve("астра цветок", "web.search").query


def test_unknown_cyrillic_words_stay_as_they_are(store):
    for query in ["борщ", "группа крови", "земфира", "новая вкладка", "лу"]:
        assert store.resolve(query, "music.play").status == "none"


def test_short_words_are_never_matched_by_sound(store):
    assert store.resolve("эстр", "music.play").status == "none"


def test_two_entities_with_the_same_spelling_are_ambiguous(tmp_path):
    path = tmp_path / "entities.json"
    path.write_text(json.dumps({"entities": [{"name": "Astro", "kind": "artist", "aliases": ["эйстра"]}]}), encoding="utf-8")
    found = EntityStore(path).resolve("эйстра", "music.play")
    assert found.status == "ambiguous" and {e.name for e in found.candidates} == {"Astra", "Astro"}


def test_the_users_file_adds_aliases_without_touching_the_code(tmp_path):
    path = tmp_path / "entities.json"
    store = EntityStore(path)
    assert store.resolve("эйстер", "music.play").status != "exact"
    path.write_text(json.dumps({"entities": [{"name": "Astra", "kind": "artist", "aliases": ["эйстер"]}]}), encoding="utf-8")
    assert store.resolve("эйстер", "music.play").query == "Astra"  # picked up without a restart
    assert store.resolve("эйстра", "music.play").query == "Astra"  # the seed's aliases are still there


def test_a_broken_file_does_not_break_resolution(tmp_path):
    path = tmp_path / "entities.json"
    path.write_text("{not json", encoding="utf-8")
    assert EntityStore(path).resolve("эйстра", "music.play").query == "Astra"


def test_a_kind_that_does_not_fit_the_slot_is_ignored():
    store = EntityStore(None, (Entity("Discord", "app", ("дискорд",)),))
    assert store.resolve("дискорд", "music.play").status == "none"
    assert store.resolve("дискорд", "web.search").query == "Discord"


def test_nothing_is_known_about_the_other_slots(store):
    assert store.resolve("эйстра", "apps.open").status == "none"


# ------------------------------------------------------ the commands


@pytest.fixture
def engine(store):
    engine = Engine(Resolver(), music="yandex")
    engine.entities = store
    return engine


def call(engine, phrase):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    return outcome


@pytest.mark.parametrize("phrase,query", [
    ("поставь Imagine Dragons", "imagine dragons"), ("играй believer", "believer"), ("поставь имэджин драгонс", "имэджин драгонс"),
    ("поставь музыку astra", "astra"), ("play Believer", "believer"),
])
def test_a_song_can_be_asked_for_with_or_without_the_word_music(engine, phrase, query):
    outcome = call(engine, phrase)
    assert outcome.tool == "music.play" and outcome.params == {"query": query}


def test_play_some_music_resumes(engine):
    assert call(engine, "play some music").tool == "media.play"


def test_a_russian_word_after_postavi_alone_is_not_a_song(engine):
    assert isinstance(engine.match("поставь стул"), NoMatch)
    for phrase in ("поставь будильник", "поставь таймер"):  # commands of their own now (they ask "на сколько?"), never a song
        outcome = engine.match(phrase)
        assert not (isinstance(outcome, Call) and outcome.tool in ("music.play", "web.youtube"))


def test_where_it_is_said_it_goes_there(engine):
    outcome = call(engine, "поставь музыку astra на youtube")
    assert outcome.tool == "web.youtube" and outcome.params == {"query": "astra", "play": True}


def test_browser_and_search_in_one_phrase(engine):
    outcome = call(engine, "открой браузер и найди astra")
    assert outcome.tool == "web.search" and outcome.params == {"query": "astra"}


@pytest.mark.parametrize("phrase", ["открой ютуб", "открой, пожалуйста, ютуб", "Нори, можешь открыть ютуб?",
                                    "нори открой ютуб", "открой ютуб пожалуйста", "Открой ютуб!"])
def test_polite_and_punctuated_phrasings_are_the_same_intent(engine, phrase):
    assert call(engine, phrase).tool == "web.open"


# ---------------------------------------------------------- the assistant


def make(store, music="yandex"):
    ran = []
    registry = Registry()
    registry.register(Tool("music.play", "music", lambda query: (ran.append(query), Result.done("Включаю."))[1],
                           {"query": Param(str)}))
    engine = Engine(Resolver(), music=music)
    engine.entities = store
    ui = FakeUi()
    assistant = Assistant(Settings(), engine, registry, FakeSpeaker(), FakeListener(), ui, ai=FakeAI(), clock=Clock(),
                          threaded=False, entities=store)
    assistant.start()
    return assistant, ran, ui


@pytest.mark.parametrize("said", ["нори поставь музыку эйстра", "нори поставь музыку эстра", "нори поставь музыку эсра"])
def test_what_the_recogniser_heard_for_astra_searches_for_astra(store, said):
    """The user's failure: Yandex Music was asked for "эйстра" and found nothing."""
    assistant, ran, ui = make(store)
    assistant.on_final(said)
    assert ran == ["Astra"] and ("heard", "поставь музыку Astra") in ui.bubbles


def test_a_name_that_is_not_known_is_searched_as_heard(store):
    assistant, ran, _ui = make(store)
    assistant.on_final("нори поставь музыку земфира")
    assert ran == ["земфира"]


def test_two_plausible_names_make_her_ask_and_nothing_runs_until_answered(tmp_path):
    path = tmp_path / "entities.json"
    path.write_text(json.dumps({"entities": [{"name": "Astro", "kind": "artist", "aliases": ["эйстра"]}]}), encoding="utf-8")
    assistant, ran, _ui = make(EntityStore(path))
    assistant.on_final("нори поставь музыку эйстра")
    assert ran == [] and assistant._pending_ask is not None and "Astra" in assistant._pending_ask.question
    assistant.on_final("нори astro")
    assert ran == ["Astro"]


def test_an_unclear_answer_cancels_instead_of_guessing(tmp_path):
    path = tmp_path / "entities.json"
    path.write_text(json.dumps({"entities": [{"name": "Astro", "kind": "artist", "aliases": ["эйстра"]}]}), encoding="utf-8")
    assistant, ran, _ui = make(EntityStore(path))
    assistant.on_final("нори поставь музыку эйстра")
    assistant.on_final("нори не знаю")
    assert ran == []

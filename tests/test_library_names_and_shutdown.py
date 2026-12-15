"""Artists of the user's music folders become known names (phase 7), and the worker always hears the shutdown."""

import threading
import time

from dronedesk.assistant import Assistant
from dronedesk.commands.engine import Engine
from dronedesk.config import Settings
from dronedesk.entities import EntityStore
from dronedesk.media import library
from dronedesk.tools.base import Registry, Result, Tool

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


def music(tmp_path):
    root = tmp_path / "Music"
    for folder in ("AJ DiSpirito/Volume 1", "AJ DiSpirito/Volume 2", "Radiohead/OK Computer", "Сборник"):
        (root / folder).mkdir(parents=True)
        (root / folder / "01 - Track.mp3").write_bytes(b"")
    return root


def test_artists_come_from_the_folders_once_and_the_root_is_not_one(tmp_path):
    root = music(tmp_path)
    albums = library.scan([str(root)])
    assert "Music" in {a.artist for a in albums}  # the scan's own naming of an album right under the root
    assert library.artists(albums, [str(root)]) == ["AJ DiSpirito", "Radiohead"]
    assert library.artists(albums, [str(root)], limit=1) == ["AJ DiSpirito"]


def test_a_library_artist_is_matched_by_sound_like_a_seeded_name(tmp_path):
    store = EntityStore(tmp_path / "entities.json")
    assert store.resolve("радиохед", "music.play").status == "none"
    store.set_library(["Radiohead", "AJ DiSpirito"])
    found = store.resolve("радиохед", "music.play")
    assert found.status == "sound" and found.query == "Radiohead"
    assert store.resolve("radiohead", "music.play").query == "Radiohead"
    assert store.resolve("радиохед", "web.search").status == "none"  # by sound only where music is asked for
    assert store.resolve("эйстра", "music.play").query == "Astra"  # the seed is still there


def test_library_names_are_not_written_and_the_users_file_still_wins(tmp_path):
    path = tmp_path / "entities.json"
    store = EntityStore(path)
    store.set_library(["Radiohead"])
    assert not path.exists()
    store.add("Radiohead", "artist", "радио голова")
    assert store.resolve("радио голова", "music.play").query == "Radiohead"
    store.set_library([])  # the folders were removed: the user's own entry stays
    assert store.resolve("радио голова", "music.play").query == "Radiohead"
    assert store.resolve("радиохед", "music.play").status == "sound"


def test_shutdown_reaches_the_worker_even_with_a_full_queue():
    started, release = threading.Event(), threading.Event()
    registry = Registry()
    registry.register(Tool("system.screenshot", "shot", lambda: (started.set(), release.wait(5), Result.done("Готово."))[2]))
    assistant = Assistant(Settings(), Engine(Resolver()), registry, FakeSpeaker(), FakeListener(), FakeUi(), ai=FakeAI(),
                          clock=Clock(), threaded=True)
    assistant.start()
    assistant.submit("сделай скриншот")
    assert started.wait(5)  # the worker is inside a command
    for i in range(assistant._jobs.maxsize):
        assistant._jobs.put_nowait((f"громкость {i}", {}, assistant._job_epoch))
    assert assistant._jobs.full()
    assistant.shutdown()  # used to give up silently here: the worker then waited for ever
    release.set()
    assistant._worker.join(5)
    assert not assistant._worker.is_alive()
    time.sleep(0)

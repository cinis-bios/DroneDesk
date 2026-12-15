"""Found on 13.11.2026 in the user's crash.log and nori.log, and by measuring the two big processes."""

import asyncio
import os
import threading

import pytest

from dronedesk import i18n
from dronedesk.media import sessions


@pytest.fixture
def media_thread():
    yield
    sessions.close()


def test_every_media_call_runs_on_the_same_living_thread(media_thread):
    """It was a new thread and a new event loop per call (every 1.5 s): the Windows objects outlived their thread and
    were freed from the interface thread (RPC_E_DISCONNECTED, then an abort inside the garbage collector)."""
    async def where():
        return threading.current_thread()

    first, second = sessions._run(where()), sessions._run(where())
    assert first is second and first.is_alive() and first.name == "dronedesk-winrt"
    assert first is not threading.current_thread()


def test_a_media_call_that_hangs_gives_none_and_one_that_fails_raises_without_its_frames(media_thread):
    async def hang():
        await asyncio.sleep(30)

    async def fail():
        windows_object = object()  # noqa: F841 - stands for what the frame would keep alive
        raise OSError("no such session")

    assert sessions._run(hang(), timeout=0.2) is None
    with pytest.raises(RuntimeError, match="OSError: no such session") as caught:
        sessions._run(fail())
    frames = []
    tb = caught.value.__traceback__
    while tb is not None:
        frames.append(tb.tb_frame.f_code.co_name)
        tb = tb.tb_next
    assert "fail" not in frames  # the frame with the Windows objects stayed in the media thread
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_the_media_thread_ends_at_shutdown_and_starts_again_if_asked():
    async def where():
        return threading.current_thread()

    thread = sessions._run(where())
    sessions.close()
    assert not thread.is_alive()
    again = sessions._run(where())
    assert again is not thread and again.is_alive()
    sessions.close()


def test_a_failed_snapshot_asks_windows_for_a_new_manager_next_time(monkeypatch, media_thread):
    async def broken(_with_thumbnails):
        raise OSError("gone")

    monkeypatch.setattr(sessions, "_cached_manager", object())
    monkeypatch.setattr(sessions, "_snapshot", broken)
    assert sessions.snapshot() == ([], "")
    assert sessions._cached_manager is None


def test_the_voice_worker_starts_with_one_openblas_thread(monkeypatch, tmp_path):
    """faiss's OpenBLAS reserved a buffer per processor thread on import: +1141 MB measured, +18 MB with one thread."""
    from dronedesk.speech import rvc_client

    seen = {}

    def popen(command, **kwargs):
        seen.update(kwargs)
        raise OSError("not started in a test")

    monkeypatch.setattr(rvc_client.subprocess, "Popen", popen)
    client = rvc_client.RvcClient("python", str(tmp_path), str(tmp_path), 3, 2, None)
    with pytest.raises(rvc_client.RvcError):
        client.start()
    assert seen["env"]["OPENBLAS_NUM_THREADS"] == "1"
    assert seen["env"].get("PATH") == os.environ.get("PATH")  # the rest of the environment is passed on


def test_her_english_sentence_with_a_russian_name_survives_a_second_pass():
    """nori.log: "no English for: Opening Википедия, boss." - the site opened and she said she can't say it in English."""
    before = i18n.language() if hasattr(i18n, "language") else "ru"
    i18n.set_language("en")
    try:
        first = i18n.localize("Открываю Госуслуги.")
        assert first == "Opening Госуслуги."
        assert i18n.localize(first) == first
        assert i18n.localize("Opening Госуслуги, boss.") == "Opening Госуслуги, boss."
        assert "Привет" not in i18n.localize("Привет, как дела у Госуслуги сегодня вечером.")  # Russian is still never said
    finally:
        i18n.set_language(before)

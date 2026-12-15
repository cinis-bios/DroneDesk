"""External source isolation and capability-aware controls; no real media session is modified."""

import datetime as dt
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QWidget

from dronedesk.config import MediaConfig
from dronedesk.media import sessions
from dronedesk.tools import media


def test_an_absent_explicit_source_never_falls_back_to_another_player():
    browser = sessions.SessionInfo("Chrome", status=sessions.PLAYING)
    assert sessions.choose([browser], explicit="yandex", last="Chrome", current="Chrome") is None
    assert sessions.choose([browser]).app_id == "Chrome"


def fake_session(*, seek=True, shuffle=True, metadata=True):
    called = []

    async def props():
        if not metadata:
            raise OSError("no metadata")
        return SimpleNamespace(title="Track", artist="Artist", album_title="Album")

    async def seek_to(ticks):
        called.append(("seek", ticks))
        return True

    async def shuffled(on):
        called.append(("shuffle", on))
        return True

    return SimpleNamespace(
        source_app_user_model_id="ru.yandex.desktop.music", try_get_media_properties_async=props,
        get_playback_info=lambda: SimpleNamespace(playback_status=4, is_shuffle_active=True,
            controls=SimpleNamespace(is_playback_position_enabled=seek, is_shuffle_enabled=shuffle)),
        get_timeline_properties=lambda: SimpleNamespace(position=dt.timedelta(seconds=10), end_time=dt.timedelta(seconds=100)),
        try_change_playback_position_async=seek_to, try_change_shuffle_active_async=shuffled,
    ), called


def install_manager(monkeypatch, found):
    async def manager():
        return SimpleNamespace(get_sessions=lambda: found, get_current_session=lambda: found[0] if found else None)

    monkeypatch.setattr(sessions, "_manager", manager)


def test_snapshot_reads_capabilities_and_tolerates_missing_metadata(monkeypatch):
    session, _ = fake_session(metadata=False)
    install_manager(monkeypatch, [session])
    found, current = sessions.snapshot()
    assert current == session.source_app_user_model_id
    assert len(found) == 1 and found[0].title == "" and found[0].status == sessions.PLAYING
    assert found[0].can_seek and found[0].can_shuffle and found[0].shuffle
    assert found[0].duration == 100


def test_unsupported_external_operations_are_not_sent(monkeypatch):
    session, called = fake_session(seek=False, shuffle=False)
    install_manager(monkeypatch, [session])
    assert sessions.control(session.source_app_user_model_id, "seek", 20) is False
    assert sessions.set_shuffle(session.source_app_user_model_id, True) is False
    assert sessions.set_shuffle("other app", True) is None
    assert not called


def test_supported_external_controls_target_only_the_selected_session(monkeypatch):
    session, called = fake_session()
    install_manager(monkeypatch, [session])
    assert sessions.control(session.source_app_user_model_id, "seek", 20)
    assert sessions.set_shuffle(session.source_app_user_model_id, False)
    assert called == [("seek", 200_000_000), ("shuffle", False)]


@pytest.fixture
def window(tmp_path, monkeypatch):
    from dronedesk.ui import player as ui

    monkeypatch.setattr(ui, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(ui.MediaPlayer, "rescan", lambda self, initial=False: self.library_ready.set())
    avatar = QWidget()
    window = ui.MediaPlayer(MediaConfig(show_external=False, mode="hidden"), avatar)
    window.tick.stop()
    window.save_timer.stop()
    window.cfg.show_external = True
    window.cfg.source = "yandex"
    window.sessions = [sessions.SessionInfo("ru.yandex.desktop.music", title="Track", status="paused",
                                           duration=100, position=10, can_seek=True, can_shuffle=True)]
    window._refresh()
    try:
        yield window
    finally:
        window.close_player()
        window.deleteLater()
        avatar.deleteLater()


def test_explicit_missing_external_source_clears_stale_progress_and_never_controls_local(window):
    assert window.progress.isEnabled() and window.b_shuffle.isEnabled()
    window.sessions = []
    window._refresh()
    assert not window._showing_local() and not window.owns_control()
    assert not window.progress.isEnabled() and not window.b_shuffle.isEnabled()
    assert window.t_end.text() == "0:00" and window.progress.value() == 0


def test_external_slider_seeks_the_current_source_instead_of_an_unused_field(window, monkeypatch):
    from dronedesk.ui import player as ui

    calls = []
    monkeypatch.setattr(sessions, "control", lambda *args: calls.append(args))

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(ui.threading, "Thread", ImmediateThread)
    window.progress.setValue(600)
    window._seek_from_slider()
    assert calls == [("ru.yandex.desktop.music", "seek", 60)]
    window.sessions[0].can_seek = False
    window._seek_from_slider()
    assert len(calls) == 1


def test_voice_shuffle_never_reports_success_by_modifying_an_invisible_local_queue(monkeypatch):
    session, called = fake_session(shuffle=True)
    monkeypatch.setattr(media, "PLAYER", SimpleNamespace(window=SimpleNamespace(cfg=SimpleNamespace(source="auto"))))
    monkeypatch.setattr(media, "_local", lambda: None)

    async def chosen():
        return session

    monkeypatch.setattr(media, "_session", chosen)
    assert media.player_shuffle(True).ok
    assert called == [("shuffle", True)]
    assert not media.player_repeat("one").ok
    session.get_playback_info = lambda: SimpleNamespace(controls=SimpleNamespace(is_shuffle_enabled=False))
    assert not media.player_shuffle(False).ok
    assert called == [("shuffle", True)]


def test_absent_explicit_source_cannot_trigger_global_media_keys_or_local_playback(monkeypatch):
    calls = []
    window = SimpleNamespace(cfg=SimpleNamespace(source="yandex"), owns_control=lambda: False,
                             play_library=lambda: calls.append("local"))
    monkeypatch.setattr(media, "PLAYER", SimpleNamespace(window=window, hub=SimpleNamespace(call=lambda fn: fn())))

    async def absent():
        return None

    monkeypatch.setattr(media, "_session", absent)
    monkeypatch.setattr(media.winapi, "press", lambda keys: calls.append(keys))
    assert not media.next_track().ok
    assert not media.previous_track().ok
    assert not media.play().ok
    assert calls == []

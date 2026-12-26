"""The welcome setup's logic (dronedesk/setup): what is recommended, what it costs, and the installer, with a local
HTTP server and fake programs: no internet, no real models, no real settings."""
import http.server
import io
import json
import threading
from pathlib import Path

import pytest

from dronedesk.config import Settings
from dronedesk.setup import catalog, installer, planner


# ---------------------------------------------------------------- planner

def test_a_light_pc_gets_one_light_recogniser_and_the_small_chat_model():
    plan = planner.recommend(planner.Answers(language="en", tier="light", uses={"commands", "chat"}), set())
    assert "stt_gigaam" in plan.parts and "stt_qwen" not in plan.parts
    assert "llm_small" in plan.parts and "llm_big" not in plan.parts
    assert "piper_en" in plan.parts and "piper_ru" not in plan.parts
    assert not {"xtts", "chatterbox", "rvc_engine"} & set(plan.parts)


def test_never_the_small_and_the_big_model_at_once():
    for tier in ("light", "medium", "high"):
        parts = set(planner.recommend(planner.Answers(tier=tier, uses={"chat"}), set()).parts)
        assert len(parts & {"stt_gigaam", "stt_qwen"}) == 1
        assert len(parts & {"llm_small", "llm_big"}) == 1


def test_high_gets_the_accurate_recogniser_and_the_big_model():
    plan = planner.recommend(planner.Answers(tier="high", uses={"agent"}), set())
    assert "stt_qwen" in plan.parts and "llm_big" in plan.parts


def test_typing_only_needs_no_recogniser_and_no_chat_no_model():
    plan = planner.recommend(planner.Answers(voice_input=False, uses={"music"}), set())
    assert not {"stt_gigaam", "stt_qwen", "llm_small", "llm_big"} & set(plan.parts)
    assert plan.off["stt_qwen"] and plan.off["llm_small"]


def test_both_languages_get_both_voices():
    plan = planner.recommend(planner.Answers(language="ru", languages={"en"}), set())
    assert {"piper_ru", "piper_en"} <= set(plan.parts)


def test_drone_voices_only_with_the_users_pack_and_before_what_needs_them():
    without = planner.recommend(planner.Answers(tier="medium", language="ru"), set())
    assert "rvc_engine" not in without.parts and "xtts" not in without.parts
    plan = planner.recommend(planner.Answers(tier="medium", language="ru"), {"rvc_voices"})
    assert plan.parts.index("rvc_voices") < plan.parts.index("rvc_engine") < plan.parts.index("xtts")


def test_totals_count_downloads_only_for_what_is_missing():
    parts = ["piper_en", "stt_gigaam"]
    full = planner.totals(parts, set())
    assert full["download_mb"] == catalog.BY_ID["piper_en"].download_mb + catalog.BY_ID["stt_gigaam"].download_mb
    assert planner.totals(parts, {"stt_gigaam"})["download_mb"] == catalog.BY_ID["piper_en"].download_mb
    assert planner.totals(parts, set(parts))["ram_mb"] == full["ram_mb"]  # memory is the same, installed or not


def test_the_memory_meter():
    assert planner.fits(3000, 16) == "ok"
    assert planner.fits(10500, 16) == "tight"
    assert planner.fits(13000, 16) == "over"


def test_answers_go_into_the_settings():
    settings = Settings()
    answers = planner.Answers(language="ru", name="  Сардор  ", fandom="new", source="friend", uses={"chat"}, tier="light")
    planner.settings_for(settings, answers, ["piper_ru", "stt_gigaam", "llm_small"], "light")
    assert settings.ui.language == "ru" and settings.ui.egg_mode == "minimal"
    assert settings.profile.name == "Сардор" and settings.profile.welcome_done
    assert settings.stt.backend == "gigaam" and settings.ai.enabled and settings.ai.model == "granite4.1:3b"
    assert settings.voice.backend == "piper"  # no voice pack: plain Piper rather than a silent drone
    assert settings.performance.tier == "auto" and settings.performance.applied == ""


def test_a_tier_above_the_pc_is_kept_as_the_users_own_choice():
    settings = Settings()
    planner.settings_for(settings, planner.Answers(tier="medium"), [], "light")
    assert settings.performance.tier == "medium"


def test_old_settings_never_show_the_welcome_but_a_new_install_does(tmp_path):
    assert Settings._from_dict({"ui": {}}).profile.welcome_done  # an existing user (no "profile" yet)
    assert not Settings().profile.welcome_done
    settings = Settings()
    settings.save()
    assert not Settings.load().profile.welcome_done


# ---------------------------------------------------------------- installer

class _Files(http.server.BaseHTTPRequestHandler):
    blobs: dict[str, bytes] = {}
    cut_after: int | None = None  # serve only this many bytes once (a broken connection)

    def do_GET(self):  # noqa: N802
        blob = self.blobs.get(self.path)
        if blob is None:
            self.send_error(404)
            return
        start = int(self.headers.get("Range", "bytes=0-")[6:].rstrip("-") or 0)
        body = blob[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if _Files.cut_after is not None:
            body, _Files.cut_after = body[:_Files.cut_after], None
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def server():
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Files)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _part(monkeypatch, base, blobs: dict[str, bytes]):
    _Files.blobs = {f"/{name}": data for name, data in blobs.items()}
    part = catalog.Part("test", "voice", ("т", "t"), ("", ""), 0,
                        files=tuple(catalog.File(f"{base}/{n}", f"models/test/{n}", len(d)) for n, d in blobs.items()))
    monkeypatch.setitem(catalog.BY_ID, "test", part)
    return part


def test_downloads_land_whole_and_report_progress(tmp_path, server, monkeypatch):
    _part(monkeypatch, server, {"a.onnx": b"x" * 3_000_000, "a.json": b"{}"})
    events = []
    results = installer.Installer(["test"], events.append, root=tmp_path).run()
    assert results == {"test": "done"}
    assert (tmp_path / "models/test/a.onnx").stat().st_size == 3_000_000
    assert not list(tmp_path.rglob("*.part"))
    assert events[-1].state == "done"


def test_a_broken_download_fails_cleanly_and_a_retry_continues(tmp_path, server, monkeypatch):
    _part(monkeypatch, server, {"big.bin": bytes(range(256)) * 8000})
    _Files.cut_after = 500_000
    events = []
    assert installer.Installer(["test"], events.append, root=tmp_path).run() == {"test": "failed"}
    assert not (tmp_path / "models/test/big.bin").exists()  # nothing half-made where DroneDesk looks
    assert (tmp_path / "models/test/big.bin.part").stat().st_size == 500_000
    assert installer.Installer(["test"], events.append, root=tmp_path).run() == {"test": "done"}
    assert (tmp_path / "models/test/big.bin").read_bytes() == bytes(range(256)) * 8000


def test_cancel_stops_and_keeps_what_was_downloaded(tmp_path, server, monkeypatch):
    _part(monkeypatch, server, {"big.bin": b"y" * 5_000_000})
    cancel = threading.Event()
    run = installer.Installer(["test"], lambda e: cancel.set() if e.state == "working" else None, root=tmp_path, cancel=cancel)
    assert run.run() == {"test": "cancelled"}
    assert not (tmp_path / "models/test/big.bin").exists()


def test_a_part_whose_requirement_failed_is_skipped():
    events = []
    run = installer.Installer(["rvc_engine"], events.append, root=Path("."), installed=lambda part, root: False)
    assert run.run() == {"rvc_voices": "failed", "rvc_engine": "skipped"}
    assert events[0].code == "need_pack"


def test_what_is_there_is_not_downloaded_again():
    run = installer.Installer(["piper_en"], lambda e: None, installed=lambda part, root: True,
                              opener=lambda *a, **k: pytest.fail("no download"))
    assert run.run() == {"piper_en": "there"}


def test_ollama_pull_reports_layers_and_says_when_ollama_is_missing(tmp_path):
    lines = [{"status": "pulling manifest"}, {"status": "pulling a", "digest": "a", "total": 100, "completed": 40},
             {"status": "pulling a", "digest": "a", "total": 100, "completed": 100}, {"status": "success"}]

    def opener(request, timeout=0):
        url = request if isinstance(request, str) else request.full_url
        return io.BytesIO(b"{}") if url.endswith("/api/version") else io.BytesIO(b"\n".join(json.dumps(x).encode() for x in lines))

    events = []
    assert installer.Installer(["llm_small"], events.append, root=tmp_path, opener=opener,
                               installed=lambda part, root: False).run() == {"llm_small": "done"}
    assert (events[-2].done, events[-2].total) == (100, 100)

    def down(*_a, **_k):
        raise OSError("refused")

    events = []
    run = installer.Installer(["llm_small"], events.append, root=tmp_path, opener=down, installed=lambda part, root: False,
                              ollama_exe="", popen=lambda *a, **k: pytest.fail("no ollama to start"))
    assert run.run() == {"llm_small": "failed"}
    assert events[-1].code == "no_ollama"


def test_a_venv_is_unfinished_until_pip_is_done(tmp_path):
    part = catalog.Part("env", "drones", ("", ""), ("", ""), 0, kind="venv", venv=".venv-x", requirements="r.txt")
    (tmp_path / ".venv-x" / "Scripts").mkdir(parents=True)
    (tmp_path / ".venv-x" / "Scripts" / "python.exe").write_text("")
    assert catalog.installed(part, tmp_path)
    (tmp_path / ".venv-x" / installer.UNFINISHED).write_text("")
    assert not catalog.installed(part, tmp_path)


def test_voice_pack_import(tmp_path):
    pack = tmp_path / "pack"
    for folder in ("uzi", "en/uzi", "n"):
        (pack / folder).mkdir(parents=True)
        (pack / folder / "voice.pth").write_bytes(b"m")
        (pack / folder / "voice.index").write_bytes(b"i")
    (pack / "rmvpe.pt").write_bytes(b"r")
    root = tmp_path / "app"
    assert installer.import_pack(pack, root) == ["uzi", "n"]
    assert (root / "models/rvc/en/uzi/voice.pth").is_file() and (root / "models/rvc/rmvpe.pt").is_file()
    assert catalog.voice_pack_drones(root) == ["uzi", "n"]
    assert installer.import_pack(tmp_path / "pack" / "n", tmp_path / "app2") == ["n"]
    assert installer.import_pack(tmp_path, tmp_path / "app3") == []


# ------------------------------------------------------------------ the window (dronedesk/ui/welcome.py)

def _window(monkeypatch, pc_tier="light", have=(), results=None, again=False, settings=None):
    import time

    from PySide6.QtWidgets import QApplication

    from dronedesk.config import Settings
    from dronedesk.setup import pc as pc_look
    from dronedesk.ui import welcome

    class Fake:
        def __init__(self, parts, on_event, cancel=None, **_):
            self.parts, self.on_event = catalog.needs(parts), on_event

        def run(self):
            out = {}
            for p in self.parts:
                out[p] = (results or {}).get(p, "done")
                self.on_event(installer.Event(p, out[p]))
            return out

    found = pc_look.Pc(cpu="Test CPU", cores=4, threads=8, ram_gb=16, graphics=["Test"], disk_free_gb=100, tier=pc_tier)
    settings = settings or Settings()
    window = welcome.Welcome(settings, again=again, look=lambda: found, make_installer=Fake,
                             installed=lambda part, root=None: part.id in have)
    window._mic_on = lambda on: None

    def wait(check, seconds=5.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not check():
            QApplication.processEvents()
            time.sleep(0.01)
        assert check()

    wait(lambda: window.pc is not None)
    return window, settings, wait


def test_the_welcome_walks_through_and_keeps_the_answers(monkeypatch):
    from dronedesk.config import Settings
    from dronedesk.ui import welcome

    window, settings, wait = _window(monkeypatch)
    window._go(welcome.YOU)
    window.name_edit.setText("Alex")
    window._forward()
    window._set_fandom("new")
    window._set_source("github")
    window._go(welcome.PACKAGE)
    assert "stt_gigaam" in window.chosen and "stt_qwen" not in window.chosen  # light: the small recogniser
    window._forward()  # starts the install
    wait(lambda: not window._running and window.results)
    window._forward()
    assert window._page == welcome.DONE
    window._forward()
    assert window.finished_ok
    saved = Settings.load()  # the temporary data folder (conftest)
    assert saved.profile.welcome_done and saved.profile.name == "Alex" and saved.profile.source == "github"
    assert saved.ui.egg_mode == "minimal" and saved.stt.backend == "gigaam"


def test_a_small_and_a_big_model_are_never_both_chosen(monkeypatch):
    from dronedesk.ui import welcome

    window, _s, _w = _window(monkeypatch, pc_tier="high")
    window._go(welcome.PACKAGE)
    assert "stt_qwen" in window.chosen
    window._toggle_part("stt_gigaam", True)
    assert "stt_gigaam" in window.chosen and "stt_qwen" not in window.chosen
    window._toggle_part("llm_small", True)
    assert not {"llm_small", "llm_big"} <= set(window.chosen)


def test_a_license_is_never_accepted_for_the_user(monkeypatch):
    from dronedesk.ui import welcome

    window, _s, _w = _window(monkeypatch, pc_tier="medium", have={"rvc_voices", "rvc_engine"})
    window._go(welcome.PACKAGE)
    assert "xtts" in window.chosen
    window._agreed_all()
    assert "xtts" not in window.chosen  # not ticked by the user: left out
    window.agreed.add("xtts")
    window._toggle_part("xtts", True)
    window._agreed_all()
    assert "xtts" in window.chosen


def test_a_failed_part_is_named_and_the_rest_still_saved(monkeypatch):
    from dronedesk.config import Settings
    from dronedesk.ui import welcome

    window, _s, wait = _window(monkeypatch, results={"llm_small": "failed"})
    window._go(welcome.PACKAGE)
    window._forward()
    wait(lambda: not window._running and window.results)
    assert window.retry.isVisibleTo(window) and window.next.isEnabled()
    saved = Settings.load()
    assert saved.profile.welcome_done and not saved.ai.enabled  # no chat model: chat stays off rather than failing


def test_skip_never_asks_again(monkeypatch):
    from dronedesk.config import Settings

    window, _s, _w = _window(monkeypatch)
    window._skip()
    assert Settings.load().profile.welcome_done and not window.finished_ok


def test_the_language_switch_rebuilds_every_word(monkeypatch):
    from dronedesk import i18n
    from dronedesk.ui import welcome

    window, _s, _w = _window(monkeypatch)
    window.lang.setCurrentIndex(0)
    assert not i18n.en() and window.next.text() == "Начать"
    window.lang.setCurrentIndex(1)
    assert i18n.en() and window.next.text() == "Let's go"
    assert welcome.host_line("light", ram="16").startswith("16 GB")


def test_pip_sizes_are_read():
    assert installer.downloaded_mb("Downloading torch-2.4.1+cpu-cp312-win_amd64.whl (204.4 MB)") == 204.4
    assert installer.downloaded_mb("Downloading numpy-2.whl (1.5 GB)") == 1536
    assert installer.downloaded_mb("Downloading six.whl (11 kB)") == 11 / 1024
    assert installer.downloaded_mb("Collecting torch (204.4 MB)") == 0


def test_pip_progress_moves_against_the_estimate(tmp_path):
    class Process:
        stdout = iter(["Collecting torch", "Downloading torch.whl (600 MB)", "Downloading x.whl (2 GB)", "Successfully installed"])

        def wait(self):
            return 0

    events = []
    run = installer.Installer([], events.append, root=tmp_path, popen=lambda *a, **k: Process())
    run._command("rvc_engine", ["pip"], ("", ""), estimate_mb=1000)
    working = [e for e in events if e.total]
    assert working[0].done < working[1].done <= 0.95 * working[1].total  # never shown as finished before it is


def test_remove_frees_only_the_parts_own_files(tmp_path):
    part = catalog.BY_ID["stt_gigaam"]
    for file in part.files:
        (tmp_path / file.target).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file.target).write_bytes(b"x" * 1024)
    neighbour = tmp_path / "models" / "keep.bin"
    neighbour.write_bytes(b"k")
    assert installer.remove(part, tmp_path) > 0
    assert not any((tmp_path / f.target).exists() for f in part.files) and neighbour.exists()

    env = catalog.BY_ID["rvc_engine"]
    (tmp_path / env.venv / "Scripts").mkdir(parents=True)
    (tmp_path / env.venv / "Scripts" / "python.exe").write_bytes(b"p" * 2048)
    installer.remove(env, tmp_path)
    assert not (tmp_path / env.venv).exists()

    deleted = []
    assert installer.remove(catalog.BY_ID["llm_big"], tmp_path, ollama_delete=deleted.append) > 0
    assert deleted == ["granite4.1:8b"]
    for never in ("rvc_voices", "chatterbox"):
        assert not installer.removable(catalog.BY_ID[never])
        with pytest.raises(ValueError):
            installer.remove(catalog.BY_ID[never], tmp_path)


def test_an_unused_model_can_be_removed_only_after_asking(monkeypatch):
    import time

    from PySide6.QtWidgets import QApplication, QPushButton

    from dronedesk.ui import welcome

    window, _s, wait = _window(monkeypatch, have={"stt_qwen", "piper_ru"})
    gone, answers = [], [False, True]
    window._remove = lambda part: gone.append(part.id) or 3800.0
    window._confirm = lambda *_: answers.pop(0)
    window._go(welcome.PACKAGE)
    assert "stt_qwen" not in window.chosen  # light PC: the big recogniser is not chosen
    buttons = [b for b in window.findChildren(QPushButton) if b.accessibleName().endswith("Qwen3-ASR (accurate)")
               or "Qwen3-ASR" in b.accessibleName()]
    assert len(buttons) == 1
    assert not [b for b in window.findChildren(QPushButton) if "Piper" in b.accessibleName()]  # chosen: never offered
    free = window.pc.disk_free_gb
    window._remove_part("stt_qwen")  # "Cancel"
    window._remove_part("stt_qwen")  # "Remove"
    wait(lambda: "stt_qwen" not in window.installed)
    assert gone == ["stt_qwen"] and window.pc.disk_free_gb > free

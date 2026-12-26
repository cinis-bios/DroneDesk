"""The sandbox for the agent's code (dronedesk/sandbox), run for real on Windows: what it must not reach, it does not.

These start real AppContainer processes. The one-time setup opens the Python installation (read and run) and a test
folder to the DroneDesk.Sandbox container only; Sandbox.revoke() takes that back.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

from dronedesk.tools.base import Param, Registry, Result, Tool

windows = pytest.mark.skipif(os.name != "nt", reason="the sandbox is Windows only")


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    from dronedesk.sandbox import Sandbox

    return Sandbox(tmp_path_factory.mktemp("sandbox"), memory_mb=256, cpu_seconds=3, wall_seconds=10)


@windows
def test_it_runs_code_and_keeps_its_files(box):
    o = box.run("print(6 * 7)\nopen('answer.txt', 'w').write('42')")
    assert o.ok and o.stdout.strip() == "42" and o.files == ["answer.txt"]
    assert (o.folder / "answer.txt").read_text() == "42"


@windows
def test_no_network(box):
    o = box.run("import socket\ntry:\n socket.create_connection(('1.1.1.1', 80), timeout=3); print('OPEN')\n"
                "except OSError as e: print('closed')")
    assert o.stdout.strip() == "closed"


@windows
def test_no_name_lookup(box):
    o = box.run("import socket\ntry: socket.gethostbyname('example.com'); print('OPEN')\nexcept OSError: print('closed')")
    assert o.stdout.strip() == "closed"


@windows
def test_the_users_folders_are_closed(box):
    home = Path.home()
    code = (f"import os\nfor p in [{str(home / 'Documents')!r}, {str(home / 'Desktop')!r}]:\n"
            f"    try: os.listdir(p); print('OPEN', p)\n    except OSError: print('closed')\n"
            f"try: open({str(home / 'Desktop' / 'sandbox_probe.txt')!r}, 'w').write('x'); print('WROTE')\n"
            f"except OSError: print('closed')")
    o = box.run(code)
    assert o.stdout.split() == ["closed", "closed", "closed"]
    assert not (home / "Desktop" / "sandbox_probe.txt").exists()


@windows
def test_it_cannot_start_programs(box):
    o = box.run("import subprocess\ntry: subprocess.run(['cmd', '/c', 'echo hi']); print('STARTED')\n"
                "except OSError: print('blocked')")
    assert o.stdout.strip() == "blocked"


@windows
def test_none_of_droneDesks_environment_reaches_it(box, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-never-leak")
    o = box.run("import os\nprint('LEAK' if any('sk-should' in v for v in os.environ.values()) else 'clean')")
    assert o.stdout.strip() == "clean"


@windows
def test_memory_limit(box):
    o = box.run("x = bytearray(400 * 1024 * 1024)\nprint('allocated')")
    assert not o.ok and o.reason == "memory" and "allocated" not in o.stdout


@windows
def test_runaway_loop_is_stopped(box):
    o = box.run("while True: pass")
    assert not o.ok and o.reason == "timeout" and o.seconds < 15


@windows
def test_cancel_kills_it_at_once(box):
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    o = box.run("import time\ntime.sleep(30)", cancel=cancel)
    assert o.reason == "cancelled" and o.seconds < 5


@windows
def test_inputs_are_copies_next_to_the_script(box):
    o = box.run("print(open('data.csv').read().count(','))", inputs={"data.csv": b"a,b,c\n1,2,3\n"})
    assert o.stdout.strip() == "4"


# ------------------------------------------------------------------------------------------------- the code.run tool

class FakeBox:
    def __init__(self, outcome):
        self.outcome, self.seen = outcome, []

    def run(self, code, inputs, cancel=None):
        self.seen.append((code, inputs))
        return self.outcome


def _registry(outcome, check_path=None):
    from dronedesk.sandbox import Outcome  # noqa: F401
    from dronedesk.tools import code

    box = FakeBox(outcome)
    registry = Registry()
    code.register(registry, lambda: box, check_path=check_path)
    return registry, box


def _outcome(**kw):
    from dronedesk.sandbox import Outcome

    base = dict(ok=True, exit_code=0, stdout="42\n", stderr="", seconds=0.2, folder=Path("run-1"), files=[], reason="")
    base.update(kw)
    return Outcome(**base)


def test_the_tool_hands_back_what_was_printed():
    registry, box = _registry(_outcome())
    result = registry.execute("code.run", {"code": "print(42)"})
    assert result.ok and result.data["stdout"] == "42" and box.seen == [("print(42)", {})]


def test_a_failure_says_why_without_the_traceback():
    registry, _box = _registry(_outcome(ok=False, exit_code=1, stdout="", stderr="Traceback...\nZeroDivisionError: x",
                                        reason="error"))
    result = registry.execute("code.run", {"code": "1/0"})
    assert not result.ok and result.data["error"] == "ZeroDivisionError: x" and "Traceback" not in result.say


def test_files_outside_the_approved_folders_are_refused(tmp_path):
    def guard(path):
        raise PermissionError("outside")

    registry, box = _registry(_outcome(), check_path=guard)
    result = registry.execute("code.run", {"code": "print(1)", "inputs": [str(tmp_path / "secret.txt")]})
    assert not result.ok and box.seen == []


def test_approved_files_are_copied_in(tmp_path):
    source = tmp_path / "data.txt"
    source.write_text("hello")
    registry, box = _registry(_outcome(), check_path=lambda p: Path(p))
    registry.execute("code.run", {"code": "print(1)", "inputs": [str(source)]})
    assert box.seen[0][1] == {"data.txt": b"hello"}


def test_the_agent_must_ask_and_the_output_counts_as_outside_text():
    from dronedesk.agent import catalog
    from dronedesk.tools import build_registry

    registry = build_registry(aliases=None, screenshot_dir=Path("."))
    tool = registry.get("code.run")
    assert catalog.asks_from_agent(tool) and catalog.reads_outside(tool.id)
    assert "code.run" in {t.id for t in catalog.choose("посчитай сумму чисел скриптом", registry)}
    assert "Запустить скрипт" in tool.confirm_text({"code": "a\nb"})

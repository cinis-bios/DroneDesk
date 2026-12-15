"""The choice that goes with the PC (dronedesk/hardware.py) and what setup does with it. No card is needed: nvidia-smi's
answer is written by hand, and nothing is downloaded."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import setup_hardware  # noqa: E402

from dronedesk import hardware  # noqa: E402
from dronedesk.config import Settings  # noqa: E402


@pytest.mark.parametrize("vram, llm, voice", [
    (2048, "granite4.1:3b", False),
    (4096, "granite4.1:3b", True),
    (6144, "granite4.1:3b", True),
    (8188, "granite4.1:8b", True),
    (24564, "granite4.1:8b", True),
])
def test_the_choice_follows_the_memory_of_the_card(vram, llm, voice):
    chosen = hardware.plan(hardware.Gpu("NVIDIA", vram))
    assert (chosen.llm, chosen.voice_on_gpu) == (llm, voice)


def test_no_card_means_everything_stays_as_it_was():
    settings = Settings()
    assert hardware.apply(settings, hardware.plan(None)) == []
    assert settings.ai.model == "granite4.1:3b" and settings.voice.device == "auto"


def test_nvidia_smi_lines_are_read_and_the_largest_card_wins():
    gpu = hardware.parse("NVIDIA GeForce RTX 2050, 4096\nNVIDIA GeForce RTX 4060, 8188\n")
    assert gpu == hardware.Gpu("NVIDIA GeForce RTX 4060", 8188)
    assert hardware.parse("") is None
    assert hardware.parse("NVIDIA-SMI has failed because it couldn't communicate with the driver.") is None


def test_a_broken_nvidia_smi_is_the_same_as_no_card(monkeypatch):
    def broken(*args, **kwargs):
        raise subprocess.TimeoutExpired("nvidia-smi", 20)

    monkeypatch.setattr(hardware, "_nvidia_smi", lambda: "nvidia-smi")
    monkeypatch.setattr(hardware.subprocess, "run", broken)
    assert hardware.detect() is None


def test_a_model_the_user_chose_is_left_alone():
    settings = Settings()
    settings.ai.model = "my-own:7b"
    hardware.apply(settings, hardware.plan(hardware.Gpu("NVIDIA", 8188)))
    assert settings.ai.model == "my-own:7b"


@pytest.fixture
def card(monkeypatch, tmp_path):
    """An 8 GB card, an empty data folder, and no downloads."""
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(hardware, "detect", lambda: hardware.Gpu("NVIDIA GeForce RTX 5050", 8151))
    monkeypatch.setattr(setup_hardware, "voice_to_gpu", lambda folder, build: None)


def test_setup_writes_the_big_model_only_when_it_is_installed(card, monkeypatch):
    monkeypatch.setattr(setup_hardware, "chat_model", lambda chosen: False)
    setup_hardware.main([])
    assert Settings.load().ai.model == "granite4.1:3b"
    monkeypatch.setattr(setup_hardware, "chat_model", lambda chosen: True)
    setup_hardware.main([])
    assert Settings.load().ai.model == "granite4.1:8b"


def test_setup_with_cpu_asked_for(card):
    setup_hardware.main(["--cpu"])
    assert Settings.load().voice.device == "cpu" and Settings.load().ai.model == "granite4.1:3b"


def test_a_gpu_build_that_fails_is_taken_back(monkeypatch, tmp_path):
    python = tmp_path / ".venv-rvc" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    installs = []
    monkeypatch.setattr(setup_hardware, "ROOT", tmp_path)
    monkeypatch.setattr(setup_hardware, "installed", lambda p: {"torch": "2.14.1+cpu"})
    monkeypatch.setattr(setup_hardware, "ask", lambda question: True)
    monkeypatch.setattr(setup_hardware, "works", lambda p: False)
    monkeypatch.setattr(setup_hardware, "pip_torch", lambda p, versions, build: installs.append(build) or True)
    setup_hardware.voice_to_gpu(".venv-rvc", "cu130")
    assert installs == ["cu130", "cpu"]

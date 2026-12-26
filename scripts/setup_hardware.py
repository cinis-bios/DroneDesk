"""Fits DroneDesk to this PC. Run by setup.bat and setup_voices.bat; safe to run again at any time.

    .venv\\Scripts\\python.exe scripts\\setup_hardware.py          looks, tells, asks
    .venv\\Scripts\\python.exe scripts\\setup_hardware.py --cpu    everything on the processor, whatever the card is
    .venv\\Scripts\\python.exe scripts\\setup_hardware.py --show   only says what it would do
    .venv\\Scripts\\python.exe scripts\\setup_hardware.py --tier   prints the performance tier; exit code 1 = Light

The performance tier (dronedesk/tiers.py) is found here too and kept in the settings: Light gets the fast voices (Piper and
RVC) and needs neither XTTS nor Chatterbox, so setup_voices.bat asks before installing them on a Light PC.

Without an NVIDIA card nothing is changed. With one: the chat model that fits its memory, and the GPU build of torch in the
voice environments that are already installed. Every download is named with its size and asked for first. If the GPU build
does not work on this PC, the processor build is put back.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dronedesk import hardware, tiers  # noqa: E402

# The versions the two voice environments were tested with stay; only the build changes. RTX 50 cards need cu128 or newer:
# torch 2.8 (XTTS) has it as cu128, torch 2.14 (RVC) as cu130.
ENVIRONMENTS = {".venv-xtts": "cu128", ".venv-rvc": "cu130"}
TORCH_PARTS = ("torch", "torchaudio", "torchvision")
CHECK = "import torch; assert torch.cuda.is_available(); x = torch.ones(8, device='cuda'); assert float((x @ x).cpu()) == 8"


def ask(question: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False  # nobody to ask: nothing is downloaded
    return input(f"{question} (y/n): ").strip().lower() in ("y", "д", "yes", "да")


def installed(python: Path) -> dict[str, str]:
    """torch and friends in that environment: name -> version without the build suffix."""
    code = ("from importlib import metadata\n"
            f"for name in {TORCH_PARTS!r}:\n"
            "    try: print(name, metadata.version(name))\n"
            "    except metadata.PackageNotFoundError: pass\n")
    done = subprocess.run([str(python), "-c", code], capture_output=True, text=True)
    return dict(line.split() for line in done.stdout.splitlines() if len(line.split()) == 2)


def works(python: Path) -> bool:
    return subprocess.run([str(python), "-c", CHECK], capture_output=True).returncode == 0


def pip_torch(python: Path, versions: dict[str, str], build: str) -> bool:
    wanted = [f"{name}=={version.split('+')[0]}+{build}" for name, version in versions.items()]
    return subprocess.run([str(python), "-m", "pip", "install", "--force-reinstall", "--no-deps", *wanted,
                           "--index-url", f"https://download.pytorch.org/whl/{build}"]).returncode == 0


def voice_to_gpu(folder: str, build: str) -> None:
    python = ROOT / folder / "Scripts" / "python.exe"
    if not python.is_file():
        return
    versions = installed(python)
    if "torch" not in versions:
        return
    if versions["torch"].endswith(f"+{build}") and works(python):
        print(f"[есть] {folder}: видеокарта уже используется")
        return
    if not ask(f"Скачать torch для видеокарты в {folder}? Это около 3 ГБ с download.pytorch.org"):
        print(f"       {folder}: остаётся на процессоре")
        return
    if pip_torch(python, versions, build) and works(python):
        print(f"       {folder}: готово, голос будет считаться на видеокарте")
        return
    print(f"       {folder}: видеокарта не заработала (часто помогает обновить драйвер NVIDIA). Возвращаю версию для процессора...")
    pip_torch(python, versions, "cpu")


def chat_model(chosen: hardware.Plan) -> bool:
    """True when the model of the plan is installed in Ollama."""
    program = shutil.which("ollama")
    if not program:
        print(f"Для разговоров поставьте Ollama (ollama.com) и выполните: ollama pull {chosen.llm}")
        return False
    listed = subprocess.run([program, "list"], capture_output=True, text=True, errors="replace").stdout
    if any(line.split()[:1] == [chosen.llm] for line in listed.splitlines()):
        print(f"[есть] Модель для разговоров: {chosen.llm}")
        return True
    if not ask(f"Скачать модель для разговоров {chosen.llm}? Около {chosen.llm_download_gb} ГБ через Ollama"):
        return False
    return subprocess.run([program, "pull", chosen.llm]).returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--tier", action="store_true")
    options = parser.parse_args(argv)

    from dronedesk.config import Settings

    gpu = hardware.detect()
    ram = tiers.ram_gb()
    tier = tiers.pick(ram, gpu)
    if options.tier:
        print(tier)
        return 1 if tier == "light" else 0
    names = {"light": "Лёгкий: быстрые голоса (Piper и RVC)", "medium": "Средний: живые голоса (Chatterbox, XTTS)",
             "high": "Высокий: живые голоса на видеокарте и большая модель для разговоров"}
    print(f"Память: {ram:.0f} ГБ. Производительность: {names[tier]}. Её можно сменить в Настройках, Голос.")
    if not options.show:
        settings = Settings.load()
        if settings.performance.detected != tier:
            settings.performance.detected = tier
            settings.save()
    chosen = hardware.plan(gpu)
    if gpu is None:
        print("Видеокарты NVIDIA нет: всё работает на процессоре, ничего менять не нужно.")
        return 0
    print(f"Видеокарта: {gpu.name}, {gpu.vram_mb / 1024:.0f} ГБ видеопамяти.")
    if not chosen.voice_on_gpu:
        print("Для моделей этого мало: всё остаётся на процессоре.")
    else:
        print(f"Рекомендуется: разговоры {chosen.llm}, голоса дронов на видеокарте. Распознавание речи остаётся на процессоре.")
    if options.show:
        return 0
    if options.cpu or (chosen.voice_on_gpu and sys.stdin and sys.stdin.isatty() and not ask("Использовать видеокарту?")):
        chosen = hardware.plan(None)
        chosen = hardware.Plan(gpu, chosen.llm, chosen.llm_download_gb, False)

    have_model = chat_model(chosen) if chosen.voice_on_gpu else True
    settings = Settings.load()
    wanted = chosen if have_model else hardware.Plan(gpu, settings.ai.model, 0, chosen.voice_on_gpu)  # never a missing model
    changed = hardware.apply(settings, wanted)
    if changed:
        settings.save()
        print("Записано в настройки:", ", ".join(changed))
    if chosen.voice_on_gpu:
        for folder, build in ENVIRONMENTS.items():
            voice_to_gpu(folder, build)
    return 0


if __name__ == "__main__":
    sys.exit(main())

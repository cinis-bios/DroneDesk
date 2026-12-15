"""Installs the speech models DroneDesk needs - explicitly, with sizes, from official sources.

    .venv\\Scripts\\python.exe scripts\\setup_models.py              asks which recogniser
    .venv\\Scripts\\python.exe scripts\\setup_models.py --stt qwen   or gigaam, or both

Nothing is downloaded silently: each file is named with its size before it is fetched, and anything already present is
left alone. Two recognisers, one voice:

* Qwen3-ASR-1.7B (int4): what the program was tuned on. More accurate with short names and English words in a Russian
  sentence, about 2 s per phrase on a processor, 3.9 GB.
* GigaAM-Multilingual (int8): smaller and faster (0.3 s), 0.6 GB, rougher with names.
* The voice: ru_RU-dmitri-medium (Piper), 63 MB.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"

QWEN_REPO = "andrewleech/qwen3-asr-1.7b-onnx"  # Apache-2.0; the repo also holds FP32 copies (tens of GB): only these are taken
QWEN_FILES = ("encoder.int4.onnx", "decoder_init.int4.onnx", "decoder_step.int4.onnx", "decoder_weights.int4.data",
              "embed_tokens.bin", "tokenizer.json", "tokenizer_config.json", "vocab.json", "added_tokens.json",
              "config.json", "preprocessor_config.json", "README.md")
GIGAAM_REPO = "istupakov/gigaam-multilingual-large-ctc-onnx"  # MIT; Russian + English
GIGAAM_FILES = ("config.json", "multilingual_vocab.txt", "multilingual_large_ctc.int8.onnx", "multilingual_large_ctc.yaml")
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/ru/ru_RU/dmitri/medium/"
PIPER_FILES = ("ru_RU-dmitri-medium.onnx", "ru_RU-dmitri-medium.onnx.json")
NORI1_PIPER = ROOT.parent / "_archive" / "nori" / "resources" / "piper"


def fetch(url: str, target: Path) -> None:
    tmp = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as response, open(tmp, "wb") as out:  # noqa: S310
        shutil.copyfileobj(response, out)
    tmp.replace(target)


def choose_recogniser(argv: list[str] | None = None) -> str:
    """"qwen", "gigaam" or "both": from --stt, or asked (Enter = Qwen) when there is a person to ask."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stt", choices=("qwen", "gigaam", "both"))
    choice = parser.parse_args(argv).stt
    if choice:
        return choice
    if not sys.stdin or not sys.stdin.isatty():
        return "qwen"
    print("Какое распознавание речи установить?\n"
          "  1  Qwen3-ASR   точнее (короткие имена, английские слова), ~2 с на фразу, 3,9 ГБ   [рекомендуется]\n"
          "  2  GigaAM      быстрее (~0,3 с), 0,6 ГБ, грубее с именами\n"
          "  3  оба")
    answer = input("Номер (Enter = 1): ").strip()
    return {"2": "gigaam", "3": "both"}.get(answer, "qwen")


def install_qwen() -> None:
    folder = MODELS / "qwen3-asr-17"
    from dronedesk.speech import qwen_asr

    if qwen_asr.available(folder):
        print("[есть] Распознавание речи: Qwen3-ASR-1.7B")
        return
    print(f"[загрузка] Распознавание речи: Qwen3-ASR-1.7B int4 (~3,9 ГБ) с huggingface.co/{QWEN_REPO} ...\n"
          "           это несколько минут; прерванную загрузку можно продолжить повторным запуском")
    from huggingface_hub import snapshot_download

    snapshot_download(QWEN_REPO, local_dir=str(folder), allow_patterns=list(QWEN_FILES))
    if not qwen_asr.available(folder):
        raise RuntimeError("Qwen3-ASR скачан не полностью: запустите setup.bat ещё раз")
    print("           готово")


def install_gigaam() -> None:
    folder = MODELS / "gigaam-ml"
    if (folder / "multilingual_large_ctc.int8.onnx").is_file():
        print("[есть] Распознавание речи: GigaAM-Multilingual")
        return
    print(f"[загрузка] Распознавание речи: GigaAM-Multilingual (~592 МБ) с huggingface.co/{GIGAAM_REPO} ...")
    from huggingface_hub import snapshot_download

    snapshot_download(GIGAAM_REPO, local_dir=str(folder), allow_patterns=list(GIGAAM_FILES))
    print("           готово")


def install_voice() -> None:
    piper_dir = MODELS / "piper"
    piper_dir.mkdir(exist_ok=True)
    for name in PIPER_FILES:
        target = piper_dir / name
        if target.is_file():
            print(f"[есть] Голос: {name}")
        elif (NORI1_PIPER / name).is_file():
            shutil.copy2(NORI1_PIPER / name, target)
            print(f"[копия] Голос: {name} - взят из старой NORI 1")
        else:
            size = "~63 МБ" if name.endswith(".onnx") else "<1 МБ"
            print(f"[загрузка] Голос: {name} ({size}) с huggingface.co/rhasspy/piper-voices ...")
            fetch(PIPER_BASE + name, target)
            print("           готово")


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(ROOT))
    MODELS.mkdir(exist_ok=True)
    choice = choose_recogniser(argv)
    if choice in ("qwen", "both"):
        install_qwen()
    if choice in ("gigaam", "both"):
        install_gigaam()
    install_voice()
    print("\nМодели речи установлены. Проверить готовность: run.bat, затем меню в трее → Дополнительно → Проверка готовности,"
          "\nили: .venv\\Scripts\\python.exe -m dronedesk --check")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001
        print(f"\nОшибка: {error}\nПроверьте интернет и запустите setup.bat ещё раз.")
        sys.exit(1)

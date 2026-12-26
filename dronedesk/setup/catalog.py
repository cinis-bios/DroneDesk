"""Every part the welcome setup can install: what it is for, how big it is, how much memory it takes while DroneDesk
runs, where it comes from, and how to tell that it is already there.

Sizes are the real file sizes (bytes, measured 2026-12-22 on the reference install). Memory figures are measured on the
reference laptop (i7-1185G7, 16 GB) with DroneDesk running: "ram_mb" is what the part adds while it is loaded.

Nothing here downloads anything; installer.py does, only for the parts the user ticked.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
HF = "https://huggingface.co"
PIPER = f"{HF}/rhasspy/piper-voices/resolve/v1.0.0"
DRONES = ("uzi", "v", "n", "j", "cyn")
BASE_RAM_MB = 700  # DroneDesk itself (the window, Piper, the media player) before any optional part
SYSTEM_RAM_MB = 4500  # what Windows and a browser or two keep for themselves: never counted as free for DroneDesk


@dataclass(frozen=True)
class File:
    url: str
    target: str  # relative to the program folder
    size: int  # bytes
    also: tuple[int, ...] = ()  # other sizes of a copy already on the disk that are fine too

    def there(self, root: Path) -> bool:
        path = root / self.target
        return path.is_file() and path.stat().st_size in (self.size, *self.also)


@dataclass(frozen=True)
class Part:
    id: str
    group: str  # "voice" | "hearing" | "brain" | "drones" | "expressive"
    title: tuple[str, str]  # (Russian, English)
    purpose: tuple[str, str]
    ram_mb: int
    kind: str = "files"  # "files" | "ollama" | "venv" | "import" | "external"
    files: tuple[File, ...] = ()
    extra_mb: int = 0  # downloaded on top of the files (a Python environment, an Ollama model)
    model: str = ""  # kind "ollama": the model name
    requirements: str = ""  # kind "venv": requirements file, relative to the program folder
    venv: str = ""  # kind "venv": its folder
    requires: tuple[str, ...] = ()
    agreement: tuple[str, str] = ("", "")  # a license the user must accept themselves before it is installed
    license_url: str = ""
    note: tuple[str, str] = ("", "")  # shown under the part: a limit worth knowing

    @property
    def download_mb(self) -> int:
        return round(sum(f.size for f in self.files) / 2**20) + self.extra_mb

    def text(self, en: bool) -> tuple[str, str]:
        return (self.title[en], self.purpose[en])


def _hf(repo: str, names: dict[str, int], folder: str, revision: str) -> tuple[File, ...]:
    """Always a fixed commit: a file changed upstream would no longer match its size here, and no download would pass."""
    return tuple(File(f"{HF}/{repo}/resolve/{revision}/{name}", f"models/{folder}/{name}", size, ALSO.get(name, ()))
                 for name, size in names.items())


QWEN_FILES = {"encoder.int4.onnx": 1270241779, "decoder_init.int4.onnx": 356165, "decoder_step.int4.onnx": 355662,
              "decoder_weights.int4.data": 2226321408, "embed_tokens.bin": 622329856, "tokenizer.json": 11429377,
              "tokenizer_config.json": 12488, "vocab.json": 2776833, "added_tokens.json": 1566, "config.json": 1251,
              "preprocessor_config.json": 298, "README.md": 3379}
GIGAAM_FILES = {"config.json": 152, "multilingual_vocab.txt": 393, "multilingual_large_ctc.int8.onnx": 591644782,
                "multilingual_large_ctc.yaml": 1180}
XTTS_FILES = {"LICENSE.txt": 4014, "config.json": 4368, "vocab.json": 361219, "speakers_xtts.pth": 7754818,
              "model.pth": 1867929118}
ALSO = {"model.pth": (1867929383,)}  # the copy on the reference install

PARTS: tuple[Part, ...] = (
    Part("piper_ru", "voice", ("Русский голос (Piper)", "Russian base voice (Piper)"),
         ("Основа её речи по-русски. Быстрый, работает на любом компьютере.",
          "What she speaks Russian with. Fast on any PC."), 120,
         files=(File(f"{PIPER}/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx", "models/piper/ru_RU-dmitri-medium.onnx", 63201294),
                File(f"{PIPER}/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json", "models/piper/ru_RU-dmitri-medium.onnx.json", 4824))),
    Part("piper_en", "voice", ("Английский голос (Piper)", "English base voice (Piper)"),
         ("Основа её речи по-английски.", "What she speaks English with. Fast on any PC."), 120,
         files=(File(f"{PIPER}/en/en_US/amy/low/en_US-amy-low.onnx", "models/piper/en_US-amy-low.onnx", 63104526),
                File(f"{PIPER}/en/en_US/amy/low/en_US-amy-low.onnx.json", "models/piper/en_US-amy-low.onnx.json", 4164))),
    Part("stt_gigaam", "hearing", ("Слух: GigaAM (быстрый)", "Hearing: GigaAM (fast)"),
         ("Распознаёт речь за ~0,3 с. Лёгкий, но хуже с короткими именами.",
          "Understands a phrase in about 0.3 s. Light, a little rougher with short names."), 900,
         files=_hf("istupakov/gigaam-multilingual-large-ctc-onnx", GIGAAM_FILES, "gigaam-ml", "a7a8d655a9922276ab2f3ede1ab9fe7c827f4269")),
    Part("stt_qwen", "hearing", ("Слух: Qwen3-ASR (точный)", "Hearing: Qwen3-ASR (accurate)"),
         ("Точнее с именами и английскими словами, ~2 с на фразу. Занимает много памяти.",
          "More accurate with names and mixed languages, about 2 s a phrase. Takes a lot of memory."), 3300,
         files=_hf("andrewleech/qwen3-asr-1.7b-onnx", QWEN_FILES, "qwen3-asr-17", "df916193ac67e59347769891a21e10d81d12acdd")),
    Part("llm_small", "brain", ("Разговор: granite4.1:3b", "Conversation: granite4.1:3b"),
         ("Отвечает своими словами и понимает просьбы не по шаблону. Через Ollama, на этом компьютере.",
          "Free conversation and requests in your own words. Runs in Ollama, on this PC."), 2500,
         kind="ollama", model="granite4.1:3b", extra_mb=2150,
         note=("Нужна программа Ollama (ollama.com).", "Needs the Ollama app (ollama.com).")),
    Part("llm_big", "brain", ("Разговор: granite4.1:8b", "Conversation: granite4.1:8b"),
         ("Умнее и подробнее. Для видеокарты от 8 ГБ.", "Smarter and more thorough. For an 8 GB+ graphics card."), 6000,
         kind="ollama", model="granite4.1:8b", extra_mb=5500,
         note=("Нужна программа Ollama (ollama.com).", "Needs the Ollama app (ollama.com).")),
    Part("rvc_engine", "drones", ("Движок голосов дронов (RVC)", "Drone voice engine (RVC)"),
         ("Превращает голос Piper в голос дрона. Своё окружение Python и две вспомогательные модели.",
          "Turns the Piper voice into the drone's own. Its own Python environment and two helper models."), 1900,
         kind="venv", venv=".venv-rvc", requirements="requirements-rvc.txt", extra_mb=1100,
         files=(File(f"{HF}/r3gm/hubert_base/resolve/10ca3ff6e99b8cc6932753989bda20bd4674644e/model.safetensors", "models/rvc/hubert_base/model.safetensors", 378298264),
                File(f"{HF}/r3gm/hubert_base/resolve/10ca3ff6e99b8cc6932753989bda20bd4674644e/config.json", "models/rvc/hubert_base/config.json", 1420),
                File(f"{HF}/r3gm/sonitranslate_voice_models/resolve/cbe63a1ea0a4eab00a983c54c4784c1bd9d084c8/rmvpe.pt", "models/rvc/rmvpe.pt", 181189687)),
         requires=("rvc_voices",),
         note=("Лицензии вспомогательных моделей не проверены (THIRD_PARTY_NOTICES.md).",
               "The helper models' licenses are not verified (THIRD_PARTY_NOTICES.md).")),
    Part("rvc_voices", "drones", ("Голоса дронов (ваш набор)", "Drone voices (your pack)"),
         ("Модели голосов Узи, Ви, Эн, Джей и Син. Их нельзя распространять, поэтому их нет в загрузке: укажите папку с набором.",
          "The voice models of Uzi, V, N, J and Cyn. They can't be redistributed, so they aren't downloaded: point to your pack."),
         0, kind="import"),
    Part("xtts", "expressive", ("Живой русский голос (XTTS-v2)", "Expressive Russian voice (XTTS-v2)"),
         ("Голос дрона с интонациями, по-русски. Медленный на процессоре: для мощного компьютера.",
          "The drone's voice with real intonation, in Russian. Slow on a processor: for a strong PC."), 3500,
         kind="venv", venv=".venv-xtts", requirements="requirements-xtts.txt", extra_mb=2000,
         files=_hf("coqui/XTTS-v2", XTTS_FILES, "xtts", "6c2b0d75eae4b7047358e3b6bd9325f857d43f77"), requires=("rvc_engine", "rvc_voices"),
         agreement=("Я принимаю Coqui Public Model License: только некоммерческое использование.",
                    "I accept the Coqui Public Model License: non-commercial use only."),
         license_url="https://coqui.ai/cpml.txt"),
    Part("chatterbox", "expressive", ("Живой английский голос (Chatterbox Turbo)", "Expressive English voice (Chatterbox Turbo)"),
         ("Эмоции в каждой фразе по-английски, на видеочипе. Ставится отдельно (chatterbox-cpp).",
          "Emotion in every English line, on the graphics chip. Installed separately (chatterbox-cpp)."), 1850,
         kind="external", requires=("rvc_engine", "rvc_voices"),
         note=("В этой версии не скачивается отсюда.", "Not downloadable from here in this version.")),
)

BY_ID = {part.id: part for part in PARTS}
GROUPS = (("hearing", ("Слух", "Hearing")), ("voice", ("Голос", "Voice")), ("drones", ("Голоса дронов", "Drone voices")),
          ("expressive", ("Живые голоса", "Expressive voices")), ("brain", ("Разговор", "Conversation")))


def _ollama_has(model: str) -> bool:
    import json
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as answer:  # noqa: S310 - local only
            names = [m.get("name", "") for m in json.load(answer).get("models", [])]
    except (OSError, ValueError):
        return False
    return any(n == model or n == f"{model}:latest" for n in names)


def voice_pack_drones(root: Path = ROOT) -> list[str]:
    """The drones whose voice models are in place, in either language (models/rvc/<id> or models/rvc/en/<id>)."""
    rvc = root / "models" / "rvc"
    return [d for d in DRONES if any((rvc / d).glob("*.pth")) or any((rvc / "en" / d).glob("*.pth"))]


def installed(part: Part, root: Path = ROOT, ollama_has=_ollama_has) -> bool:
    if part.kind == "import":
        return bool(voice_pack_drones(root))
    if part.kind == "external":
        from ..speech import chatterbox_client

        return chatterbox_client.available(str(root.parent / "chatterbox-cpp"), "turbo")
    if part.kind == "ollama":
        return ollama_has(part.model)
    files_there = all(f.there(root) for f in part.files)
    if part.kind == "venv":
        venv = root / part.venv
        return files_there and (venv / "Scripts" / "python.exe").is_file() and not (venv / ".dronedesk-installing").exists()
    return files_there


def needs(chosen: list[str]) -> list[str]:
    """The parts in install order, with what each requires (a part never comes before what it needs)."""
    out: list[str] = []

    def add(part_id: str) -> None:
        if part_id in out:
            return
        for other in BY_ID[part_id].requires:
            add(other)
        out.append(part_id)

    for part_id in chosen:
        add(part_id)
    return out

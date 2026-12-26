"""The welcome answers and the PC -> which parts to install, why, and the settings that go with them.

Pure: no Qt, no network, no disk writes (`installed` is passed in), so every rule is tested.

The rule of thumb (the user's request, 2026-12-22): a new user installs what *they* need for *their* PC, never the small
and the big model at once. So there is one recogniser, one chat model and one voice per language in any plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import catalog

USES = ("commands", "chat", "music", "productivity", "agent", "company")
SOURCES = ("friend", "youtube", "tiktok", "github", "site", "other")
FANDOM = ("fan", "some", "new")


@dataclass
class Answers:
    language: str = "en"  # the interface and her speech: "ru" | "en"
    languages: set = field(default_factory=set)  # every language the user will speak to her
    name: str = ""  # what the drones call the user; "" = they don't use a name
    fandom: str = "some"  # "fan" | "some" | "new": how well the user knows Murder Drones
    source: str = ""  # where they heard of DroneDesk: kept on this PC only, never sent anywhere
    uses: set = field(default_factory=lambda: {"commands", "chat"})
    voice_input: bool = True  # talk to her by voice (False: typing only -> no recogniser)
    tier: str = "light"

    @property
    def spoken(self) -> set:
        return set(self.languages) | {self.language}


@dataclass
class Plan:
    parts: list[str]  # ticked, in install order
    reasons: dict[str, tuple[str, str]]  # part -> (Russian, English) why it is in, or why it is not
    off: dict[str, tuple[str, str]]  # parts shown but not ticked -> why not


def recommend(answers: Answers, installed: set[str]) -> Plan:
    """The parts for these answers. Parts already installed are kept in (nothing is downloaded for them)."""
    parts: list[str] = []
    reasons: dict[str, tuple[str, str]] = {}
    off: dict[str, tuple[str, str]] = {}
    tier = answers.tier

    for lang in sorted(answers.spoken):
        part = f"piper_{lang}"
        parts.append(part)
        reasons[part] = ("Без него она не заговорит на этом языке.", "She can't speak this language without it.")

    if answers.voice_input:
        hearing = "stt_gigaam" if tier == "light" else "stt_qwen"
        other = "stt_qwen" if hearing == "stt_gigaam" else "stt_gigaam"
        parts.append(hearing)
        reasons[hearing] = (("Лёгкий и быстрый: оставляет память для остального.", "Light and fast: leaves memory for the rest.")
                            if hearing == "stt_gigaam" else
                            ("Точнее; памяти на этом компьютере хватает.", "More accurate; this PC has the memory for it."))
        off[other] = ("Один слух на выбор: второй не нужен.", "One recogniser is enough.")
    else:
        for part in ("stt_gigaam", "stt_qwen"):
            off[part] = ("Вы будете писать, а не говорить.", "You'll type, not talk.")

    if answers.uses & {"chat", "agent"}:
        brain = "llm_big" if tier == "high" else "llm_small"
        parts.append(brain)
        reasons[brain] = ("Для разговора и просьб своими словами.", "For conversation and requests in your own words.")
        other = "llm_small" if brain == "llm_big" else "llm_big"
        off[other] = (("Для видеокарты от 8 ГБ.", "For an 8 GB+ graphics card.") if other == "llm_big"
                      else ("Взята модель побольше.", "The bigger model is in."))
    else:
        for part in ("llm_small", "llm_big"):
            off[part] = ("Разговор не выбран: команды работают и без него.", "Conversation not chosen: commands work without it.")

    if "rvc_voices" in installed:
        parts += ["rvc_voices", "rvc_engine"]
        reasons["rvc_engine"] = ("Ваш набор голосов найден: дроны заговорят своими голосами.",
                                 "Your voice pack was found: the drones will speak in their own voices.")
    else:
        off["rvc_engine"] = off["rvc_voices"] = ("Сначала укажите папку с набором голосов.", "Point to your voice pack first.")

    expressive = tier in ("medium", "high") and "rvc_voices" in installed
    for part, lang in (("xtts", "ru"), ("chatterbox", "en")):
        if not expressive:
            off[part] = (("Для этого компьютера тяжело: быстрые голоса лучше.", "Too heavy for this PC: the fast voices suit it better.")
                         if tier == "light" else ("Нужен набор голосов дронов.", "Needs the drone voice pack."))
        elif lang not in answers.spoken:
            off[part] = ("Этот язык не выбран.", "This language isn't chosen.")
        elif part == "chatterbox" and part not in installed:
            off[part] = catalog.BY_ID[part].note
        else:
            parts.append(part)
            reasons[part] = ("Живая речь с эмоциями: компьютер потянет.", "Expressive speech: this PC can carry it.")

    parts = [p for p in catalog.needs(parts) if p not in off or p in installed]
    return Plan(parts, reasons, off)


def totals(parts: list[str], installed: set[str], vram_mb: int = 0) -> dict[str, int]:
    """MB to download (what is not there yet), MB of memory while she runs, and MB on the graphics card, for these parts.
    `vram_mb`: an NVIDIA card's memory; a chat model that fits on it (with room to spare) is counted there, not in RAM."""
    download = sum(catalog.BY_ID[p].download_mb for p in parts if p not in installed)
    ram = catalog.BASE_RAM_MB + sum(catalog.BY_ID[p].ram_mb for p in parts if not p.startswith("llm_"))
    llm = max((catalog.BY_ID[p].ram_mb for p in parts if p.startswith("llm_")), default=0)
    # the chat model leaves memory 3 minutes after the last question (ai.KEEP_ALIVE): counted, as it is there while she talks
    on_card = bool(llm) and vram_mb >= llm + 500
    return {"download_mb": download, "ram_mb": ram + (0 if on_card else llm), "card_mb": llm if on_card else 0}


def fits(ram_mb: int, pc_ram_gb: float) -> str:
    """"ok" | "tight" | "over": the parts' memory against what this PC has left after Windows and a browser."""
    free = pc_ram_gb * 1024 - catalog.SYSTEM_RAM_MB
    if ram_mb <= free * 0.8:
        return "ok"
    return "tight" if ram_mb <= free else "over"


def settings_for(settings, answers: Answers, parts: list[str], pc_tier: str) -> None:
    """Put the answers into the settings. Run after installing: a part that failed is simply not in `parts`."""
    settings.ui.language = answers.language
    settings.ui.egg_mode = "minimal" if answers.fandom == "new" else "full"
    profile = settings.profile
    profile.name, profile.source, profile.fandom = answers.name.strip()[:40], answers.source, answers.fandom
    profile.uses = sorted(answers.uses)
    profile.welcome_done = True
    if "stt_qwen" in parts:
        settings.stt.backend = "qwen"
    elif "stt_gigaam" in parts:
        settings.stt.backend = "gigaam"
    brain = next((p for p in ("llm_big", "llm_small") if p in parts), None)
    settings.ai.enabled = brain is not None
    if brain:
        settings.ai.model = catalog.BY_ID[brain].model
    settings.voice.backend = "rvc" if {"rvc_engine", "rvc_voices"} <= set(parts) else "piper"
    perf = settings.performance
    perf.detected = pc_tier
    perf.tier = "auto" if answers.tier == pc_tier else answers.tier
    perf.applied = ""  # the tier is put in at the first start (tiers.settle), with what is really installed

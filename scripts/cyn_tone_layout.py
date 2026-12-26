"""Which mood each of Cyn's own English lines is voiced in (same interface as uzi_tone_layout.py, used via DRONEDESK_CHAR=cyn).
Cyn has almost no emotion: five barely-there moods, each a reference cut from her clean lines (voice-data/cyn_en), chosen by the
user on 2026-12-13 from variants: polite B, playful D, sad B, annoyed D, eerie D (B flat, D a hint of feeling, both with RVC).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uzi_tone_layout as _uzi

POLITE, PLAYFUL, SAD, ANNOYED, EERIE = "polite", "playful", "sad", "annoyed", "eerie"
BODRAYA = POLITE  # the everyday tone the renderer uses for every stock reply

TONES = {  # name: (reference clip in voice-data/cyn_en/refs, exaggeration, cfg_weight, temperature)
    POLITE: ("polite.wav", 0.25, 0.5, 0.6),
    PLAYFUL: ("playful.wav", 0.5, 0.5, 0.75),
    SAD: ("sad.wav", 0.25, 0.5, 0.6),
    ANNOYED: ("annoyed.wav", 0.5, 0.5, 0.75),
    EERIE: ("eerie.wav", 0.5, 0.5, 0.75),
}

GROUP_TONE = {
    POLITE: """startup startup_morning startup_rare greeting wake success unknown app_launch web_search volume system_status
        thanks who confusion farewell avatar_switch listening processing delay reminder alarm explain app_again
        time@morning time@day time@evening report_end usage_week frustration rare switch_midwork sleep quiet_on
        unusual@food world@copper9 egg@arrive
        always_on journal memory_review watch_set phone_sent rules_locked""",
    PLAYFUL: """music compliment boredom repeat repeat_many streak timer battery_ok quiet_off egg@real egg@best egg@sing
        topic@dogs topic@pen topic@oil topic@gala unusual@fly chain@dollhouse.1 called_often welcome_back switch_spam
        about@n avatar_switch@n avatar_switch@j world@colony
        watch_fired glance@game glance@video""",
    SAD: """failure criticism battery_low egg@missed about_unknown world@humans topic@basement unusual@selfdestruct
        unusual@meaning chain@dollhouse.no""",
    ANNOYED: """failure_again egg@annoyed about@nori about@khan topic@railgun topic@sun about@uzi""",
    EERIE: """idle conversation egg@secret egg@glitch about@j about@v about@solver about@tessa world@company world@drones
        topic@glasses topic@plan chain@dollhouse.2 chain@dollhouse.3 night_first time@night startup_night switch_back
        avatar_switch@uzi avatar_switch@v
        watch_stopped""",
}
GROUP_TONE = {g: tone for tone, names in GROUP_TONE.items() for g in names.split()}


def tone_of_text() -> dict[str, str]:
    from dronedesk.voicelines import lines_for
    return {t: GROUP_TONE[g] for g, texts in lines_for("cyn", "en").items() for t in texts}


filled = _uzi.filled


def tone_of_filled() -> dict[str, str]:
    out: dict[str, str] = {}
    for text, tone in tone_of_text().items():
        for t in filled(text):
            assert out.get(t, tone) == tone, f"two tones for {t!r}: {out[t]} and {tone}"
            out[t] = tone
    return out


def check() -> dict[str, int]:
    from dronedesk.voicelines import lines_for
    groups = set(lines_for("cyn", "en"))
    missing, extra = groups - set(GROUP_TONE), set(GROUP_TONE) - groups
    assert not missing and not extra, f"no tone for {sorted(missing)}, not hers {sorted(extra)}"
    counts = {t: 0 for t in TONES}
    for g, texts in lines_for("cyn", "en").items():
        counts[GROUP_TONE[g]] += len(texts)
    return counts


if __name__ == "__main__":
    sys.path.insert(0, ".")
    print(check())
    print(len(tone_of_filled()), "filled texts, no text in two tones")

"""Which tone each of J's own English lines is voiced in (same interface as uzi_tone_layout.py, used via DRONEDESK_CHAR=j).
Four tones, each a reference clip cut from J's real English dub (voice-data/j_en/refs, made by j_tone_pick.py from the clip's measured
speed / pitch range / loudness) plus exaggeration / cfg / temperature. Groups follow the situations of Uzi's layout: J is a controlled,
corporate drone, so her 'goryachaya' is emphatic rather than explosive and the numbers are a little lower.

    python -c "import j_tone_layout"
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uzi_tone_layout as _uzi

BODRAYA, SUHAYA, GORYACHAYA, SHIROKAYA = _uzi.BODRAYA, _uzi.SUHAYA, _uzi.GORYACHAYA, _uzi.SHIROKAYA

TONES = {  # name: (reference clip in voice-data/j_en/refs, exaggeration, cfg_weight, temperature)
    BODRAYA: ("ref_J_bodraya.wav", 0.55, 0.5, 0.8),        # brisk corporate cheer
    SUHAYA: ("ref_J_suhaya.wav", 0.45, 0.5, 0.8),          # slow, deadpan, bureaucratic
    GORYACHAYA: ("ref_J_goryachaya.wav", 0.85, 0.35, 0.8),  # emphatic: irritation, triumph, alarm
    SHIROKAYA: ("ref_J_shirokaya.wav", 0.7, 0.5, 0.8),     # wide range: the personal (Tessa, Khan, missing)
}

GROUP_TONE = dict(_uzi.GROUP_TONE)
GROUP_TONE.update({  # groups J has and Uzi does not
    "about@uzi": SUHAYA, "avatar_switch@uzi": SUHAYA,        # her opinion of Uzi: dry, complaints filed
    "chain@quarter.1": BODRAYA, "chain@quarter.2": BODRAYA, "chain@quarter.3": BODRAYA, "chain@quarter.no": SUHAYA,
    "shift_start": BODRAYA, "shift_end": BODRAYA,
})
for _group in ("about@j", "avatar_switch@j"):  # Uzi's layout has these for Uzi's view of J: J does not have them
    GROUP_TONE.pop(_group, None)
# Part F (voicelines/v3.py): procedure is cheerful, a breach of it is not
GROUP_TONE.update({"always_on": BODRAYA, "journal": BODRAYA, "memory_review": BODRAYA, "watch_set": BODRAYA,
                   "watch_stopped": BODRAYA, "phone_sent": BODRAYA, "rules_locked": GORYACHAYA, "watch_fired": GORYACHAYA})


def tone_of_text() -> dict[str, str]:
    from dronedesk.voicelines import lines_for
    return {t: GROUP_TONE[g] for g, texts in lines_for("j", "en").items() for t in texts}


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
    groups = set(lines_for("j", "en"))
    missing = groups - set(GROUP_TONE)
    assert not missing, f"no tone for: {sorted(missing)}"
    counts = {t: 0 for t in TONES}
    for g, texts in lines_for("j", "en").items():
        counts[GROUP_TONE[g]] += len(texts)
    return counts


if __name__ == "__main__":
    sys.path.insert(0, ".")
    print(check())
    print(len(tone_of_filled()), "filled texts, no text in two tones")

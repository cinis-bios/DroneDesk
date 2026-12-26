"""Which tone each of V's own English lines is voiced in (same interface as uzi_tone_layout.py, used via DRONEDESK_CHAR=v).
Four tones, each a reference clip cut from V's real English dub (voice-data/v_en/refs, made by v_tone_pick.py from the clip's
measured speed / pitch range / loudness) plus exaggeration / cfg / temperature. The groups follow Uzi's layout (the same
situations); V's own: a menacing joke she is in on is dry (suhaya) or brisk (bodraya), what she hides for N is the wide soft tone
(shirokaya), the Solver and real alarm are goryachaya.

    python -c "import v_tone_layout"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uzi_tone_layout as _uzi

BODRAYA, SUHAYA, GORYACHAYA, SHIROKAYA = _uzi.BODRAYA, _uzi.SUHAYA, _uzi.GORYACHAYA, _uzi.SHIROKAYA

# variant B chosen by the user on 2026-11-12 (stronger emotion): exaggeration +0.3, cfg 0.3, temperature 0.9
TONES = {  # name: (reference clip in voice-data/v_en/refs, exaggeration, cfg_weight, temperature)
    BODRAYA: ("ref_V_bodraya.wav", 0.85, 0.3, 0.9),        # quick, teasing
    SUHAYA: ("ref_V_suhaya.wav", 0.8, 0.3, 0.9),           # slow, deadpan: the dark joke, the fake indifference
    GORYACHAYA: ("ref_V_goryachaya.wav", 1.2, 0.3, 0.9),  # sharp: warnings, the Solver, anger
    SHIROKAYA: ("ref_V_shirokaya.wav", 1.05, 0.3, 0.9),    # wide range: what she cares about and hides (N)
}

GROUP_TONE = dict(_uzi.GROUP_TONE)
GROUP_TONE.update({  # groups V has and Uzi does not
    "about@uzi": SUHAYA, "avatar_switch@uzi": SUHAYA,
    "chain@secret.1": SUHAYA, "chain@secret.2": SHIROKAYA, "chain@secret.3": SHIROKAYA, "chain@secret.no": SUHAYA,
})
# the fear: the Solver and Cyn are not a joke for her
GROUP_TONE.update({"about@solver": GORYACHAYA, "about@cyn": GORYACHAYA})
# Part F (voicelines/v3.py): the teasing, the fake indifference, the watch as a hunt
GROUP_TONE.update({"always_on": SUHAYA, "watch_stopped": SUHAYA, "rules_locked": GORYACHAYA, "watch_set": GORYACHAYA,
                   "journal": BODRAYA, "memory_review": BODRAYA, "watch_fired": BODRAYA, "phone_sent": BODRAYA})


def tone_of_text() -> dict[str, str]:
    from dronedesk.voicelines import lines_for
    return {t: GROUP_TONE[g] for g, texts in lines_for("v", "en").items() for t in texts}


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
    groups = set(lines_for("v", "en"))
    missing = groups - set(GROUP_TONE)
    assert not missing, f"no tone for: {sorted(missing)}"
    counts = {t: 0 for t in TONES}
    for g, texts in lines_for("v", "en").items():
        counts[GROUP_TONE[g]] += len(texts)
    return counts


if __name__ == "__main__":
    sys.path.insert(0, ".")
    print(check())
    print(len(tone_of_filled()), "filled texts, no text in two tones")

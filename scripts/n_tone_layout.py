"""Which tone each of N's own English lines is voiced in (same interface as uzi_tone_layout.py, used via DRONEDESK_CHAR=n).
Four tones, each a reference clip cut from N's real English voice (voice-data/n_en/refs) plus exaggeration / cfg / temperature.
N is not Uzi: where she is dry, he is quiet, shy or sorry, so the groups are laid out for him and not taken from hers.

    python -c "import n_tone_layout"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uzi_tone_layout as _uzi

BODRAYA, SUHAYA, GORYACHAYA, SHIROKAYA = _uzi.BODRAYA, _uzi.SUHAYA, _uzi.GORYACHAYA, _uzi.SHIROKAYA

TONES = {  # name: (reference clip in voice-data/n_en/refs, exaggeration, cfg_weight, temperature)
    BODRAYA: ("ref_N_bodraya2.wav", 0.6, 0.5, 0.8),        # friendly, cheerful: his everyday voice
    SUHAYA: ("ref_N_suhaya.wav", 0.5, 0.5, 0.8),          # quiet: shy, sorry, uneasy
    GORYACHAYA: ("ref_N_goryachaya.wav", 0.9, 0.35, 0.8),  # excited or alarmed
    SHIROKAYA: ("ref_N_shirokaya.wav", 0.7, 0.5, 0.8),    # warm and lively: friends, stories
}

GROUP_TONE = {
    BODRAYA: """startup startup_morning startup_rare greeting success app_launch web_search music volume system_status who
        conversation farewell boredom avatar_switch avatar_switch@uzi avatar_switch@v avatar_switch@j avatar_switch@cyn
        listening processing timer reminder quiet_off explain idle thanks repeat repeat_many app_again delay
        egg@best egg@arrive world@copper9 world@drones time@morning time@day time@evening switch_midwork switch_back
        topic@glasses topic@handshake topic@manga topic@plan topic@sun topic@oil topic@prom unusual@fly unusual@food
        report_end usage_week about@lizzy
        always_on journal memory_review watch_set watch_stopped phone_sent
        glance@game glance@video""",
    SUHAYA: """failure failure_again unknown confusion criticism frustration sleep quiet_on battery_low
        egg@glitch egg@missed about@j about@cyn about@solver about_unknown world@humans world@company
        topic@basement topic@gala time@night startup_night night_first egg@secret wake
        rules_locked""",
    GORYACHAYA: """alarm battery_ok streak rare topic@dogs topic@pen topic@railgun unusual@selfdestruct
        chain@railgun.1 chain@railgun.2 chain@railgun.3 egg@annoyed egg@sing switch_spam compliment
        watch_fired""",
    SHIROKAYA: """about@uzi about@v about@nori about@khan about@tessa about@thad about@n world@colony unusual@meaning
        welcome_back called_often egg@real chain@dogs.1 chain@dogs.2 chain@dogs.3 chain@dogs.no chain@railgun.no""",
}
GROUP_TONE = {g: tone for tone, names in GROUP_TONE.items() for g in names.split()}


def tone_of_text() -> dict[str, str]:
    from dronedesk.voicelines import lines_for
    return {t: GROUP_TONE[g] for g, texts in lines_for("n", "en").items() for t in texts}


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
    groups = set(lines_for("n", "en"))
    missing = groups - set(GROUP_TONE)
    assert not missing, f"no tone for: {sorted(missing)}"
    counts = {t: 0 for t in TONES}
    for g, texts in lines_for("n", "en").items():
        counts[GROUP_TONE[g]] += len(texts)
    return counts


if __name__ == "__main__":
    sys.path.insert(0, ".")
    print(check())
    print(len(tone_of_filled()), "filled texts, no text in two tones")

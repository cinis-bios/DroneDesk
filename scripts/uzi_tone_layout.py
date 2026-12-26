"""Which tone each of Uzi's own English lines is voiced in. Chatterbox has no emotion labels: a tone is a reference clip
of her real voice plus exaggeration / cfg / temperature. The four tones are the ones in voice-samples/emotions/.

Measured on those samples (pitch with librosa.pyin, 3 lines each): "suhaya" is the slowest (17 chars/s against 25) and has
a wide pitch range; "bodraya" is the fast everyday one; "goryachaya" is as fast but its pitch is flatter, not wilder;
"shirokaya" has the widest pitch range. So the tone is chosen by the situation, not by loudness.

    python -c "import uzi_tone_layout"    # the self-check: every group has exactly one tone
"""
import re

BODRAYA, SUHAYA, GORYACHAYA, SHIROKAYA = "bodraya", "suhaya", "goryachaya", "shirokaya"

TONES = {  # name: (reference clip in voice-data/uzi_en/refs, exaggeration, cfg_weight, temperature)
    BODRAYA: ("ref_B_energetic.wav", 0.6, 0.5, 0.8),     # the variant K the user chose: everyday, quick, a bit proud
    SUHAYA: ("ref_D_dry.wav", 0.5, 0.5, 0.8),            # slow, deadpan: sarcasm, grumbling, "whatever"
    GORYACHAYA: ("ref_B_energetic.wav", 1.0, 0.3, 0.8),  # intense: anger, triumph, alarm
    SHIROKAYA: ("ref_C_wide.wav", 0.8, 0.5, 0.8),        # wide range: the personal and the soft (family, N, missing someone)
}

GROUP_TONE = {
    BODRAYA: """greeting wake success app_launch web_search music volume system_status who conversation farewell boredom
        avatar_switch avatar_switch@n avatar_switch@v listening processing timer reminder quiet_off explain
        egg@best egg@secret egg@arrive about@solver world@copper9 world@drones
        topic@dogs topic@pen topic@glasses topic@handshake topic@manga topic@plan
        unusual@fly unusual@food unusual@selfdestruct time@day time@evening time@night
        startup_night startup_rare report_end usage_week switch_midwork night_first
        journal memory_review watch_set watch_fired phone_sent
        glance@game glance@video""",
    SUHAYA: """startup startup_morning time@morning failure unknown confusion idle compliment criticism thanks
        repeat repeat_many app_again sleep quiet_on delay switch_spam switch_back about_unknown
        egg@real egg@sing egg@glitch about@v about@j about@cyn avatar_switch@j avatar_switch@cyn
        world@humans world@company topic@basement topic@sun topic@oil topic@prom topic@gala chain@railgun.no
        always_on rules_locked watch_stopped""",
    GORYACHAYA: """failure_again frustration egg@annoyed alarm battery_low battery_ok rare streak
        topic@railgun chain@railgun.1 chain@railgun.2 chain@railgun.3""",
    SHIROKAYA: """about@n about@nori about@khan about@tessa about@thad about@lizzy world@colony unusual@meaning
        egg@missed welcome_back called_often""",
}
GROUP_TONE = {g: tone for tone, names in GROUP_TONE.items() for g in names.split()}


def tone_of_text() -> dict[str, str]:
    """text (with {label}/{where} as in the library) -> tone, for all her own lines."""
    from dronedesk.voicelines import lines_for
    return {t: GROUP_TONE[g] for g, texts in lines_for("uzi", "en").items() for t in texts}


def filled(text: str) -> list[str]:
    """The texts as prerender_en_lines.py writes them into lines.json ({label} and {where} filled in)."""
    if "{label}" in text:
        out = [text.replace("{label}", label) for label in ("YouTube", "Telegram", "browser")]
    elif "{where}" in text:
        out = [text.replace("{where}", ""), text.replace("{where}", " on YouTube")]
    else:
        out = [text]
    return [re.sub(r"\s+", " ", t).strip() for t in out]


def tone_of_filled() -> dict[str, str]:
    """Filled text -> tone. A text in two of her groups with two different tones is an error in the layout."""
    out: dict[str, str] = {}
    for text, tone in tone_of_text().items():
        for t in filled(text):
            assert out.get(t, tone) == tone, f"two tones for {t!r}: {out[t]} and {tone}"
            out[t] = tone
    return out


def check() -> dict[str, int]:
    from dronedesk.voicelines import lines_for
    groups = set(lines_for("uzi", "en"))
    missing, unknown = groups - set(GROUP_TONE), set(GROUP_TONE) - groups
    assert not missing, f"no tone for: {sorted(missing)}"
    assert not unknown, f"not a group of hers: {sorted(unknown)}"
    counts = {t: 0 for t in TONES}
    for g, texts in lines_for("uzi", "en").items():
        counts[GROUP_TONE[g]] += len(texts)
    return counts


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    print(check())
    print(len(tone_of_filled()), "filled texts, no text in two tones")

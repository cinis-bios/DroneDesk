"""The noise gate follows the room, so "loud" means louder than this room usually is (quiet voices still count)."""

from nori.speech.stt import NoiseGate


def feed(gate, levels):
    return [gate.update(level) for level in levels]


def test_room_noise_is_quiet_and_speech_is_loud():
    gate = NoiseGate(85)
    assert not any(feed(gate, [0.0003] * 30)[10:])  # once the floor is learned, pure noise is not "loud"
    assert all(feed(gate, [0.02, 0.03, 0.02]))


def test_quiet_voice_counts_where_the_fixed_threshold_would_have_dropped_it():
    gate = NoiseGate(85)
    feed(gate, [0.0003] * 40)
    fixed_gate = (100 - 85) / 100 * 0.04  # 0.006, what the first version used
    quiet_word = 0.003
    assert quiet_word < fixed_gate  # the old gate would have silenced this
    assert gate.update(quiet_word)


def test_noisy_room_never_raises_the_threshold_above_the_users_ceiling():
    gate = NoiseGate(85)
    feed(gate, [0.02] * 100)  # a loud room: the floor rises
    assert gate.threshold <= gate.ceiling


def test_floor_does_not_chase_speech():
    gate = NoiseGate(85)
    feed(gate, [0.0003] * 40)
    floor = gate.floor
    feed(gate, [0.05] * 50)
    assert gate.floor < floor * 1.5

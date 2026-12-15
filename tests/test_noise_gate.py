"""The noise gate follows the room, so "loud" means louder than this room usually is (quiet voices still count)."""

from dronedesk.speech.stt import NoiseGate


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


# ------------------------------------------------- sustained sound (music, a video)


def test_music_above_the_ceiling_stops_counting_as_speech_once_absorbed():
    gate = NoiseGate(85)
    feed(gate, [0.0003] * 40)
    music = 0.02  # well above the 0.006 ceiling: before, every block of it was "loud" for as long as it played
    assert all(feed(gate, [music] * 5))
    gate.absorb(music)
    assert not any(feed(gate, [music] * 50))  # the same music is now the room
    assert gate.update(music * 3)  # a voice clearly over it still counts


def test_the_memory_of_music_fades_quickly_once_it_stops():
    gate = NoiseGate(85)
    feed(gate, [0.0003] * 40)
    gate.absorb(0.02)
    feed(gate, [0.0003] * 60)  # six seconds of quiet
    assert gate.ambient < 0.002  # from 0.02: gone within seconds, not the ~40 s a slow fade would take
    assert gate.update(0.004)  # a normal voice is heard again


def test_a_sustained_stretch_is_reported_as_long_not_as_a_command():
    from dronedesk.speech.stt import Endpointer, sustained_level

    ep = Endpointer(max_blocks=100, drop_long=True)
    events = [ep.feed(b"\x40\x00" * 1600, True) for _ in range(120)]
    assert "long" in events and "end" not in events
    pcm = ep.take()
    assert 0.001 < sustained_level(pcm) < 0.01


def test_without_drop_long_the_cut_is_still_an_ordinary_end():
    from dronedesk.speech.stt import Endpointer

    ep = Endpointer(max_blocks=50)
    events = [ep.feed(b"\x40\x00" * 1600, True) for _ in range(120)]
    assert "end" in events and "long" not in events

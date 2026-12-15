"""The vocabulary hint of Qwen3-ASR: it goes into the system message, and the model reading it back on noise is thrown away."""

from dronedesk.speech.qwen_asr import HINT, QwenAsr, reads_back_the_hint


def test_the_hint_read_back_is_recognised():
    assert reads_back_the_hint("Команды: таймер, будильник, напомни, отмени, заметка.")
    assert reads_back_the_hint("таймер будильник напомни отмени")
    assert reads_back_the_hint("Голосовые команды таймер, будильник, напомни, отмени")


def test_ordinary_phrases_with_those_words_are_kept():
    assert not reads_back_the_hint("Поставь таймер на пять минут.")
    assert not reads_back_the_hint("Отмени таймер и будильник.")
    assert not reads_back_the_hint("Напомни про встречу с Узи.")
    assert not reads_back_the_hint("таймер будильник напомни отмени", hint="")  # no hint given: nothing to read back


class _Tokenizer:
    def encode(self, text):
        class Out:
            ids = [ord(c) for c in text]

        return Out()


def _bare(hint):
    asr = QwenAsr.__new__(QwenAsr)
    asr.tokenizer, asr.hint, asr.language = _Tokenizer(), hint, ""
    asr.im_start, asr.im_end, asr.audio_start, asr.audio_end, asr.audio_pad = 1, 2, 3, 4, 5
    return asr


def test_the_audio_goes_where_the_prompt_says_with_or_without_a_hint():
    for hint in ("", HINT):
        ids, offset = _bare(hint)._prompt(7)
        assert ids[offset:offset + 7] == [5] * 7 and ids[offset - 1] == 3 and ids[offset + 7] == 4
    plain, _ = _bare("")._prompt(7)
    hinted, _ = _bare(HINT)._prompt(7)
    assert len(hinted) == len(plain) + len(HINT)

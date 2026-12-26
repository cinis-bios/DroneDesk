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


def test_the_merged_decoder_answers_as_the_two_old_sessions_did():
    """qwen_merge.py (2026-12-24): one session, `prefill` picks the branch, the other branch gets empty stand-ins."""
    from types import SimpleNamespace

    from dronedesk.speech.qwen_asr import _Merged

    seen = []

    class Session:
        def get_inputs(self):
            return [SimpleNamespace(name="past_keys", shape=[28, "batch", 8, "past_seq_len", 128]),
                    SimpleNamespace(name="input_embeds", shape=["batch", 1, 2048])]

        def run(self, outputs, feed):
            seen.append(feed)
            return ["logits", "keys", "values"]

    init, step = _Merged.pair(Session())
    init.run(None, {"input_ids": "ids"})
    step.run(None, {"input_embeds": "embeds"})
    assert bool(seen[0]["prefill"]) and seen[0]["input_ids"] == "ids"
    assert not bool(seen[1]["prefill"]) and seen[1]["input_embeds"] == "embeds"
    assert seen[1]["past_keys"].shape == (28, 1, 8, 0, 128)

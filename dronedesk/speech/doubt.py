"""Which words of a phrase might really be English?

GigaAM-Multilingual is a character model with both alphabets and no language switch, so an English
word inside a Russian sentence comes out in Russian letters ("имэджин драгонс"). The text alone cannot
tell "драгонс" from a Russian word, but the sound can: the same probabilities are read twice, once
as the model reads them and once with every non-Latin letter forbidden, and per word

    gap = confidence(own reading) - confidence(best all-Latin reading)

A Russian word has a clear gap (measured on the user's voice: 2 to 5), an English word spelled in Russian
letters has almost none (0.0 to 1.3). The words below GAP_DOUBTFUL are handed on with their gap and with the
all-Latin reading itself ("эйстра" -> "astra", "блюбук" -> "blue book" on the user's voice): that is the
sound's own evidence of the English spelling, which latinize.py shows to the language model and checks its
answer against. Nothing is rewritten here, and only these words may ever be changed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

GAP_DOUBTFUL = 1.5  # below this a word may be English (real voice: up to 1.3); Russian words measured 2.0 and up


@dataclass(frozen=True)
class Doubt:
    gap: float  # how much surer the model is of its own (Russian-letter) reading than of the best Latin one
    latin: str = ""  # the best all-Latin reading of the same sound ("" when there is none worth showing)


class WordDoubt:
    def __init__(self, vocab: dict[int, str], blank: int) -> None:
        self.vocab, self.blank = vocab, blank
        allowed = [i for i, t in vocab.items() if t in (" ", "'") or (len(t) == 1 and t.isascii() and t.isalpha())]
        self._latin = np.full(len(vocab), -1e9, np.float32)
        self._latin[allowed + [blank]] = 0.0

    def _words(self, path) -> list[tuple[str, int, int]]:
        """A frame-wise path -> [(word, first frame, last frame)], collapsing repeats and blanks."""
        out, current, start, previous = [], "", None, self.blank
        for frame, token in enumerate(path):
            token = int(token)
            if token != self.blank and token != previous:
                letter = self.vocab[token]
                if letter == " ":
                    if current:
                        out.append((current, start, frame - 1))
                    current, start = "", None
                else:
                    if start is None:
                        start = frame
                    current += letter
            previous = token
        if current:
            out.append((current, start, len(path) - 1))
        return out

    def _latin_reading(self, latin: np.ndarray, first: int, last: int, frames: int) -> str:
        a, b = max(0, first - 1), min(frames - 1, last + 1)
        reading = " ".join(w for w, _f, _l in self._words(latin[a:b + 1].argmax(-1)))
        return reading if sum(ch.isalpha() for ch in reading) >= 2 else ""

    def gaps(self, logprobs: np.ndarray) -> list[tuple[str, float, str]]:
        """[(word, gap, latin reading)] for every word of the model's own reading."""
        if logprobs.shape[0] == 0:
            return []
        latin = logprobs + self._latin
        result = []
        for word, first, last in self._words(logprobs.argmax(-1)):
            a, b = max(0, first - 1), min(len(logprobs) - 1, last + 1)
            gap = float(logprobs[a:b + 1].max(-1).mean() - latin[a:b + 1].max(-1).mean())
            result.append((word, gap, self._latin_reading(latin, first, last, len(logprobs))))
        return result

    def doubtful(self, logprobs: np.ndarray) -> dict[str, Doubt]:
        """{word: Doubt} for every word still in Russian letters; latinize.py keeps those below GAP_DOUBTFUL
        (and all of them when a search came back empty)."""
        return {word: Doubt(gap, reading) for word, gap, reading in self.gaps(logprobs)
                if any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in word)}

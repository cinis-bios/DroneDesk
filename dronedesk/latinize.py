"""English words heard in Russian letters, put back into Latin.

GigaAM writes "Imagine Dragons" said inside a Russian sentence as "имэджин драгонс", and a word it did not
catch well as "лу ерсел" ("Lose Yourself"). Two things are known about such a word:

* the sound flagged it as possibly English and has its own all-Latin reading ("эйстра" -> "astra", "лу ерсел" ->
  "lu yersel"): speech/doubt.py, `doubtful` = {word: Doubt(gap, latin)};
* the local language model knows how names are spelled, and with the Latin reading in front of it can also
  spell the ones it does not know.

A small model also invents things ("эйстра" -> "Einstürzende Neubauten", "блюбук" -> "Spotify"), so its answer is
only a proposal, and `apply` accepts a change only when

* it replaces words the sound flagged (a word the recogniser was sure is Russian is never touched),
* the new text is Latin only, does not pad the phrase with words and does not swallow Russian words the sound was sure of,
* it is backed by the sound: either the Latin reading of the same sound spells nearly the same letters
  ("Lose Yourself" ~ "lu yersel"), or the consonant skeleton of the Russian and the English spelling matches
  ("имэджин драгонс" ~ "Imagine Dragons", but not "эйстра" ~ "Einstürzende Neubauten"),

Anything else stays as the recogniser wrote it. Used only for search queries (music, YouTube, web) and the
hearing check: a program name is matched against the catalogue in Russian letters just as well.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import time
import urllib.request
from typing import Callable

from .config import KEEP_ALIVE, AiConfig
from .speech.doubt import GAP_DOUBTFUL, Doubt

log = logging.getLogger("dronedesk.latinize")

MIN_SIMILARITY = 0.8  # skeleton route
MIN_LETTERS_ALIKE = 0.6  # letter route: the proposal against the sound's own Latin reading
SOUNDS_ENGLISH = 1.0  # a flagged word this quiet is worth a second question with the sound's reading
TIMEOUT_S = 8.0

SYSTEM = (
    "Ты исправляешь запись речи. В русской фразе английские слова записаны русскими буквами, иногда с ошибками. "
    "Верни ту же фразу, где английские слова, названия и бренды записаны латиницей, как они пишутся по-английски. "
    "Если ты знаешь название песни, исполнителя или программы, пиши его правильно полностью. "
    "Русские слова не меняй ни в одной букве. Ничего не добавляй и не объясняй."
)
HINT_NOTE = (
    " В строке «слух» для подозрительных слов указано, как они звучат по-английски: подсказка неточная, "
    "она нужна, чтобы определить написание незнакомого слова."
)
# (heard, {word: the sound's own Latin reading of it}, the right answer)
SHOTS = [
    ("поставь музыку имэджин дрэгонс", {"имэджин": "imagin", "дрэгонс": "dragons"}, "поставь музыку Imagine Dragons"),
    ("найди в ютубе айфон ревью", {"айфон": "iphone", "ревью": "review"}, "найди в ютубе iPhone review"),
    ("включи группа крови", {"крови": "krovi"}, "включи группа крови"),
    ("поставь музыку колдплей", {"колдплей": "coldplay"}, "поставь музыку Coldplay"),
    ("найди в ютубе рецепт борща", {"борща": "borsha"}, "найди в ютубе рецепт борща"),
    ("включи свит чайлд о майн", {"свит": "sweet", "чайлд": "child", "о": "o", "майн": "mine"}, "включи Sweet Child o' Mine"),
    ("поставь музыку данс монки", {"данс": "dans", "монки": "monki"}, "поставь музыку Dance Monkey"),
    ("поставь музыку эйстра", {"эйстра": "astra"}, "поставь музыку Astra"),
]

# ---------------------------------------------------------------- sounds alike

_LATIN_DIGRAPHS = (("ph", "f"), ("sh", "S"), ("ch", "C"), ("th", "t"), ("ck", "k"), ("qu", "kv"), ("x", "ks"), ("w", "v"),
                   ("kn", "n"), ("wr", "r"))
_CYRILLIC_CLASS = dict(zip("бвгджзклмнпрстфхцчшщ", "bvgdjzklmnprstfhsCSS"))


def _collapse(text: str) -> str:
    return re.sub(r"(.)\1+", r"\1", text)


def sound_of_latin(text: str) -> str:
    """Consonants and vowel positions of an English spelling: 'Imagine Dragons' -> 'VmVjVndrVgVns'."""
    out = []
    for word in re.sub(r"[^a-z ]", "", text.lower()).split():
        word = word[:-1] if len(word) > 3 and word.endswith("e") else word  # silent final e
        for old, new in _LATIN_DIGRAPHS:
            word = word.replace(old, new)
        word = re.sub(r"c(?=[eiy])", "s", word).replace("c", "k")
        word = re.sub(r"g(?=[eiy])", "j", word)
        out.append(re.sub(r"[aeiouy]+", "V", word))
    return _collapse("".join(out))


def sound_of_russian(text: str) -> str:
    """The same skeleton for Russian letters: 'имэджин драгонс' -> 'VmVndrVgVns'."""
    out = []
    for ch in text.lower().replace("дж", "j"):
        if ch in "аеёиоуыэюяй":
            out.append("V")
        elif ch in _CYRILLIC_CLASS or ch == "j":
            out.append(_CYRILLIC_CLASS.get(ch, ch))
    return _collapse("".join(out))


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


# ---------------------------------------------------------------- the guard

_LATIN_ONLY = re.compile(r"[A-Za-z0-9'’&\- ]+")


def _backed_by_sound(span: list[str], proposal: str, doubtful: dict[str, Doubt]) -> float:
    """0 when nothing in the sound supports `proposal` as the spelling of `span`, else how well it does."""
    best = 0.0
    heard, written = sound_of_russian(" ".join(span)), sound_of_latin(proposal)
    if heard and written and 0.9 <= len(written) / len(heard) <= 1.15:  # a syllable or a word more or less: another name
        similarity = difflib.SequenceMatcher(None, heard, written).ratio()
        if similarity >= MIN_SIMILARITY:
            best = similarity
    evidence = "".join(_letters(doubtful[w.lower()].latin) for w in span if w.lower() in doubtful)
    spelled = _letters(proposal)
    if evidence and spelled and 0.6 <= len(spelled) / len(evidence) <= 1.8:
        alike = difflib.SequenceMatcher(None, evidence, spelled).ratio()
        if alike >= MIN_LETTERS_ALIKE:
            best = max(best, alike)
    return best if best and _every_word_kept(span, spelled, doubtful) else 0.0


def _every_word_kept(span: list[str], spelled: str, doubtful: dict[str, Doubt]) -> bool:
    """No flagged word of the span vanished from the proposal ("Queen Bohemian Rhapsody" -> "Bohemian Rhapsody")."""
    for word in span:
        heard = _letters(doubtful[word.lower()].latin) if word.lower() in doubtful else ""
        if len(heard) >= 4:
            kept = difflib.SequenceMatcher(None, heard, spelled).find_longest_match(0, len(heard), 0, len(spelled)).size
            if kept < 0.5 * len(heard):
                return False
    return True


def _accept(old: list[str], new: list[str], doubtful: dict[str, Doubt]) -> list[str]:
    """One block the model rewrote: the words that replace it, or the original words."""
    proposal = " ".join(new)
    if not _LATIN_ONLY.fullmatch(proposal):
        return old
    marked = [k for k, w in enumerate(old) if w.lower() in doubtful]
    if not marked:
        return old  # the sound did not flag a single word of this block
    # first the flagged words alone (Russian words around them stay as they are), then the whole block, but only
    # when it sounds almost exactly alike: the model also respelled a neighbour the sound had not flagged
    for (i, j), needed in (((marked[0], marked[-1] + 1), 0.0), ((0, len(old)), 0.9)):
        if len(new) > j - i + (1 if j - i == 1 else 0):  # one word may be split ("блюбук" -> "Blue Book"), nothing is padded
            continue
        if len(marked) < j - i and len(new) < j - i:  # a word the sound was sure of, inside the span, must not be swallowed
            continue
        backing = _backed_by_sound(old[i:j], proposal, doubtful)
        if not backing or backing < needed:
            continue
        return old[:i] + new + old[j:]
    return old


def apply(original: str, answer: str, doubtful: dict[str, Doubt]) -> str:
    """`original` with the model's `answer` merged in, as far as the guard allows."""
    old, new = original.split(), _clean(answer).split()
    out: list[str] = []
    matcher = difflib.SequenceMatcher(None, [w.lower() for w in old], [w.lower() for w in new], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        # equal / delete / insert: words the model kept, dropped or invented are not its business
        out += _accept(old[i1:i2], new[j1:j2], doubtful) if tag == "replace" else old[i1:i2]
    return " ".join(out)


def _clean(answer: str) -> str:
    line = (answer.strip().splitlines() or [""])[0].strip().strip("\"'`«»")
    line = re.sub(r"(?<=[A-Za-z])\.(?=[A-Za-z])", " ", line)  # "Yandex.Music" -> "Yandex Music"
    return line.rstrip(".!?")


# ------------------------------------------------------------------ the model


def _question(text: str, readings: dict[str, str]) -> str:
    """The phrase and, below it, what the sound itself spelled for the flagged words, in the order spoken."""
    pairs, seen = [], set()
    for word in text.split():
        key = word.lower()
        if readings.get(key) and key not in seen:
            seen.add(key)
            pairs.append(f"{key}={readings[key]}")
    return text + ("\nслух: " + "; ".join(pairs) if pairs else "")


class Latinizer:
    def __init__(self, config: AiConfig, chat: Callable[[list[dict]], str] | None = None) -> None:
        self.config = config
        self._chat = chat or self._ollama
        self._cache: dict[tuple, str] = {}

    @staticmethod
    def _messages(text: str, doubtful: dict[str, Doubt], hinted: bool) -> list[dict]:
        """The instructions, the worked examples and the phrase; the sound's own Latin reading only when `hinted`."""
        messages = [{"role": "system", "content": SYSTEM + (HINT_NOTE if hinted else "")}]
        for heard, readings, written in SHOTS:
            messages += [{"role": "user", "content": _question(heard, readings if hinted else {})},
                         {"role": "assistant", "content": written}]
        readings = {w.lower(): d.latin for w, d in doubtful.items()} if hinted else {}
        return messages + [{"role": "user", "content": _question(text, readings)}]

    def fix(self, text: str, doubtful: dict[str, Doubt], everything: bool = False) -> str:
        """`text` with English words respelled in Latin, or `text` itself when there is nothing to do or no answer.

        The model is asked first without the sound's Latin reading: a small model given a wrong spelling copies it
        ("лу ерсел" -> "Lu Yersel"), while from the words alone it often knows the name ("Lose Yourself"). Only
        when that changes nothing is it asked again with the reading, which is what lets it spell a name it does
        not know ("эйстра" -> "Astra")."""
        present = {w.lower() for w in text.split()}
        # words outside the command do not matter; `everything` (a search came back empty) trusts no Russian spelling
        doubtful = {w: d for w, d in doubtful.items() if w in present and (everything or d.gap < GAP_DOUBTFUL)}
        if not doubtful or not re.search("[а-яё]", text.lower()):
            return text
        key = (text, tuple(sorted((w, d.gap, d.latin) for w, d in doubtful.items())))
        if key in self._cache:
            return self._cache[key]
        started, fixed, asked = time.perf_counter(), text, 0
        try:
            for hinted in (False, True):
                if hinted and not any(d.latin and (everything or d.gap < SOUNDS_ENGLISH) for d in doubtful.values()):
                    break
                asked += 1
                fixed = apply(text, self._chat(self._messages(text, doubtful, hinted)), doubtful)
                if fixed != text:
                    break
        except Exception as error:  # noqa: BLE001 - no model, no answer, a timeout: the words stay as heard
            log.info("respelling skipped: %s", error)
            return text
        log.info("respelling %s in %.1f s (%d question%s)", "changed the phrase" if fixed != text else "left it as it was",
                 time.perf_counter() - started, asked, "" if asked == 1 else "s")
        if len(self._cache) > 64:
            self._cache.clear()
        self._cache[key] = fixed
        return fixed

    def _ollama(self, messages: list[dict]) -> str:
        body = json.dumps({"model": self.config.model, "messages": messages, "stream": False, "keep_alive": KEEP_ALIVE,
                           "options": {"temperature": 0, "num_predict": 48}}).encode()
        request = urllib.request.Request(f"{self.config.url}/api/chat", data=body,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - the local Ollama
            return json.loads(response.read())["message"]["content"]

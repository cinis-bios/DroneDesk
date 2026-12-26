"""Qwen3-ASR-1.7B on the CPU through ONNX Runtime (andrewleech/qwen3-asr-1.7b-onnx, int4 decoder).

A speech LLM: an audio encoder feeds a Qwen3 decoder that writes the text itself, so an English name inside a
Russian sentence is written the way the language model knows it ("Imagine Dragons"), not letter by letter.
The pipeline follows the export's README: log-mel -> encoder -> prefill (prompt tokens with the audio features
scattered in at `audio_offset`) -> greedy steps with the KV cache, the token embedding looked up from
`embed_tokens.bin` (float16, kept memory-mapped).

The model's system message may hold a hint: words to expect (see HINT; `stt.qwen_hint`, off by default). Measured: a big gain on
a robotic voice (Piper: commands 67 -> 87 of 105, names 2 -> 13 of 30), a small one on natural speech (XTTS voices: 95 -> 98,
20 -> 21), and almost a second more on every phrase. On silence or noise it may read the hint back; such an answer is dropped.

Audio is only ever held in memory. Nothing is written to disk.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("dronedesk.qwen")

N_FFT, HOP, N_MELS, RATE = 400, 160, 128, 16000
MAX_READ_S = 8.0  # normal: 1-2 s for a command; the longest healthy one in the logs is ~3.5 s
FILES = ("encoder.int4.onnx", "decoder_init.int4.onnx", "decoder_step.int4.onnx", "decoder_weights.int4.data",
         "embed_tokens.bin", "tokenizer.json", "config.json")


# Words she is likely to hear. Short on purpose: every word is evaluated with every phrase, on a processor.
HINT = "Команды: таймер, будильник, напомни, отмени, заметка, задача, встреча, ютуб, Узи, Ви, Эн, Джей, Син."
_HINT_WORDS = {w.strip(".,:").lower() for w in HINT.split()}


def reads_back_the_hint(text: str, hint: str = HINT) -> bool:
    """On noise the model sometimes writes the hint instead of hearing anything: four of its words in a row is that."""
    if not hint:
        return False
    words = [w.strip(".,:;!?").lower() for w in text.split()]
    run = best = 0
    for word in words:
        run = run + 1 if word in _HINT_WORDS else 0
        best = max(best, run)
    return best >= 4


def _merged_decoder(folder: Path) -> Path | None:
    """The one-session decoder (qwen_merge.py), made the first time it is missing; None if it cannot be."""
    from .qwen_merge import OUT_NAME

    out = folder / OUT_NAME
    sources = [folder / "decoder_init.int4.onnx", folder / "decoder_step.int4.onnx"]
    if out.exists() and all(out.stat().st_mtime >= s.stat().st_mtime for s in sources):
        return out
    try:
        from .qwen_merge import merge

        started = time.perf_counter()
        merge(folder)
        log.info("speech decoder merged in %.0f s", time.perf_counter() - started)
        return out
    except Exception as error:  # noqa: BLE001 - no onnx package, a read-only folder, another model: two sessions then
        log.warning("speech decoder not merged (%s: %s)", type(error).__name__, error)
        return None


class _Merged:
    """The merged decoder answering as the two old sessions did: `prefill` picks the branch, and the branch not taken
    gets empty stand-ins for its inputs (they are never read)."""

    def __init__(self, session, prefill: bool, blanks: dict) -> None:
        self.session, self.prefill, self.blanks = session, np.array(prefill), blanks

    def run(self, outputs, feed: dict):
        return self.session.run(outputs, {**self.blanks, **feed, "prefill": self.prefill})

    @classmethod
    def pair(cls, session) -> tuple["_Merged", "_Merged"]:
        shapes = {i.name: i.shape for i in session.get_inputs()}
        layers, _, heads, _, size = shapes["past_keys"]
        hidden = shapes["input_embeds"][-1]
        blanks = {"input_ids": np.zeros((1, 1), np.int64), "audio_features": np.zeros((1, 1, hidden), np.float32),
                  "audio_offset": np.zeros(1, np.int64), "input_embeds": np.zeros((1, 1, hidden), np.float32),
                  "past_keys": np.zeros((layers, 1, heads, 0, size), np.float32),
                  "past_values": np.zeros((layers, 1, heads, 0, size), np.float32)}
        return cls(session, True, blanks), cls(session, False, blanks)


def available(folder: str | Path) -> bool:
    return all((Path(folder) / name).exists() for name in FILES)


def _hz_to_mel(f: np.ndarray) -> np.ndarray:  # Slaney scale, as librosa / Whisper
    f = np.asarray(f, dtype=np.float64)
    mel = f / (200.0 / 3)
    log_region = f >= 1000.0
    mel[log_region] = 15.0 + np.log(f[log_region] / 1000.0) / (np.log(6.4) / 27.0)
    return mel


def _mel_to_hz(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float64)
    f = m * (200.0 / 3)
    log_region = m >= 15.0
    f[log_region] = 1000.0 * np.exp((np.log(6.4) / 27.0) * (m[log_region] - 15.0))
    return f


def mel_filters() -> np.ndarray:
    freqs = np.linspace(0, RATE / 2, 1 + N_FFT // 2)
    edges = _mel_to_hz(np.linspace(_hz_to_mel(np.array([0.0]))[0], _hz_to_mel(np.array([RATE / 2]))[0], N_MELS + 2))
    ramps = edges[:, None] - freqs[None, :]
    lower = -ramps[:-2] / np.diff(edges)[:-1, None]
    upper = ramps[2:] / np.diff(edges)[1:, None]
    weights = np.maximum(0, np.minimum(lower, upper)) * (2.0 / (edges[2:] - edges[:-2]))[:, None]
    return weights.astype(np.float32)


_FILTERS = None


def log_mel(audio: np.ndarray) -> np.ndarray:
    """Whisper-style log-mel spectrogram [128, frames]."""
    global _FILTERS
    if _FILTERS is None:
        _FILTERS = mel_filters()
    padded = np.pad(audio.astype(np.float32), (N_FFT // 2, N_FFT // 2), mode="reflect")
    frames = 1 + (len(padded) - N_FFT) // HOP
    index = np.arange(N_FFT)[None, :] + HOP * np.arange(frames)[:, None]
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)
    power = np.abs(np.fft.rfft(padded[index] * window, axis=1)) ** 2
    spec = np.log10(np.maximum(_FILTERS @ power.T, 1e-10))
    spec = np.maximum(spec, spec.max() - 8.0)
    return ((spec + 4.0) / 4.0).astype(np.float32)


class QwenAsr:
    def __init__(self, folder: str | Path, threads: int = 4, language: str = "", hint: str = "") -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.folder, self.language, self.hint = Path(folder), language, hint
        config = json.loads((self.folder / "config.json").read_text(encoding="utf-8"))
        special = config["special_tokens"]
        self.eos = set(special["eos_token_ids"])
        self.im_start, self.im_end = special["im_start_token_id"], special["im_end_token_id"]
        self.audio_start, self.audio_end, self.audio_pad = (special["audio_start_token_id"], special["audio_end_token_id"],
                                                            special["audio_pad_token_id"])
        self.tokenizer = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.log_severity_level = 3
        # CPU only: measured on the Iris Xe through DirectML, the encoder is faster (0.23 s against 0.5 s) but the
        # prefill and the steps are slower (5.3 s a phrase against 2.4 s), and the first run compiles for 13 s. The
        # steps are bound by memory speed, and the integrated GPU shares that memory with the CPU.
        providers = ["CPUExecutionProvider"]
        # The encoder and the prefill run once a phrase and ask for large blocks; with ONNX Runtime's arena those blocks
        # were never given back (about 300 MB held for good after the first phrases). Without it they are freed after
        # each run. Measured on this laptop, 13.11.2026: 4059 -> 3761 MB after three phrases, the same reading time.
        # The step runs dozens of times a phrase and keeps its arena: without it a phrase read ~15% slower.
        once = ort.SessionOptions()
        once.intra_op_num_threads = threads
        once.log_severity_level = 3
        once.enable_cpu_mem_arena = False
        self.encoder = ort.InferenceSession(str(self.folder / "encoder.int4.onnx"), once, providers=providers)
        # The prefill and the step share all 648 decoder weights byte for byte, and two sessions packed them twice (about
        # 1 GB). One merged decoder holds them once: measured 24.12.2026 on this laptop, 3706 -> 2636 MB, the same text
        # for every test phrase and no slower. The two old files stay as the way back.
        merged = _merged_decoder(self.folder)
        if merged is not None:
            try:
                self.init, self.step = _Merged.pair(ort.InferenceSession(str(merged), options, providers=providers))
                log.info("speech decoder: one merged session")
            except Exception as error:  # noqa: BLE001 - a broken merged file: the two sessions as before
                log.warning("merged speech decoder not usable (%s): two sessions", type(error).__name__)
                merged = None
        if merged is None:
            self.init = ort.InferenceSession(str(self.folder / "decoder_init.int4.onnx"), once, providers=providers)
            self.step = ort.InferenceSession(str(self.folder / "decoder_step.int4.onnx"), options, providers=providers)
        hidden = config["decoder"]["hidden_size"]
        self.embed = np.memmap(self.folder / "embed_tokens.bin", dtype=np.float16, mode="r").reshape(-1, hidden)
        self._encoder_input = self.encoder.get_inputs()[0].name

    # ----------------------------------------------------------------- pieces

    def _prompt(self, audio_tokens: int) -> tuple[list[int], int]:
        enc = lambda text: self.tokenizer.encode(text).ids  # noqa: E731
        hint = enc(self.hint) if self.hint else []
        ids = [self.im_start, *enc("system"), 198, *hint, self.im_end, 198, self.im_start, *enc("user"), 198, self.audio_start]
        offset = len(ids)
        ids += [self.audio_pad] * audio_tokens + [self.audio_end, self.im_end, 198, self.im_start, *enc("assistant"), 198]
        if self.language:
            ids += enc(f"language {self.language}<asr_text>")
        return ids, offset

    def transcribe(self, audio: np.ndarray, max_new_tokens: int = 96, max_seconds: float | None = MAX_READ_S) -> str:
        """Text of one phrase (a few seconds). `audio`: float32, 16 kHz, mono.

        A reading that runs past `max_seconds` (the processor was taken by something else: once 41 s for 2.5 s of speech) gives
        "" and not the half of a sentence it has so far - half of a command is a different command."""
        if len(audio) < RATE // 4:
            return ""
        started = time.perf_counter()
        max_new_tokens = min(max_new_tokens, 12 + int(len(audio) / RATE * 8))  # speech is ~6 tokens a second: never run on
        mel = log_mel(audio)
        features = self.encoder.run(None, {self._encoder_input: mel[None, :, :]})[0]
        features = features.reshape(1, -1, features.shape[-1]).astype(np.float32)
        ids, offset = self._prompt(features.shape[1])
        positions = np.arange(len(ids), dtype=np.int64)[None, :]
        logits, keys, values = self.init.run(None, {
            "input_ids": np.array([ids], dtype=np.int64), "position_ids": positions,
            "audio_features": features, "audio_offset": np.array([offset], dtype=np.int64)})
        token = int(np.argmax(logits[0, -1]))
        out, position = [token], len(ids)
        while token not in self.eos and len(out) < max_new_tokens:
            if max_seconds is not None and time.perf_counter() - started > max_seconds:
                log.warning("reading given up after %.0f s (%d words in)", time.perf_counter() - started, len(out))
                return ""
            logits, keys, values = self.step.run(None, {
                "input_embeds": self.embed[token].astype(np.float32)[None, None, :],
                "position_ids": np.array([[position]], dtype=np.int64), "past_keys": keys, "past_values": values})
            token = int(np.argmax(logits[0, -1]))
            out.append(token)
            position += 1
        if out and out[-1] in self.eos:
            out.pop()
        text = self._clean(self.tokenizer.decode(out, skip_special_tokens=True))
        return "" if reads_back_the_hint(text, self.hint) else text

    @staticmethod
    def _clean(raw: str) -> str:
        """'language Russian<asr_text>Поставь музыку.' -> 'Поставь музыку.'"""
        raw = raw.split("<asr_text>", 1)[-1]
        return re.sub(r"^language \w+", "", raw).strip()

"""The XTTS-v2 voice worker. Started by DroneDesk with .venv-xtts's Python; never run by hand.

Protocol on stdin/stdout (binary, little-endian):
  worker -> client, once the model is loaded:   b"RDY1"
  client -> worker:  b"TTS1" + uint32 speed*1000 + uint32 n + n bytes utf-8 voice folder + uint32 m + m bytes utf-8 text
  worker -> client:  any number of b"CHK1" + uint32 n_samples + float32 samples (24 kHz), then b"END1",
                     or b"ERR1" + uint32 n_bytes + utf-8 message
  client -> worker:  b"VOX1" + uint32 n + n bytes utf-8 voice folder: load this voice now; answered with b"RDY1" or b"ERR1"
  client -> worker:  b"STOP" at any moment: the phrase in progress ends early (its b"END1" still comes)
stdout is reserved for the protocol: anything a library prints is sent to stderr instead.

A voice is a folder holding ref.wav. The conditioning computed from it is kept next to it as latents.pth.
"""

import argparse
import os
import queue
import struct
import sys
import threading
import traceback

OUT_RATE = 24000
LANGUAGE = "ru"


def read_exactly(stream, count: int) -> bytes:
    data = b""
    while len(data) < count:
        piece = stream.read(count - len(data))
        if not piece:
            raise EOFError
        data += piece
    return data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--temperature", type=float, default=0.65)
    parser.add_argument("--device", default="auto", choices=("auto", "cpu", "cuda"))
    args = parser.parse_args()

    proto_out = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)  # stray prints from libraries now go to stderr
    proto_in = sys.stdin.buffer

    try:
        import numpy as np
        import soundfile as sf
        import torch
        from TTS.tts.configs.xtts_config import XttsConfig
        from TTS.tts.models.xtts import Xtts

        torch.set_num_threads(args.threads)
        config = XttsConfig()
        config.load_json(os.path.join(args.model, "config.json"))
        model = Xtts.init_from_config(config)
        model.load_checkpoint(config, checkpoint_dir=args.model, use_deepspeed=False, eval=True)
        device = "cpu"
        if args.device != "cpu" and torch.cuda.is_available():
            try:
                model.cuda()
                device = "cuda"
            except Exception:  # noqa: BLE001 - the card is full (the chat model lives there too) or the driver is too old
                traceback.print_exc()
                model.cpu()
        print(f"voice model on {device}", file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 2

    voices: dict[str, tuple] = {}

    def load_voice(folder: str) -> tuple:
        if folder in voices:
            return voices[folder]
        ref, cached = os.path.join(folder, "ref.wav"), os.path.join(folder, "latents.pth")
        if os.path.isfile(cached) and (not os.path.isfile(ref) or os.path.getmtime(cached) >= os.path.getmtime(ref)):
            data = torch.load(cached, map_location="cpu", weights_only=True)
            voices[folder] = (data["gpt"].to(device), data["speaker"].to(device))
            return voices[folder]
        with torch.inference_mode():
            gpt, speaker = conditioning(model, ref, sf, np, torch, device)
        torch.save({"gpt": gpt.cpu(), "speaker": speaker.cpu()}, cached)
        voices[folder] = (gpt, speaker)
        return voices[folder]

    # (a warm-up synthesis was measured here and removed: first sound 2.27 s with it, 2.11 s without)
    proto_out.write(b"RDY1")

    jobs: queue.Queue = queue.Queue()
    stop = threading.Event()

    def reader() -> None:
        try:
            while True:
                magic = read_exactly(proto_in, 4)
                if magic == b"STOP":
                    stop.set()
                elif magic == b"VOX1":
                    size = struct.unpack("<I", read_exactly(proto_in, 4))[0]
                    jobs.put(("voice", read_exactly(proto_in, size).decode("utf-8")))
                elif magic == b"TTS1":
                    speed, size = struct.unpack("<II", read_exactly(proto_in, 8))
                    voice = read_exactly(proto_in, size).decode("utf-8")
                    size = struct.unpack("<I", read_exactly(proto_in, 4))[0]
                    jobs.put(("tts", speed / 1000.0, voice, read_exactly(proto_in, size).decode("utf-8")))
                else:
                    jobs.put(None)
                    return
        except EOFError:
            jobs.put(None)  # DroneDesk closed the pipe: quit

    threading.Thread(target=reader, daemon=True).start()

    def error(exception: Exception) -> None:
        traceback.print_exc()
        message = f"{type(exception).__name__}: {exception}".encode("utf-8")[:500]
        proto_out.write(b"ERR1" + struct.pack("<I", len(message)) + message)

    def to_processor() -> None:
        nonlocal device
        device = "cpu"
        model.cpu()
        voices.clear()
        torch.cuda.empty_cache()
        print("the card ran out: the voice moves to the processor", file=sys.stderr, flush=True)

    while True:
        job = jobs.get()
        if job is None:
            return 0
        if job[0] == "voice":
            try:
                try:
                    load_voice(job[1])
                except RuntimeError:
                    if device == "cpu":
                        raise
                    to_processor()
                    load_voice(job[1])
                proto_out.write(b"RDY1")
            except Exception as exception:  # noqa: BLE001
                error(exception)
            continue
        _kind, speed, voice, text = job
        stop.clear()
        sent = False

        def speak() -> None:
            nonlocal sent
            gpt, speaker = load_voice(voice)
            with torch.inference_mode():
                stream = model.inference_stream(text, LANGUAGE, gpt, speaker, temperature=args.temperature, speed=speed,
                                                enable_text_splitting=False, stream_chunk_size=30, overlap_wav_len=1024,
                                                repetition_penalty=5.0, top_p=0.85, top_k=50)
                for chunk in stream:
                    if stop.is_set():
                        break
                    samples = chunk.detach().cpu().numpy().astype("float32").reshape(-1)
                    proto_out.write(b"CHK1" + struct.pack("<I", len(samples)) + samples.tobytes())
                    sent = True

        try:
            try:
                speak()
            except RuntimeError:
                if device == "cpu" or sent:  # half a phrase was heard already: saying it again would be worse
                    if device != "cpu":
                        to_processor()
                    raise
                to_processor()
                speak()
            proto_out.write(b"END1")
        except Exception as exception:  # noqa: BLE001
            error(exception)


def conditioning(model, path, sf, np, torch, device="cpu"):
    """The model's own get_conditioning_latents, fed with audio read here (its loader needs torchcodec, which needs FFmpeg)."""
    audio, rate = sf.read(path, dtype="float32", always_2d=True)
    audio = torch.from_numpy(audio.mean(axis=1)).unsqueeze(0)
    import torchaudio.functional as F

    gpt_audio = F.resample(audio, rate, model.config.audio.sample_rate if hasattr(model.config.audio, "sample_rate") else 22050)
    gpt_rate = model.config.audio.sample_rate if hasattr(model.config.audio, "sample_rate") else 22050
    gpt = model.get_gpt_cond_latents(gpt_audio[:, : gpt_rate * 30].to(device), gpt_rate, length=model.config.gpt_cond_len,
                                     chunk_length=model.config.gpt_cond_chunk_len)
    speaker_audio = F.resample(audio, rate, 16000)
    speaker = model.hifigan_decoder.speaker_encoder.forward(speaker_audio.to(device), l2_norm=True).unsqueeze(-1)
    return gpt, speaker


if __name__ == "__main__":
    raise SystemExit(main())

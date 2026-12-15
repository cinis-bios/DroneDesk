"""The voice-conversion worker. Started by DroneDesk with .venv-rvc's Python; never run by hand.

Protocol on stdin/stdout (binary, little-endian):
  worker -> client, once the model is loaded:   b"RDY1"
  client -> worker:  b"RVC1" + uint32 sample_rate + uint32 n_samples + n_samples float32
  worker -> client:  b"OK01" + uint32 n_samples + n_samples float32 (24 kHz)   or
                     b"ERR1" + uint32 n_bytes + utf-8 message
  client -> worker:  b"MDL1" + uint32 (pitch + 100) + uint32 n_bytes + n_bytes utf-8 model folder
                     (another character's voice: loaded in this process, answered with b"RDY1" or b"ERR1";
                     on ERR1 the previous model stays loaded)
stdout is reserved for the protocol: anything a library prints is sent to stderr instead.
"""

import argparse
import os
import struct
import sys
import traceback

OUT_RATE = 24000
PITCH_BIAS = 100  # the pitch travels as an unsigned number


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", required=True)
    parser.add_argument("--pitch", type=int, default=3)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--device", default="auto", choices=("auto", "cpu", "cuda"))
    parser.add_argument("--root", required=True, help="the DroneDesk project folder (for imports)")
    args = parser.parse_args()

    proto_out = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)  # stray prints from libraries now go to stderr
    proto_in = sys.stdin.buffer
    sys.path.insert(0, args.root)

    import numpy as np

    from dronedesk.speech.rvc_engine import RvcEngine

    device, folder, pitch = args.device, args.folder, args.pitch

    def build(folder: str, pitch: int):
        """An engine on the chosen device; a card that fails (full, old driver) means the processor from then on."""
        nonlocal device
        while True:
            try:
                built = RvcEngine(folder, pitch=pitch, threads=args.threads, device=device)
                built.convert(np.zeros(8000, np.float32) + 1e-4, 16000, OUT_RATE)  # first call is the slow one
                print(f"voice model on {built.device}", file=sys.stderr, flush=True)
                return built
            except Exception:  # noqa: BLE001
                if device == "cpu":
                    raise
                traceback.print_exc()
                device = "cpu"

    try:
        engine = build(folder, pitch)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 2
    proto_out.write(b"RDY1")

    while True:
        header = proto_in.read(12)
        if len(header) < 12:
            return 0  # DroneDesk closed the pipe: quit
        magic, rate, count = struct.unpack("<4sII", header)
        if magic == b"MDL1":
            raw = proto_in.read(count) if count <= 4096 else b""
            try:
                wanted, semitones = raw.decode("utf-8"), rate - PITCH_BIAS
                engine = build(wanted, semitones)  # the old one serves until now
                folder, pitch = wanted, semitones
                proto_out.write(b"RDY1")
            except Exception as error:  # noqa: BLE001
                traceback.print_exc()
                message = f"{type(error).__name__}: {error}".encode("utf-8")[:500]
                proto_out.write(b"ERR1" + struct.pack("<I", len(message)) + message)
            continue
        if magic != b"RVC1" or count > rate * 60:
            proto_out.write(b"ERR1" + struct.pack("<I", 9) + b"bad frame")
            return 3
        raw = proto_in.read(count * 4)
        try:
            audio = np.frombuffer(raw, np.float32)
            try:
                out = engine.convert(audio, rate, OUT_RATE)
            except RuntimeError:  # the card ran out in the middle of her work
                if device == "cpu":
                    raise
                traceback.print_exc()
                device = "cpu"
                engine = build(folder, pitch)
                out = engine.convert(audio, rate, OUT_RATE)
            proto_out.write(b"OK01" + struct.pack("<I", len(out)) + out.astype(np.float32).tobytes())
        except Exception as error:  # noqa: BLE001
            traceback.print_exc()
            message = f"{type(error).__name__}: {error}".encode("utf-8")[:500]
            proto_out.write(b"ERR1" + struct.pack("<I", len(message)) + message)


if __name__ == "__main__":
    raise SystemExit(main())

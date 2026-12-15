"""Makes the reference recording of each drone's voice for XTTS-v2 out of the voice she already has.

    .venv\\Scripts\\python.exe scripts\\make_voice_refs.py [uzi v n j cyn]

Piper says a long, varied text and the drone's RVC model re-voices it, exactly the way she spoke before; that recording goes
to models/voices/<id>/ref.wav. XTTS then takes the timbre from it and speaks in it with its own, more natural delivery.
Nothing is recorded from a microphone and nothing leaves this computer. Needs .venv-rvc and models/rvc/<id>.
"""

from __future__ import annotations

import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Twenty-odd seconds of ordinary speech with all the Russian sounds: questions, pauses, soft and hard consonants.
TEXT = ("Съешь же ещё этих мягких французских булок, да выпей чаю. Сегодня я проверила все системы, и знаешь, что нашла? "
        "Ничего страшного: пара ошибок, три забытых файла и одна очень странная записка. Вечером обещали дождь, поэтому лучше "
        "остаться дома, включить музыку и наконец разобрать эту гору задач. Где лежит мой инструмент? Я же просила не трогать! "
        "Ладно, давай по порядку: сначала документы, потом почта, а в конце короткий отчёт. Щука в реке, жёлтый шарф, "
        "цветы у окна и тихий шорох за дверью.")


def main(argv: list[str]) -> int:
    from piper import PiperVoice

    from dronedesk.characters import BY_ID, ROSTER
    from dronedesk.config import MODELS_DIR, Settings
    from dronedesk.speech.rvc_client import OUT_RATE, RvcClient

    settings = Settings()
    voice = PiperVoice.load(settings.voice.model_path)
    wanted = argv or [c.id for c in ROSTER if c.rvc]
    client = None
    for drone in wanted:
        character = BY_ID[drone]
        folder = MODELS_DIR / "voices" / drone
        folder.mkdir(parents=True, exist_ok=True)
        rvc_dir = str(MODELS_DIR / "rvc" / character.rvc)
        pitch = character.rvc_pitch
        if client is None:
            client = RvcClient(settings.voice.rvc_python, rvc_dir, str(ROOT), pitch, settings.voice.rvc_threads, None,
                               Path(tempfile.gettempdir()) / "rvc_refs.log")
            client.start()
        else:
            client.load_model(rvc_dir, pitch)
        parts = []
        for chunk in voice.synthesize(TEXT):
            parts.append(client.convert(np.asarray(chunk.audio_float_array, dtype=np.float32), chunk.sample_rate))
            parts.append(np.zeros(int(0.25 * OUT_RATE), np.float32))
        audio = np.concatenate(parts)
        audio = audio / max(1e-3, np.abs(audio).max()) * 0.9
        with wave.open(str(folder / "ref.wav"), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(OUT_RATE)
            out.writeframes((audio * 32767).astype(np.int16).tobytes())
        print(f"{drone}: {len(audio) / OUT_RATE:.1f} s -> {folder / 'ref.wav'}", flush=True)
    if client is not None:
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

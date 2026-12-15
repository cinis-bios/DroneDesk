"""What the speech path really does, measured. Nothing is recorded to disk or played aloud.

    .venv\\Scripts\\python.exe scripts\\diag_speech.py mic [seconds]
        which input device is used, its native format, and the level/clipping statistics of
        the room for a few seconds. Stay quiet for the noise floor; talk for the speech level.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dronedesk.config import Settings  # noqa: E402
from dronedesk.speech.stt import BLOCK, RATE  # noqa: E402


def mic(seconds: float) -> None:
    import sounddevice as sd

    settings = Settings.load()
    default = sd.default.device[0]
    info = sd.query_devices(default)
    print(f"выбрано в настройках: {settings.stt.input_device or '(устройство по умолчанию)'}")
    print(f"фактически используется: [{default}] {info['name']}")
    print(f"родная частота: {info['default_samplerate']:.0f} Гц, каналов: {info['max_input_channels']}; "
          f"DroneDesk открывает поток: {RATE} Гц, 16 бит, моно, блок {BLOCK} ({BLOCK * 1000 // RATE} мс)")
    levels, peaks, clipped = [], 0.0, 0
    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK) as stream:
        for _ in range(int(seconds * RATE / BLOCK)):
            data, overflow = stream.read(BLOCK)
            x = data[:, 0].astype(np.float32) / 32768.0
            levels.append(float(np.sqrt(np.mean(x * x))))
            peaks = max(peaks, float(np.max(np.abs(x))))
            clipped += int(np.sum(np.abs(data[:, 0]) >= 32760))
            if overflow:
                print("переполнение буфера!")
    arr = np.array(levels)
    gate = (100 - settings.stt.sensitivity) / 100 * 0.04
    print(f"за {seconds:.0f} с: RMS медиана {np.median(arr):.4f}, 95-й процентиль {np.percentile(arr, 95):.4f}, "
          f"пик {peaks:.3f}, отсчётов на пределе {clipped}")
    print(f"порог шумоподавителя DroneDesk при чувствительности {settings.stt.sensitivity}: {gate:.4f} "
          f"({'шум комнаты ВЫШЕ порога: шумоподавитель его не режет' if np.median(arr) > gate else 'комната ниже порога: тишина режется'})")


if __name__ == "__main__":
    mic(float(sys.argv[2]) if len(sys.argv) > 2 else 4)

# Third-party notices

DroneDesk is an unofficial fan project. The [DroneDesk Source License](LICENSE) covers **only the original DroneDesk code and
documents** written by the project owner. It does not cover anything on this page, and the project owner claims no ownership of
any of it.

**Rule for this repository:** nothing third-party is published here unless its redistribution rights have been verified. Where
permission is unclear, the item is left out and the table says how to obtain it legally.

Verified means: read from the item's own license text or package metadata on the date below. "Not verified" means exactly that.
Status on 2026-11-04. Nothing here is legal advice.

## 1. Not in this repository (and why)

| Item | Owner / source | Status | What to do |
|---|---|---|---|
| **Murder Drones** (characters, names, series) | (c) GLITCH Productions | DroneDesk is unofficial and **not affiliated with or endorsed by** GLITCH Productions. No series material (images, audio, video, scripts) is included. The characters' lines in `dronedesk/characters.py` and `dronedesk/eggs.py` were written for this project, in their manner; they are not quotes. | Watch the series from its official sources. |
| **Murder Drones original soundtrack** (Pilot, Volume 1-3) and its album covers | Music by AJ DiSpirito; (c) GLITCH Productions | The player has a place for it inside the program (`dronedesk/media/ost/`) and the list of its albums and titles (`ost.json`), but **the recordings and the covers are not published here**: no permission to redistribute them is known to the project. | Use your own copy: `python scripts/import_ost.py <folder with Pilot, Volume 1, Volume 2, Volume 3>`. Without it the player simply has no built-in albums. |
| **Mini PNGTuber artwork** (Uzi, V, N, J, Cyn) | **MegBanned** ([@megbanned](https://instagram.com/megbanned)), pack "MDMiniPNGtubers" | According to the project owner, the artist allowed the use of the avatars in this application on 2026-10-28, in a private message, **on condition of credit**. That permission was not verified independently and says nothing about redistribution, so **the artwork is not published here**. The screenshots in the README show the program with the pictures loaded, with the credit visible; the picture files are not in the repository. The credit is shown in the application (About window, drone selection screen) and in every character's data. | Ask the artist for the pack and import it yourself with `scripts/import_mini_pack.py`. Without it, a built-in placeholder portrait is drawn. |
| "UZI PNGTUBER V.1" (a larger model) | Author **unknown** | Terms unknown. Not published. Do not assume it is by MegBanned. | Optional; `scripts/import_avatar.py` can import a model you have the right to use. |
| **Futura MdCn BT** (title font of the intro screen) | Bitstream, commercial | Not published and not required. The code only asks for the font by family name; when it is absent, the Windows font Bahnschrift is used. | Install it yourself if you hold a license (optional). |
| **RVC voice models** of the five drones (`models/rvc/...`) | Fan-made, **authors and terms not stated** in the archives | Not published. They imitate the characters' Russian dub voices; the rights of the voice performers and of the dub are unknown to the project. | Optional. Without them DroneDesk speaks with the Piper voice or with XTTS-v2 without per-drone voices. |
| HuBERT base (`r3gm/hubert_base`) and RMVPE (`rmvpe.pt`, `r3gm/sonitranslate_voice_models`) | Hugging Face repositories named here | Licenses **not verified**. Not published. | Needed only for the optional RVC voices. |
| **Voice samples** `models/voices/<drone>/ref.wav` and rendered lines | Derived from the RVC models above | Inherit their restrictions. Not published. | Made locally by `scripts/make_voice_refs.py`. |

## 2. Models that setup downloads (not redistributed here)

| Model | Source | License |
|---|---|---|
| Qwen3-ASR-1.7B, ONNX int4 export | `andrewleech/qwen3-asr-1.7b-onnx` on Hugging Face (export of `Qwen/Qwen3-ASR-1.7B`) | Apache-2.0 as stated in the export's metadata; the original model's page was not re-checked |
| GigaAM-Multilingual CTC, ONNX int8 | `istupakov/gigaam-multilingual-large-ctc-onnx` (original: `ai-sage/GigaAM-Multilingual`) | MIT |
| Piper voice `ru_RU-dmitri-medium` | `rhasspy/piper-voices` | The voice's own model card governs; **not verified here** |
| XTTS-v2 (optional) | `coqui/XTTS-v2` | **Coqui Public Model License 1.0.0, non-commercial use only** (https://coqui.ai/cpml.txt). Its output is covered too. `setup_voices.bat` shows this and asks for agreement; the text is saved as `models/xtts/LICENSE.txt`. |
| Granite 4.1 3B (optional, through Ollama) | https://ollama.com | Apache-2.0 as reported by `ollama show granite4.1:3b` |
| Whisper OpenVINO export (optional second reader for GigaAM) | Not downloaded by setup | Not verified |

## 3. Python libraries

Installed by the user with `pip`; none of their code is copied into this repository. Licenses are those declared in the installed
packages' metadata (checked 2026-11-04).

| Package | Version | License | Used for |
|---|---|---|---|
| PySide6 | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | windows, tray, drawing |
| onnx-asr | 0.12.0 | MIT | GigaAM recognition |
| onnxruntime | 1.31.1 | MIT | running the ONNX models |
| sounddevice | 0.5.6 | MIT | microphone and speakers |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | audio and numbers |
| **piper-tts** | 1.8.0 | **GPL-3.0-or-later** | the Piper voice |
| pycaw | 20260927 | MIT | Windows volume |
| comtypes | 1.4.17 | MIT | Windows COM |
| psutil | 7.2.2 | BSD-3-Clause | processes and battery |
| pillow | 13.0.0 | MIT-CMU | screenshots, icons |
| winrt-runtime and `winrt-Windows.*` | 4.0.3 / 10.0.28000.2705 | MIT | media session |
| huggingface_hub, tokenizers | 2.3.0 / 0.23.3 | Apache-2.0 | model download, tokenizer |
| pytest (development only) | 9.1.1 | MIT | tests |
| Optional XTTS environment: torch / torchaudio 2.8.0 (BSD-3-Clause), coqui-tts 0.28.0 (MPL-2.0), transformers 5.22.1 (Apache-2.0), soundfile 0.14.0 (BSD-3-Clause), six (MIT) | | | XTTS-v2 voice |
| Optional RVC environment (not listed in this repository's requirements): infer-rvc-python 1.3.1 (MIT), torch (BSD-3-Clause and others), faiss-cpu (MIT) | | | RVC voices |

**About piper-tts (GPL-3.0-or-later).** DroneDesk imports it at run time; its code is not part of this repository. The DroneDesk
license does not change piper-tts's license. If you build or distribute a bundle that contains piper-tts together with DroneDesk,
the GPL terms for piper-tts apply to what you distribute, and this repository's license does not allow such distribution of
DroneDesk without the owner's written permission.

## 4. Credit for ideas

**Capricorn** (kystt29, MIT, https://github.com/kystt29/capricorn). No code or images were copied. These ideas were reimplemented
from scratch: streaming recognition with live text, wake word inside the recognized text with spelling variants, the dictionary of
spoken key names, the order of steps for Telegram Desktop automation, and typing with `KEYEVENTF_UNICODE`. Not carried over:
Google cloud recognition, Microsoft edge-tts, the Anthropic client.

## 5. System resources not distributed

Windows system fonts (Segoe UI, Bahnschrift, Arial) are used from the user's Windows installation. Windows programs launched by
commands (Word, Excel, Telegram Desktop, Yandex Music, browsers) belong to their owners; DroneDesk only starts them or drives their
windows.

## 6. Other trademarks

Names such as Murder Drones, Google, Gmail, Microsoft, Word, Excel, Telegram, YouTube, Yandex and Windows belong to their owners
and are used only to name what a command does.

Russian version with more detail: [docs/NOTICE.ru.md](docs/NOTICE.ru.md).

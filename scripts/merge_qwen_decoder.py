"""Make the merged Qwen speech decoder by hand (DroneDesk also makes it by itself on first use).

    python scripts/merge_qwen_decoder.py [models/qwen3-asr-17]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dronedesk.speech.qwen_merge import merge  # noqa: E402

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    print(merge(Path(sys.argv[1]) if len(sys.argv) > 1 else root / "models" / "qwen3-asr-17"))

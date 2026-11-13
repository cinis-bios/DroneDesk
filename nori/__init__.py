"""DroneDesk 2.0 (the package keeps its old name `nori`) - локальный русскоязычный голосовой ассистент для Windows."""

import os as _os

# numpy and scipy each bring an OpenBLAS that, when imported, reserves a buffer for every processor thread: measured on
# this laptop (8 threads), 13.11.2026: +235 MB for numpy and +280 MB for scipy of committed memory in every process,
# against +10 and +55 MB with one thread. Nothing here multiplies large matrices with numpy (the models run in ONNX
# Runtime and torch, which have their own thread pools), so one thread costs no speed. Set before numpy is first
# imported; the voice workers inherit it. A value the user set themselves wins.
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

__version__ = "2.0.0-rc1"

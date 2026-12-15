"""Windowless launcher (used by run.bat and «Запускать вместе с Windows»).

It starts DroneDesk in a child process and starts it again if it dies abnormally (a crash in native code leaves no
traceback and no window; the stack goes to crash.log). A normal exit (tray «Выход») ends everything. Gives up after
five restarts in ten minutes, so a program that cannot start does not loop forever.
"""

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if "--child" in sys.argv:
    from dronedesk.app import main  # noqa: E402

    sys.exit(main())

starts: list[float] = []
while True:
    started = time.time()
    code = subprocess.call([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--child"],
                           creationflags=0x08000000)  # CREATE_NO_WINDOW
    if code == 0:
        sys.exit(0)
    starts = [t for t in starts if started - t < 600] + [started]
    if len(starts) > 5:
        sys.exit(code)
    time.sleep(3)

"""Keeps Windows from sleeping while another process runs (SetThreadExecutionState: a request of this process only, no
setting is changed; it ends with this process). A closed lid still sleeps.

    .venv/Scripts/python.exe scripts/stay_awake_while.py prerender_en_chatterbox.py prerender_en_rvc.py
"""
import ctypes
import subprocess
import sys
import time

ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def running(names: list[str]) -> bool:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\").CommandLine"],
                         capture_output=True, text=True).stdout
    lines = [line for line in out.splitlines() if "stay_awake_while" not in line]  # not itself: its own command line names them
    return any(name in line for line in lines for name in names)


def main(names: list[str]) -> int:
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    print("keeping the computer awake while", names, "run", flush=True)
    while running(names):
        time.sleep(120)
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    print("they have finished; sleep allowed again", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["prerender_en_chatterbox.py"]))

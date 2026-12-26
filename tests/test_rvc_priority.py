"""The voice worker idles at below-normal priority and runs at normal while converting."""
import ctypes
import os
import subprocess
import sys

import pytest

from dronedesk.speech import rvc_client

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows priority classes")


def _priority(proc) -> int:
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetPriorityClass.argtypes = [ctypes.c_void_p]
    return kernel32.GetPriorityClass(ctypes.c_void_p(int(proc._handle)))


def test_priority_goes_up_and_back_down():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                            creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        assert _priority(proc) == 0x4000
        rvc_client.set_priority(proc, True)
        assert _priority(proc) == 0x20
        rvc_client.set_priority(proc, False)
        assert _priority(proc) == 0x4000
    finally:
        proc.kill()
        proc.wait()


def test_a_dead_or_missing_worker_is_ignored():
    rvc_client.set_priority(None, True)
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    rvc_client.set_priority(proc, True)

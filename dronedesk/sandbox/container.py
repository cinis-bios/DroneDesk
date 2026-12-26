"""Tier A sandbox: a Python script runs in a Windows AppContainer inside a Job Object. No administrator rights, no restart.

What the code inside can do, and what it can't (each is enforced by Windows, not by asking Python nicely):

  * Network: none. An AppContainer gets the network only through capabilities, and it is given none.
  * Files: it reads and writes its own working folder (sandbox/<run>) and reads the Python installation it runs on.
    Everything else of the user's (Desktop, Documents, other programs' data) is closed to it: an AppContainer reaches
    only what is explicitly opened to its own identity.
  * Processes: exactly one. It cannot start another program (the job's active-process limit), and it dies with the job.
  * Resources: a memory ceiling, a processor-time ceiling and a wall-clock limit; idle priority, so that DroneDesk keeps
    hearing the user while it works (a heavy job at normal priority made her drop phrases).
  * Desktop: no clipboard, no other windows' handles, no logging off or changing display settings (UI restrictions).

The one-time setup opens two folders to this container's identity only (not to every app): the Python installation
(read and run) and the sandbox folder (full). `revoke()` takes both back and deletes the container profile.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import uuid
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("dronedesk.sandbox")

CONTAINER = "DroneDesk.Sandbox"
MAX_OUTPUT = 64_000  # characters of stdout/stderr kept from one run


class SandboxError(Exception):
    pass


@dataclass
class Outcome:
    ok: bool
    exit_code: int | None
    stdout: str
    stderr: str
    seconds: float
    folder: Path
    files: list[str] = field(default_factory=list)  # what the script left in its folder (relative paths)
    reason: str = ""  # "timeout" | "memory" | "error" | ""


# ------------------------------------------------------------------------------------------------- Win32 declarations

PSID = ctypes.c_void_p
HRESULT = ctypes.c_long
SIZE_T = ctypes.c_size_t
ULONG_PTR = ctypes.c_size_t


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", PSID), ("Attributes", wintypes.DWORD)]


class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [("AppContainerSid", PSID), ("Capabilities", ctypes.POINTER(SID_AND_ATTRIBUTES)),
                ("CapabilityCount", wintypes.DWORD), ("Reserved", wintypes.DWORD)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", SIZE_T), ("MaximumWorkingSetSize", SIZE_T),
                ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ULONG_PTR), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", SIZE_T), ("JobMemoryLimit", SIZE_T), ("PeakProcessMemoryUsed", SIZE_T),
                ("PeakJobMemoryUsed", SIZE_T)]


class JOBOBJECT_BASIC_UI_RESTRICTIONS(ctypes.Structure):
    _fields_ = [("UIRestrictionsClass", wintypes.DWORD)]


JobObjectBasicUIRestrictions = 4
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_PROCESS_TIME = 0x2
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x8
JOB_OBJECT_LIMIT_PRIORITY_CLASS = 0x20
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x200
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x400
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_UILIMIT_ALL = 0xFF
IDLE_PRIORITY_CLASS = 0x40

EXTENDED_STARTUPINFO_PRESENT = 0x80000
CREATE_SUSPENDED = 0x4
CREATE_UNICODE_ENVIRONMENT = 0x400
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x100
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x20002
PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x20009
WAIT_TIMEOUT = 0x102
STATUS_JOB_TIME_LIMIT = 0xC0000044 & 0xFFFFFFFF  # what a process killed for its processor time exits with (STATUS_QUOTA_EXCEEDED)
ALREADY_EXISTS = -2147024713  # HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS)


def _dlls():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    userenv.CreateAppContainerProfile.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                                  ctypes.POINTER(SID_AND_ATTRIBUTES), wintypes.DWORD, ctypes.POINTER(PSID)]
    userenv.CreateAppContainerProfile.restype = HRESULT
    userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(PSID)]
    userenv.DeriveAppContainerSidFromAppContainerName.restype = HRESULT
    userenv.DeleteAppContainerProfile.argtypes = [wintypes.LPCWSTR]
    userenv.DeleteAppContainerProfile.restype = HRESULT
    adv.ConvertSidToStringSidW.argtypes = [PSID, ctypes.POINTER(wintypes.LPWSTR)]
    adv.FreeSid.argtypes = [PSID]
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                                      ctypes.POINTER(SIZE_T)]
    k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ULONG_PTR, ctypes.c_void_p, SIZE_T,
                                              ctypes.c_void_p, ctypes.c_void_p]
    k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    k32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                                   wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFOEXW),
                                   ctypes.POINTER(PROCESS_INFORMATION)]
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                              ctypes.c_void_p]
    return k32, userenv, adv


def _base_python() -> Path:
    """The installed interpreter, not DroneDesk's virtual environment: the sandbox gets none of DroneDesk's packages."""
    exe = Path(sys.base_prefix) / "python.exe"
    if not exe.is_file():
        raise SandboxError(f"no python.exe in {sys.base_prefix}")
    return exe


# -------------------------------------------------------------------------------------------------------- the sandbox

class Sandbox:
    def __init__(self, root: Path, memory_mb: int = 512, cpu_seconds: int = 30, wall_seconds: int = 60,
                 keep_runs: int = 20) -> None:
        if os.name != "nt":
            raise SandboxError("the sandbox needs Windows")
        self.root = Path(root)
        self.memory_mb, self.cpu_seconds, self.wall_seconds, self.keep_runs = memory_mb, cpu_seconds, wall_seconds, keep_runs
        self._k32, self._userenv, self._adv = _dlls()
        self._sid: PSID | None = None
        self._sid_text = ""

    # ------------------------------------------------------------------------------------------ identity and access

    def _container_sid(self) -> PSID:
        if self._sid is not None:
            return self._sid
        sid = PSID()
        hr = self._userenv.CreateAppContainerProfile(CONTAINER, "DroneDesk sandbox",
                                                     "Runs code the DroneDesk agent writes: no network, own folder only.",
                                                     None, 0, ctypes.byref(sid))
        if hr == ALREADY_EXISTS:
            hr = self._userenv.DeriveAppContainerSidFromAppContainerName(CONTAINER, ctypes.byref(sid))
        if hr != 0:
            raise SandboxError(f"AppContainer profile: HRESULT {hr & 0xFFFFFFFF:#x}")
        text = wintypes.LPWSTR()
        if not self._adv.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise SandboxError("SID to text failed")
        self._sid_text = text.value
        self._k32.LocalFree(text)
        self._sid = sid
        return sid

    @property
    def sid(self) -> str:
        self._container_sid()
        return self._sid_text

    @property
    def _grants_file(self) -> Path:
        return self.root / ".granted.json"

    def granted(self) -> list[str]:
        try:
            return list(json.loads(self._grants_file.read_text(encoding="utf-8")).get("paths", []))
        except (OSError, ValueError):
            return []

    def _icacls(self, *args: str) -> None:
        done = subprocess.run(["icacls", *args], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        if done.returncode != 0:
            raise SandboxError(f"icacls {args[0]}: {done.stdout.strip()} {done.stderr.strip()}".strip())

    def prepare(self) -> None:
        """Once: open the Python installation (read and run) and the sandbox folder (full) to this container only."""
        self.root.mkdir(parents=True, exist_ok=True)
        sid = self.sid
        wanted = {str(Path(sys.base_prefix)): "(OI)(CI)(RX)", str(self.root): "(OI)(CI)(M)"}
        done = set(self.granted())
        if set(wanted) <= done:
            return
        for path, rights in wanted.items():
            if path not in done:
                self._icacls(path, "/grant", f"*{sid}:{rights}", "/Q")
                log.info("sandbox: opened %s to the container (%s)", path, rights)
        self._grants_file.write_text(json.dumps({"sid": sid, "paths": sorted(wanted)}), encoding="utf-8")

    def revoke(self) -> None:
        """Takes back everything prepare() opened and deletes the container profile. The run folders stay until deleted."""
        sid = self.sid
        for path in self.granted():
            if Path(path).exists():
                try:
                    self._icacls(path, "/remove:g", f"*{sid}", "/Q")
                except SandboxError as error:
                    log.warning("sandbox: %s", error)
        self._grants_file.unlink(missing_ok=True)
        self._userenv.DeleteAppContainerProfile(CONTAINER)
        self._sid, self._sid_text = None, ""

    # ------------------------------------------------------------------------------------------------------ one run

    def run(self, code: str, inputs: dict[str, bytes] | None = None, cancel=None) -> Outcome:
        """Runs `code` (Python source) in a new folder of its own. `inputs`: files to put next to it first (name -> bytes).
        `cancel`: a threading.Event; set, the run is killed at once."""
        self.prepare()
        self._tidy()
        folder = self.root / (time.strftime("run-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
        folder.mkdir(parents=True)
        for name, data in (inputs or {}).items():
            target = (folder / Path(name).name)
            target.write_bytes(data)
        (folder / "main.py").write_text(code, encoding="utf-8")
        before = {p for p in folder.rglob("*")}
        started = time.perf_counter()
        exit_code, reason = self._launch(folder, cancel)
        seconds = time.perf_counter() - started
        stdout = self._read(folder / ".stdout.txt")
        stderr = self._read(folder / ".stderr.txt")
        files = sorted(str(p.relative_to(folder)) for p in folder.rglob("*")
                       if p.is_file() and p not in before and not p.name.startswith(".std"))
        ok = reason == "" and exit_code == 0
        if not reason and exit_code not in (0, None):
            reason = "error"
        log.info("sandbox run: exit %s %s in %.1f s, %d new files", exit_code, reason or "ok", seconds, len(files))
        return Outcome(ok, exit_code, stdout, stderr, seconds, folder, files, reason)

    @staticmethod
    def _read(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n…"

    def _tidy(self) -> None:
        runs = sorted((p for p in self.root.glob("run-*") if p.is_dir()), key=lambda p: p.name)
        for old in runs[: max(0, len(runs) - self.keep_runs + 1)]:
            shutil.rmtree(old, ignore_errors=True)

    def _job(self) -> wintypes.HANDLE:
        k32 = self._k32
        job = k32.CreateJobObjectW(None, None)
        if not job:
            raise SandboxError(f"CreateJobObject: {ctypes.get_last_error()}")
        limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        basic = limits.BasicLimitInformation
        basic.LimitFlags = (JOB_OBJECT_LIMIT_PROCESS_TIME | JOB_OBJECT_LIMIT_ACTIVE_PROCESS | JOB_OBJECT_LIMIT_PRIORITY_CLASS
                            | JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
                            | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        basic.PerProcessUserTimeLimit = int(self.cpu_seconds * 10_000_000)  # 100 ns units
        basic.ActiveProcessLimit = 1
        basic.PriorityClass = IDLE_PRIORITY_CLASS
        limits.JobMemoryLimit = int(self.memory_mb) * 1024 * 1024
        if not k32.SetInformationJobObject(job, JobObjectExtendedLimitInformation, ctypes.byref(limits),
                                           ctypes.sizeof(limits)):
            k32.CloseHandle(job)
            raise SandboxError(f"job limits: {ctypes.get_last_error()}")
        ui = JOBOBJECT_BASIC_UI_RESTRICTIONS(JOB_OBJECT_UILIMIT_ALL)
        k32.SetInformationJobObject(job, JobObjectBasicUIRestrictions, ctypes.byref(ui), ctypes.sizeof(ui))
        return job

    def _launch(self, folder: Path, cancel) -> tuple[int | None, str]:
        import msvcrt

        k32 = self._k32
        python = _base_python()
        out = open(folder / ".stdout.txt", "wb")
        err = open(folder / ".stderr.txt", "wb")
        nul = open(os.devnull, "rb")
        handles = [msvcrt.get_osfhandle(f.fileno()) for f in (nul, out, err)]
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        attributes = None
        info = PROCESS_INFORMATION()
        job = self._job()
        try:
            capabilities = SECURITY_CAPABILITIES(self._container_sid(), None, 0, 0)  # no capabilities: no network
            size = SIZE_T(0)
            k32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
            attributes = ctypes.create_string_buffer(size.value)
            if not k32.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)):
                raise SandboxError(f"attribute list: {ctypes.get_last_error()}")
            if not k32.UpdateProcThreadAttribute(attributes, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
                                                 ctypes.byref(capabilities), ctypes.sizeof(capabilities), None, None):
                raise SandboxError(f"security capabilities: {ctypes.get_last_error()}")
            # Only these three handles are inherited, not every inheritable handle DroneDesk happens to hold.
            handle_list = (wintypes.HANDLE * 3)(*handles)
            if not k32.UpdateProcThreadAttribute(attributes, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handle_list,
                                                 ctypes.sizeof(handle_list), None, None):
                raise SandboxError(f"handle list: {ctypes.get_last_error()}")
            startup = STARTUPINFOEXW()
            startup.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
            startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES
            startup.StartupInfo.hStdInput, startup.StartupInfo.hStdOutput, startup.StartupInfo.hStdError = handles
            startup.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
            system_root = os.environ.get("SystemRoot", r"C:\Windows")
            # A clean environment: nothing of DroneDesk's own (no keys, no tokens, no user paths) reaches the code.
            env = {"SystemRoot": system_root, "windir": system_root, "SystemDrive": system_root[:2],
                   "PATH": rf"{system_root}\System32;{system_root}", "TEMP": str(folder), "TMP": str(folder),
                   "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
                   # Windows points these at the container's own folder (Packages\<container>\AC) and refuses to start
                   # an AppContainer process without them (error 203).
                   **{k: os.environ[k] for k in ("USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOMEDRIVE", "HOMEPATH")
                      if k in os.environ}}
            block = "".join(f"{k}={v}\0" for k, v in env.items()) + "\0"
            env_buffer = ctypes.create_unicode_buffer(block, len(block) + 1)
            command = ctypes.create_unicode_buffer(f'"{python}" -I -B main.py')
            flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW
            if not k32.CreateProcessW(str(python), command, None, None, True, flags, ctypes.cast(env_buffer, ctypes.c_void_p), str(folder),
                                      ctypes.byref(startup), ctypes.byref(info)):
                raise SandboxError(f"CreateProcess: {ctypes.get_last_error()}")
            if not k32.AssignProcessToJobObject(job, info.hProcess):
                k32.TerminateProcess(info.hProcess, 1)
                raise SandboxError(f"job: {ctypes.get_last_error()}")
            k32.ResumeThread(info.hThread)
            reason = ""
            deadline = time.monotonic() + self.wall_seconds
            while True:
                if k32.WaitForSingleObject(info.hProcess, 100) != WAIT_TIMEOUT:
                    break
                if cancel is not None and cancel.is_set():
                    k32.TerminateJobObject(job, 1)
                    reason = "cancelled"
                    break
                if time.monotonic() > deadline:
                    k32.TerminateJobObject(job, 1)
                    reason = "timeout"
                    break
            k32.WaitForSingleObject(info.hProcess, 2000)
            code = wintypes.DWORD()
            k32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            exit_code = int(code.value)
            if not reason:
                if exit_code == STATUS_JOB_TIME_LIMIT:
                    reason = "timeout"
                elif self._hit_memory(job):
                    reason = "memory"
            return exit_code, reason
        finally:
            if attributes is not None:
                k32.DeleteProcThreadAttributeList(attributes)
            for handle in (info.hThread, info.hProcess):
                if handle:
                    k32.CloseHandle(handle)
            k32.CloseHandle(job)  # KILL_ON_JOB_CLOSE: nothing of the run survives this
            for f in (nul, out, err):
                f.close()

    def _hit_memory(self, job) -> bool:
        limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        if not self._k32.QueryInformationJobObject(job, JobObjectExtendedLimitInformation, ctypes.byref(limits),
                                                   ctypes.sizeof(limits), None):
            return False
        return limits.PeakJobMemoryUsed >= limits.JobMemoryLimit * 0.95

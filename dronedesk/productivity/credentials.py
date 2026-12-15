"""Secrets in Windows Credential Manager (Credential Manager -> Windows Credentials -> "DroneDesk/..."), never in a file.

Only the OAuth refresh token and the account it belongs to are stored: the short-lived access token stays in memory.
The user can see and delete the entry in the Windows control panel; "отключи аккаунт Google" deletes it as well.
`MemoryVault` stands in for tests.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
from ctypes import wintypes

log = logging.getLogger("dronedesk.credentials")

PREFIX = "DroneDesk/"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
MAX_BLOB = 2560
ERROR_NOT_FOUND = 1168


class VaultError(Exception):
    pass


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR)]


class WindowsVault:
    def __init__(self) -> None:
        if os.name != "nt":
            raise VaultError("Windows Credential Manager is only on Windows")
        self._advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self._advapi.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        self._advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                           ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
        self._advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._advapi.CredFree.argtypes = [ctypes.c_void_p]

    def put(self, name: str, secret: dict, user: str = "") -> None:
        blob = json.dumps(secret).encode("utf-8")
        if len(blob) > MAX_BLOB:
            raise VaultError("secret too large")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIAL()
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = PREFIX + name
        cred.Comment = "DroneDesk: доступ к подключённому сервису"
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = user or "DroneDesk"
        if not self._advapi.CredWriteW(ctypes.byref(cred), 0):
            raise VaultError(f"CredWrite failed: {ctypes.get_last_error()}")

    def get(self, name: str) -> dict | None:
        pointer = ctypes.POINTER(_CREDENTIAL)()
        if not self._advapi.CredReadW(PREFIX + name, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == ERROR_NOT_FOUND:
                return None
            raise VaultError(f"CredRead failed: {ctypes.get_last_error()}")
        try:
            cred = pointer.contents
            blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return json.loads(blob.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            log.error("credential %s is unreadable", name)
            return None
        finally:
            self._advapi.CredFree(pointer)

    def delete(self, name: str) -> bool:
        if self._advapi.CredDeleteW(PREFIX + name, CRED_TYPE_GENERIC, 0):
            return True
        if ctypes.get_last_error() == ERROR_NOT_FOUND:
            return False
        raise VaultError(f"CredDelete failed: {ctypes.get_last_error()}")


class MemoryVault:
    def __init__(self) -> None:
        self.items: dict[str, dict] = {}

    def put(self, name: str, secret: dict, user: str = "") -> None:
        self.items[name] = dict(secret)

    def get(self, name: str) -> dict | None:
        return dict(self.items[name]) if name in self.items else None

    def delete(self, name: str) -> bool:
        return self.items.pop(name, None) is not None


def default_vault():
    try:
        return WindowsVault()
    except VaultError:
        return MemoryVault()

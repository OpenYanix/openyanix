# SPDX-License-Identifier: GPL-3.0-only
"""Run the game inside a Windows AppContainer (experimental, Windows 8 or newer)."""

import ctypes
import subprocess
from pathlib import Path

from . import config

NAME = "OpenYanix.Game"
INTERNET_CLIENT = "S-1-15-3-1"
SE_GROUP_ENABLED = 0x4
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
ALREADY_EXISTS = 0x800700B7

DWORD = ctypes.c_uint32
WORD = ctypes.c_uint16
HANDLE = ctypes.c_void_p
PSID = ctypes.c_void_p
LPWSTR = ctypes.c_wchar_p


class SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", PSID), ("Attributes", DWORD)]


class SecurityCapabilities(ctypes.Structure):
    _fields_ = [("AppContainerSid", PSID), ("Capabilities", ctypes.POINTER(SidAndAttributes)),
                ("CapabilityCount", DWORD), ("Reserved", DWORD)]


class StartupInfo(ctypes.Structure):
    _fields_ = ([("cb", DWORD)]
                + [(n, LPWSTR) for n in ("lpReserved", "lpDesktop", "lpTitle")]
                + [(n, DWORD) for n in ("dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars",
                                        "dwYCountChars", "dwFillAttribute", "dwFlags")]
                + [("wShowWindow", WORD), ("cbReserved2", WORD), ("lpReserved2", ctypes.c_void_p)]
                + [(n, HANDLE) for n in ("hStdInput", "hStdOutput", "hStdError")])


class StartupInfoEx(ctypes.Structure):
    _fields_ = [("StartupInfo", StartupInfo), ("lpAttributeList", ctypes.c_void_p)]


class ProcessInformation(ctypes.Structure):
    _fields_ = [("hProcess", HANDLE), ("hThread", HANDLE),
                ("dwProcessId", DWORD), ("dwThreadId", DWORD)]


class UnsafeFolder(ValueError):
    """Sharing this folder would expose the user's home."""


def check_folder(folder, home=None):
    real = Path(folder).resolve()
    home = Path(home or Path.home()).resolve()
    if real == home or real in home.parents:
        raise UnsafeFolder(str(folder))


def probe():
    """Return (truthy, None) if AppContainer can be used, else (None, reason key)."""
    if not hasattr(ctypes, "WinDLL"):
        return None, "sandbox_simulated"
    try:
        ctypes.WinDLL("userenv").CreateAppContainerProfile  # noqa: B018
    except (OSError, AttributeError):
        return None, "sandbox_broken"
    return "appcontainer", None


def _fail(what):
    raise OSError(f"{what} failed (Windows error {ctypes.get_last_error()})")


def _container_sid():
    userenv = ctypes.WinDLL("userenv")
    create = userenv.CreateAppContainerProfile
    create.argtypes = [LPWSTR, LPWSTR, LPWSTR, ctypes.c_void_p, DWORD, ctypes.POINTER(PSID)]
    create.restype = ctypes.c_long
    derive = userenv.DeriveAppContainerSidFromAppContainerName
    derive.argtypes = [LPWSTR, ctypes.POINTER(PSID)]
    derive.restype = ctypes.c_long
    sid = PSID()
    result = create(NAME, "OpenYanix game", "Sandbox for Yandere Simulator", None, 0,
                    ctypes.byref(sid))
    if result & 0xFFFFFFFF == ALREADY_EXISTS:
        result = derive(NAME, ctypes.byref(sid))
    if result != 0:
        raise OSError(f"cannot create the AppContainer (HRESULT {result & 0xFFFFFFFF:#010x})")
    return sid


def _sid_text(advapi, kernel, sid):
    convert = advapi.ConvertSidToStringSidW
    convert.argtypes = [PSID, ctypes.POINTER(ctypes.c_void_p)]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    pointer = ctypes.c_void_p()
    if not convert(sid, ctypes.byref(pointer)):
        _fail("ConvertSidToStringSidW")
    text = ctypes.wstring_at(pointer)
    kernel.LocalFree(pointer)
    return text


class Process:
    """The part of Popen that the window uses."""

    def __init__(self, kernel, handle):
        self.kernel, self.handle, self.status = kernel, handle, None

    def poll(self):
        if self.status is None and self.kernel.WaitForSingleObject(self.handle, 0) == 0:
            code = DWORD()
            self.kernel.GetExitCodeProcess(self.handle, ctypes.byref(code))
            self.kernel.CloseHandle(self.handle)
            self.status = code.value
        return self.status


def spawn(command, folder):
    """Start `command` in the AppContainer, able to modify only `folder`."""
    check_folder(folder)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    sid = _container_sid()

    # The grant stays on the folder; it names this container only.
    grant = subprocess.run(
        ["icacls", str(folder), "/grant", f"*{_sid_text(advapi, kernel, sid)}:(OI)(CI)M",
         "/T", "/Q"], capture_output=True, creationflags=0x08000000)  # no console window
    if grant.returncode:
        raise OSError(f"icacls could not share {folder}")

    to_sid = advapi.ConvertStringSidToSidW
    to_sid.argtypes = [LPWSTR, ctypes.POINTER(PSID)]
    network = PSID()
    if not to_sid(INTERNET_CLIENT, ctypes.byref(network)):
        _fail("ConvertStringSidToSidW")
    allowed = (SidAndAttributes * 1)(SidAndAttributes(network, SE_GROUP_ENABLED))
    capabilities = SecurityCapabilities(sid, allowed, 1, 0)

    size = ctypes.c_size_t()
    init = kernel.InitializeProcThreadAttributeList
    init.argtypes = [ctypes.c_void_p, DWORD, DWORD, ctypes.POINTER(ctypes.c_size_t)]
    init(None, 1, 0, ctypes.byref(size))  # first call only reports the size
    attributes = ctypes.create_string_buffer(size.value)
    if not init(attributes, 1, 0, ctypes.byref(size)):
        _fail("InitializeProcThreadAttributeList")
    update = kernel.UpdateProcThreadAttribute
    update.argtypes = [ctypes.c_void_p, DWORD, ctypes.c_size_t, ctypes.c_void_p,
                       ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    if not update(attributes, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
                  ctypes.byref(capabilities), ctypes.sizeof(capabilities), None, None):
        _fail("UpdateProcThreadAttribute")

    startup = StartupInfoEx()
    startup.StartupInfo.cb = ctypes.sizeof(startup)
    startup.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
    info = ProcessInformation()
    create = kernel.CreateProcessW
    create.argtypes = [LPWSTR, LPWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, DWORD,
                       ctypes.c_void_p, LPWSTR, ctypes.c_void_p, ctypes.c_void_p]
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    started = create(None, line, None, None, False, EXTENDED_STARTUPINFO_PRESENT, None,
                     str(folder), ctypes.byref(startup), ctypes.byref(info))
    error = ctypes.get_last_error()
    kernel.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel.DeleteProcThreadAttributeList(attributes)
    if not started:
        raise OSError(f"CreateProcessW failed (Windows error {error})")
    kernel.CloseHandle.argtypes = [HANDLE]
    kernel.WaitForSingleObject.argtypes = [HANDLE, DWORD]
    kernel.GetExitCodeProcess.argtypes = [HANDLE, ctypes.POINTER(DWORD)]
    kernel.CloseHandle(info.hThread)
    config.warn("the game is running in an AppContainer (experimental).")
    return Process(kernel, info.hProcess)

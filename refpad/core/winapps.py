"""Windows: which app is in front, the apps that have windows open, and on-top switching for one window.

Used by "Keep on top of one app": RefPad stays above that app while it (or RefPad) is in front, and drops
back behind other apps. Everything here is a no-op off Windows.
"""
import ctypes
import os
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_uint]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                     ctypes.POINTER(wintypes.DWORD)]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_QUERY_LIMITED = 0x1000
_GW_OWNER = 4
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_FLAGS = 0x0001 | 0x0002 | 0x0010   # no size, no move, don't activate


def _pid(hwnd) -> int:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe(pid: int) -> str:
    """The program file name of a process, lower case (for example "clipstudiopaint.exe"), or ""."""
    h = _kernel32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        _kernel32.CloseHandle(h)


def foreground():
    """(window handle, program file name, is it RefPad itself) for the window in front, or None."""
    if not IS_WINDOWS:
        return None
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = _pid(hwnd)
    return hwnd, _exe(pid), pid == os.getpid()


def _title(hwnd) -> str:
    n = _user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


SKIP = {"explorer.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
        "textinputhost.exe", "applicationframehost.exe", "systemsettings.exe", "lockapp.exe"}


def open_apps() -> list:
    """[(program file name, a window title)] for apps with a visible window, RefPad left out."""
    if not IS_WINDOWS:
        return []
    found = {}
    me = os.getpid()

    def each(hwnd, _):
        if not _user32.IsWindowVisible(hwnd) or _user32.GetWindow(hwnd, _GW_OWNER):
            return True
        title = _title(hwnd).strip()
        if not title:
            return True
        pid = _pid(hwnd)
        if pid == me:
            return True
        exe = _exe(pid)
        if exe and exe not in SKIP and exe not in found:
            found[exe] = title
        return True

    _user32.EnumWindows(_ENUM(each), 0)
    return sorted(found.items(), key=lambda kv: app_name(kv[0]).lower())


def app_name(exe: str) -> str:
    """A readable name from a program file name: "clipstudiopaint.exe" -> "Clipstudiopaint"."""
    stem = exe[:-4] if exe.lower().endswith(".exe") else exe
    return stem[:1].upper() + stem[1:]


def set_topmost(hwnd: int, on: bool, behind=None):
    """Puts a window above all normal windows (on) or back among them, without moving or activating it.

    Turning it off with `behind` (the window in front) tucks it right behind that window: a plain "not on
    top" would leave it above every normal window, covering the app the user just switched to.
    """
    if not (IS_WINDOWS and hwnd):
        return
    after = _HWND_TOPMOST if on else (behind or _HWND_NOTOPMOST)
    _user32.SetWindowPos(hwnd, after, 0, 0, 0, 0, _SWP_FLAGS)

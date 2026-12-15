"""A system-wide Ctrl+Shift+X while click-through is on: the floating window ignores the mouse then, so this
key (pressed in any app) is how you get it back. Windows only; elsewhere register() returns False."""
import ctypes
import os

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

WM_HOTKEY = 0x0312
MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x0002, 0x0004, 0x4000
VK_X = 0x58
HOTKEY_ID = 0x5246   # "RF"

_filter = None


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        try:
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.callback()
                return True, 0
        except Exception:
            pass
        return False, 0


def register(callback) -> bool:
    """Starts listening for Ctrl+Shift+X anywhere; returns False if it can't (taken by another app)."""
    global _filter
    if os.name != "nt":
        return False
    unregister()
    try:
        ok = bool(ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_X))
    except Exception:
        return False
    if ok:
        _filter = _Filter(callback)
        QCoreApplication.instance().installNativeEventFilter(_filter)
    return ok


def unregister():
    global _filter
    if os.name == "nt":
        try:
            ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
        except Exception:
            pass
    if _filter is not None:
        QCoreApplication.instance().removeNativeEventFilter(_filter)
        _filter = None

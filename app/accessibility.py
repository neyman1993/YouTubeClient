from __future__ import annotations

import ctypes
import sys
import threading

SPEECH_CATEGORIES = ("search", "player", "downloads", "actions")


class Speaker:
    """Thread-safe screen reader announcement helper with per-category filtering."""

    def __init__(self) -> None:
        self.enabled = True
        self.categories: dict[str, bool] = {cat: True for cat in SPEECH_CATEGORIES}
        self._speaker = None
        self._lock = threading.Lock()
        try:
            from accessible_output2.outputs.auto import Auto

            self._speaker = Auto()
        except Exception:
            self._speaker = None

    def apply_config(self, config) -> None:
        self.enabled = bool(config.get("speech_announcements", default=True))
        cats = config.get("speech_categories", default={}) or {}
        for cat in SPEECH_CATEGORIES:
            self.categories[cat] = bool(cats.get(cat, True))

    def say(self, text: str, interrupt: bool = True, category: str = "actions") -> None:
        if not self.enabled or not text or self._speaker is None:
            return
        if category in self.categories and not self.categories.get(category, True):
            return
        with self._lock:
            try:
                self._speaker.speak(text, interrupt=interrupt)
            except Exception:
                pass


def copy_text_to_clipboard(text: str) -> bool:
    """Copy Unicode text persistently to OS clipboard (survives application exit)."""
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.restype = ctypes.c_int
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]

        raw = text.encode("utf-16-le") + b"\x00\x00"
        if user32.OpenClipboard(None):
            h_mem = None
            try:
                user32.EmptyClipboard()
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
                if h_mem:
                    ptr = kernel32.GlobalLock(h_mem)
                    if ptr:
                        ctypes.memmove(ptr, raw, len(raw))
                        kernel32.GlobalUnlock(h_mem)
                        if user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                            h_mem = None
                            return True
            finally:
                if h_mem:
                    kernel32.GlobalFree(h_mem)
                user32.CloseClipboard()

    try:
        import wx

        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(text))
            wx.TheClipboard.Flush()
            wx.TheClipboard.Close()
            return True
    except Exception:
        pass
    return False


speaker = Speaker()

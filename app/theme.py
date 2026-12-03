from __future__ import annotations

import ctypes
import sys
import winreg
import wx

THEME_CHOICES = ("system", "light", "dark")
_active_theme_mode: str = "system"


def set_active_theme_mode(mode: str | None) -> str:
    global _active_theme_mode
    val = str(mode or "system").strip().lower()
    if val not in THEME_CHOICES:
        val = "system"
    _active_theme_mode = val
    return val


def get_active_theme_mode() -> str:
    return _active_theme_mode


def is_system_dark() -> bool:
    """Detect whether Windows apps currently use dark mode."""
    try:
        app = wx.GetApp()
        if app is not None and hasattr(wx.SystemSettings, "GetAppearance"):
            ap = wx.SystemSettings.GetAppearance()
            if ap and ap.IsDark():
                return True
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except Exception:
            pass
    return False


def is_dark_effective(mode: str | None = None) -> bool:
    m = (mode or _active_theme_mode).strip().lower()
    if m == "dark":
        return True
    if m == "light":
        return False
    return is_system_dark()


def _set_dwm_dark_titlebar(win: wx.Window, dark: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = int(win.GetHandle())
        if not hwnd:
            return
        val = ctypes.c_int(1 if dark else 0)
        dwm = ctypes.windll.dwmapi
        # Windows 11 / Win10 2004+ (20) and older Win10 (19)
        for attr in (20, 19):
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def _set_win_theme(ctrl: wx.Window, theme_name: str | None) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = int(ctrl.GetHandle())
        if hwnd:
            ctypes.windll.uxtheme.SetWindowTheme(hwnd, theme_name, None)
    except Exception:
        pass


def apply_theme(root: wx.Window, mode: str | None = None) -> bool:
    """Recursively apply Dark, Light, or System theme colors to a window and its children."""
    dark = is_dark_effective(mode)
    if isinstance(root, wx.TopLevelWindow):
        _set_dwm_dark_titlebar(root, dark)

    win_bg = wx.Colour(30, 30, 30) if dark else wx.NullColour
    ctrl_bg = wx.Colour(37, 37, 38) if dark else wx.NullColour
    btn_bg = wx.Colour(52, 52, 56) if dark else wx.NullColour
    fg = wx.Colour(240, 240, 240) if dark else wx.NullColour

    def _walk(w: wx.Window) -> None:
        if getattr(w, "_keep_black_surface", False):
            return
        try:
            if isinstance(w, wx.Button):
                w.SetBackgroundColour(btn_bg)
                w.SetForegroundColour(fg)
            elif isinstance(w, (wx.TextCtrl, wx.ListCtrl, wx.Choice, wx.ComboBox, wx.SpinCtrl)):
                w.SetBackgroundColour(ctrl_bg)
                w.SetForegroundColour(fg)
                if isinstance(w, wx.ListCtrl):
                    _set_win_theme(w, "DarkMode_Explorer" if dark else "Explorer")
            else:
                w.SetBackgroundColour(win_bg)
                w.SetForegroundColour(fg)
        except Exception:
            pass

        for child in w.GetChildren():
            _walk(child)

        try:
            w.Refresh()
        except Exception:
            pass

    _walk(root)
    return dark

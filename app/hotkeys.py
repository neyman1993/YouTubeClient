from __future__ import annotations

from typing import Any

import wx

from app.config import DEFAULT_HOTKEYS
from app.i18n import _

ACTION_ORDER: tuple[str, ...] = (
    "play_selected",
    "play_video",
    "play_audio_only",
    "toggle_pause",
    "stop_playback",
    "seek_backward",
    "seek_forward",
    "seek_backward_big",
    "seek_forward_big",
    "volume_up",
    "volume_down",
    "mute_toggle",
    "speed_down",
    "speed_up",
    "speed_reset",
    "next_track",
    "prev_track",
    "go_back",
    "download_audio",
    "download_video",
    "toggle_mark_item",
    "announce_downloads",
    "open_downloads",
    "view_description",
    "view_comments",
    "like_video",
    "dislike_video",
    "favorite_toggle",
    "open_channel",
    "open_channel_playlists",
    "subscribe_local",
    "copy_url",
    "open_in_browser",
    "focus_search",
    "search_history",
    "filter_list",
    "load_subscriptions",
    "subs_feed",
    "announce_time",
    "chapters_list",
    "next_chapter",
    "prev_chapter",
    "fullscreen_toggle",
    "sleep_timer",
    "sort_default",
    "sort_title",
    "sort_channel",
    "sort_duration",
    "sort_date",
    "open_settings",
    "open_user_guide",
)

# Actions that should NOT hijack keystrokes when typing inside a TextCtrl / ComboBox
TEXT_SAFE_PASS_KEYS = {
    "Return",
    "Shift+Return",
    "Space",
    "Left",
    "Right",
    "Ctrl+Left",
    "Ctrl+Right",
    "Back",
    "I",
    "C",
    "G",
    "M",
    "[",
    "]",
    "Shift+N",
    "Shift+P",
}

_WXK_TO_NAME: dict[int, str] = {
    wx.WXK_RETURN: "Return",
    wx.WXK_NUMPAD_ENTER: "Return",
    wx.WXK_SPACE: "Space",
    wx.WXK_ESCAPE: "Escape",
    wx.WXK_LEFT: "Left",
    wx.WXK_RIGHT: "Right",
    wx.WXK_UP: "Up",
    wx.WXK_DOWN: "Down",
    wx.WXK_BACK: "Back",
    wx.WXK_DELETE: "Delete",
    wx.WXK_INSERT: "Insert",
    wx.WXK_HOME: "Home",
    wx.WXK_END: "End",
    wx.WXK_PAGEUP: "PgUp",
    wx.WXK_PAGEDOWN: "PgDn",
    wx.WXK_TAB: "Tab",
    getattr(wx, "WXK_MEDIA_NEXT_TRACK", 427): "MediaNext",
    getattr(wx, "WXK_MEDIA_PREV_TRACK", 428): "MediaPrev",
    getattr(wx, "WXK_MEDIA_STOP", 429): "MediaStop",
    getattr(wx, "WXK_MEDIA_PLAY_PAUSE", 430): "MediaPlayPause",
    **{getattr(wx, f"WXK_F{i}"): f"F{i}" for i in range(1, 13)},
}

# Windows Virtual-Key fallback so shortcuts work regardless of active RU/TR/AZ keyboard layout
_VK_TO_NAME: dict[int, str] = {
    **{code: chr(code) for code in range(ord("A"), ord("Z") + 1)},
    **{code: chr(code) for code in range(ord("0"), ord("9") + 1)},
    0xB0: "MediaNext",
    0xB1: "MediaPrev",
    0xB2: "MediaStop",
    0xB3: "MediaPlayPause",
    0xDB: "[",
    0xDD: "]",
    0xBC: ",",
    0xBE: ".",
    0xBD: "-",
    0xBB: "=",
    0xBF: "/",
    0xBA: ";",
    0xDE: "'",
    0xDC: "\\",
    0xC0: "`",
}

_MODIFIER_KEYCODES = {
    wx.WXK_SHIFT,
    wx.WXK_CONTROL,
    wx.WXK_ALT,
    wx.WXK_RAW_CONTROL,
    wx.WXK_WINDOWS_LEFT,
    wx.WXK_WINDOWS_RIGHT,
}


def key_event_to_shortcut(event: wx.KeyEvent) -> str:
    """Convert a wx.KeyEvent into a canonical shortcut string (layout-independent on Windows)."""
    keycode = event.GetKeyCode()
    if keycode in _MODIFIER_KEYCODES:
        return ""

    key_name = _WXK_TO_NAME.get(keycode)
    if key_name is None:
        raw_vk = event.GetRawKeyCode() if hasattr(event, "GetRawKeyCode") else 0
        if raw_vk in _VK_TO_NAME:
            key_name = _VK_TO_NAME[raw_vk]
        elif 33 <= keycode <= 126:
            ch = chr(keycode)
            key_name = ch.upper() if ch.isalpha() else ch
        else:
            return ""

    parts: list[str] = []
    if event.ControlDown():
        parts.append("Ctrl")
    if event.AltDown():
        parts.append("Alt")
    if event.ShiftDown():
        parts.append("Shift")
    parts.append(key_name)
    return "+".join(parts)


def normalize_shortcut(shortcut: str) -> str:
    """Canonicalize a shortcut string like 'ctrl+shift+d' -> 'Ctrl+Shift+D'."""
    if not shortcut or not shortcut.strip():
        return ""
    tokens = [t.strip() for t in shortcut.split("+") if t.strip()]
    if not tokens:
        return ""
    mods = set()
    key = tokens[-1]
    for m in tokens[:-1]:
        low = m.lower()
        if low in ("ctrl", "control"):
            mods.add("Ctrl")
        elif low == "alt":
            mods.add("Alt")
        elif low == "shift":
            mods.add("Shift")

    if len(key) == 1 and key.isalpha():
        key = key.upper()
    elif key.lower() == "enter":
        key = "Return"
    elif key.lower() == "esc":
        key = "Escape"
    elif key.lower() == "backspace":
        key = "Back"
    elif key.lower() == "space":
        key = "Space"

    ordered_mods = [m for m in ("Ctrl", "Alt", "Shift") if m in mods]
    return "+".join(ordered_mods + [key])


_KEY_DISPLAY_MAP: dict[str, str] = {
    "Return": "key.return",
    "Space": "key.space",
    "Back": "key.back",
    "Escape": "key.escape",
    "Left": "key.left",
    "Right": "key.right",
    "Up": "key.up",
    "Down": "key.down",
    "Delete": "key.delete",
}


def format_shortcut_display(shortcut: str) -> str:
    """Format canonical shortcut token into localized human/screen-reader readable form."""
    if not shortcut:
        return ""
    parts = [p.strip() for p in shortcut.split("+") if p.strip()]
    out: list[str] = []
    for p in parts:
        loc_key = _KEY_DISPLAY_MAP.get(p)
        out.append(_(loc_key) if loc_key else p)
    return "+".join(out)


class HotkeyManager:
    """Maps configured shortcuts to action names."""

    def __init__(self, hotkeys_config: dict[str, dict[str, Any]] | None = None) -> None:
        self.bindings: dict[str, dict[str, Any]] = {}
        self.load_from_config(hotkeys_config or DEFAULT_HOTKEYS)

    def load_from_config(self, hotkeys_config: dict[str, dict[str, Any]]) -> None:
        self.bindings = {}
        for action in ACTION_ORDER:
            default_entry = DEFAULT_HOTKEYS.get(action, {"shortcut": "", "enabled": False})
            entry = hotkeys_config.get(action, default_entry)
            shortcut = normalize_shortcut(str(entry.get("shortcut", "")))
            enabled = bool(entry.get("enabled", True)) and bool(shortcut)
            self.bindings[action] = {"shortcut": shortcut, "enabled": enabled}

    def match(self, shortcut: str) -> str | None:
        norm = normalize_shortcut(shortcut)
        if not norm:
            return None
        for action in ACTION_ORDER:
            entry = self.bindings.get(action)
            if entry and entry.get("enabled") and entry.get("shortcut") == norm:
                return action
        return None

    def get_shortcut(self, action: str) -> str:
        entry = self.bindings.get(action, {})
        if not entry.get("enabled"):
            return ""
        return str(entry.get("shortcut", ""))

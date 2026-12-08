from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from app.paths import DATA_DIR, ensure_portable_dirs

CONFIG_FILE = DATA_DIR / "config.json"

DEFAULT_HOTKEYS: dict[str, dict[str, Any]] = {
    "play_selected": {"shortcut": "Return", "enabled": True},
    "play_video": {"shortcut": "Shift+Return", "enabled": True},
    "play_audio_only": {"shortcut": "Ctrl+Return", "enabled": True},
    "toggle_pause": {"shortcut": "Space", "enabled": True},
    "stop_playback": {"shortcut": "Escape", "enabled": True},
    "seek_backward": {"shortcut": "Left", "enabled": True},
    "seek_forward": {"shortcut": "Right", "enabled": True},
    "seek_backward_big": {"shortcut": "Ctrl+Left", "enabled": True},
    "seek_forward_big": {"shortcut": "Ctrl+Right", "enabled": True},
    "volume_up": {"shortcut": "Ctrl+Up", "enabled": True},
    "volume_down": {"shortcut": "Ctrl+Down", "enabled": True},
    "mute_toggle": {"shortcut": "M", "enabled": True},
    "speed_down": {"shortcut": "[", "enabled": True},
    "speed_up": {"shortcut": "]", "enabled": True},
    "speed_reset": {"shortcut": "", "enabled": False},
    "next_track": {"shortcut": "Shift+N", "enabled": True},
    "prev_track": {"shortcut": "Shift+P", "enabled": True},
    "go_back": {"shortcut": "Back", "enabled": True},
    "download_audio": {"shortcut": "Ctrl+D", "enabled": True},
    "download_video": {"shortcut": "Ctrl+Shift+D", "enabled": True},
    "toggle_mark_item": {"shortcut": "Ctrl+Space", "enabled": True},
    "announce_downloads": {"shortcut": "F6", "enabled": True},
    "open_downloads": {"shortcut": "Ctrl+J", "enabled": True},
    "view_description": {"shortcut": "I", "enabled": True},
    "view_comments": {"shortcut": "C", "enabled": True},
    "like_video": {"shortcut": "Ctrl+L", "enabled": True},
    "dislike_video": {"shortcut": "Ctrl+Shift+L", "enabled": True},
    "favorite_toggle": {"shortcut": "Ctrl+E", "enabled": True},
    "open_channel": {"shortcut": "Ctrl+H", "enabled": True},
    "open_channel_playlists": {"shortcut": "Ctrl+P", "enabled": True},
    "subscribe_local": {"shortcut": "Ctrl+B", "enabled": True},
    "copy_url": {"shortcut": "Ctrl+Shift+C", "enabled": True},
    "open_in_browser": {"shortcut": "Ctrl+O", "enabled": True},
    "focus_search": {"shortcut": "Ctrl+F", "enabled": True},
    "search_history": {"shortcut": "Ctrl+Shift+H", "enabled": True},
    "filter_list": {"shortcut": "Ctrl+Shift+F", "enabled": True},
    "load_subscriptions": {"shortcut": "Ctrl+S", "enabled": True},
    "subs_feed": {"shortcut": "Ctrl+Shift+S", "enabled": True},
    "home_feed": {"shortcut": "", "enabled": False},
    "shorts_feed": {"shortcut": "", "enabled": False},
    "related_videos": {"shortcut": "", "enabled": False},
    "announce_time": {"shortcut": "Ctrl+Shift+T", "enabled": True},
    "chapters_list": {"shortcut": "G", "enabled": True},
    "next_chapter": {"shortcut": "Ctrl+Alt+Right", "enabled": True},
    "prev_chapter": {"shortcut": "Ctrl+Alt+Left", "enabled": True},
    "fullscreen_toggle": {"shortcut": "F11", "enabled": True},
    "sleep_timer": {"shortcut": "", "enabled": False},
    "sort_default": {"shortcut": "Ctrl+1", "enabled": True},
    "sort_title": {"shortcut": "Ctrl+2", "enabled": True},
    "sort_channel": {"shortcut": "Ctrl+3", "enabled": True},
    "sort_duration": {"shortcut": "Ctrl+4", "enabled": True},
    "sort_date": {"shortcut": "Ctrl+5", "enabled": True},
    "open_settings": {"shortcut": "Ctrl+,", "enabled": True},
    "open_user_guide": {"shortcut": "F1", "enabled": True},
    "minimize_tray": {"shortcut": "Ctrl+M", "enabled": True},
    "cycle_repeat": {"shortcut": "Ctrl+R", "enabled": True},
    "toggle_shuffle": {"shortcut": "Ctrl+Shift+R", "enabled": True},
    "equalizer": {"shortcut": "Ctrl+Shift+E", "enabled": True},
    "check_new_uploads": {"shortcut": "Ctrl+Shift+U", "enabled": True},
    "goto_time": {"shortcut": "Ctrl+G", "enabled": True},
    "bookmark_add": {"shortcut": "Ctrl+Shift+B", "enabled": True},
    "bookmarks_list": {"shortcut": "Ctrl+Alt+B", "enabled": True},
    "live_feed": {"shortcut": "", "enabled": False},
}

EQ_BANDS: tuple[int, ...] = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)

EQ_PRESETS: dict[str, list[int]] = {
    "flat": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "speech": [-4, -3, -1, 0, 2, 4, 5, 4, 1, -1],
    "bass_boost": [6, 5, 4, 2, 0, 0, 0, 1, 1, 0],
    "treble": [0, 0, 0, 0, 1, 2, 3, 4, 5, 5],
    "podcast": [-5, -3, 0, 2, 3, 4, 4, 3, 0, -2],
    "music": [3, 2, 1, 0, 1, 2, 2, 3, 3, 2],
    "night": [-2, 0, 1, 2, 2, 2, 1, 0, -1, -2],
}

DEFAULT_GLOBAL_HOTKEYS: dict[str, dict[str, Any]] = {
    "toggle_pause": {"shortcut": "Ctrl+Shift+Alt+Space", "enabled": True},
    "next_track": {"shortcut": "Ctrl+Shift+Alt+N", "enabled": True},
    "prev_track": {"shortcut": "Ctrl+Shift+Alt+P", "enabled": True},
    "seek_backward": {"shortcut": "Ctrl+Shift+Alt+Left", "enabled": True},
    "seek_forward": {"shortcut": "Ctrl+Shift+Alt+Right", "enabled": True},
    "download_audio": {"shortcut": "Ctrl+Shift+Alt+A", "enabled": True},
    "download_video": {"shortcut": "Ctrl+Shift+Alt+V", "enabled": True},
}

DEFAULT_CONFIG: dict[str, Any] = {
    "language": "system",
    "theme": "system",
    "license_accepted": False,
    "minimize_to_tray": False,
    "global_hotkeys_enabled": False,
    "global_hotkeys": copy.deepcopy(DEFAULT_GLOBAL_HOTKEYS),
    "speech_announcements": True,
    "speech_categories": {
        "search": True,
        "player": True,
        "downloads": True,
        "actions": True,
    },
    "search_limit": 50,
    "comments_limit": 40,
    "ytm_countries": ["AUTO"],
    "playback": {
        "audio_only_default": True,
        "show_video_panel": False,
        "audio_track_pref": "original",  # original | auto | lang
        "audio_track_lang": "",
        "remember_audio_track": False,
        "audio_device": "auto",
        "remember_position": False,
        "remember_speed": False,
        "eq_preset": "flat",  # flat | speech | bass_boost | treble | podcast | music | night | custom
        "eq_bands": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        "normalize_audio": False,
        "volume": 80,
        "volume_boost": False,
        "speed": 1.0,
        "seek_step": 10,
        "seek_step_big": 60,
        "speed_step": 0.25,
        "max_video_height": 1080,
        "hwdec": "auto",
        "repeat_mode": "off",  # off | one | all
        "shuffle": False,
        "sync_watch_history": False,
        "ytm_autoplay_radio": True,
    },
    "logging": {
        "error_log_enabled": False,
    },
    "notifications": {
        "check_on_start": False,
        "show_popup": True,
    },
    "engine": {
        "js_runtime": "auto",  # auto | quickjs | deno | node | none
        "js_runtime_path": "",
        "ytdlp_channel": "stable",  # stable | beta
        "check_updates_on_start": False,
        "auto_update_ytdlp_on_start": False,
        "check_engines_on_start": True,
        "auto_update_engines_on_start": False,
        "app_channel": "stable",  # stable | beta
        "check_app_updates_on_start": True,
    },
    "download": {
        "folder": "downloads",
        "audio_format": "mp3",  # mp3 | m4a | opus
        "mp3_bitrate": "192",  # 64 | 96 | 128 | 192 | 256 | 320
        "video_format": "mp4",  # mp4 | mkv | webm
        "video_quality": "1080",  # best | 2160 | 1440 | 1080 | 720 | 480 | 360
        "playlist_numbering": "none",  # none | dot | dash | bracket
        "download_subtitles": False,
        "subtitle_langs": "ru,en,tr,az",
        "embed_metadata_thumbnail": False,
        "skip_downloaded": True,
    },
    "account": {
        "mode": "none",  # none | google_oauth | local_import | both
        "use_cookies": False,
        "cookies_file": str(DATA_DIR / "cookies.txt"),
        "firefox_profile_dir": "",
    },
    "hotkeys": copy.deepcopy(DEFAULT_HOTKEYS),
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


class ConfigManager:
    """Loads and saves portable JSON configuration."""

    def __init__(self, path: Path | None = None) -> None:
        ensure_portable_dirs()
        self.path = path or CONFIG_FILE
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.data = _deep_merge(DEFAULT_CONFIG, raw)
            except Exception:
                self.data = copy.deepcopy(DEFAULT_CONFIG)
        else:
            self.save()
        return self.data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def get(self, *keys: str, default: Any = None) -> Any:
        cur: Any = self.data
        for key in keys:
            if not isinstance(cur, dict) or key not in cur:
                return default
            cur = cur[key]
        return cur

    def set(self, *keys_and_value: Any) -> None:
        if len(keys_and_value) < 2:
            raise ValueError("Need at least one key and a value")
        *keys, value = keys_and_value
        cur = self.data
        for key in keys[:-1]:
            if key not in cur or not isinstance(cur[key], dict):
                cur[key] = {}
            cur = cur[key]
        cur[keys[-1]] = value
        self.save()

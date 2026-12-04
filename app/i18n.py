from __future__ import annotations

import ctypes
import json
import locale
import sys
from pathlib import Path
from typing import Any

from app.paths import LOCALES_DIR

SUPPORTED_LANGUAGES = ("system", "ru", "en", "tr", "az", "uk", "de", "fr", "es")


def detect_system_language() -> str:
    """Detect Windows UI / OS locale and map to supported language."""
    lang_code = ""
    if sys.platform == "win32":
        try:
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            win_name = locale.windows_locale.get(lcid, "")
            if win_name:
                lang_code = win_name.split("_")[0].lower()
        except Exception:
            pass
    if not lang_code:
        try:
            loc = locale.getlocale()[0] or ""
            lang_code = loc.split("_")[0].lower()
        except Exception:
            lang_code = "en"

    if lang_code in ("ru", "tr", "az", "uk", "de", "fr", "es", "en"):
        return lang_code
    return "en"


class Translator:
    """Simple JSON-based i18n helper with system language detection."""

    def __init__(self, locales_dir: Path | None = None) -> None:
        self.locales_dir = locales_dir or LOCALES_DIR
        self._strings: dict[str, dict[str, str]] = {}
        self.language_setting = "system"
        self.active_language = "en"
        self._load_all()
        self.set_language("system")

    def _load_all(self) -> None:
        for code in ("en", "ru", "tr", "az", "uk", "de", "fr", "es"):
            path = self.locales_dir / f"{code}.json"
            if path.is_file():
                try:
                    self._strings[code] = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    self._strings[code] = {}
            else:
                self._strings[code] = {}

    def set_language(self, lang: str) -> str:
        self.language_setting = lang if lang in SUPPORTED_LANGUAGES else "system"
        resolved = detect_system_language() if self.language_setting == "system" else self.language_setting
        if resolved not in self._strings:
            resolved = "en"
        self.active_language = resolved
        return resolved

    def t(self, key: str, **kwargs: Any) -> str:
        text = self._strings.get(self.active_language, {}).get(key)
        if text is None:
            text = self._strings.get("en", {}).get(key, key)
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text


i18n = Translator()


def _(key: str, **kwargs: Any) -> str:
    return i18n.t(key, **kwargs)

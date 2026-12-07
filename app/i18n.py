from __future__ import annotations

import ctypes
import json
import locale
import sys
from pathlib import Path
from typing import Any

from app.paths import DATA_LOCALES_DIR, LOCALES_DIR, USER_LOCALES_DIR

BUILTIN_LANGUAGES = ("az", "ru", "en", "tr", "uk", "ar", "de", "fr", "es")
SUPPORTED_LANGUAGES = ("system", *BUILTIN_LANGUAGES)

# Helpful display names for community-contributed *.json locale files dropped into locales/
COMMON_LANGUAGE_NAMES: dict[str, str] = {
    "ar": "Arabic (العربية)",
    "az": "Azerbaijani (Azərbaycan)",
    "be": "Belarusian (Беларуская)",
    "bg": "Bulgarian (Български)",
    "cs": "Czech (Čeština)",
    "da": "Danish (Dansk)",
    "de": "German (Deutsch)",
    "el": "Greek (Ελληνικά)",
    "en": "English",
    "es": "Spanish (Español)",
    "et": "Estonian (Eesti)",
    "fa": "Persian (فارسی)",
    "fi": "Finnish (Suomi)",
    "fr": "French (Français)",
    "he": "Hebrew (עברית)",
    "hi": "Hindi (हिन्दी)",
    "hr": "Croatian (Hrvatski)",
    "hu": "Hungarian (Magyar)",
    "id": "Indonesian (Bahasa Indonesia)",
    "it": "Italian (Italiano)",
    "ja": "Japanese (日本語)",
    "ka": "Georgian (ქართული)",
    "kk": "Kazakh (Қазақша)",
    "ko": "Korean (한국어)",
    "ky": "Kyrgyz (Кыргызча)",
    "lt": "Lithuanian (Lietuvių)",
    "lv": "Latvian (Latviešu)",
    "nl": "Dutch (Nederlands)",
    "no": "Norwegian (Norsk)",
    "pl": "Polish (Polski)",
    "pt": "Portuguese (Português)",
    "ro": "Romanian (Română)",
    "ru": "Russian (Русский)",
    "sk": "Slovak (Slovenčina)",
    "sr": "Serbian (Српски)",
    "sv": "Swedish (Svenska)",
    "tg": "Tajik (Тоҷикӣ)",
    "th": "Thai (ไทย)",
    "tr": "Turkish (Türkçe)",
    "uk": "Ukrainian (Українська)",
    "uz": "Uzbek (Oʻzbek)",
    "vi": "Vietnamese (Tiếng Việt)",
    "zh": "Chinese (中文)",
}


def detect_system_language(available_codes: set[str] | tuple[str, ...] | None = None) -> str:
    """Detect Windows UI / OS locale and map to supported or dynamically loaded language."""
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

    allowed = set(available_codes) if available_codes is not None else set(BUILTIN_LANGUAGES)
    if lang_code and lang_code in allowed:
        return lang_code
    return "en"


class Translator:
    """JSON-based i18n helper supporting built-in and auto-discovered external *.json locales."""

    def __init__(self, locales_dir: Path | None = None) -> None:
        self._explicit_dir = locales_dir is not None
        self.locales_dir = locales_dir or LOCALES_DIR
        self._strings: dict[str, dict[str, str]] = {}
        self.language_setting = "system"
        self.active_language = "en"
        self._load_all()
        self.set_language("system")

    def _locale_search_dirs(self) -> list[Path]:
        if self._explicit_dir:
            return [self.locales_dir]
        # Later folders override / extend earlier ones (so user locales/ & data/locales/ override bundled)
        dirs: list[Path] = []
        seen: set[Path] = set()
        for d in (self.locales_dir, DATA_LOCALES_DIR, USER_LOCALES_DIR):
            try:
                res = d.resolve()
            except Exception:
                res = d
            if res not in seen:
                seen.add(res)
                dirs.append(d)
        return dirs

    def _load_all(self) -> None:
        loaded: dict[str, dict[str, str]] = {}
        for d in self._locale_search_dirs():
            if not d.is_dir():
                continue
            for path in sorted(d.glob("*.json")):
                code = path.stem.strip().lower()
                if not code or code.startswith(("_", ".")) or code == "system":
                    continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(raw, dict):
                    clean = {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
                    loaded.setdefault(code, {}).update(clean)
        for code in BUILTIN_LANGUAGES:
            loaded.setdefault(code, {})
        self._strings = loaded

    def reload_languages(self) -> None:
        """Re-scan locale folders so newly dropped *.json translations become active immediately."""
        cur_setting = self.language_setting
        self._load_all()
        self.set_language(cur_setting)

    def get_available_language_codes(self) -> list[str]:
        """Return language codes with 'az' first among real languages, then built-ins, then custom."""
        ordered: list[str] = []
        for code in BUILTIN_LANGUAGES:
            if code in self._strings:
                ordered.append(code)
        extras = sorted(c for c in self._strings.keys() if c not in ordered)
        ordered.extend(extras)
        return ordered

    def get_language_display_name(self, code: str) -> str:
        if code == "system":
            return self.t("settings.lang.system")
        own = self._strings.get(code, {})
        meta_name = own.get("_meta.language_name") or own.get("language.name") or own.get("_language_name")
        if meta_name:
            return meta_name.strip()
        key = f"settings.lang.{code}"
        cur_lbl = self._strings.get(self.active_language, {}).get(key)
        if cur_lbl:
            return cur_lbl
        own_lbl = own.get(key)
        if own_lbl:
            return own_lbl
        en_lbl = self._strings.get("en", {}).get(key)
        if en_lbl:
            return en_lbl
        if code in COMMON_LANGUAGE_NAMES:
            return COMMON_LANGUAGE_NAMES[code]
        return code.upper()

    def get_language_choices(self, reload: bool = False) -> list[tuple[str, str]]:
        """Return [('system', label), ('az', label), ...] for Settings UI."""
        if reload:
            self.reload_languages()
        choices: list[tuple[str, str]] = [("system", self.t("settings.lang.system"))]
        for code in self.get_available_language_codes():
            choices.append((code, self.get_language_display_name(code)))
        return choices

    def set_language(self, lang: str) -> str:
        norm = (lang or "system").strip().lower()
        if norm != "system" and norm not in self._strings:
            norm = "system"
        self.language_setting = norm
        if norm == "system":
            resolved = detect_system_language(available_codes=set(self._strings.keys()))
        else:
            resolved = norm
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

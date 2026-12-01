from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from app.i18n import i18n
from app.version import APP_VERSION, GITHUB_REPO


@dataclass
class AppUpdateResult:
    current_version: str
    latest_version: str
    channel: str
    update_available: bool
    release_url: str
    download_url: str
    notes: str


def _parse_ver(ver: str) -> tuple[int, ...]:
    cleaned = ver.lstrip("vV").split("-")[0].strip()
    parts: list[int] = []
    for p in cleaned.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts) or (0,)


def extract_localized_notes(body: str, lang: str | None = None) -> str:
    if not body:
        return ""
    lang = lang or i18n.active_language
    pattern = re.compile(r"\[lang:([a-z]{2})\](.*?)(?=\[lang:[a-z]{2}\]|\Z)", re.DOTALL | re.IGNORECASE)
    sections = {m.group(1).lower(): m.group(2).strip() for m in pattern.finditer(body)}
    if not sections:
        return body.strip()
    return sections.get(lang) or sections.get("en") or next(iter(sections.values()), body.strip())


def check_app_updates(channel: str = "stable", timeout: int = 15) -> AppUpdateResult:
    headers = {"User-Agent": f"YouTubeClient/{APP_VERSION}", "Accept": "application/vnd.github+json"}
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=10"
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    releases = resp.json()
    if not isinstance(releases, list) or not releases:
        return AppUpdateResult(
            current_version=APP_VERSION,
            latest_version=APP_VERSION,
            channel=channel,
            update_available=False,
            release_url=f"https://github.com/{GITHUB_REPO}/releases",
            download_url="",
            notes="",
        )

    filtered = [r for r in releases if not r.get("draft")]
    if channel != "beta":
        filtered = [r for r in filtered if not r.get("prerelease")]

    if not filtered:
        return AppUpdateResult(
            current_version=APP_VERSION,
            latest_version=APP_VERSION,
            channel=channel,
            update_available=False,
            release_url=f"https://github.com/{GITHUB_REPO}/releases",
            download_url="",
            notes="",
        )

    best = max(filtered, key=lambda r: _parse_ver(str(r.get("tag_name") or "0")))
    latest = str(best.get("tag_name") or APP_VERSION).lstrip("vV")
    release_url = str(best.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases")
    dl_url = ""
    for asset in best.get("assets") or []:
        name = str(asset.get("name") or "").lower()
        if name.endswith(".zip") or name.endswith(".exe"):
            dl_url = str(asset.get("browser_download_url") or "")
            break

    notes = extract_localized_notes(str(best.get("body") or ""))
    update_available = _parse_ver(latest) > _parse_ver(APP_VERSION)
    return AppUpdateResult(
        current_version=APP_VERSION,
        latest_version=latest,
        channel=channel,
        update_available=update_available,
        release_url=release_url,
        download_url=dl_url,
        notes=notes,
    )

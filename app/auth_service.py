from __future__ import annotations

import csv
import json
import re
import shutil
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from app.config import ConfigManager
from app.innertube_client import (
    COOKIES_TXT_FILE,
    InnerTubeAuthClient,
    import_cookies_from_installed_browser,
    interactive_browser_login,
)
from app.paths import APP_DIR, DATA_DIR, ensure_portable_dirs
from app.youtube_service import VideoItem

CLIENT_SECRET_FILE = DATA_DIR / "client_secret.json"
APP_CLIENT_SECRET_FILE = APP_DIR / "client_secret.json"
GOOGLE_TOKEN_FILE = DATA_DIR / "google_token.json"
SUBSCRIPTIONS_FILE = DATA_DIR / "subscriptions.json"
FAVORITES_FILE = DATA_DIR / "favorites.json"
WATCH_HISTORY_FILE = DATA_DIR / "watch_history.json"
RESUME_POSITIONS_FILE = DATA_DIR / "resume_positions.json"
VIDEO_SPEEDS_FILE = DATA_DIR / "video_speeds.json"
VIDEO_TRACKS_FILE = DATA_DIR / "video_tracks.json"
BOOKMARKS_FILE = DATA_DIR / "bookmarks.json"
SEARCH_HISTORY_FILE = DATA_DIR / "search_history.json"
SEEN_UPLOADS_FILE = DATA_DIR / "seen_uploads.json"

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
CHANNEL_ID_RE = re.compile(r"\b(UC[A-Za-z0-9_-]{22})\b")


@dataclass
class SubscribedChannel:
    channel_id: str
    title: str
    url: str
    source: str = "local"  # local | import | google


class AuthAndSubscriptionsService:
    """Handles keyless browser Google/YouTube login (InnerTube), optional OAuth, imports, RSS feeds, and rating."""

    def __init__(self, config: ConfigManager) -> None:
        ensure_portable_dirs()
        self.config = config
        self.channels: dict[str, SubscribedChannel] = {}
        self.favorites: dict[str, VideoItem] = {}
        self.watch_history: list[VideoItem] = []
        self.resume_positions: dict[str, float] = {}
        self.video_speeds: dict[str, float] = {}
        self.video_tracks: dict[str, str] = {}
        self.bookmarks: list[dict[str, Any]] = []
        self.search_history: list[str] = []
        self.load_subscriptions()
        self.load_favorites()
        self.load_watch_history()
        self.load_resume_positions()
        self.load_video_speeds()
        self.load_video_tracks()
        self.load_bookmarks()
        self.load_search_history()

    @staticmethod
    def _video_to_dict(it: VideoItem) -> dict[str, Any]:
        return {
            "video_id": it.video_id,
            "title": it.title,
            "url": it.url,
            "channel": it.channel,
            "channel_id": it.channel_id,
            "channel_url": it.channel_url,
            "duration_str": it.duration_str,
            "duration_sec": it.duration_sec,
            "published": it.published,
            "item_type": it.item_type,
            "tab": it.source_tab,
        }

    @staticmethod
    def _dict_to_video(item: dict[str, Any]) -> VideoItem | None:
        vid = str(item.get("video_id") or "").strip()
        if not vid:
            return None
        return VideoItem(
            video_id=vid,
            title=str(item.get("title") or vid),
            url=str(item.get("url") or f"https://www.youtube.com/watch?v={vid}"),
            channel=str(item.get("channel") or ""),
            channel_id=str(item.get("channel_id") or ""),
            channel_url=str(item.get("channel_url") or ""),
            duration_str=str(item.get("duration_str") or ""),
            duration_sec=float(item.get("duration_sec") or 0.0),
            published=str(item.get("published") or ""),
            item_type=str(item.get("item_type") or "video"),
            source_tab=str(item.get("tab") or ""),
        )

    # ------------------------------------------------------------------
    # Local Favorites Persistence
    # ------------------------------------------------------------------

    def load_favorites(self) -> list[VideoItem]:
        self.favorites = {}
        if FAVORITES_FILE.is_file():
            try:
                raw = json.loads(FAVORITES_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for entry in raw:
                        if isinstance(entry, dict):
                            v = self._dict_to_video(entry)
                            if v:
                                self.favorites[v.video_id] = v
            except Exception:
                self.favorites = {}
        return self.get_favorites()

    def save_favorites(self) -> None:
        payload = [self._video_to_dict(it) for it in self.favorites.values()]
        FAVORITES_FILE.parent.mkdir(parents=True, exist_ok=True)
        FAVORITES_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # Watch History, Resume Positions & Search History
    # ------------------------------------------------------------------

    def load_watch_history(self) -> list[VideoItem]:
        self.watch_history = []
        if WATCH_HISTORY_FILE.is_file():
            try:
                raw = json.loads(WATCH_HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for entry in raw:
                        if isinstance(entry, dict):
                            v = self._dict_to_video(entry)
                            if v:
                                self.watch_history.append(v)
            except Exception:
                self.watch_history = []
        return list(self.watch_history)

    def save_watch_history(self) -> None:
        WATCH_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = [self._video_to_dict(it) for it in self.watch_history[:400]]
        WATCH_HISTORY_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _infer_tab(item: VideoItem) -> str:
        t = (getattr(item, "source_tab", "") or "").strip().lower()
        if t in ("yt", "ytm"):
            return t
        return "ytm" if "music.youtube.com" in (item.url or "").lower() else "yt"

    def record_watch_history(self, item: VideoItem, tab: str | None = None) -> None:
        key = item.video_id or item.url
        if not key or item.item_type != "video":
            return
        resolved_tab = (tab or self._infer_tab(item) or "yt").lower()
        item.source_tab = resolved_tab
        self.watch_history = [
            it for it in self.watch_history
            if not ((it.video_id or it.url) == key and self._infer_tab(it) == resolved_tab)
        ]
        self.watch_history.insert(0, item)
        self.watch_history = self.watch_history[:400]
        self.save_watch_history()

    def remove_watch_history(self, video_id: str, tab: str | None = None) -> None:
        self.watch_history = [
            it for it in self.watch_history
            if not ((it.video_id or it.url) == video_id and (tab is None or self._infer_tab(it) == tab))
        ]
        self.save_watch_history()

    def clear_watch_history(self, tab: str | None = None) -> None:
        if tab is None or tab == "all":
            self.watch_history.clear()
        else:
            self.watch_history = [it for it in self.watch_history if self._infer_tab(it) != tab]
        self.save_watch_history()

    def get_watch_history(self, tab: str | None = None) -> list[VideoItem]:
        if tab is None or tab == "all":
            return list(self.watch_history)
        return [it for it in self.watch_history if self._infer_tab(it) == tab]

    def load_resume_positions(self) -> dict[str, float]:
        self.resume_positions = {}
        if RESUME_POSITIONS_FILE.is_file():
            try:
                raw = json.loads(RESUME_POSITIONS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.resume_positions = {str(k): float(v) for k, v in raw.items() if float(v) > 0}
            except Exception:
                self.resume_positions = {}
        return self.resume_positions

    def save_resume_positions(self) -> None:
        RESUME_POSITIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        trimmed = dict(list(self.resume_positions.items())[-500:])
        self.resume_positions = trimmed
        RESUME_POSITIONS_FILE.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_resume_position(self, video_id: str) -> float:
        if not video_id:
            return 0.0
        return float(self.resume_positions.get(video_id, 0.0))

    def set_resume_position(self, video_id: str, pos_sec: float, duration_sec: float = 0.0) -> None:
        if not video_id:
            return
        if pos_sec < 10.0 or (duration_sec > 0 and (duration_sec - pos_sec) <= 10.0):
            if video_id in self.resume_positions:
                del self.resume_positions[video_id]
                self.save_resume_positions()
            return
        self.resume_positions.pop(video_id, None)
        self.resume_positions[video_id] = round(pos_sec, 1)
        self.save_resume_positions()

    def clear_resume_position(self, video_id: str) -> None:
        if video_id in self.resume_positions:
            del self.resume_positions[video_id]
            self.save_resume_positions()

    def load_video_speeds(self) -> dict[str, float]:
        self.video_speeds = {}
        if VIDEO_SPEEDS_FILE.is_file():
            try:
                raw = json.loads(VIDEO_SPEEDS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.video_speeds = {str(k): float(v) for k, v in raw.items() if k and v}
            except Exception:
                self.video_speeds = {}
        return self.video_speeds

    def save_video_speeds(self) -> None:
        VIDEO_SPEEDS_FILE.parent.mkdir(parents=True, exist_ok=True)
        items = list(self.video_speeds.items())[-500:]
        VIDEO_SPEEDS_FILE.write_text(json.dumps(dict(items), ensure_ascii=False, indent=2), encoding="utf-8")

    def get_video_speed(self, video_id: str) -> float | None:
        if not video_id:
            return None
        val = self.video_speeds.get(video_id)
        return float(val) if val else None

    def set_video_speed(self, video_id: str, speed: float) -> None:
        if not video_id:
            return
        spd = round(float(speed), 2)
        if abs(spd - 1.0) < 0.01:
            if video_id in self.video_speeds:
                del self.video_speeds[video_id]
                self.save_video_speeds()
            return
        self.video_speeds[video_id] = spd
        self.save_video_speeds()

    def load_video_tracks(self) -> dict[str, str]:
        self.video_tracks = {}
        if VIDEO_TRACKS_FILE.is_file():
            try:
                raw = json.loads(VIDEO_TRACKS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.video_tracks = {str(k): str(v) for k, v in raw.items() if k and v}
            except Exception:
                self.video_tracks = {}
        return self.video_tracks

    def save_video_tracks(self) -> None:
        VIDEO_TRACKS_FILE.parent.mkdir(parents=True, exist_ok=True)
        items = list(self.video_tracks.items())[-500:]
        VIDEO_TRACKS_FILE.write_text(json.dumps(dict(items), ensure_ascii=False, indent=2), encoding="utf-8")

    def get_video_audio_track(self, video_id: str) -> str | None:
        return self.video_tracks.get(video_id) if video_id else None

    def set_video_audio_track(self, video_id: str, format_id: str) -> None:
        if not video_id or not format_id:
            return
        self.video_tracks[video_id] = str(format_id)
        self.save_video_tracks()

    def load_bookmarks(self) -> list[dict[str, Any]]:
        self.bookmarks = []
        if BOOKMARKS_FILE.is_file():
            try:
                raw = json.loads(BOOKMARKS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self.bookmarks = [x for x in raw if isinstance(x, dict) and x.get("url")]
            except Exception:
                self.bookmarks = []
        return list(self.bookmarks)

    def save_bookmarks(self) -> None:
        BOOKMARKS_FILE.parent.mkdir(parents=True, exist_ok=True)
        BOOKMARKS_FILE.write_text(json.dumps(self.bookmarks[:500], ensure_ascii=False, indent=2), encoding="utf-8")

    def get_bookmarks(self, video_id: str | None = None) -> list[dict[str, Any]]:
        if video_id:
            return [b for b in self.bookmarks if b.get("video_id") == video_id]
        return list(self.bookmarks)

    def add_bookmark(self, item: VideoItem, time_sec: float, note: str = "") -> dict[str, Any]:
        from app.youtube_service import format_duration

        sec = max(0.0, float(time_sec))
        ts = format_duration(sec) or "0:00"
        entry: dict[str, Any] = {
            "video_id": item.video_id,
            "title": item.title,
            "url": item.url,
            "channel": item.channel,
            "time_sec": round(sec, 1),
            "time_str": ts,
            "note": note.strip(),
        }
        self.bookmarks.insert(0, entry)
        self.bookmarks = self.bookmarks[:500]
        self.save_bookmarks()
        return entry

    def remove_bookmark(self, index: int) -> bool:
        if 0 <= index < len(self.bookmarks):
            self.bookmarks.pop(index)
            self.save_bookmarks()
            return True
        return False

    def detect_new_subscription_uploads(self, max_per_channel: int = 3, manual: bool = False) -> tuple[list[VideoItem], bool]:
        """Fetch subscription uploads and compare against seen_uploads.json.

        Returns (new_items, baseline_initialized).
        On automatic first check without prior state, seeds seen IDs quietly and returns ([], True).
        When manual=True on first run, returns latest uploads so user sees immediate results.
        """
        had_baseline = SEEN_UPLOADS_FILE.is_file()
        seen: list[str] = []
        if had_baseline:
            try:
                raw = json.loads(SEEN_UPLOADS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    seen = [str(x) for x in raw if x]
            except Exception:
                seen = []
        seen_set = set(seen)

        feed = self.fetch_subscriptions_feed(max_per_channel=max_per_channel)
        if not feed:
            return [], False

        feed_ids = [it.video_id for it in feed if it.video_id]
        merged_seen = list(dict.fromkeys(feed_ids + seen))[:1000]
        SEEN_UPLOADS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SEEN_UPLOADS_FILE.write_text(json.dumps(merged_seen, ensure_ascii=False, indent=2), encoding="utf-8")

        if not had_baseline and not seen:
            return (feed if manual else []), True

        new_items = [it for it in feed if it.video_id and it.video_id not in seen_set]
        return new_items, False

    def load_search_history(self) -> list[str]:
        self.search_history = []
        if SEARCH_HISTORY_FILE.is_file():
            try:
                raw = json.loads(SEARCH_HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self.search_history = [str(x).strip() for x in raw if str(x).strip()][:50]
            except Exception:
                self.search_history = []
        return list(self.search_history)

    def save_search_history(self) -> None:
        SEARCH_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        SEARCH_HISTORY_FILE.write_text(json.dumps(self.search_history[:50], ensure_ascii=False, indent=2), encoding="utf-8")

    def record_search_query(self, query: str) -> None:
        q = query.strip()
        if not q:
            return
        self.search_history = [x for x in self.search_history if x.lower() != q.lower()]
        self.search_history.insert(0, q)
        self.search_history = self.search_history[:50]
        self.save_search_history()

    def get_search_history(self) -> list[str]:
        return list(self.search_history)

    def clear_search_history(self) -> None:
        self.search_history.clear()
        self.save_search_history()

    def get_favorites(self, tab: str | None = None) -> list[VideoItem]:
        items = list(reversed(list(self.favorites.values())))
        if tab is None or tab == "all":
            return items
        return [it for it in items if self._infer_tab(it) == tab]

    def is_favorite(self, video_id: str, tab: str | None = None) -> bool:
        if not video_id or video_id not in self.favorites:
            return False
        if tab is None or tab == "all":
            return True
        return self._infer_tab(self.favorites[video_id]) == tab

    def toggle_favorite(self, item: VideoItem, tab: str | None = None) -> bool:
        vid = item.video_id
        if not vid:
            return False
        resolved_tab = (tab or self._infer_tab(item) or "yt").lower()
        if vid in self.favorites and self._infer_tab(self.favorites[vid]) == resolved_tab:
            del self.favorites[vid]
            self.save_favorites()
            return False
        item.source_tab = resolved_tab
        self.favorites[vid] = item
        self.save_favorites()
        return True

    # ------------------------------------------------------------------
    # Local / Cached Subscriptions Persistence & Import
    # ------------------------------------------------------------------

    def load_subscriptions(self) -> list[SubscribedChannel]:
        self.channels = {}
        if SUBSCRIPTIONS_FILE.is_file():
            try:
                raw = json.loads(SUBSCRIPTIONS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for item in raw:
                        cid = str(item.get("channel_id") or "").strip()
                        if not cid:
                            continue
                        title = str(item.get("title") or cid).strip()
                        url = str(item.get("url") or f"https://www.youtube.com/channel/{cid}").strip()
                        source = str(item.get("source") or "local")
                        self.channels[cid] = SubscribedChannel(cid, title, url, source)
            except Exception:
                self.channels = {}
        return self.get_subscriptions()

    def save_subscriptions(self) -> None:
        payload = [
            {
                "channel_id": ch.channel_id,
                "title": ch.title,
                "url": ch.url,
                "source": ch.source,
            }
            for ch in sorted(self.channels.values(), key=lambda c: c.title.lower())
        ]
        SUBSCRIPTIONS_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_subscriptions(self) -> list[SubscribedChannel]:
        return sorted(self.channels.values(), key=lambda c: c.title.lower())

    def is_subscribed(self, channel_id: str) -> bool:
        return bool(channel_id and channel_id in self.channels)

    def add_subscription(self, channel_id: str, title: str, url: str = "", source: str = "local") -> bool:
        cid = channel_id.strip()
        if not cid:
            return False
        if not url:
            url = f"https://www.youtube.com/channel/{cid}"
        it = self._get_innertube()
        if it and it.is_valid():
            it.subscribe_channel(cid, subscribe=True)
            source = "google"
        is_new = cid not in self.channels
        self.channels[cid] = SubscribedChannel(cid, title.strip() or cid, url, source)
        self.save_subscriptions()
        return is_new

    def remove_subscription(self, channel_id: str) -> bool:
        it = self._get_innertube()
        if it and it.is_valid():
            it.subscribe_channel(channel_id, subscribe=False)
        if channel_id in self.channels:
            del self.channels[channel_id]
            self.save_subscriptions()
            return True
        return False

    def clear_local_subscriptions(self) -> None:
        self.channels.clear()
        self.save_subscriptions()

    def import_subscriptions_file(self, file_path: str | Path) -> tuple[int, int]:
        """Import Google Takeout CSV, JSON, or OPML subscriptions file."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(str(path))

        ext = path.suffix.lower()
        if ext == ".csv":
            parsed = self._parse_takeout_csv(path)
        elif ext == ".json":
            parsed = self._parse_json_subs(path)
        elif ext in (".opml", ".xml"):
            parsed = self._parse_opml_subs(path)
        else:
            text = path.read_text(encoding="utf-8-sig", errors="replace").lstrip()
            if text.startswith("{") or text.startswith("["):
                parsed = self._parse_json_subs(path)
            elif text.startswith("<"):
                parsed = self._parse_opml_subs(path)
            else:
                parsed = self._parse_takeout_csv(path)

        added = 0
        for ch in parsed:
            if ch.channel_id not in self.channels:
                added += 1
            self.channels[ch.channel_id] = ch

        self.save_subscriptions()
        return added, len(self.channels)

    def _parse_takeout_csv(self, path: Path) -> list[SubscribedChannel]:
        results: list[SubscribedChannel] = []
        raw_text = path.read_text(encoding="utf-8-sig", errors="replace")
        reader = csv.reader(raw_text.splitlines())
        for row_idx, row in enumerate(reader):
            if not row:
                continue
            joined = " ".join(row)
            match = CHANNEL_ID_RE.search(joined)
            if not match:
                continue
            cid = match.group(1)
            url = f"https://www.youtube.com/channel/{cid}"
            title = ""
            for cell in row:
                c = cell.strip()
                if not c:
                    continue
                if "youtube.com/" in c or c.startswith("http"):
                    url = c
                elif c != cid:
                    title = c
            if row_idx == 0 and title.lower() in ("channel title", "название канала"):
                continue
            results.append(SubscribedChannel(cid, title or cid, url, source="import"))
        return results

    def _parse_json_subs(self, path: Path) -> list[SubscribedChannel]:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        results: list[SubscribedChannel] = []
        items = data if isinstance(data, list) else data.get("items", [])
        for entry in items:
            if not isinstance(entry, dict):
                continue
            snippet = entry.get("snippet")
            if isinstance(snippet, dict):
                res = snippet.get("resourceId") or {}
                cid = str(res.get("channelId") or entry.get("channelId") or "").strip()
                title = str(snippet.get("title") or cid).strip()
            else:
                cid = str(entry.get("channel_id") or entry.get("channelId") or entry.get("id") or "").strip()
                title = str(entry.get("title") or entry.get("channelTitle") or cid).strip()
                if not cid:
                    m = CHANNEL_ID_RE.search(json.dumps(entry))
                    if m:
                        cid = m.group(1)
            if cid:
                url = str(entry.get("url") or f"https://www.youtube.com/channel/{cid}")
                results.append(SubscribedChannel(cid, title or cid, url, source="import"))
        return results

    def _parse_opml_subs(self, path: Path) -> list[SubscribedChannel]:
        tree = ET.parse(path)
        root = tree.getroot()
        results: list[SubscribedChannel] = []
        for outline in root.iter("outline"):
            xml_url = outline.attrib.get("xmlUrl") or outline.attrib.get("htmlUrl") or ""
            m = CHANNEL_ID_RE.search(xml_url)
            if not m:
                continue
            cid = m.group(1)
            title = (outline.attrib.get("title") or outline.attrib.get("text") or cid).strip()
            results.append(
                SubscribedChannel(
                    cid,
                    title,
                    f"https://www.youtube.com/channel/{cid}",
                    source="import",
                )
            )
        return results

    # ------------------------------------------------------------------
    # Keyless Browser Account (InnerTube) + Optional OAuth 2.0
    # ------------------------------------------------------------------

    def _get_innertube(self) -> InnerTubeAuthClient | None:
        return InnerTubeAuthClient.load_saved()

    def _get_oauth_credentials(self) -> Any | None:
        if not GOOGLE_TOKEN_FILE.is_file():
            return None
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        creds = Credentials.from_authorized_user_file(str(GOOGLE_TOKEN_FILE), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            GOOGLE_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        if creds and creds.valid:
            return creds
        return None

    def is_google_signed_in(self) -> bool:
        it = self._get_innertube()
        if it and it.is_valid():
            return True
        try:
            return self._get_oauth_credentials() is not None
        except Exception:
            return False

    def get_google_account_label(self) -> str:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.account_label or "Google / YouTube"
        creds = self._get_oauth_credentials()
        if not creds:
            return ""
        try:
            import googleapiclient.discovery

            yt = googleapiclient.discovery.build("youtube", "v3", credentials=creds)
            resp = yt.channels().list(part="snippet", mine=True).execute()
            items = resp.get("items") or []
            if items:
                return str(items[0]["snippet"].get("title") or "Google Account")
        except Exception:
            pass
        return "Google Account"

    def sign_in_via_browser(self, browser_exe: str | None = None) -> str:
        """Sign in using system browser OAuth if bundled client_secret.json exists, else chosen browser window."""
        secret_path = CLIENT_SECRET_FILE if CLIENT_SECRET_FILE.is_file() else (APP_CLIENT_SECRET_FILE if APP_CLIENT_SECRET_FILE.is_file() else None)
        if secret_path is not None:
            from google_auth_oauthlib.flow import InstalledAppFlow

            flow = InstalledAppFlow.from_client_secrets_file(str(secret_path), SCOPES)
            creds = flow.run_local_server(port=0, open_browser=True)
            GOOGLE_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            return self.get_google_account_label() or "Google Account"

        _cookies, label = interactive_browser_login(browser_exe=browser_exe)
        self.config.set("account", "use_cookies", True)
        self.config.set("account", "cookies_file", "data/cookies.txt")
        return label

    def import_session_from_browser(self, browser_name: str, profile: str | None = None) -> str:
        """Grab session cookies directly from an already signed-in desktop or portable browser."""
        chosen = (profile or "").strip() or None
        if chosen is None and browser_name.lower() == "firefox":
            saved = str(self.config.get("account", "firefox_profile_dir", default="") or "").strip()
            if saved:
                chosen = saved
        label = import_cookies_from_installed_browser(browser_name, profile=chosen)
        self.config.set("account", "use_cookies", True)
        self.config.set("account", "cookies_file", "data/cookies.txt")
        return label

    def has_client_secret(self) -> bool:
        return CLIENT_SECRET_FILE.is_file()

    def set_client_secret(self, src_path: str | Path) -> Path:
        shutil.copy2(str(src_path), str(CLIENT_SECRET_FILE))
        return CLIENT_SECRET_FILE

    def sign_in_google(self) -> str:
        """Primary sign-in: uses keyless browser sign-in unless OAuth client_secret is explicitly used."""
        return self.sign_in_via_browser()

    def sign_out_google(self) -> None:
        InnerTubeAuthClient.clear_session()
        if GOOGLE_TOKEN_FILE.is_file():
            GOOGLE_TOKEN_FILE.unlink()
        if COOKIES_TXT_FILE.is_file():
            COOKIES_TXT_FILE.unlink()
        self.config.set("account", "use_cookies", False)

    def _build_youtube_api(self) -> Any:
        creds = self._get_oauth_credentials()
        if not creds:
            raise RuntimeError("Not signed in to Google Account")
        import googleapiclient.discovery

        return googleapiclient.discovery.build("youtube", "v3", credentials=creds)

    def sync_google_subscriptions(self) -> list[SubscribedChannel]:
        it = self._get_innertube()
        if it and it.is_valid():
            raw = it.fetch_subscribed_channels()
            synced: list[SubscribedChannel] = []
            for item in raw:
                ch = SubscribedChannel(
                    channel_id=item["channel_id"],
                    title=item["title"],
                    url=item["url"],
                    source="google",
                )
                self.channels[ch.channel_id] = ch
                synced.append(ch)
            self.save_subscriptions()
            return synced

        yt = self._build_youtube_api()
        req = yt.subscriptions().list(part="snippet", mine=True, maxResults=50)
        synced = []
        while req is not None:
            resp = req.execute()
            for item in resp.get("items", []):
                snippet = item.get("snippet") or {}
                cid = str((snippet.get("resourceId") or {}).get("channelId") or "")
                title = str(snippet.get("title") or cid)
                if cid:
                    ch = SubscribedChannel(
                        channel_id=cid,
                        title=title,
                        url=f"https://www.youtube.com/channel/{cid}",
                        source="google",
                    )
                    self.channels[cid] = ch
                    synced.append(ch)
            req = yt.subscriptions().list_next(req, resp)
        self.save_subscriptions()
        return synced

    def fetch_subscriptions_feed(self, max_per_channel: int = 5) -> list[VideoItem]:
        # If signed in via InnerTube, fetch live personalized subscriptions feed first!
        it = self._get_innertube()
        if it and it.is_valid():
            try:
                live = it.fetch_subscriptions_feed(limit=50)
                if live:
                    return live
            except Exception:
                pass

        channels = self.get_subscriptions()
        if not channels:
            return []

        items: list[VideoItem] = []

        def _fetch_one(ch: SubscribedChannel) -> list[VideoItem]:
            rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={ch.channel_id}"
            resp = requests.get(rss_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            if not resp.ok:
                return []
            ns = {
                "atom": "http://www.w3.org/2005/Atom",
                "yt": "http://www.youtube.com/xml/schemas/2015",
            }
            root = ET.fromstring(resp.content)
            out: list[VideoItem] = []
            for entry in root.findall("atom:entry", ns)[:max_per_channel]:
                vid_el = entry.find("yt:videoId", ns)
                title_el = entry.find("atom:title", ns)
                pub_el = entry.find("atom:published", ns)
                author_el = entry.find("atom:author/atom:name", ns)
                if vid_el is None or not vid_el.text:
                    continue
                vid = vid_el.text.strip()
                pub_raw = (pub_el.text or "").strip() if pub_el is not None else ""
                pub_fmt = pub_raw[:10]
                if len(pub_fmt) == 10 and pub_fmt[4] == "-":
                    pub_fmt = f"{pub_fmt[8:10]}.{pub_fmt[5:7]}.{pub_fmt[0:4]}"
                out.append(
                    VideoItem(
                        video_id=vid,
                        title=(title_el.text or vid).strip() if title_el is not None else vid,
                        url=f"https://www.youtube.com/watch?v={vid}",
                        channel=(author_el.text or ch.title).strip() if author_el is not None else ch.title,
                        channel_id=ch.channel_id,
                        channel_url=ch.url,
                        published=pub_fmt,
                        item_type="video",
                    )
                )
            return out

        with ThreadPoolExecutor(max_workers=min(12, max(1, len(channels)))) as pool:
            futures = [pool.submit(_fetch_one, ch) for ch in channels]
            for fut in as_completed(futures):
                try:
                    items.extend(fut.result())
                except Exception:
                    pass

        def _sort_key(v: VideoItem) -> str:
            p = v.published
            if len(p) == 10 and p[2] == "." and p[5] == ".":
                return f"{p[6:10]}-{p[3:5]}-{p[0:2]}"
            return p

        items.sort(key=_sort_key, reverse=True)
        return items

    def fetch_google_playlists(self) -> list[VideoItem]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.fetch_playlists()

        yt = self._build_youtube_api()
        resp = yt.playlists().list(part="snippet,contentDetails", mine=True, maxResults=50).execute()
        out: list[VideoItem] = []
        for item in resp.get("items", []):
            pid = str(item.get("id") or "")
            snippet = item.get("snippet") or {}
            count = (item.get("contentDetails") or {}).get("itemCount", 0)
            out.append(
                VideoItem(
                    video_id=pid,
                    title=str(snippet.get("title") or pid),
                    url=f"https://www.youtube.com/playlist?list={pid}",
                    channel=str(snippet.get("channelTitle") or ""),
                    published=f"{count} videos",
                    item_type="playlist",
                )
            )
        return out

    def fetch_google_liked_videos(self, max_results: int = 30) -> list[VideoItem]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.fetch_liked_videos(limit=max_results)

        yt = self._build_youtube_api()
        resp = yt.videos().list(part="snippet,contentDetails", myRating="like", maxResults=max_results).execute()
        out: list[VideoItem] = []
        for item in resp.get("items", []):
            vid = str(item.get("id") or "")
            snippet = item.get("snippet") or {}
            pub = str(snippet.get("publishedAt") or "")[:10]
            if len(pub) == 10 and pub[4] == "-":
                pub = f"{pub[8:10]}.{pub[5:7]}.{pub[0:4]}"
            out.append(
                VideoItem(
                    video_id=vid,
                    title=str(snippet.get("title") or vid),
                    url=f"https://www.youtube.com/watch?v={vid}",
                    channel=str(snippet.get("channelTitle") or ""),
                    channel_id=str(snippet.get("channelId") or ""),
                    published=pub,
                    item_type="video",
                )
            )
        return out

    def fetch_playlist_videos_paged(
        self,
        playlist_id_or_url: str,
        start: int = 1,
        limit: int = 50,
    ) -> tuple[list[VideoItem], bool]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.fetch_playlist_videos_paged(playlist_id_or_url, start=start, limit=limit)
        return [], False

    def fetch_playlist_videos(self, playlist_id_or_url: str, limit: int = 200) -> list[VideoItem]:
        items, _more = self.fetch_playlist_videos_paged(playlist_id_or_url, start=1, limit=limit)
        return items

    def rate_video(self, video_id: str, rating: str) -> None:
        """Rate video: 'like', 'dislike', or 'none'."""
        if rating not in ("like", "dislike", "none"):
            raise ValueError(f"Unsupported rating: {rating}")
        it = self._get_innertube()
        if it and it.is_valid():
            it.rate_video(video_id, rating)
            return
        yt = self._build_youtube_api()
        yt.videos().rate(id=video_id, rating=rating).execute()

    def get_online_playlist_options(self, video_id: str) -> list[dict[str, Any]]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.get_add_to_playlist_options(video_id)
        yt = self._build_youtube_api()
        resp = yt.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        return [
            {
                "playlist_id": str(item.get("id") or ""),
                "title": str((item.get("snippet") or {}).get("title") or item.get("id") or ""),
                "contains": False,
            }
            for item in resp.get("items", [])
            if item.get("id")
        ]

    def set_video_in_online_playlist(self, playlist_id: str, video_id: str, add: bool = True) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.edit_playlist_video(playlist_id, video_id, add=add)
            return
        yt = self._build_youtube_api()
        if add:
            yt.playlistItems().insert(
                part="snippet",
                body={
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": video_id},
                    }
                },
            ).execute()
        else:
            items = yt.playlistItems().list(part="id", playlistId=playlist_id, videoId=video_id, maxResults=10).execute()
            for pi in items.get("items", []):
                if pi.get("id"):
                    yt.playlistItems().delete(id=pi["id"]).execute()

    def create_online_playlist(self, title: str, privacy_status: str = "PRIVATE", video_id: str | None = None) -> str:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.create_playlist(title, privacy_status=privacy_status, video_ids=[video_id] if video_id else None)
        yt = self._build_youtube_api()
        resp = yt.playlists().insert(
            part="snippet,status",
            body={
                "snippet": {"title": title.strip()},
                "status": {"privacyStatus": privacy_status.lower()},
            },
        ).execute()
        pid = str(resp.get("id") or "")
        if pid and video_id:
            self.set_video_in_online_playlist(pid, video_id, add=True)
        return pid

    def fetch_subscriptions_feed_paged(self, start: int = 1, limit: int = 50) -> tuple[list[VideoItem], bool]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.fetch_subscriptions_feed_paged(start=start, limit=limit)
        return [], False

    def fetch_google_history_paged(self, start: int = 1, limit: int = 50) -> tuple[list[VideoItem], bool]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.fetch_history_paged(start=start, limit=limit)
        return [], False

    def rename_online_playlist(self, playlist_id: str, new_title: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.rename_playlist(playlist_id, new_title)
            return
        yt = self._build_youtube_api()
        yt.playlists().update(part="snippet", body={"id": playlist_id, "snippet": {"title": new_title.strip()}}).execute()

    def delete_online_playlist(self, playlist_id: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.delete_playlist(playlist_id)
            return
        yt = self._build_youtube_api()
        yt.playlists().delete(id=playlist_id).execute()

    def post_comment(self, video_id: str, text: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.create_comment(video_id, text)
            return
        yt = self._build_youtube_api()
        yt.commentThreads().insert(
            part="snippet",
            body={"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text.strip()}}}},
        ).execute()

    def reply_to_comment(self, create_reply_params: str, text: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.reply_to_comment(create_reply_params, text)
            return
        raise RuntimeError("Google sign-in via browser is required to reply to comments.")

    def perform_comment_action(self, action_token: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.perform_comment_action(action_token)
            return
        raise RuntimeError("Google sign-in via browser is required to rate comments.")

    def fetch_google_home_paged(self, start: int = 1, limit: int = 50) -> tuple[list[VideoItem], bool]:
        it = self._get_innertube()
        if it and it.is_valid():
            return it.fetch_home_feed_paged(start=start, limit=limit)
        return [], False

    def set_online_playlist_privacy(self, playlist_id: str, privacy_status: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.set_playlist_privacy(playlist_id, privacy_status)
            return
        yt = self._build_youtube_api()
        yt.playlists().update(
            part="status",
            body={"id": playlist_id, "status": {"privacyStatus": privacy_status.lower()}},
        ).execute()

    def set_online_playlist_description(self, playlist_id: str, description: str) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.set_playlist_description(playlist_id, description)
            return
        yt = self._build_youtube_api()
        yt.playlists().update(
            part="snippet",
            body={"id": playlist_id, "snippet": {"description": description}},
        ).execute()

    def move_online_playlist_video(
        self,
        playlist_id: str,
        set_video_id: str,
        target_set_video_id: str | None = None,
    ) -> None:
        it = self._get_innertube()
        if it and it.is_valid():
            it.move_playlist_video(playlist_id, set_video_id, target_set_video_id=target_set_video_id)
            return
        raise RuntimeError("Google sign-in is required to reorder playlists.")

    def sync_google_watch_history(self, video_id: str) -> None:
        if not bool(self.config.get("playback", "sync_watch_history", default=False)):
            return
        it = self._get_innertube()
        if it and it.is_valid():
            try:
                it.report_watch_history(video_id)
            except Exception:
                pass

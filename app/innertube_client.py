from __future__ import annotations

import asyncio
import hashlib
import http.cookiejar
import json
import os
import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

import aiohttp
import requests

from app.paths import DATA_DIR
from app.youtube_service import VideoItem

INNERTUBE_SESSION_FILE = DATA_DIR / "innertube_session.json"
COOKIES_TXT_FILE = DATA_DIR / "cookies.txt"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_auth"

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)


def _lookup_app_path_reg(exe_name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}") as k:
                    val, _t = winreg.QueryValueEx(k, None)
                    if val and os.path.isfile(str(val).strip('"')):
                        return str(val).strip('"')
            except OSError:
                continue
    except Exception:
        pass
    return None


def find_all_chromium_browsers() -> list[tuple[str, str]]:
    """Return list of (display_name, exe_path) for installed Chromium browsers on Windows."""
    import shutil

    specs: list[tuple[str, list[str], list[str]]] = [
        (
            "Microsoft Edge",
            [
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
            ],
            ["msedge.exe"],
        ),
        (
            "Google Chrome",
            [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            ],
            ["chrome.exe"],
        ),
        (
            "Yandex Browser",
            [
                os.path.expandvars(r"%LOCALAPPDATA%\Yandex\YandexBrowser\Application\browser.exe"),
                r"C:\Program Files (x86)\Yandex\YandexBrowser\Application\browser.exe",
                r"C:\Program Files\Yandex\YandexBrowser\Application\browser.exe",
            ],
            ["browser.exe"],
        ),
        (
            "Brave",
            [
                r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
            ],
            ["brave.exe"],
        ),
        (
            "Opera",
            [
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera\opera.exe"),
                r"C:\Program Files\Opera\opera.exe",
                r"C:\Program Files (x86)\Opera\opera.exe",
            ],
            ["opera.exe"],
        ),
        (
            "Opera GX",
            [
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera GX\opera.exe"),
                r"C:\Program Files\Opera GX\opera.exe",
            ],
            [],
        ),
        (
            "Vivaldi",
            [
                os.path.expandvars(r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe"),
                r"C:\Program Files\Vivaldi\Application\vivaldi.exe",
            ],
            ["vivaldi.exe"],
        ),
        (
            "Chromium",
            [
                os.path.expandvars(r"%LOCALAPPDATA%\Chromium\Application\chrome.exe"),
                r"C:\Program Files\Chromium\Application\chrome.exe",
            ],
            [],
        ),
    ]
    found: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    for name, paths, exes in specs:
        chosen = ""
        for p in paths:
            if p and os.path.isfile(p):
                chosen = p
                break
        if not chosen:
            for ex in exes:
                reg_p = _lookup_app_path_reg(ex)
                if reg_p and os.path.isfile(reg_p):
                    if name != "Yandex Browser" or "yandex" in reg_p.lower():
                        chosen = reg_p
                        break
                w = shutil.which(ex)
                if w and os.path.isfile(w):
                    chosen = w
                    break
        if chosen:
            norm = os.path.normcase(os.path.abspath(chosen))
            if norm not in seen_paths:
                seen_paths.add(norm)
                found.append((name, chosen))
    return found


def find_chromium_browser() -> str | None:
    """Locate Microsoft Edge, Chrome, Yandex Browser, Brave, Opera, or Vivaldi executable."""
    browsers = find_all_chromium_browsers()
    return browsers[0][1] if browsers else None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def write_netscape_cookies(cookies: list[dict[str, Any]], out_path: Path) -> None:
    """Write cookies in Netscape cookies.txt format for yt-dlp."""
    lines = ["# Netscape HTTP Cookie File", "# Generated by YouTubeClient", ""]
    for c in cookies:
        domain = str(c.get("domain") or "")
        if not domain:
            continue
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        path = str(c.get("path") or "/")
        secure = "TRUE" if c.get("secure") else "FALSE"
        exp = c.get("expires", 0)
        try:
            expiry = max(0, int(float(exp)))
        except Exception:
            expiry = 0
        name = str(c.get("name") or "")
        value = str(c.get("value") or "")
        if not name:
            continue
        lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{expiry}\t{name}\t{value}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _extract_yt_cookies_header(cookies: list[dict[str, Any]]) -> tuple[str, str]:
    """Return (cookie_header_string, sapisid_value) for youtube.com."""
    by_name: dict[str, str] = {}
    for c in cookies:
        dom = str(c.get("domain") or "").lower()
        if "youtube.com" in dom or "google.com" in dom:
            name = str(c.get("name") or "")
            val = str(c.get("value") or "")
            if name and val:
                # Prefer youtube.com domain cookies over google.com when same name
                if name not in by_name or "youtube.com" in dom:
                    by_name[name] = val

    sapisid = by_name.get("SAPISID") or by_name.get("__Secure-3PAPISID") or by_name.get("__Secure-1PAPISID") or ""
    header = "; ".join(f"{k}={v}" for k, v in by_name.items())
    return header, sapisid


class BrowserLoginError(RuntimeError):
    """Structured error from browser login / cookie extraction for clean localization."""

    def __init__(self, code: str, detail: str = "", browser: str = "") -> None:
        self.code = code
        self.detail = detail
        self.browser = browser
        super().__init__(detail or code)


def interactive_browser_login(
    timeout_sec: int = 240,
    browser_exe: str | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Open chosen Chromium browser (Edge, Chrome, Yandex, Brave, Opera, Vivaldi) for Google login.

    Captures session cookies automatically via local CDP once signed in.
    Returns (cookies_list, account_label).
    """
    exe = (browser_exe or "").strip() or find_chromium_browser()
    if not exe or not os.path.isfile(exe):
        raise BrowserLoginError(
            "no_browser",
            "No supported Chromium browser was found on this PC.",
        )

    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    port = _pick_free_port()
    login_url = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"

    try:
        proc = subprocess.Popen(
            [
                exe,
                f"--user-data-dir={BROWSER_PROFILE_DIR}",
                f"--remote-debugging-port={port}",
                "--no-first-run",
                "--no-default-browser-check",
                "--new-window",
                f"--app={login_url}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as exc:
        raise BrowserLoginError("launch_failed", str(exc), browser=exe) from exc

    captured_cookies: list[dict[str, Any]] = []
    deadline = time.monotonic() + timeout_sec

    async def _poll_cdp() -> list[dict[str, Any]]:
        nonlocal captured_cookies
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                raw = urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1.5).read()
                targets = json.loads(raw)
                page_target = next((t for t in targets if t.get("webSocketDebuggerUrl") and t.get("type") == "page"), None)
                if page_target:
                    cur_url = str(page_target.get("url") or "").lower()
                    ws_url = page_target["webSocketDebuggerUrl"]
                    async with aiohttp.ClientSession() as session:
                        async with session.ws_connect(ws_url, timeout=5) as ws:
                            await ws.send_json({"id": 1, "method": "Network.getAllCookies"})
                            msg = await ws.receive_json(timeout=5)
                            cookies = (msg.get("result") or {}).get("cookies") or []
                            yt_cookies = [
                                c
                                for c in cookies
                                if "youtube.com" in str(c.get("domain", "")).lower()
                                or "google.com" in str(c.get("domain", "")).lower()
                            ]
                            names_yt = {
                                c["name"]
                                for c in yt_cookies
                                if "youtube.com" in str(c.get("domain", "")).lower()
                            }
                            on_youtube = (
                                ("youtube.com" in cur_url or "music.youtube.com" in cur_url)
                                and "accounts.google" not in cur_url
                                and "consent.youtube" not in cur_url
                            )
                            has_auth = bool({"SAPISID", "__Secure-3PAPISID", "__Secure-1PAPISID"} & names_yt) and bool(
                                {"SID", "__Secure-3PSID", "__Secure-1PSID"} & names_yt
                            )
                            if on_youtube and has_auth:
                                return yt_cookies
            except Exception:
                pass
            await asyncio.sleep(0.35)
        return []

    try:
        captured_cookies = asyncio.run(_poll_cdp())
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()

    if not captured_cookies:
        raise BrowserLoginError(
            "login_closed",
            "Login window was closed or timed out before sign-in completed.",
            browser=exe,
        )

    client = InnerTubeAuthClient.from_cookies_list(captured_cookies)
    label = client.fetch_account_name() or "Google / YouTube"
    client.save_session(label=label, cookies_list=captured_cookies)
    return captured_cookies, label


def resolve_firefox_profile_path(folder: str | Path) -> str | None:
    """Locate a Firefox profile directory containing cookies.sqlite inside a standard or portable Firefox Data folder."""
    root = Path(folder)
    if not root.is_dir():
        return None
    if (root / "cookies.sqlite").is_file():
        return str(root)
    for rel in ("profile", "Data/profile", "Data"):
        cand = root / rel
        if (cand / "cookies.sqlite").is_file():
            return str(cand)
    candidates: list[Path] = []
    for base in (root, root / "Profiles", root / "Data", root / "Data" / "Profiles"):
        if base.is_dir():
            try:
                for sub in base.iterdir():
                    if sub.is_dir() and (sub / "cookies.sqlite").is_file():
                        candidates.append(sub / "cookies.sqlite")
            except OSError:
                pass
    if not candidates:
        try:
            for p in root.rglob("cookies.sqlite"):
                if len(p.relative_to(root).parts) <= 4:
                    candidates.append(p)
        except OSError:
            pass
    if not candidates:
        return None
    newest = max(candidates, key=lambda p: p.stat().st_mtime)
    return str(newest.parent)


def import_cookies_from_installed_browser(browser_name: str, profile: str | None = None) -> str:
    """Extract YouTube cookies from an installed or portable browser via yt-dlp's cookie extractor."""
    import yt_dlp.cookies

    resolved_profile = (profile or "").strip() or None
    if resolved_profile and browser_name.lower() == "firefox":
        found = resolve_firefox_profile_path(resolved_profile)
        resolved_profile = found or resolved_profile

    try:
        jar = yt_dlp.cookies.extract_cookies_from_browser(browser_name, profile=resolved_profile)
    except Exception as exc:
        msg = str(exc)
        low = msg.lower()
        if "dpapi" in low or "decrypt" in low:
            raise BrowserLoginError("dpapi", msg, browser=browser_name) from exc
        if "could not find" in low or "not exist" in low or isinstance(exc, FileNotFoundError):
            raise BrowserLoginError("browser_not_found", msg, browser=browser_name) from exc
        raise BrowserLoginError("cookie_import_failed", msg, browser=browser_name) from exc

    cookies_list: list[dict[str, Any]] = []
    for c in jar:
        dom = str(c.domain or "").lower()
        if "youtube.com" in dom or "google.com" in dom:
            cookies_list.append(
                {
                    "domain": c.domain,
                    "path": c.path or "/",
                    "secure": bool(c.secure),
                    "expires": c.expires or 0,
                    "name": c.name,
                    "value": c.value,
                }
            )

    _hdr, sapisid = _extract_yt_cookies_header(cookies_list)
    if not sapisid:
        raise BrowserLoginError("no_session", f"No active YouTube sign-in session found in {browser_name}.", browser=browser_name)

    client = InnerTubeAuthClient.from_cookies_list(cookies_list)
    label = client.fetch_account_name() or f"Google ({browser_name})"
    client.save_session(label=label, cookies_list=cookies_list)
    return label


def load_cookies_txt_as_list(path: Path) -> list[dict[str, Any]]:
    jar = http.cookiejar.MozillaCookieJar(str(path))
    jar.load(ignore_discard=True, ignore_expires=True)
    out: list[dict[str, Any]] = []
    for c in jar:
        out.append(
            {
                "domain": c.domain,
                "path": c.path or "/",
                "secure": bool(c.secure),
                "expires": c.expires or 0,
                "name": c.name,
                "value": c.value,
            }
        )
    return out


class InnerTubeAuthClient:
    """Authenticated YouTube InnerTube client using browser session cookies + SAPISIDHASH."""

    def __init__(self, cookie_header: str = "", sapisid: str = "", account_label: str = "") -> None:
        self.cookie_header = cookie_header
        self.sapisid = sapisid
        self.account_label = account_label
        self._api_key = ""
        self._client_version = "2.20251101.00.00"
        self._visitor_data = ""

    @classmethod
    def from_cookies_list(cls, cookies: list[dict[str, Any]], label: str = "") -> "InnerTubeAuthClient":
        hdr, sapisid = _extract_yt_cookies_header(cookies)
        return cls(cookie_header=hdr, sapisid=sapisid, account_label=label)

    @classmethod
    def load_saved(cls) -> "InnerTubeAuthClient | None":
        if INNERTUBE_SESSION_FILE.is_file():
            try:
                data = json.loads(INNERTUBE_SESSION_FILE.read_text(encoding="utf-8"))
                if data.get("cookie_header") and data.get("sapisid"):
                    return cls(
                        cookie_header=str(data["cookie_header"]),
                        sapisid=str(data["sapisid"]),
                        account_label=str(data.get("account_label") or "Google / YouTube"),
                    )
            except Exception:
                pass
        if COOKIES_TXT_FILE.is_file():
            try:
                cookies = load_cookies_txt_as_list(COOKIES_TXT_FILE)
                client = cls.from_cookies_list(cookies)
                if client.is_valid():
                    return client
            except Exception:
                pass
        return None

    def is_valid(self) -> bool:
        return bool(self.cookie_header and self.sapisid)

    def save_session(self, label: str = "", cookies_list: list[dict[str, Any]] | None = None) -> None:
        if label:
            self.account_label = label
        INNERTUBE_SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        INNERTUBE_SESSION_FILE.write_text(
            json.dumps(
                {
                    "account_label": self.account_label,
                    "sapisid": self.sapisid,
                    "cookie_header": self.cookie_header,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        if cookies_list:
            write_netscape_cookies(cookies_list, COOKIES_TXT_FILE)

    @staticmethod
    def clear_session() -> None:
        if INNERTUBE_SESSION_FILE.is_file():
            INNERTUBE_SESSION_FILE.unlink()

    def _sapisid_hash(self, origin: str = "https://www.youtube.com") -> str:
        ts = int(time.time())
        digest = hashlib.sha1(f"{ts} {self.sapisid} {origin}".encode("utf-8")).hexdigest()
        return f"SAPISIDHASH {ts}_{digest}"

    def _ensure_ytcfg(self) -> None:
        if self._api_key:
            return
        resp = requests.get(
            "https://www.youtube.com/",
            headers={
                "User-Agent": DEFAULT_UA,
                "Cookie": self.cookie_header,
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=15,
        )
        resp.raise_for_status()
        html = resp.text
        m_key = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html)
        m_ver = re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html)
        m_vis = re.search(r'"VISITOR_DATA":"([^"]+)"', html)
        if m_key:
            self._api_key = m_key.group(1)
        if m_ver:
            self._client_version = m_ver.group(1)
        if m_vis:
            self._visitor_data = m_vis.group(1)
        if not self._api_key:
            raise RuntimeError("Could not obtain YouTube InnerTube API key.")

    def _post(self, endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
        self._ensure_ytcfg()
        origin = "https://www.youtube.com"
        payload = {
            "context": {
                "client": {
                    "clientName": "WEB",
                    "clientVersion": self._client_version,
                    "hl": "en",
                    "gl": "US",
                }
            },
            **body,
        }
        headers = {
            "User-Agent": DEFAULT_UA,
            "Content-Type": "application/json",
            "Origin": origin,
            "X-Origin": origin,
            "X-Goog-AuthUser": "0",
            "Authorization": self._sapisid_hash(origin),
            "Cookie": self.cookie_header,
        }
        if self._visitor_data:
            headers["X-Goog-Visitor-Id"] = self._visitor_data
        resp = requests.post(
            f"https://www.youtube.com/youtubei/v1/{endpoint}?key={self._api_key}",
            headers=headers,
            json=payload,
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    def fetch_account_name(self) -> str:
        try:
            data = self._post("account/account_menu", {"deviceTheme": "DEVICE_THEME_SUPPORTED"})
            name = _find_first_text(data, "accountName")
            handle = _find_first_text(data, "channelHandle")
            if name and handle:
                return f"{name} ({handle})"
            return name or handle or ""
        except Exception:
            return ""

    def fetch_subscribed_channels(self) -> list[dict[str, str]]:
        channels: dict[str, dict[str, str]] = {}

        def _collect_from_browse(payload: dict[str, Any]) -> list[str]:
            tokens: list[str] = []
            for node in _iter_dicts(payload):
                for key in ("channelRenderer", "gridChannelRenderer"):
                    if key in node:
                        ch = node[key]
                        cid = str(ch.get("channelId") or "")
                        title = _runs_text(ch.get("title"))
                        if cid:
                            channels[cid] = {
                                "channel_id": cid,
                                "title": title or cid,
                                "url": f"https://www.youtube.com/channel/{cid}",
                            }
                cc = node.get("continuationCommand")
                if isinstance(cc, dict) and cc.get("token"):
                    tokens.append(str(cc["token"]))
            return tokens

        # 1. Fetch FEchannels and follow pagination continuations (so >100 subscriptions load completely)
        try:
            data = self._post("browse", {"browseId": "FEchannels"})
            queue = _collect_from_browse(data)
            seen_tokens: set[str] = set()
            pages = 0
            while queue and pages < 20:
                tok = queue.pop(0)
                if tok in seen_tokens:
                    continue
                seen_tokens.add(tok)
                pages += 1
                next_data = self._post("browse", {"continuation": tok})
                queue.extend(_collect_from_browse(next_data))
        except Exception:
            pass

        # 2. Also inspect guide endpoint (catches any channels missed by FEchannels)
        try:
            gdata = self._post("guide", {})
            for node in _iter_dicts(gdata):
                ge = node.get("guideEntryRenderer")
                if not isinstance(ge, dict):
                    continue
                ep = (ge.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
                cid = str(ep.get("browseId") or "")
                if cid.startswith("UC"):
                    title = (
                        _runs_text(ge.get("formattedTitle"))
                        or _runs_text(ge.get("title"))
                        or str((ge.get("accessibility") or {}).get("accessibilityData", {}).get("label") or cid)
                    )
                    channels.setdefault(
                        cid,
                        {
                            "channel_id": cid,
                            "title": title.strip() or cid,
                            "url": f"https://www.youtube.com/channel/{cid}",
                        },
                    )
        except Exception:
            pass

        return list(channels.values())

    def _fetch_browse_paged(
        self,
        browse_id: str,
        start: int = 1,
        limit: int = 50,
    ) -> tuple[list[VideoItem], bool]:
        start_idx = max(1, start)
        target_total = (start_idx - 1 + limit + 1) if limit > 0 else 1000
        items: list[VideoItem] = []
        seen_ids: set[str] = set()
        seen_tokens: set[str] = set()

        data = self._post("browse", {"browseId": browse_id})
        queue: list[str] = []
        while True:
            page_items = _extract_videos_from_browse(data, limit=target_total - len(items))
            for it in page_items:
                if it.video_id not in seen_ids:
                    seen_ids.add(it.video_id)
                    items.append(it)
            if len(items) >= target_total:
                break
            for node in _iter_dicts(data):
                cc = node.get("continuationCommand")
                if isinstance(cc, dict) and cc.get("token"):
                    tok = str(cc["token"])
                    if tok not in seen_tokens:
                        queue.append(tok)
            while queue and queue[0] in seen_tokens:
                queue.pop(0)
            if not queue or len(seen_tokens) >= 15:
                break
            tok = queue.pop(0)
            seen_tokens.add(tok)
            data = self._post("browse", {"continuation": tok})

        window = items[start_idx - 1:]
        if limit > 0:
            has_more = len(window) > limit
            return window[:limit], has_more
        return window, False

    def fetch_subscriptions_feed_paged(self, start: int = 1, limit: int = 50) -> tuple[list[VideoItem], bool]:
        return self._fetch_browse_paged("FEsubscriptions", start=start, limit=limit)

    def fetch_home_feed_paged(self, start: int = 1, limit: int = 50) -> tuple[list[VideoItem], bool]:
        return self._fetch_browse_paged("FEwhat_to_watch", start=start, limit=limit)

    def fetch_subscriptions_feed(self, limit: int = 50) -> list[VideoItem]:
        items, _more = self.fetch_subscriptions_feed_paged(start=1, limit=limit)
        return items

    def fetch_history_paged(self, start: int = 1, limit: int = 50) -> tuple[list[VideoItem], bool]:
        return self._fetch_browse_paged("FEhistory", start=start, limit=limit)

    def fetch_liked_videos(self, limit: int = 40) -> list[VideoItem]:
        return self.fetch_playlist_videos("LL", limit=limit)

    def fetch_playlist_videos_paged(
        self,
        playlist_id_or_url: str,
        start: int = 1,
        limit: int = 50,
    ) -> tuple[list[VideoItem], bool]:
        pid = playlist_id_or_url.strip()
        m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", pid)
        if m:
            pid = m.group(1)
        browse_id = pid if pid.startswith("VL") else f"VL{pid}"
        return self._fetch_browse_paged(browse_id, start=start, limit=limit)

    def fetch_playlist_videos(self, playlist_id_or_url: str, limit: int = 200) -> list[VideoItem]:
        items, _more = self.fetch_playlist_videos_paged(playlist_id_or_url, start=1, limit=limit)
        return items

    def fetch_playlists(self) -> list[VideoItem]:
        playlists: dict[str, VideoItem] = {}

        # 1. Library Playlists tab (contains all user-created and saved playlists + LL + WL)
        for root_bid in ("FEplaylist_aggregation", "FElibrary"):
            try:
                data = self._post("browse", {"browseId": root_bid})
                queue = _extract_playlists_from_payload(data, playlists)
                seen_tokens: set[str] = set()
                pages = 0
                while queue and pages < 10:
                    tok = queue.pop(0)
                    if tok in seen_tokens:
                        continue
                    seen_tokens.add(tok)
                    pages += 1
                    next_data = self._post("browse", {"continuation": tok})
                    queue.extend(_extract_playlists_from_payload(next_data, playlists))
            except Exception:
                pass

        # 2. Sidebar guide fallback (catches Watch Later / Liked Videos if omitted)
        try:
            gdata = self._post("guide", {})
            for node in _iter_dicts(gdata):
                ge = node.get("guideEntryRenderer")
                if not isinstance(ge, dict):
                    continue
                browse = (ge.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
                bid = str(browse.get("browseId") or "")
                if bid.startswith("VL"):
                    pid = bid[2:]
                    if pid and pid not in playlists:
                        title = _runs_text(ge.get("title")) or str(ge.get("formattedTitle", {}).get("simpleText") or pid)
                        playlists[pid] = VideoItem(
                            video_id=pid,
                            title=title,
                            url=f"https://www.youtube.com/playlist?list={pid}",
                            item_type="playlist",
                        )
        except Exception:
            pass

        return list(playlists.values())

    def rate_video(self, video_id: str, rating: str) -> None:
        endpoint = {
            "like": "like/like",
            "dislike": "like/dislike",
            "none": "like/removelike",
        }.get(rating)
        if not endpoint:
            raise ValueError(f"Unsupported rating: {rating}")
        self._post(endpoint, {"target": {"videoId": video_id}})

    def subscribe_channel(self, channel_id: str, subscribe: bool = True) -> None:
        ep = "subscription/subscribe" if subscribe else "subscription/unsubscribe"
        self._post(ep, {"channelIds": [channel_id]})

    def get_add_to_playlist_options(self, video_id: str) -> list[dict[str, Any]]:
        data = self._post("playlist/get_add_to_playlist", {"videoIds": [video_id]})
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for node in _iter_dicts(data):
            opt = node.get("playlistAddToOptionRenderer")
            if isinstance(opt, dict):
                pid = str(opt.get("playlistId") or "")
                if not pid or pid in seen:
                    continue
                seen.add(pid)
                title = _runs_text(opt.get("title")) or pid
                contains = str(opt.get("containsSelectedVideos") or "NONE").upper() == "ALL"
                out.append({"playlist_id": pid, "title": title, "contains": contains})
        return out

    def edit_playlist_video(self, playlist_id: str, video_id: str, add: bool = True) -> None:
        if add:
            action = {"action": "ACTION_ADD_VIDEO", "addedVideoId": video_id}
        else:
            action = {"action": "ACTION_REMOVE_VIDEO_BY_VIDEO_ID", "removedVideoId": video_id}
        self._post("browse/edit_playlist", {"playlistId": playlist_id, "actions": [action]})

    def create_playlist(
        self,
        title: str,
        privacy_status: str = "PRIVATE",
        video_ids: list[str] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "title": title.strip(),
            "privacyStatus": privacy_status if privacy_status in ("PRIVATE", "UNLISTED", "PUBLIC") else "PRIVATE",
        }
        if video_ids:
            payload["videoIds"] = list(video_ids)
        resp = self._post("playlist/create", payload)
        return str(resp.get("playlistId") or "")

    def rename_playlist(self, playlist_id: str, new_title: str) -> None:
        self._post(
            "browse/edit_playlist",
            {
                "playlistId": playlist_id,
                "actions": [{"action": "ACTION_SET_PLAYLIST_NAME", "playlistName": new_title.strip()}],
            },
        )

    def delete_playlist(self, playlist_id: str) -> None:
        self._post("playlist/delete", {"playlistId": playlist_id})

    def set_playlist_privacy(self, playlist_id: str, privacy_status: str) -> None:
        priv = str(privacy_status or "PRIVATE").upper()
        if priv not in ("PRIVATE", "UNLISTED", "PUBLIC"):
            priv = "PRIVATE"
        self._post(
            "browse/edit_playlist",
            {
                "playlistId": playlist_id,
                "actions": [{"action": "ACTION_SET_PLAYLIST_PRIVACY", "playlistPrivacy": priv}],
            },
        )

    def set_playlist_description(self, playlist_id: str, description: str) -> None:
        self._post(
            "browse/edit_playlist",
            {
                "playlistId": playlist_id,
                "actions": [{"action": "ACTION_SET_PLAYLIST_DESCRIPTION", "playlistDescription": description}],
            },
        )

    def move_playlist_video(
        self,
        playlist_id: str,
        set_video_id: str,
        target_set_video_id: str | None = None,
    ) -> None:
        if not playlist_id or not set_video_id:
            raise ValueError("Playlist ID and setVideoId are required to reorder playlist items.")
        action: dict[str, Any] = {
            "action": "ACTION_MOVE_VIDEO_BEFORE",
            "setVideoId": set_video_id,
        }
        if target_set_video_id:
            action["movedSetVideoIdPredecessor"] = target_set_video_id
        self._post("browse/edit_playlist", {"playlistId": playlist_id, "actions": [action]})

    def create_comment(self, video_id: str, text: str) -> dict[str, Any]:
        clean = text.strip()
        if not clean:
            raise ValueError("Comment text cannot be empty.")
        d0 = self._post("next", {"videoId": video_id})
        params = ""
        tokens: list[str] = []
        for node in _iter_dicts(d0):
            cc = node.get("continuationCommand")
            if isinstance(cc, dict) and cc.get("token"):
                tokens.append(str(cc["token"]))
        if tokens:
            dc = self._post("next", {"continuation": tokens[0]})
            for node in _iter_dicts(dc):
                p = node.get("createCommentParams")
                if isinstance(p, str) and p:
                    params = p
                    break
        if not params:
            for node in _iter_dicts(d0):
                p = node.get("createCommentParams")
                if isinstance(p, str) and p:
                    params = p
                    break
        if not params:
            raise RuntimeError("Could not obtain createCommentParams for commenting.")
        return self._post("comment/create_comment", {"createCommentParams": params, "commentText": clean})

    def reply_to_comment(self, create_reply_params: str, text: str) -> dict[str, Any]:
        clean = text.strip()
        if not clean:
            raise ValueError("Reply text cannot be empty.")
        if not create_reply_params:
            raise RuntimeError("Reply parameters missing for this comment.")
        return self._post(
            "comment/create_comment_reply",
            {"createReplyParams": create_reply_params, "commentText": clean},
        )

    def perform_comment_action(self, action_token: str) -> dict[str, Any]:
        if not action_token:
            raise RuntimeError("Action token missing for this comment.")
        return self._post("comment/perform_comment_action", {"actions": [action_token]})

    def report_watch_history(self, video_id: str) -> None:
        """Report playback + initial watchtime ping so YouTube marks this video in account Watch History."""
        if not video_id or not self.is_valid():
            return
        import secrets
        from urllib.parse import urlencode

        data = self._post(
            "player",
            {
                "videoId": video_id,
                "playbackContext": {
                    "contentPlaybackContext": {"html5Preference": "HTML5_PREF_WANTS"}
                },
            },
        )
        pt = data.get("playbackTracking") or {}
        pb_url = str((pt.get("videostatsPlaybackUrl") or {}).get("baseUrl") or "")
        wt_url = str((pt.get("videostatsWatchtimeUrl") or {}).get("baseUrl") or "")
        if not pb_url:
            return
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        cpn = "".join(secrets.choice(alphabet) for _ in range(16))
        headers = {
            "User-Agent": DEFAULT_UA,
            "Origin": "https://www.youtube.com",
            "Referer": f"https://www.youtube.com/watch?v={video_id}",
            "Cookie": self.cookie_header,
        }
        common_q = urlencode({"cpn": cpn, "el": "detailpage", "ver": "2", "fmt": "251"})
        sep1 = "&" if "?" in pb_url else "?"
        requests.get(f"{pb_url}{sep1}{common_q}", headers=headers, timeout=10)
        if wt_url:
            wt_q = urlencode({"cpn": cpn, "el": "detailpage", "ver": "2", "fmt": "251", "st": "0", "et": "5", "state": "playing"})
            sep2 = "&" if "?" in wt_url else "?"
            requests.get(f"{wt_url}{sep2}{wt_q}", headers=headers, timeout=10)


def _runs_text(obj: Any) -> str:
    if not isinstance(obj, dict):
        return ""
    if "simpleText" in obj:
        return str(obj["simpleText"])
    runs = obj.get("runs")
    if isinstance(runs, list):
        return "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict))
    return ""


def _iter_dicts(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _iter_dicts(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_dicts(item)


def _find_first_text(data: Any, key: str) -> str:
    for d in _iter_dicts(data):
        if key in d:
            txt = _runs_text(d[key])
            if txt:
                return txt
    return ""


def _extract_videos_from_browse(data: dict[str, Any], limit: int = 50) -> list[VideoItem]:
    items: list[VideoItem] = []
    seen: set[str] = set()
    for node in _iter_dicts(data):
        # Classic videoRenderer / gridVideoRenderer / playlistVideoRenderer
        vr = node.get("videoRenderer") or node.get("gridVideoRenderer") or node.get("playlistVideoRenderer")
        if isinstance(vr, dict):
            vid = str(vr.get("videoId") or "")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            title = _runs_text(vr.get("title")) or vid
            channel = _runs_text(vr.get("longBylineText")) or _runs_text(vr.get("shortBylineText")) or _runs_text(vr.get("ownerText"))
            dur = _runs_text(vr.get("lengthText"))
            pub = _runs_text(vr.get("publishedTimeText"))

            cid = ""
            for byline_key in ("longBylineText", "shortBylineText", "ownerText"):
                bl = vr.get(byline_key) or {}
                for run in bl.get("runs") or []:
                    ep = (run.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
                    if str(ep.get("browseId") or "").startswith("UC"):
                        cid = str(ep["browseId"])
                        break
                if cid:
                    break

            items.append(
                VideoItem(
                    video_id=vid,
                    title=title,
                    url=f"https://www.youtube.com/watch?v={vid}",
                    channel=channel,
                    channel_id=cid,
                    channel_url=f"https://www.youtube.com/channel/{cid}" if cid else "",
                    duration_str=dur,
                    published=pub,
                    item_type="video",
                    set_video_id=str(vr.get("setVideoId") or ""),
                )
            )
            if len(items) >= limit:
                break

        # Newer YouTube lockupViewModel
        lvm = node.get("lockupViewModel")
        if isinstance(lvm, dict) and lvm.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO":
            vid = str(lvm.get("contentId") or "")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            meta = lvm.get("metadata", {}).get("lockupMetadataViewModel", {})
            title = str((meta.get("title") or {}).get("content") or vid)
            channel = ""
            pub = ""
            rows = (meta.get("metadata") or {}).get("contentMetadataViewModel", {}).get("metadataRows") or []
            if rows:
                parts0 = rows[0].get("metadataParts") or []
                if parts0:
                    channel = str((parts0[0].get("text") or {}).get("content") or "")
                if len(rows) > 1:
                    parts1 = rows[1].get("metadataParts") or []
                    if parts1:
                        pub = str((parts1[-1].get("text") or {}).get("content") or "")
            items.append(
                VideoItem(
                    video_id=vid,
                    title=title,
                    url=f"https://www.youtube.com/watch?v={vid}",
                    channel=channel,
                    published=pub,
                    item_type="video",
                )
            )
            if len(items) >= limit:
                break
    return items


def _extract_playlists_from_payload(payload: dict[str, Any], out: dict[str, VideoItem]) -> list[str]:
    """Collect playlist items (classic renderers + newer lockupViewModel) and continuation tokens."""
    tokens: list[str] = []
    for node in _iter_dicts(payload):
        for key in ("playlistRenderer", "gridPlaylistRenderer", "compactPlaylistRenderer"):
            pr = node.get(key)
            if isinstance(pr, dict):
                pid = str(pr.get("playlistId") or "")
                if pid and pid not in out:
                    title = _runs_text(pr.get("title")) or pid
                    channel = _runs_text(pr.get("shortBylineText")) or _runs_text(pr.get("longBylineText"))
                    count_txt = _runs_text(pr.get("videoCountText")) or _runs_text(pr.get("videoCountShortText"))
                    out[pid] = VideoItem(
                        video_id=pid,
                        title=title,
                        url=f"https://www.youtube.com/playlist?list={pid}",
                        channel=channel,
                        published=count_txt,
                        item_type="playlist",
                    )

        lvm = node.get("lockupViewModel")
        if isinstance(lvm, dict) and lvm.get("contentType") == "LOCKUP_CONTENT_TYPE_PLAYLIST":
            pid = str(lvm.get("contentId") or "")
            if pid and pid not in out:
                meta = (lvm.get("metadata") or {}).get("lockupMetadataViewModel") or {}
                title = str((meta.get("title") or {}).get("content") or pid)
                channel = ""
                rows = ((meta.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
                if rows:
                    parts0 = rows[0].get("metadataParts") or []
                    if parts0:
                        channel = str((parts0[0].get("text") or {}).get("content") or "")
                out[pid] = VideoItem(
                    video_id=pid,
                    title=title,
                    url=f"https://www.youtube.com/playlist?list={pid}",
                    channel=channel,
                    item_type="playlist",
                )

        cc = node.get("continuationCommand")
        if isinstance(cc, dict) and cc.get("token"):
            tokens.append(str(cc["token"]))
    return tokens

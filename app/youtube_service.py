from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote_plus

import requests
import yt_dlp

from app.config import ConfigManager
from app.paths import BIN_DIR, DATA_DIR, find_binary, resolve_cookies_file, resolve_download_folder


@dataclass
class VideoItem:
    video_id: str
    title: str
    url: str
    channel: str = ""
    channel_id: str = ""
    channel_url: str = ""
    duration_str: str = ""
    duration_sec: float = 0.0
    published: str = ""
    view_count: int | None = None
    item_type: str = "video"  # video | playlist | channel
    published_ts: float = 0.0
    set_video_id: str = ""
    source_tab: str = ""  # "" | "yt" | "ytm"


@dataclass
class CommentItem:
    author: str
    text: str
    likes: str = "0"
    time_text: str = ""
    is_pinned: bool = False
    reply_token: str = ""
    reply_count: str = ""
    comment_id: str = ""
    like_action: str = ""
    unlike_action: str = ""
    dislike_action: str = ""
    undislike_action: str = ""
    reply_params: str = ""
    is_liked: bool = False
    is_disliked: bool = False


@dataclass
class VideoDetails:
    video_id: str
    title: str
    channel: str
    channel_url: str
    upload_date: str
    view_count: int | None
    like_count: int | None
    duration_str: str
    description: str
    webpage_url: str
    chapters: list[dict[str, Any]] = field(default_factory=list)


def format_numbered_prefix(mode: str, index: int, total: int = 0) -> str:
    """Format optional filename index prefix when downloading playlists."""
    if mode in ("", "none") or index <= 0:
        return ""
    width = max(2, len(str(max(total, index))))
    num = str(index).zfill(width)
    if mode == "dot":
        return f"{num}. "
    if mode == "dash":
        return f"{num} - "
    if mode == "bracket":
        return f"[{num}] "
    return ""


def format_duration(seconds: float | int | None) -> str:
    if seconds is None:
        return ""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:d}:{s:02d}"


def format_upload_date(raw: str | None) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    if re.fullmatch(r"\d{8}", s):
        return f"{s[6:8]}.{s[4:6]}.{s[0:4]}"
    return s


def parse_duration_seconds(text: str | None) -> float:
    """Convert '12:34' or '1:02:03' text into seconds."""
    if not text:
        return 0.0
    s = str(text).strip()
    if not s or not re.fullmatch(r"\d+(?::\d{1,2}){0,2}", s):
        return 0.0
    parts = [int(p) for p in s.split(":")]
    if len(parts) == 1:
        return float(parts[0])
    if len(parts) == 2:
        return float(parts[0] * 60 + parts[1])
    return float(parts[0] * 3600 + parts[1] * 60 + parts[2])


def extract_video_id(url_or_id: str) -> str:
    if not url_or_id:
        return ""
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url_or_id):
        return url_or_id
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})", url_or_id)
    return m.group(1) if m else ""


class YouTubeService:
    """Wrapper around yt-dlp for searching, metadata, comments, streams, and downloads."""

    def __init__(self, config: ConfigManager) -> None:
        self.config = config
        self._http = requests.Session()
        self._http.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Encoding": "gzip, deflate",
        })
        self._search_state: dict[tuple[str, str, int], tuple[list[VideoItem], str | None]] = {}

    def _build_base_opts(self) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
        }

        ffmpeg_path = find_binary("ffmpeg.exe")
        if ffmpeg_path:
            opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)
        elif BIN_DIR.is_dir():
            opts["ffmpeg_location"] = str(BIN_DIR)

        if self.config.get("account", "use_cookies", default=False):
            cookie_file = resolve_cookies_file(str(self.config.get("account", "cookies_file", default="") or ""))
            if cookie_file:
                opts["cookiefile"] = cookie_file

        js_runtimes = self._build_js_runtimes()
        if js_runtimes is not None:
            opts["js_runtimes"] = js_runtimes
            if js_runtimes:
                opts["remote_components"] = ["ejs:github"]

        return opts

    def _build_js_runtimes(self) -> dict[str, dict[str, str]] | None:
        mode = str(self.config.get("engine", "js_runtime", default="auto") or "auto").lower()
        custom_path = str(self.config.get("engine", "js_runtime_path", default="") or "").strip()

        if mode == "none":
            return {}

        runtimes: dict[str, dict[str, str]] = {}
        if mode == "auto":
            qjs = find_binary("qjs.exe")
            deno = find_binary("deno.exe")
            node = find_binary("node.exe")
            if qjs:
                runtimes["quickjs"] = {"path": qjs}
            if deno:
                runtimes["deno"] = {"path": deno}
            if node and not runtimes:
                runtimes["node"] = {"path": node}
            return runtimes or None

        if mode in ("quickjs", "deno", "node"):
            exe_name = {"quickjs": "qjs.exe", "deno": "deno.exe", "node": "node.exe"}[mode]
            resolved = custom_path if (custom_path and os.path.isfile(custom_path)) else find_binary(exe_name)
            if resolved:
                runtimes[mode] = {"path": resolved}
            else:
                runtimes[mode] = {}
            return runtimes

        return None

    def _entry_to_item(self, entry: dict[str, Any]) -> VideoItem | None:
        if not isinstance(entry, dict):
            return None
        vid = str(entry.get("id") or "")
        raw_url = str(entry.get("webpage_url") or entry.get("url") or "")
        if not raw_url and vid:
            raw_url = f"https://www.youtube.com/watch?v={vid}"
        elif raw_url and not raw_url.startswith("http") and vid:
            raw_url = f"https://www.youtube.com/watch?v={vid}"

        if not vid:
            vid = extract_video_id(raw_url)

        title = str(entry.get("title") or vid or raw_url or "Untitled")
        channel = str(entry.get("channel") or entry.get("uploader") or "")
        channel_id = str(entry.get("channel_id") or entry.get("uploader_id") or "")
        channel_url = str(entry.get("channel_url") or entry.get("uploader_url") or "")
        if not channel_url and channel_id.startswith("UC"):
            channel_url = f"https://www.youtube.com/channel/{channel_id}"

        is_live = bool(entry.get("is_live") or entry.get("live_status") == "is_live")
        duration_sec = float(entry.get("duration") or 0.0)
        duration_str = str(entry.get("duration_string") or format_duration(duration_sec))
        if is_live and not duration_str:
            duration_str = "LIVE"
        raw_ud = entry.get("upload_date")
        raw_ts = entry.get("timestamp") or entry.get("release_timestamp")
        published = format_upload_date(raw_ud) or str(raw_ts or "")
        published_ts = 0.0
        if raw_ts:
            try:
                published_ts = float(raw_ts)
            except (TypeError, ValueError):
                published_ts = 0.0
        elif raw_ud and re.fullmatch(r"\d{8}", str(raw_ud).strip()):
            try:
                published_ts = float(int(str(raw_ud).strip()))
            except ValueError:
                published_ts = 0.0
        views = entry.get("view_count")

        ie_key = str(entry.get("ie_key") or "").lower()
        entry_type = str(entry.get("_type") or "")
        if "playlist?list=" in raw_url or "playlist" in ie_key or entry_type == "playlist":
            item_type = "playlist"
        elif "channel" in ie_key or (("/@" in raw_url or "/channel/" in raw_url) and "watch?v=" not in raw_url):
            item_type = "channel"
        else:
            item_type = "video"

        return VideoItem(
            video_id=vid,
            title=title,
            url=raw_url,
            channel=channel,
            channel_id=channel_id,
            channel_url=channel_url,
            duration_str=duration_str,
            duration_sec=duration_sec,
            published=published,
            view_count=int(views) if isinstance(views, (int, float)) else None,
            item_type=item_type,
            published_ts=published_ts,
        )

    def _resolve_page_limit(self, limit: int | None) -> int:
        if limit is not None:
            return int(limit)
        cfg_val = self.config.get("search_limit", default=50)
        return 0 if cfg_val in (0, "0") else int(cfg_val or 50)

    @staticmethod
    def _text_of(obj: Any) -> str:
        if not isinstance(obj, dict):
            return ""
        if "simpleText" in obj:
            return str(obj.get("simpleText") or "")
        if "content" in obj:
            return str(obj.get("content") or "")
        runs = obj.get("runs")
        if isinstance(runs, list):
            return "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict))
        return ""

    def _parse_innertube_search_item(self, wrapper: dict[str, Any], search_type: str) -> VideoItem | None:
        if "videoRenderer" in wrapper:
            vr = wrapper["videoRenderer"]
            vid = str(vr.get("videoId") or "")
            if not vid:
                return None
            title = self._text_of(vr.get("title")) or vid
            ch_runs = (vr.get("ownerText") or vr.get("longBylineText") or {}).get("runs") or []
            channel = "".join(str(r.get("text") or "") for r in ch_runs if isinstance(r, dict))
            ch_id = ""
            ch_url = ""
            if ch_runs and isinstance(ch_runs[0], dict):
                nav = ch_runs[0].get("navigationEndpoint") or {}
                be = nav.get("browseEndpoint") or {}
                ch_id = str(be.get("browseId") or "")
                canon = str(be.get("canonicalBaseUrl") or "")
                if canon:
                    ch_url = f"https://www.youtube.com{canon}"
                elif ch_id:
                    ch_url = f"https://www.youtube.com/channel/{ch_id}"
            dur_str = self._text_of(vr.get("lengthText"))
            dur_sec = parse_duration_seconds(dur_str)
            badges = json.dumps(vr.get("badges") or [], ensure_ascii=False)
            is_live = (search_type == "live") or ("BADGE_STYLE_TYPE_LIVE_NOW" in badges) or (not dur_str)
            if is_live and not dur_str:
                dur_str = "LIVE"
            pub = self._text_of(vr.get("publishedTimeText"))
            return VideoItem(
                video_id=vid,
                title=title,
                url=f"https://www.youtube.com/watch?v={vid}",
                channel=channel,
                channel_id=ch_id,
                channel_url=ch_url,
                duration_str=dur_str,
                duration_sec=dur_sec,
                published=pub,
                item_type="video",
            )

        if "channelRenderer" in wrapper:
            cr = wrapper["channelRenderer"]
            cid = str(cr.get("channelId") or "")
            if not cid:
                return None
            title = self._text_of(cr.get("title")) or cid
            canon = str(((cr.get("navigationEndpoint") or {}).get("browseEndpoint") or {}).get("canonicalBaseUrl") or "")
            url = f"https://www.youtube.com{canon}" if canon else f"https://www.youtube.com/channel/{cid}"
            subs = self._text_of(cr.get("subscriberCountText"))
            return VideoItem(
                video_id=cid,
                title=title,
                url=url,
                channel=title,
                channel_id=cid,
                channel_url=url,
                published=subs,
                item_type="channel",
            )

        if "playlistRenderer" in wrapper:
            pr = wrapper["playlistRenderer"]
            pid = str(pr.get("playlistId") or "")
            if not pid:
                return None
            title = self._text_of(pr.get("title")) or pid
            ch = self._text_of(pr.get("shortBylineText") or pr.get("longBylineText"))
            cnt = str(pr.get("videoCount") or "")
            return VideoItem(
                video_id=pid,
                title=title,
                url=f"https://www.youtube.com/playlist?list={pid}",
                channel=ch,
                published=cnt,
                item_type="playlist",
            )

        if "lockupViewModel" in wrapper:
            lvm = wrapper["lockupViewModel"]
            pid = str(lvm.get("contentId") or "")
            if not pid:
                return None
            meta = (lvm.get("metadata") or {}).get("lockupMetadataViewModel") or {}
            title = self._text_of(meta.get("title")) or pid
            ch = ""
            rows = ((meta.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
            if rows and isinstance(rows[0], dict):
                parts = rows[0].get("metadataParts") or []
                if parts and isinstance(parts[0], dict):
                    ch = self._text_of(parts[0].get("text"))
            return VideoItem(
                video_id=pid,
                title=title,
                url=f"https://www.youtube.com/playlist?list={pid}",
                channel=ch,
                item_type="playlist",
            )

        if "shortsLockupViewModel" in wrapper:
            slvm = wrapper["shortsLockupViewModel"]
            nav_cmd = ((slvm.get("onTap") or {}).get("innertubeCommand") or {})
            vid = str((nav_cmd.get("reelWatchEndpoint") or {}).get("videoId") or "")
            if not vid:
                ent = str(slvm.get("entityId") or "")
                if ent.startswith("shorts-shelf-item-"):
                    vid = ent.removeprefix("shorts-shelf-item-")
            if not vid:
                return None
            om = slvm.get("overlayMetadata") or {}
            title = self._text_of(om.get("primaryText")) or str(slvm.get("accessibilityText") or "").split(" - play Short")[0].strip() or vid
            views = self._text_of(om.get("secondaryText"))
            return VideoItem(
                video_id=vid,
                title=title,
                url=f"https://www.youtube.com/shorts/{vid}",
                channel="",
                duration_str="Shorts",
                published=views,
                item_type="video",
            )

        if "reelItemRenderer" in wrapper:
            rr = wrapper["reelItemRenderer"]
            vid = str(rr.get("videoId") or "")
            if not vid:
                return None
            title = self._text_of(rr.get("headline")) or vid
            views = self._text_of(rr.get("viewCountText"))
            return VideoItem(
                video_id=vid,
                title=title,
                url=f"https://www.youtube.com/shorts/{vid}",
                channel="",
                duration_str="Shorts",
                published=views,
                item_type="video",
            )
        return None

    def _parse_ytm_music_item(self, wrapper: dict[str, Any]) -> VideoItem | None:
        mr = wrapper.get("musicResponsiveListItemRenderer")
        if not isinstance(mr, dict):
            return None
        flex = mr.get("flexColumns") or []
        title = ""
        if flex and isinstance(flex[0], dict):
            title = self._text_of((flex[0].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text"))
    def _post_ytm(
        self,
        endpoint: str,
        body: dict[str, Any],
        auth_client: Any | None = None,
        params: dict[str, str] | None = None,
        gl: str | None = None,
    ) -> dict[str, Any]:
        client_ctx: dict[str, str] = {
            "clientName": "WEB_REMIX",
            "clientVersion": "1.20241127.01.00",
            "hl": "en",
        }
        gl_clean = (gl or "").strip().upper()
        if gl_clean and gl_clean != "AUTO":
            client_ctx["gl"] = gl_clean
        payload = {
            "context": {"client": client_ctx},
            **body,
        }
        headers: dict[str, str] = {}
        if auth_client is not None and getattr(auth_client, "is_valid", lambda: False)():
            origin = "https://music.youtube.com"
            ts = int(time.time())
            sapisid = str(getattr(auth_client, "sapisid", "") or "")
            cookie_hdr = str(getattr(auth_client, "cookie_header", "") or "")
            if sapisid and cookie_hdr:
                digest = hashlib.sha1(f"{ts} {sapisid} {origin}".encode("utf-8")).hexdigest()
                headers = {
                    "Origin": origin,
                    "X-Origin": origin,
                    "X-Goog-AuthUser": "0",
                    "Authorization": f"SAPISIDHASH {ts}_{digest}",
                    "Cookie": cookie_hdr,
                }
        resp = self._http.post(
            f"https://music.youtube.com/youtubei/v1/{endpoint}",
            params=params,
            headers=headers or None,
            json=payload,
            timeout=12,
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _extract_ytm_channel_from_runs(runs: Any) -> tuple[str, str]:
        if isinstance(runs, list):
            for run in runs:
                if not isinstance(run, dict):
                    continue
                be = (run.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
                bid = str(be.get("browseId") or "")
                if bid.startswith("UC"):
                    return bid, f"https://www.youtube.com/channel/{bid}"
        return "", ""

    @staticmethod
    def _split_ytm_subtitle(subtitle: str) -> tuple[str, str]:
        """Split a two-row YTM card subtitle into (channel_or_artist, type_or_year) without duplicating text."""
        clean = subtitle.strip()
        if not clean:
            return "", ""
        parts = [p.strip() for p in clean.split("•") if p.strip()]
        if len(parts) <= 1:
            return clean, ""
        kind_words = {
            "single",
            "album",
            "ep",
            "playlist",
            "chart",
            "podcast",
            "video",
            "song",
            "сингл",
            "альбом",
            "плейлист",
            "трек",
            "tekli",
            "albüm",
            "liste",
            "sinql",
            "albom",
            "pleylist",
        }
        if parts[0].lower() in kind_words:
            channel = parts[1]
            rest = [parts[0], *parts[2:]]
            return channel, " • ".join(rest)
        return parts[0], " • ".join(parts[1:])

    def _parse_ytm_music_item(self, wrapper: dict[str, Any]) -> VideoItem | None:
        if not isinstance(wrapper, dict):
            return None

        # 1. Queue / Track Radio panel item (next endpoint)
        ppvr = wrapper.get("playlistPanelVideoRenderer")
        if isinstance(ppvr, dict):
            vid = str(ppvr.get("videoId") or "")
            if not vid:
                return None
            title = self._text_of(ppvr.get("title")) or vid
            byline = ppvr.get("longBylineText") or ppvr.get("shortBylineText") or {}
            channel = self._text_of(byline)
            ch_id, ch_url = self._extract_ytm_channel_from_runs(byline.get("runs"))
            dur_str = self._text_of(ppvr.get("lengthText"))
            return VideoItem(
                video_id=vid,
                title=title,
                url=f"https://www.youtube.com/watch?v={vid}",
                channel=channel,
                channel_id=ch_id,
                channel_url=ch_url,
                duration_str=dur_str,
                duration_sec=parse_duration_seconds(dur_str),
                item_type="video",
            )

        # 2. Carousel / Shelf Card (Home, Explore, Charts, Library)
        two = wrapper.get("musicTwoRowItemRenderer")
        if isinstance(two, dict):
            title = self._text_of(two.get("title"))
            sub = two.get("subtitle") or {}
            subtitle = self._text_of(sub)
            ch_id, ch_url = self._extract_ytm_channel_from_runs(sub.get("runs"))

            nav = two.get("navigationEndpoint") or {}
            be = nav.get("browseEndpoint") or {}
            bid = str(be.get("browseId") or "")
            page_type = str(
                ((be.get("browseEndpointContextSupportedConfigs") or {}).get("browseEndpointContextMusicConfig") or {}).get(
                    "pageType"
                )
                or ""
            )

            play_nav = (
                (((two.get("thumbnailOverlay") or {}).get("musicItemThumbnailOverlayRenderer") or {}).get("content") or {})
                .get("musicPlayButtonRenderer", {})
                .get("playNavigationEndpoint", {})
            )
            pl_id = str(
                (play_nav.get("watchPlaylistEndpoint") or {}).get("playlistId")
                or (nav.get("watchPlaylistEndpoint") or {}).get("playlistId")
                or ""
            )
            if not pl_id:
                if bid.startswith("VL"):
                    pl_id = bid[2:]
                elif bid.startswith("MPSP"):
                    pl_id = bid.removeprefix("MPSP")

            if page_type == "MUSIC_PAGE_TYPE_ARTIST" or (bid.startswith("UC") and not pl_id and not play_nav.get("watchEndpoint")):
                cid = bid or ch_id
                if cid:
                    return VideoItem(
                        video_id=cid,
                        title=title or cid,
                        url=f"https://www.youtube.com/channel/{cid}",
                        channel=title or cid,
                        channel_id=cid,
                        channel_url=f"https://www.youtube.com/channel/{cid}",
                        published=subtitle,
                        item_type="channel",
                    )

            if pl_id:
                ch_txt, pub_txt = self._split_ytm_subtitle(subtitle)
                return VideoItem(
                    video_id=pl_id,
                    title=title or pl_id,
                    url=f"https://www.youtube.com/playlist?list={pl_id}",
                    channel=ch_txt,
                    channel_id=ch_id,
                    channel_url=ch_url,
                    published=pub_txt,
                    item_type="playlist",
                )

            if bid.startswith("MPREb_"):
                ch_txt, pub_txt = self._split_ytm_subtitle(subtitle)
                return VideoItem(
                    video_id=bid,
                    title=title or bid,
                    url=f"https://music.youtube.com/browse/{bid}",
                    channel=ch_txt,
                    channel_id=ch_id,
                    channel_url=ch_url,
                    published=pub_txt,
                    item_type="playlist",
                )

            vid = str(
                (play_nav.get("watchEndpoint") or {}).get("videoId")
                or (nav.get("watchEndpoint") or {}).get("videoId")
                or ""
            )
            if vid:
                ch_txt, pub_txt = self._split_ytm_subtitle(subtitle)
                return VideoItem(
                    video_id=vid,
                    title=title or vid,
                    url=f"https://www.youtube.com/watch?v={vid}",
                    channel=ch_txt,
                    channel_id=ch_id,
                    channel_url=ch_url,
                    published=pub_txt,
                    item_type="video",
                )
            return None

        # 3. Standard List Item (Search results, Charts list, Album tracks)
        mr = wrapper.get("musicResponsiveListItemRenderer")
        if not isinstance(mr, dict):
            return None
        flex = mr.get("flexColumns") or []
        title = ""
        if flex and isinstance(flex[0], dict):
            title = self._text_of((flex[0].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text"))
        channel = ""
        ch_id = ""
        ch_url = ""
        dur_str = ""
        if len(flex) > 1 and isinstance(flex[1], dict):
            col2_txt = (flex[1].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text") or {}
            channel = self._text_of(col2_txt)
            ch_id, ch_url = self._extract_ytm_channel_from_runs(col2_txt.get("runs"))
            for run in col2_txt.get("runs") or []:
                t_part = str((run or {}).get("text") or "").strip()
                if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", t_part):
                    dur_str = t_part
        if len(flex) > 2 and not dur_str and isinstance(flex[2], dict):
            c3 = self._text_of((flex[2].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text")).strip()
            if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", c3):
                dur_str = c3
        if not dur_str:
            for fc in mr.get("fixedColumns") or []:
                if isinstance(fc, dict):
                    ftxt = self._text_of(
                        (fc.get("musicResponsiveListItemFixedColumnRenderer") or {}).get("text")
                    ).strip()
                    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", ftxt):
                        dur_str = ftxt
                        break

        play_nav = (
            (((mr.get("overlay") or {}).get("musicItemThumbnailOverlayRenderer") or {}).get("content") or {})
            .get("musicPlayButtonRenderer", {})
            .get("playNavigationEndpoint", {})
        )
        nav = mr.get("navigationEndpoint") or {}
        be = nav.get("browseEndpoint") or {}
        nav_bid = str(be.get("browseId") or "")
        page_type = str(
            ((be.get("browseEndpointContextSupportedConfigs") or {}).get("browseEndpointContextMusicConfig") or {}).get(
                "pageType"
            )
            or ""
        )

        pl_id = str((play_nav.get("watchPlaylistEndpoint") or {}).get("playlistId") or "")
        if not pl_id:
            if nav_bid.startswith("MPSP"):
                pl_id = nav_bid.removeprefix("MPSP")
            elif nav_bid.startswith("VL"):
                pl_id = nav_bid[2:]

        if page_type == "MUSIC_PAGE_TYPE_ARTIST" or (nav_bid.startswith("UC") and not pl_id and not play_nav.get("watchEndpoint")):
            cid = nav_bid or ch_id
            if cid:
                return VideoItem(
                    video_id=cid,
                    title=title or cid,
                    url=f"https://www.youtube.com/channel/{cid}",
                    channel=title or cid,
                    channel_id=cid,
                    channel_url=f"https://www.youtube.com/channel/{cid}",
                    published=channel,
                    item_type="channel",
                )

        if pl_id:
            return VideoItem(
                video_id=pl_id,
                title=title or pl_id,
                url=f"https://www.youtube.com/playlist?list={pl_id}",
                channel=channel,
                channel_id=ch_id,
                channel_url=ch_url,
                item_type="playlist",
            )

        if nav_bid.startswith("MPREb_"):
            return VideoItem(
                video_id=nav_bid,
                title=title or nav_bid,
                url=f"https://music.youtube.com/browse/{nav_bid}",
                channel=channel,
                channel_id=ch_id,
                channel_url=ch_url,
                item_type="playlist",
            )

        vid = str((play_nav.get("watchEndpoint") or {}).get("videoId") or "")
        if vid:
            return VideoItem(
                video_id=vid,
                title=title or vid,
                url=f"https://www.youtube.com/watch?v={vid}",
                channel=channel,
                channel_id=ch_id,
                channel_url=ch_url,
                duration_str=dur_str,
                duration_sec=parse_duration_seconds(dur_str),
                item_type="video",
            )
        return None

    def _search_ytm_paged(
        self,
        query: str,
        mode: str,
        start: int,
        page_size: int,
        auth_client: Any | None = None,
    ) -> tuple[list[VideoItem], bool]:
        ytm_params = {
            "songs": "EgWKAQIIAWoSEAUQCRAOEAQQAxAKEBAQFRAR",
            "albums": "EgWKAQIYAWoSEAUQCRAOEAQQAxAKEBAQFRAR",
            "artists": "EgWKAQIgAWoSEAUQCRAOEAQQAxAKEBAQFRAR",
            "playlists": "EgeKAQQoADgBahIQBRAJEA4QBBADEAoQEBAVEBE=",
            "podcast": "EgWKAQJQAWoSEAUQCRAOEAQQAxAKEBAQFRAR",
        }
        sp = ytm_params.get(mode, ytm_params["songs"])
        state_kind = f"ytm:{mode}"
        target_count = page_size if page_size > 0 else 100
        key = (query, state_kind, start)
        items: list[VideoItem] = []
        next_tok: str | None = None
        if start > 1 and key in self._search_state:
            buffered, next_tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False

        seen_ids = {(it.video_id or it.url) for it in items}
        first_call = (start == 1 and not items)

        while len(items) < target_count and (first_call or next_tok):
            if first_call:
                data = self._post_ytm("search", {"query": query, "params": sp}, auth_client=auth_client)
                first_call = False
                shelves: list[dict[str, Any]] = []
                tabs = ((data.get("contents") or {}).get("tabbedSearchResultsRenderer") or {}).get("tabs") or []
                if tabs:
                    secs = ((((tabs[0].get("tabRenderer") or {}).get("content") or {}).get("sectionListRenderer") or {}).get("contents") or [])
                    for sec in secs:
                        if isinstance(sec, dict) and "musicShelfRenderer" in sec:
                            shelves.append(sec["musicShelfRenderer"])
            else:
                data = self._post_ytm(
                    "search",
                    {},
                    auth_client=auth_client,
                    params={"ctoken": str(next_tok), "continuation": str(next_tok)},
                )
                cs = ((data.get("continuationContents") or {}).get("musicShelfContinuation") or {})
                shelves = [cs] if cs else []

            candidate_tok: str | None = None
            added = 0
            for shelf in shelves:
                for raw_item in shelf.get("contents") or []:
                    parsed = self._parse_ytm_music_item(raw_item)
                    if parsed:
                        k = parsed.video_id or parsed.url
                        if k and k in seen_ids:
                            continue
                        if k:
                            seen_ids.add(k)
                        items.append(parsed)
                        added += 1
                for cont in shelf.get("continuations") or []:
                    tok = (cont.get("nextContinuationData") or {}).get("continuation")
                    if tok:
                        candidate_tok = str(tok)
                        break
            next_tok = candidate_tok if (candidate_tok and added > 0 and candidate_tok != next_tok) else None

        if page_size > 0:
            out = items[:page_size]
            leftover = items[page_size:]
            has_more = bool(leftover or next_tok)
            if has_more:
                self._search_state[(query, state_kind, start + len(out))] = (leftover, next_tok)
            return out, has_more
        return items, False

    def search_ytm_paged(
        self,
        query: str,
        mode: str = "songs",
        start: int = 1,
        limit: int | None = None,
        auth_client: Any | None = None,
    ) -> tuple[list[VideoItem], bool]:
        page_size = self._resolve_page_limit(limit)
        q = query.strip()
        if not q:
            return [], False
        return self._search_ytm_paged(q, mode=mode, start=start, page_size=page_size, auth_client=auth_client)

    def _fetch_ytm_browse_single(
        self,
        browse_id: str,
        start: int,
        page_size: int,
        auth_client: Any | None = None,
        gl: str | None = None,
        browse_params: str | None = None,
    ) -> tuple[list[VideoItem], bool]:
        target_count = page_size if page_size > 0 else 200
        key = (f"{browse_id}:{browse_params or ''}:{gl or 'AUTO'}", "ytm_browse", start)
        items: list[VideoItem] = []
        next_tok: str | None = None
        if start > 1 and key in self._search_state:
            buffered, next_tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False

        seen_ids = {(it.video_id or it.url) for it in items}
        first_call = (start == 1 and not items)

        while len(items) < target_count and (first_call or next_tok):
            if first_call:
                payload: dict[str, Any] = {"browseId": browse_id}
                if browse_params:
                    payload["params"] = browse_params
                data = self._post_ytm("browse", payload, auth_client=auth_client, gl=gl)
                first_call = False
            else:
                data = self._post_ytm(
                    "browse",
                    {},
                    auth_client=auth_client,
                    params={"ctoken": str(next_tok), "continuation": str(next_tok)},
                    gl=gl,
                )

            stack: list[Any] = [data]
            added = 0
            candidate_tok: str | None = None
            while stack:
                cur = stack.pop(0)
                if isinstance(cur, dict):
                    if "musicResponsiveListItemRenderer" in cur or "musicTwoRowItemRenderer" in cur:
                        parsed = self._parse_ytm_music_item(cur)
                        if parsed:
                            k = parsed.video_id or parsed.url
                            if k and k not in seen_ids:
                                seen_ids.add(k)
                                items.append(parsed)
                                added += 1
                    if not candidate_tok and "nextContinuationData" in cur:
                        tok = (cur.get("nextContinuationData") or {}).get("continuation")
                        if tok:
                            candidate_tok = str(tok)
                    for val in cur.values():
                        if isinstance(val, (dict, list)):
                            stack.append(val)
                elif isinstance(cur, list):
                    stack.extend(cur)

            next_tok = candidate_tok if (candidate_tok and added > 0 and candidate_tok != next_tok) else None

        if browse_id == "FEmusic_explore" and start == 1 and items:
            items = self._unwrap_ytm_explore_singles_and_prioritize_tracks(items, auth_client=auth_client, gl=gl)

        if page_size > 0:
            out = items[:page_size]
            leftover = items[page_size:]
            has_more = bool(leftover or next_tok)
            if has_more:
                self._search_state[(f"{browse_id}:{browse_params or ''}:{gl or 'AUTO'}", "ytm_browse", start + len(out))] = (leftover, next_tok)
            return out, has_more
        return items, False

    def _unwrap_ytm_explore_singles_and_prioritize_tracks(
        self,
        items: list[VideoItem],
        auth_client: Any | None = None,
        gl: str | None = None,
    ) -> list[VideoItem]:
        """Convert 1-track Single releases into directly playable tracks and place tracks before Albums/EPs."""
        single_indices = [
            idx
            for idx, it in enumerate(items)
            if it.item_type == "playlist"
            and (it.published or "").strip().lower() == "single"
            and str(it.video_id or "").startswith("OLAK")
        ]
        resolved: dict[int, VideoItem] = {}
        if single_indices:
            from concurrent.futures import ThreadPoolExecutor

            def _resolve_one(idx: int) -> tuple[int, VideoItem | None]:
                it = items[idx]
                try:
                    tracks, _ = self._fetch_ytm_browse_single(
                        f"VL{it.video_id}",
                        start=1,
                        page_size=5,
                        auth_client=auth_client,
                        gl=gl,
                    )
                    if len(tracks) == 1 and tracks[0].item_type == "video":
                        t = tracks[0]
                        if not t.channel and it.channel:
                            t.channel = it.channel
                        if not t.published and it.published:
                            t.published = it.published
                        return idx, t
                except Exception:
                    pass
                return idx, None

            with ThreadPoolExecutor(max_workers=min(8, len(single_indices))) as ex:
                for idx, track in ex.map(_resolve_one, single_indices):
                    if track is not None:
                        resolved[idx] = track

        updated = [resolved.get(i, it) for i, it in enumerate(items)]
        # Deduplicate & put direct playable tracks ('video') first, then Album/EP playlists
        seen: set[str] = set()
        tracks_list: list[VideoItem] = []
        playlists_list: list[VideoItem] = []
        for it in updated:
            k = it.video_id or it.url
            if k and k in seen:
                continue
            if k:
                seen.add(k)
            if it.item_type == "playlist":
                playlists_list.append(it)
            else:
                tracks_list.append(it)
        return tracks_list + playlists_list

    def fetch_ytm_browse_paged(
        self,
        browse_id: str,
        start: int = 1,
        limit: int | None = None,
        auth_client: Any | None = None,
        browse_params: str | None = None,
    ) -> tuple[list[VideoItem], bool]:
        page_size = self._resolve_page_limit(limit)
        raw_countries = self.config.get("ytm_countries", default=["AUTO"]) or ["AUTO"]
        countries = [str(c).strip().upper() for c in raw_countries if str(c).strip()] or ["AUTO"]
        if browse_id not in ("FEmusic_home", "FEmusic_explore", "FEmusic_charts") or len(countries) <= 1 or browse_params:
            gl = None if countries[0] == "AUTO" else countries[0]
            return self._fetch_ytm_browse_single(
                browse_id,
                start=start,
                page_size=page_size,
                auth_client=auth_client,
                gl=gl,
                browse_params=browse_params,
            )

        key = (f"{browse_id}:{'+'.join(countries)}", "ytm_browse_multi", start)
        if start > 1:
            if key in self._search_state:
                buffered, _tok = self._search_state.pop(key)
                if page_size > 0:
                    out = buffered[:page_size]
                    rest = buffered[page_size:]
                    if rest:
                        self._search_state[(key[0], "ytm_browse_multi", start + len(out))] = (rest, None)
                    return out, bool(rest)
                return buffered, False
            return [], False

        from concurrent.futures import ThreadPoolExecutor

        per_country: list[list[VideoItem]] = [[] for _ in countries]
        with ThreadPoolExecutor(max_workers=min(4, len(countries))) as ex:
            futs = {
                idx: ex.submit(self._fetch_ytm_browse_single, browse_id, 1, 0, auth_client, gl)
                for idx, gl in enumerate(countries)
            }
            for idx, fut in futs.items():
                try:
                    c_items, _m = fut.result()
                    per_country[idx] = c_items
                except Exception:
                    per_country[idx] = []

        merged: list[VideoItem] = []
        seen: set[str] = set()
        max_len = max((len(lst) for lst in per_country), default=0)
        for row_idx in range(max_len):
            for c_list in per_country:
                if row_idx < len(c_list):
                    it = c_list[row_idx]
                    k = it.video_id or it.url
                    if k and k in seen:
                        continue
                    if k:
                        seen.add(k)
                    merged.append(it)

        if page_size > 0:
            out = merged[:page_size]
            rest = merged[page_size:]
            if rest:
                self._search_state[(key[0], "ytm_browse_multi", start + len(out))] = (rest, None)
            return out, bool(rest)
        return merged, False

    def fetch_ytm_radio_paged(
        self,
        video_id: str,
        start: int = 1,
        limit: int | None = None,
        auth_client: Any | None = None,
    ) -> tuple[list[VideoItem], bool]:
        vid = extract_video_id(video_id)
        if not vid:
            return [], False
        page_size = self._resolve_page_limit(limit)
        data = self._post_ytm("next", {"playlistId": f"RDAMVM{vid}", "isAudioOnly": True}, auth_client=auth_client)
        items: list[VideoItem] = []
        seen_ids: set[str] = set()
        stack: list[Any] = [data]
        while stack:
            cur = stack.pop(0)
            if isinstance(cur, dict):
                if "playlistPanelVideoRenderer" in cur:
                    parsed = self._parse_ytm_music_item(cur)
                    if parsed and parsed.video_id not in seen_ids:
                        seen_ids.add(parsed.video_id)
                        items.append(parsed)
                for val in cur.values():
                    if isinstance(val, (dict, list)):
                        stack.append(val)
            elif isinstance(cur, list):
                stack.extend(cur)
        start_idx = max(1, start)
        window = items[start_idx - 1 :]
        if page_size > 0:
            has_more = len(window) > page_size
            return window[:page_size], has_more
        return window, False

    def fetch_ytm_moods_categories(
        self,
        auth_client: Any | None = None,
    ) -> list[tuple[str, str, str]]:
        """Return [(label, browse_id, params)] from YouTube Music Moods & Genres."""
        from app.innertube_client import _iter_dicts

        raw_countries = self.config.get("ytm_countries", default=["AUTO"]) or ["AUTO"]
        gl = None if str(raw_countries[0]).upper() == "AUTO" else str(raw_countries[0]).upper()
        data = self._post_ytm("browse", {"browseId": "FEmusic_moods_and_genres"}, auth_client=auth_client, gl=gl)
        out: list[tuple[str, str, str]] = []
        seen: set[tuple[str, str]] = set()
        for d in _iter_dicts(data):
            nb = d.get("musicNavigationButtonRenderer")
            if not isinstance(nb, dict):
                continue
            lbl = self._text_of(nb.get("buttonText")).strip()
            be = (nb.get("clickCommand") or {}).get("browseEndpoint") or {}
            bid = str(be.get("browseId") or "").strip()
            prms = str(be.get("params") or "").strip()
            if lbl and bid and (bid, prms) not in seen:
                seen.add((bid, prms))
                out.append((lbl, bid, prms))
        return out

    def fetch_ytm_lyrics(
        self,
        video_url_or_id: str,
        auth_client: Any | None = None,
    ) -> tuple[str, str]:
        """Fetch (lyrics_text, source_footer) for a YTM track via InnerTube next -> MPLYt browse."""
        from app.innertube_client import _iter_dicts

        vid = extract_video_id(video_url_or_id)
        if not vid:
            return "", ""
        next_data = self._post_ytm("next", {"videoId": vid, "isAudioOnly": True}, auth_client=auth_client)
        lyrics_bid = ""
        for d in _iter_dicts(next_data):
            tr = d.get("tabRenderer")
            if isinstance(tr, dict):
                be = (tr.get("endpoint") or {}).get("browseEndpoint") or {}
                bid = str(be.get("browseId") or "")
                if bid.startswith("MPLYt"):
                    lyrics_bid = bid
                    break
        if not lyrics_bid:
            return "", ""
        br_data = self._post_ytm("browse", {"browseId": lyrics_bid}, auth_client=auth_client)
        for d in _iter_dicts(br_data):
            mdsr = d.get("musicDescriptionShelfRenderer")
            if isinstance(mdsr, dict):
                txt = self._text_of(mdsr.get("description")).strip()
                footer = self._text_of(mdsr.get("footer")).strip()
                if txt:
                    return txt, footer
        return "", ""

    @staticmethod
    def build_yt_search_sp(search_type: str = "video", filters: dict[str, str] | None = None) -> str:
        """Encode InnerTube Search protobuf `sp` from search_type + optional sort_by / upload_date / duration."""
        f = filters or {}
        sort_by = str(f.get("sort_by") or "relevance").lower()
        upload_date = str(f.get("upload_date") or "any").lower()
        duration = str(f.get("duration") or "any").lower()

        sort_map = {"relevance": 0, "rating": 1, "date": 2, "views": 3}
        date_map = {"hour": 1, "today": 2, "week": 3, "month": 4, "year": 5}
        type_map = {"video": 1, "channel": 2, "playlist": 3}
        dur_map = {"short": 1, "long": 2, "medium": 3}

        has_extra = (sort_map.get(sort_by, 0) != 0) or (upload_date in date_map) or (duration in dur_map)
        if not has_extra:
            return {
                "video": "EgIQAQ==",
                "shorts": "EgIQCQ==",
                "channel": "EgIQAg==",
                "playlist": "EgIQAw==",
                "live": "EgJAAQ==",
            }.get(search_type, "EgIQAQ==")

        sub = bytearray()
        if upload_date in date_map:
            sub += bytes([0x08, date_map[upload_date]])
        if search_type in type_map:
            sub += bytes([0x10, type_map[search_type]])
        elif search_type == "live":
            sub += bytes([0x10, 1, 0x40, 1])
        elif search_type == "shorts":
            sub += bytes([0x10, 1])
        if duration in dur_map:
            sub += bytes([0x18, dur_map[duration]])
        msg = bytearray()
        sval = sort_map.get(sort_by, 0)
        if sval:
            msg += bytes([0x08, sval])
        if sub:
            msg += bytes([0x12, len(sub)]) + sub
        return base64.b64encode(bytes(msg)).decode("ascii") if msg else "EgIQAQ=="

    def _search_innertube_paged(
        self,
        query: str,
        search_type: str,
        start: int,
        page_size: int,
        search_filters: dict[str, str] | None = None,
    ) -> tuple[list[VideoItem], bool]:
        sp = self.build_yt_search_sp(search_type, search_filters)
        target_count = page_size if page_size > 0 else 200
        key = (query, f"{search_type}:{sp}", start)

        items: list[VideoItem] = []
        next_tok: str | None = None
        if start > 1 and key in self._search_state:
            buffered, next_tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False

        seen_ids = {(it.video_id or it.url) for it in items}
        first_call = (start == 1 and not items)

        while len(items) < target_count and (first_call or next_tok):
            payload: dict[str, Any] = {
                "context": {
                    "client": {
                        "clientName": "WEB",
                        "clientVersion": "2.20241126.01.00",
                        "hl": "en",
                        "gl": "US",
                    }
                }
            }
            if first_call:
                payload["query"] = query
                payload["params"] = sp
                first_call = False
            else:
                payload["continuation"] = next_tok

            resp = self._http.post("https://www.youtube.com/youtubei/v1/search", json=payload, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            sections: list[dict[str, Any]] = []
            primary = (
                (data.get("contents") or {})
                .get("twoColumnSearchResultsRenderer", {})
                .get("primaryContents", {})
                .get("sectionListRenderer", {})
                .get("contents", [])
            )
            if isinstance(primary, list):
                sections.extend(primary)
            for cmd in data.get("onResponseReceivedCommands") or []:
                cont_items = (cmd.get("appendContinuationItemsAction") or {}).get("continuationItems") or []
                if isinstance(cont_items, list):
                    sections.extend(cont_items)

            candidate_tok: str | None = None
            added = 0
            for sec in sections:
                if not isinstance(sec, dict):
                    continue
                if "itemSectionRenderer" in sec:
                    for raw_item in sec["itemSectionRenderer"].get("contents") or []:
                        sub_items = (
                            (raw_item.get("gridShelfViewModel") or {}).get("contents") or []
                            if isinstance(raw_item, dict) and "gridShelfViewModel" in raw_item
                            else [raw_item]
                        )
                        for cand in sub_items:
                            parsed = self._parse_innertube_search_item(cand, search_type)
                            if parsed:
                                k = parsed.video_id or parsed.url
                                if k and k in seen_ids:
                                    continue
                                if k:
                                    seen_ids.add(k)
                                items.append(parsed)
                                added += 1
                elif "continuationItemRenderer" in sec:
                    tok = (
                        (sec["continuationItemRenderer"].get("continuationEndpoint") or {})
                        .get("continuationCommand", {})
                        .get("token")
                    )
                    if tok:
                        candidate_tok = str(tok)
            next_tok = candidate_tok if (candidate_tok and added > 0 and candidate_tok != next_tok) else None

        if page_size > 0:
            out = items[:page_size]
            leftover = items[page_size:]
            has_more = bool(leftover or next_tok)
            if has_more:
                self._search_state[(query, f"{search_type}:{sp}", start + len(out))] = (leftover, next_tok)
            return out, has_more
        return items, False

    def search_paged(
        self,
        query: str,
        search_type: str = "video",
        start: int = 1,
        limit: int | None = None,
        search_filters: dict[str, str] | None = None,
    ) -> tuple[list[VideoItem], bool]:
        page_size = self._resolve_page_limit(limit)
        q = query.strip()
        if not q:
            return [], False

        if re.match(r"^https?://", q, re.IGNORECASE):
            return self.fetch_url_items_paged(q, start=start, limit=page_size)

        if search_type == "podcast":
            try:
                it_items, it_more = self._search_ytm_paged(q, "podcast", start=start, page_size=page_size)
                if it_items or start > 1:
                    return it_items, it_more
            except Exception:
                pass
            items, has_more = self.fetch_url_items_paged(
                f"https://www.youtube.com/results?search_query={quote_plus(q)}+podcast&sp=EgIQAw%3D%3D",
                start=start,
                limit=page_size if page_size > 0 else 200,
                unlimited_cap=200,
            )
            for it in items:
                it.item_type = "playlist"
            return items, has_more

        if search_type in ("video", "shorts", "channel", "playlist", "live"):
            try:
                it_items, it_more = self._search_innertube_paged(
                    q, search_type, start=start, page_size=page_size, search_filters=search_filters
                )
                if it_items or start > 1:
                    return it_items, it_more
            except Exception:
                pass

        if search_type == "shorts":
            items, has_more = self.fetch_url_items_paged(
                f"https://www.youtube.com/results?search_query={quote_plus(q)}&sp=EgIQCQ%3D%3D",
                start=start,
                limit=page_size if page_size > 0 else 200,
                unlimited_cap=200,
            )
            for it in items:
                it.item_type = "video"
                if not it.duration_str:
                    it.duration_str = "Shorts"
            return items, has_more

        if search_type == "channel":
            items, has_more = self.fetch_url_items_paged(
                f"https://www.youtube.com/results?search_query={quote_plus(q)}&sp=EgIQAg%3D%3D",
                start=start,
                limit=page_size if page_size > 0 else 200,
                unlimited_cap=200,
            )
            for it in items:
                it.item_type = "channel"
                if not it.channel:
                    it.channel = it.title
                if not it.channel_url:
                    it.channel_url = it.url
            return items, has_more

        if search_type == "playlist":
            items, has_more = self.fetch_url_items_paged(
                f"https://www.youtube.com/results?search_query={quote_plus(q)}&sp=EgIQAw%3D%3D",
                start=start,
                limit=page_size if page_size > 0 else 200,
                unlimited_cap=200,
            )
            for it in items:
                it.item_type = "playlist"
            return items, has_more

        if search_type == "live":
            items, has_more = self.fetch_url_items_paged(
                f"https://www.youtube.com/results?search_query={quote_plus(q)}&sp=EgJAAQ%3D%3D",
                start=start,
                limit=page_size if page_size > 0 else 200,
                unlimited_cap=200,
            )
            for it in items:
                it.item_type = "video"
                if not it.duration_str:
                    it.duration_str = "LIVE"
            return items, has_more

        opts = self._build_base_opts()
        opts["extract_flat"] = "in_playlist"
        opts["skip_download"] = True
        start_idx = max(1, start)
        if page_size > 0:
            ask_total = start_idx + page_size
            opts["playliststart"] = start_idx
            opts["playlistend"] = ask_total
            search_spec = f"ytsearch{ask_total}:{q}"
        else:
            opts["playliststart"] = start_idx
            search_spec = f"ytsearch500:{q}"

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(search_spec, download=False)

        entries = list((info or {}).get("entries") or [])
        results: list[VideoItem] = []
        for entry in entries:
            item = self._entry_to_item(entry)
            if item:
                results.append(item)

        if page_size > 0:
            has_more = len(results) > page_size
            return results[:page_size], has_more
        return results, False

    def search(self, query: str, limit: int | None = None, search_type: str = "video") -> list[VideoItem]:
        items, _more = self.search_paged(query, search_type=search_type, start=1, limit=limit)
        return items

    def fetch_url_items_paged(
        self,
        url: str,
        start: int = 1,
        limit: int | None = None,
        unlimited_cap: int = 0,
    ) -> tuple[list[VideoItem], bool]:
        m_ytm = re.match(r"^https?://music\.youtube\.com/browse/([A-Za-z0-9_-]+)", url.strip())
        if m_ytm:
            return self.fetch_ytm_browse_paged(m_ytm.group(1), start=start, limit=limit)

        page_size = self._resolve_page_limit(limit)
        opts = self._build_base_opts()
        opts["extract_flat"] = "in_playlist"
        opts["skip_download"] = True
        start_idx = max(1, start)
        opts["playliststart"] = start_idx
        if page_size > 0:
            opts["playlistend"] = start_idx + page_size
        elif unlimited_cap > 0:
            opts["playlistend"] = start_idx + unlimited_cap - 1

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if not info:
            return [], False

        entries = info.get("entries")
        if entries is not None:
            items: list[VideoItem] = []
            default_channel = str(info.get("channel") or info.get("uploader") or info.get("title") or "")
            default_cid = str(info.get("channel_id") or info.get("uploader_id") or "")
            default_curl = str(info.get("channel_url") or info.get("uploader_url") or "")
            for entry in entries:
                item = self._entry_to_item(entry)
                if item:
                    if not item.channel:
                        item.channel = default_channel
                    if not item.channel_id:
                        item.channel_id = default_cid
                    if not item.channel_url:
                        item.channel_url = default_curl
                    items.append(item)
            if page_size > 0:
                has_more = len(items) > page_size
                return items[:page_size], has_more
            return items, False

        single = self._entry_to_item(info)
        return ([single] if single else []), False

    def fetch_url_items(self, url: str, limit: int = 50) -> list[VideoItem]:
        items, _more = self.fetch_url_items_paged(url, start=1, limit=limit)
        return items

    @staticmethod
    def _normalize_channel_tab_url(channel_url_or_id: str, tab: str) -> str:
        url = channel_url_or_id.strip()
        if url.startswith("UC") and "://" not in url:
            return f"https://www.youtube.com/channel/{url}/{tab}"
        if "youtube.com/" in url:
            base = re.sub(r"/(videos|shorts|streams|podcasts|playlists)/?$", "", url.rstrip("/"))
            return f"{base}/{tab}"
        return url

    def fetch_channel_videos_paged(
        self,
        channel_url_or_id: str,
        start: int = 1,
        limit: int | None = None,
    ) -> tuple[list[VideoItem], bool]:
        url = self._normalize_channel_tab_url(channel_url_or_id, "videos")
        return self.fetch_url_items_paged(url, start=start, limit=limit)

    def fetch_channel_videos(self, channel_url_or_id: str, limit: int = 30) -> list[VideoItem]:
        items, _more = self.fetch_channel_videos_paged(channel_url_or_id, start=1, limit=limit)
        return items

    def fetch_channel_streams_paged(
        self,
        channel_url_or_id: str,
        start: int = 1,
        limit: int | None = None,
    ) -> tuple[list[VideoItem], bool]:
        url = self._normalize_channel_tab_url(channel_url_or_id, "streams")
        items, has_more = self.fetch_url_items_paged(url, start=start, limit=limit)
        for it in items:
            it.item_type = "video"
            if not it.duration_str:
                it.duration_str = "LIVE"
        return items, has_more

    def fetch_channel_shorts_paged(
        self,
        channel_url_or_id: str,
        start: int = 1,
        limit: int | None = None,
    ) -> tuple[list[VideoItem], bool]:
        url = self._normalize_channel_tab_url(channel_url_or_id, "shorts")
        items, has_more = self.fetch_url_items_paged(url, start=start, limit=limit)
        for it in items:
            it.item_type = "video"
        return items, has_more

    def fetch_channel_podcasts_paged(
        self,
        channel_url_or_id: str,
        start: int = 1,
        limit: int | None = None,
    ) -> tuple[list[VideoItem], bool]:
        url = self._normalize_channel_tab_url(channel_url_or_id, "podcasts")
        try:
            items, has_more = self.fetch_url_items_paged(url, start=start, limit=limit)
        except Exception as exc:
            if "does not have a podcasts tab" in str(exc).lower():
                return [], False
            raise
        for it in items:
            if "playlist?list=" in it.url or not it.duration_str:
                it.item_type = "playlist"
        return items, has_more

    def fetch_channel_playlists_paged(
        self,
        channel_url_or_id: str,
        start: int = 1,
        limit: int | None = None,
    ) -> tuple[list[VideoItem], bool]:
        url = self._normalize_channel_tab_url(channel_url_or_id, "playlists")
        items, has_more = self.fetch_url_items_paged(url, start=start, limit=limit)
        for it in items:
            if "playlist?list=" in it.url or not it.duration_str:
                it.item_type = "playlist"
        return items, has_more

    def fetch_channel_playlists(self, channel_url_or_id: str, limit: int = 40) -> list[VideoItem]:
        items, _more = self.fetch_channel_playlists_paged(channel_url_or_id, start=1, limit=limit)
        return items

    def _resolve_channel_id(self, channel_url_or_id: str) -> str:
        s = (channel_url_or_id or "").strip()
        m_uc = re.search(r"(UC[A-Za-z0-9_-]{20,})", s)
        if m_uc:
            return m_uc.group(1)
        url = s if s.startswith("http") else f"https://www.youtube.com/{s.lstrip('/')}"
        try:
            r = self._http.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
            if r.ok:
                m = re.search(r'"browseId":"(UC[A-Za-z0-9_-]{20,})"', r.text) or re.search(r'"channelId":"(UC[A-Za-z0-9_-]{20,})"', r.text)
                if m:
                    return m.group(1)
        except Exception:
            pass
        return ""

    def search_channel_paged(
        self,
        channel_url_or_id: str,
        query: str,
        start: int = 1,
        limit: int | None = None,
    ) -> tuple[list[VideoItem], bool]:
        """Search videos inside a specific YouTube channel via InnerTube browse."""
        from app.innertube_client import _extract_videos_from_browse, _iter_dicts

        q = (query or "").strip()
        if not q:
            return [], False
        cid = self._resolve_channel_id(channel_url_or_id)
        if not cid:
            return [], False
        page_size = self._resolve_page_limit(limit)
        target_count = page_size if page_size > 0 else 100
        key = (cid, f"ch_search:{q}", start)
        items: list[VideoItem] = []
        next_tok: str | None = None
        if start > 1 and key in self._search_state:
            buffered, next_tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False

        seen_ids = {it.video_id for it in items if it.video_id}
        first_call = (start == 1 and not items)
        ctx = {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en", "gl": "US"}}

        while len(items) < target_count and (first_call or next_tok):
            if first_call:
                first_call = False
                payload: dict[str, Any] = {
                    "context": ctx,
                    "browseId": cid,
                    "params": "EgZzZWFyY2jyBgQKAloA",
                    "query": q,
                }
            else:
                payload = {"context": ctx, "continuation": str(next_tok)}
            resp = self._http.post("https://www.youtube.com/youtubei/v1/browse", json=payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            batch = _extract_videos_from_browse(data, limit=target_count * 2)
            added = 0
            for it in batch:
                if it.video_id and it.video_id not in seen_ids:
                    seen_ids.add(it.video_id)
                    items.append(it)
                    added += 1
            cand: str | None = None
            for d in _iter_dicts(data):
                cir = d.get("continuationItemRenderer")
                if isinstance(cir, dict):
                    t = ((cir.get("continuationEndpoint") or {}).get("continuationCommand") or {}).get("token")
                    if t:
                        cand = str(t)
                        break
            next_tok = cand if (cand and added > 0 and cand != next_tok) else None

        if page_size > 0:
            out = items[:page_size]
            leftover = items[page_size:]
            has_more = bool(leftover or next_tok)
            if has_more:
                self._search_state[(cid, f"ch_search:{q}", start + len(out))] = (leftover, next_tok)
            return out, has_more
        return items, False

    def fetch_shorts_feed_paged(
        self,
        start: int = 1,
        limit: int | None = None,
        auth_client: Any | None = None,
    ) -> tuple[list[VideoItem], bool]:
        """Fetch infinite YouTube Shorts feed using reel_watch_sequence (personalized when signed in)."""
        from concurrent.futures import ThreadPoolExecutor

        page_size = self._resolve_page_limit(limit)
        target_count = page_size if page_size > 0 else 24
        # Keep each page crisp (Shorts batches load ~8-16 items fast)
        target_count = min(target_count, 24) if page_size > 0 else 24
        key = ("FEshorts", "shorts_feed", start)
        items: list[VideoItem] = []
        next_tok: str | None = None
        if start > 1 and key in self._search_state:
            buffered, next_tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False

        hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        cookie_hdr = str(getattr(auth_client, "cookie_header", "") or "") if auth_client else ""
        if cookie_hdr:
            hdr["Cookie"] = cookie_hdr
        ctx = {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en", "gl": "US"}}

        seen_ids = {it.video_id for it in items if it.video_id}
        first_call = (start == 1 and not items)

        while len(items) < target_count and (first_call or next_tok):
            if first_call:
                first_call = False
                if auth_client is not None and getattr(auth_client, "is_valid", lambda: False)():
                    r_home = self._http.get("https://www.youtube.com/shorts", headers=hdr, timeout=12)
                    m_init = re.search(r"var ytInitialData = (\{.*?\});</script>", r_home.text)
                    init_d = json.loads(m_init.group(1)) if m_init else {}
                    next_tok = str(init_d.get("sequenceContinuation") or "") or None
                    if not next_tok:
                        break
                    data = auth_client._post("reel/reel_watch_sequence", {"continuation": next_tok})
                else:
                    r_home = self._http.get("https://www.youtube.com/shorts", headers=hdr, timeout=12)
                    r_home.raise_for_status()
                    m_init = re.search(r"var ytInitialData = (\{.*?\});</script>", r_home.text)
                    init_d = json.loads(m_init.group(1)) if m_init else {}
                    next_tok = str(init_d.get("sequenceContinuation") or "") or None
                    if not next_tok:
                        break
                    resp = self._http.post(
                        "https://www.youtube.com/youtubei/v1/reel/reel_watch_sequence",
                        json={"context": ctx, "continuation": next_tok},
                        headers=hdr,
                        timeout=12,
                    )
                    resp.raise_for_status()
                    data = resp.json()
            else:
                if auth_client is not None and getattr(auth_client, "is_valid", lambda: False)():
                    data = auth_client._post("reel/reel_watch_sequence", {"continuation": str(next_tok)})
                else:
                    resp = self._http.post(
                        "https://www.youtube.com/youtubei/v1/reel/reel_watch_sequence",
                        json={"context": ctx, "continuation": str(next_tok)},
                        headers=hdr,
                        timeout=12,
                    )
                    resp.raise_for_status()
                    data = resp.json()

            raw_entries = data.get("entries") or []
            new_vids: list[str] = []
            for ent in raw_entries:
                rwe = ((ent.get("command") or {}).get("reelWatchEndpoint") or {})
                vid = str(rwe.get("videoId") or "")
                if vid and vid not in seen_ids:
                    seen_ids.add(vid)
                    new_vids.append(vid)

            def _fetch_short_meta(vid: str) -> VideoItem:
                title = f"Short ({vid})"
                channel = ""
                try:
                    ro = self._http.get(
                        f"https://www.youtube.com/oembed?url=https://www.youtube.com/shorts/{vid}&format=json",
                        headers=hdr,
                        timeout=6,
                    )
                    if ro.ok:
                        od = ro.json()
                        title = str(od.get("title") or title)
                        channel = str(od.get("author_name") or "")
                except Exception:
                    pass
                return VideoItem(
                    video_id=vid,
                    title=title,
                    url=f"https://www.youtube.com/shorts/{vid}",
                    channel=channel,
                    duration_str="Shorts",
                    item_type="video",
                )

            if new_vids:
                with ThreadPoolExecutor(max_workers=min(8, len(new_vids))) as ex:
                    items.extend(list(ex.map(_fetch_short_meta, new_vids)))

            cand = (
                ((data.get("continuationEndpoint") or {}).get("continuationCommand") or {}).get("token")
                or data.get("sequenceContinuation")
            )
            next_tok = str(cand) if (cand and new_vids and str(cand) != next_tok) else None

        if page_size > 0 and len(items) > target_count:
            out = items[:target_count]
            leftover = items[target_count:]
            self._search_state[("FEshorts", "shorts_feed", start + len(out))] = (leftover, next_tok)
            return out, True
        if next_tok:
            self._search_state[("FEshorts", "shorts_feed", start + len(items))] = ([], next_tok)
        return items, bool(next_tok)

    def fetch_related_videos_paged(
        self,
        video_url_or_id: str,
        start: int = 1,
        limit: int | None = None,
        auth_client: Any | None = None,
    ) -> tuple[list[VideoItem], bool]:
        """Fetch related / suggested next videos for a video via InnerTube 'next'."""
        from app.innertube_client import _extract_videos_from_browse, _iter_dicts

        vid = extract_video_id(video_url_or_id)
        if not vid:
            return [], False
        page_size = self._resolve_page_limit(limit)
        target_count = page_size if page_size > 0 else 50
        key = (vid, "related", start)
        items: list[VideoItem] = []
        next_tok: str | None = None
        if start > 1 and key in self._search_state:
            buffered, next_tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False

        hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        ctx = {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en", "gl": "US"}}
        seen_ids = {it.video_id for it in items if it.video_id}
        first_call = (start == 1 and not items)

        while len(items) < target_count and (first_call or next_tok):
            if first_call:
                first_call = False
                if auth_client is not None and getattr(auth_client, "is_valid", lambda: False)():
                    data = auth_client._post("next", {"videoId": vid})
                else:
                    r = self._http.post(
                        "https://www.youtube.com/youtubei/v1/next",
                        json={"context": ctx, "videoId": vid},
                        headers=hdr,
                        timeout=12,
                    )
                    r.raise_for_status()
                    data = r.json()
            else:
                if auth_client is not None and getattr(auth_client, "is_valid", lambda: False)():
                    data = auth_client._post("next", {"continuation": str(next_tok)})
                else:
                    r = self._http.post(
                        "https://www.youtube.com/youtubei/v1/next",
                        json={"context": ctx, "continuation": str(next_tok)},
                        headers=hdr,
                        timeout=12,
                    )
                    r.raise_for_status()
                    data = r.json()

            batch = _extract_videos_from_browse(data, limit=target_count * 2)
            added = 0
            for it in batch:
                if it.video_id and it.video_id not in seen_ids and it.video_id != vid:
                    seen_ids.add(it.video_id)
                    items.append(it)
                    added += 1

            cand: str | None = None
            # Only use continuations inside twoColumnWatchNextResults secondaryResults (avoid picking comments token!)
            sec_results = (
                ((data.get("contents") or {}).get("twoColumnWatchNextResults") or {}).get("secondaryResults")
                or data.get("onResponseReceivedEndpoints")
                or {}
            )
            for node in _iter_dicts(sec_results):
                cir = node.get("continuationItemRenderer")
                if isinstance(cir, dict):
                    t = ((cir.get("continuationEndpoint") or {}).get("continuationCommand") or {}).get("token")
                    if t:
                        cand = str(t)
                        break
            next_tok = cand if (cand and added > 0 and cand != next_tok) else None

        if page_size > 0:
            out = items[:page_size]
            leftover = items[page_size:]
            has_more = bool(leftover or next_tok)
            if has_more:
                self._search_state[(vid, "related", start + len(out))] = (leftover, next_tok)
            return out, has_more
        return items, False

    def fetch_live_feed_paged(
        self,
        start: int = 1,
        limit: int | None = None,
        auth_client: Any | None = None,
    ) -> tuple[list[VideoItem], bool]:
        """Fetch active YouTube Live streams from youtube.com/live."""
        from app.innertube_client import _extract_videos_from_browse

        page_size = self._resolve_page_limit(limit)
        target_count = page_size if page_size > 0 else 50
        key = ("live", "live_feed", start)
        items: list[VideoItem] = []
        if start > 1 and key in self._search_state:
            buffered, _tok = self._search_state.pop(key)
            items.extend(buffered)
        elif start > 1:
            return [], False
        else:
            hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            cookie_hdr = str(getattr(auth_client, "cookie_header", "") or "") if auth_client else ""
            if cookie_hdr:
                hdr["Cookie"] = cookie_hdr
            r = self._http.get("https://www.youtube.com/live", headers=hdr, timeout=15)
            r.raise_for_status()
            m_init = re.search(r"var ytInitialData = (\{.*?\});</script>", r.text)
            init_d = json.loads(m_init.group(1)) if m_init else {}
            extracted = _extract_videos_from_browse(init_d, limit=max(80, target_count * 2))
            seen: set[str] = set()
            for it in extracted:
                if it.item_type != "video" or not it.video_id or it.video_id in seen:
                    continue
                seen.add(it.video_id)
                if not it.duration_str:
                    it.duration_str = "LIVE"
                items.append(it)

        if page_size > 0:
            out = items[:page_size]
            leftover = items[page_size:]
            has_more = bool(leftover)
            if has_more:
                self._search_state[("live", "live_feed", start + len(out))] = (leftover, None)
            return out, has_more
        return items, False

    def get_video_details(self, url: str) -> VideoDetails:
        opts = self._build_base_opts()
        opts["skip_download"] = True
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if not info:
            raise RuntimeError("Could not extract video details.")

        vid = str(info.get("id") or extract_video_id(url))
        return VideoDetails(
            video_id=vid,
            title=str(info.get("title") or ""),
            channel=str(info.get("channel") or info.get("uploader") or ""),
            channel_url=str(info.get("channel_url") or info.get("uploader_url") or ""),
            upload_date=format_upload_date(info.get("upload_date")),
            view_count=info.get("view_count"),
            like_count=info.get("like_count"),
            duration_str=str(info.get("duration_string") or format_duration(info.get("duration"))),
            description=str(info.get("description") or ""),
            webpage_url=str(info.get("webpage_url") or url),
            chapters=list(info.get("chapters") or []),
        )

    def get_video_comments(
        self,
        url: str,
        limit: int | None = None,
        sort_mode: str = "top",
        auth_client: Any | None = None,
    ) -> list[CommentItem]:
        items, _next_tok = self.get_video_comments_paged(
            url, limit=limit, continuation=None, sort_mode=sort_mode, auth_client=auth_client
        )
        return items

    def get_video_comments_paged(
        self,
        url: str,
        limit: int | None = None,
        continuation: str | None = None,
        sort_mode: str = "top",
        auth_client: Any | None = None,
    ) -> tuple[list[CommentItem], str | None]:
        """Fetch a page of top-level comments via InnerTube continuation, falling back to yt-dlp."""
        page_limit = limit or int(self.config.get("comments_limit", default=40) or 40)
        vid = extract_video_id(url)
        if vid or continuation:
            try:
                return self._fetch_comments_innertube(
                    vid,
                    page_limit,
                    continuation,
                    sort_mode=sort_mode,
                    auth_client=auth_client,
                )
            except Exception:
                if continuation is not None:
                    raise

        # Fallback via yt-dlp on first page if InnerTube unavailable
        opts = self._build_base_opts()
        opts["skip_download"] = True
        opts["getcomments"] = True
        opts["extractor_args"] = {
            "youtube": {
                "max_comments": [f"{page_limit},all,0,0"],
                "comment_sort": ["new" if sort_mode == "newest" else "top"],
            }
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if not info:
            return [], None

        raw_comments = info.get("comments") or []
        comments: list[CommentItem] = []
        for c in raw_comments[:page_limit]:
            likes = c.get("like_count")
            comments.append(
                CommentItem(
                    author=str(c.get("author") or "User"),
                    text=str(c.get("text") or ""),
                    likes=str(likes if likes is not None else 0),
                    time_text=str(c.get("_time_text") or ""),
                    is_pinned=bool(c.get("is_pinned", False)),
                )
            )
        return comments, None

    def _fetch_comments_innertube(
        self,
        video_id: str,
        limit: int,
        continuation: str | None,
        sort_mode: str = "top",
        auth_client: Any | None = None,
    ) -> tuple[list[CommentItem], str | None]:
        import json
        import requests
        from app.innertube_client import _iter_dicts

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        ctx = {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20250101.00.00",
                "hl": "en",
                "gl": "US",
            }
        }

        def _post_next(payload: dict[str, Any]) -> dict[str, Any]:
            if auth_client is not None and getattr(auth_client, "is_valid", lambda: False)():
                return auth_client._post("next", payload)
            r = requests.post(
                "https://www.youtube.com/youtubei/v1/next",
                json={"context": ctx, **payload},
                headers=headers,
                timeout=12,
            )
            r.raise_for_status()
            return r.json()

        token = continuation
        if not token:
            d0 = _post_next({"videoId": video_id})
            comments_panel: dict[str, Any] | None = None
            for panel in d0.get("engagementPanels") or []:
                ep = panel.get("engagementPanelSectionListRenderer") or {}
                if ep.get("panelIdentifier") == "engagement-panel-comments-section":
                    comments_panel = ep
                    break

            def _pick_sort_token(container: dict[str, Any]) -> str:
                for node in _iter_dicts(container):
                    sf = node.get("sortFilterSubMenuRenderer")
                    if isinstance(sf, dict):
                        sub_items = sf.get("subMenuItems") or []
                        picked = ""
                        for sm in sub_items:
                            t_lbl = str(sm.get("title") or "").lower()
                            if sort_mode == "newest" and ("new" in t_lbl or "нов" in t_lbl or "yeni" in t_lbl):
                                picked = str(((sm.get("serviceEndpoint") or {}).get("continuationCommand") or {}).get("token") or "")
                                break
                            if sort_mode != "newest" and sm.get("selected"):
                                picked = str(((sm.get("serviceEndpoint") or {}).get("continuationCommand") or {}).get("token") or "")
                                break
                        if not picked and sort_mode == "newest" and len(sub_items) >= 2:
                            picked = str(((sub_items[1].get("serviceEndpoint") or {}).get("continuationCommand") or {}).get("token") or "")
                        if picked:
                            return picked
                return ""

            picked_from_panel = ""
            if comments_panel:
                picked_from_panel = _pick_sort_token(comments_panel)
                if picked_from_panel:
                    token = picked_from_panel
                else:
                    panel_toks = re.findall(r'"token"\s*:\s*"([^"]+)"', json.dumps(comments_panel))
                    if panel_toks:
                        token = panel_toks[0]

            if not token:
                for node in _iter_dicts(d0):
                    if node.get("sectionIdentifier") == "comment-item-section" or node.get("targetId") == "comments-section":
                        sec_toks = re.findall(r'"token"\s*:\s*"([^"]+)"', json.dumps(node))
                        if sec_toks:
                            token = sec_toks[0]
                            break

            if not token:
                all_toks = re.findall(r'"token"\s*:\s*"([^"]+)"', json.dumps(d0))
                non_chat = [t for t in all_toks if not t.startswith("kta-")]
                picked_list = non_chat or all_toks
                if not picked_list:
                    return [], None
                token = picked_list[0]

            if sort_mode == "newest" and not picked_from_panel:
                d_head = _post_next({"continuation": token})
                picked = _pick_sort_token(d_head)
                if picked:
                    token = picked

        collected: list[CommentItem] = []
        seen_ids: set[str] = set()
        next_tok: str | None = token

        while next_tok and len(collected) < limit:
            data = _post_next({"continuation": next_tok})

            # Map commentId -> (reply_token, reply_count, toolbar_surface_key) from commentThreadRenderer / commentViewModel
            reply_meta: dict[str, tuple[str, str]] = {}
            surface_key_by_cid: dict[str, str] = {}
            for ep in data.get("onResponseReceivedEndpoints") or []:
                cont_items = (
                    (ep.get("reloadContinuationItemsCommand") or ep.get("appendContinuationItemsAction") or {})
                ).get("continuationItems") or []
                for it in cont_items:
                    # Also handle direct commentViewModel in replies endpoint
                    cvm_direct = it.get("commentViewModel") or ((it.get("commentThreadRenderer") or {}).get("commentViewModel") or {}).get("commentViewModel") or {}
                    if isinstance(cvm_direct, dict):
                        c_id0 = str(cvm_direct.get("commentId") or "")
                        skey = str(cvm_direct.get("toolbarSurfaceKey") or "")
                        if c_id0 and skey:
                            surface_key_by_cid[c_id0] = skey

                    ctr = it.get("commentThreadRenderer")
                    if not isinstance(ctr, dict):
                        continue
                    cvm = (ctr.get("commentViewModel") or {}).get("commentViewModel") or {}
                    c_id = str(cvm.get("commentId") or "")
                    skey = str(cvm.get("toolbarSurfaceKey") or "")
                    if c_id and skey:
                        surface_key_by_cid[c_id] = skey
                    crr = (ctr.get("replies") or {}).get("commentRepliesRenderer") or {}
                    rep_toks = re.findall(r'"token"\s*:\s*"([^"]+)"', json.dumps(crr))
                    rep_cnt = str(
                        ((crr.get("viewReplies") or {}).get("buttonRenderer") or {}).get("text", {}).get("simpleText")
                        or ((ctr.get("renderingPriority") and "") or "")
                    )
                    if not rep_cnt and rep_toks:
                        runs = ((crr.get("viewReplies") or {}).get("buttonRenderer") or {}).get("text", {}).get("runs") or []
                        rep_cnt = "".join(str(r.get("text") or "") for r in runs)
                    if c_id and rep_toks:
                        reply_meta[c_id] = (rep_toks[0], rep_cnt)

            fw = (data.get("frameworkUpdates") or {}).get("entityBatchUpdate") or {}
            mutations = fw.get("mutations") or []

            # Pre-index toolbar state & toolbar surface mutations (signed-in action tokens!)
            toolbar_states: dict[str, dict[str, Any]] = {}
            toolbar_surfaces: dict[str, dict[str, Any]] = {}
            for m in mutations:
                payload = m.get("payload") or {}
                if "engagementToolbarStateEntityPayload" in payload:
                    st = payload["engagementToolbarStateEntityPayload"]
                    k = str(st.get("key") or m.get("entityKey") or "")
                    if k:
                        toolbar_states[k] = st
                elif "engagementToolbarSurfaceEntityPayload" in payload:
                    sf_p = payload["engagementToolbarSurfaceEntityPayload"]
                    k = str(sf_p.get("key") or m.get("entityKey") or "")
                    if k:
                        toolbar_surfaces[k] = sf_p

            added_this_page = 0
            for m in mutations:
                payload = m.get("payload") or {}
                ce = payload.get("commentEntityPayload")
                if not ce:
                    continue
                props = ce.get("properties") or {}
                cid = str(props.get("commentId") or m.get("entityKey") or "")
                if cid and cid in seen_ids:
                    continue
                if cid:
                    seen_ids.add(cid)
                author = ce.get("author") or {}
                toolbar = ce.get("toolbar") or {}
                text = str((props.get("content") or {}).get("content") or "")
                if not text:
                    continue
                rep_tok, rep_cnt = reply_meta.get(cid, ("", str(toolbar.get("replyCount") or "")))

                # Resolve like/unlike/dislike action tokens & replyParams if authenticated
                tstate = toolbar_states.get(str(props.get("toolbarStateKey") or ""), {})
                like_state = str(tstate.get("likeState") or "").upper()
                is_liked = "LIKE" in like_state and "DISLIKE" not in like_state and "INDIFFERENT" not in like_state
                is_disliked = "DISLIKE" in like_state

                tsurf = toolbar_surfaces.get(surface_key_by_cid.get(cid, ""), {})
                like_act = str(
                    (((tsurf.get("likeCommand") or {}).get("innertubeCommand") or {}).get("performCommentActionEndpoint") or {}).get("action")
                    or ""
                )
                unlike_act = str(
                    (((tsurf.get("unlikeCommand") or {}).get("innertubeCommand") or {}).get("performCommentActionEndpoint") or {}).get("action")
                    or ""
                )
                dislike_act = str(
                    (((tsurf.get("dislikeCommand") or {}).get("innertubeCommand") or {}).get("performCommentActionEndpoint") or {}).get("action")
                    or ""
                )
                undislike_act = str(
                    (((tsurf.get("undislikeCommand") or {}).get("innertubeCommand") or {}).get("performCommentActionEndpoint") or {}).get("action")
                    or ""
                )
                reply_params = ""
                rep_dlg = (
                    (((tsurf.get("replyCommand") or {}).get("innertubeCommand") or {}).get("createCommentReplyDialogEndpoint") or {}).get("dialog")
                    or {}
                )
                if isinstance(rep_dlg, dict) and rep_dlg:
                    for subn in _iter_dicts(rep_dlg):
                        crp = (subn.get("createCommentReplyEndpoint") or {}).get("createReplyParams")
                        if isinstance(crp, str) and crp:
                            reply_params = crp
                            break

                collected.append(
                    CommentItem(
                        author=str(author.get("displayName") or "User"),
                        text=text,
                        likes=str(toolbar.get("likeCountLiked") if is_liked else (toolbar.get("likeCountNotliked") or "0")),
                        time_text=str(props.get("publishedTime") or ""),
                        is_pinned=False,
                        reply_token=rep_tok,
                        reply_count=rep_cnt,
                        comment_id=cid,
                        like_action=like_act,
                        unlike_action=unlike_act,
                        dislike_action=dislike_act,
                        undislike_action=undislike_act,
                        reply_params=reply_params,
                        is_liked=is_liked,
                        is_disliked=is_disliked,
                    )
                )
                added_this_page += 1

            # Extract top-level section continuation token from endpoints
            candidate_next: str | None = None
            for ep in data.get("onResponseReceivedEndpoints") or []:
                cont_items = (
                    (ep.get("reloadContinuationItemsCommand") or ep.get("appendContinuationItemsAction") or {})
                ).get("continuationItems") or []
                for it in cont_items:
                    cir = it.get("continuationItemRenderer")
                    if cir:
                        t = ((cir.get("continuationEndpoint") or {}).get("continuationCommand") or {}).get("token")
                        if t:
                            candidate_next = str(t)
            next_tok = candidate_next if (candidate_next and added_this_page > 0 and candidate_next != next_tok) else None

        return collected, next_tok

    def get_comment_replies_paged(
        self,
        reply_token: str,
        limit: int = 30,
        auth_client: Any | None = None,
    ) -> tuple[list[CommentItem], str | None]:
        """Fetch replies to a comment thread via its continuation token."""
        return self._fetch_comments_innertube("", limit=limit, continuation=reply_token, auth_client=auth_client)

    def get_subtitles_list(self, url: str) -> list[dict[str, Any]]:
        """List manual subtitles and auto-generated captions for a video."""
        opts = self._build_base_opts()
        opts["skip_download"] = True
        info = self._extract_info_fast_then_full(url, opts)
        tracks: list[dict[str, Any]] = []
        for is_auto, src_key in ((False, "subtitles"), (True, "automatic_captions")):
            mapping = info.get(src_key) or {}
            if not isinstance(mapping, dict):
                continue
            for lang, fmt_list in mapping.items():
                if not isinstance(fmt_list, list) or not fmt_list:
                    continue
                chosen = next(
                    (f for f in fmt_list if f.get("ext") in ("vtt", "srt") and f.get("url")),
                    next((f for f in fmt_list if f.get("url")), None),
                )
                if not chosen:
                    continue
                name = str(chosen.get("name") or lang)
                tracks.append(
                    {
                        "lang": str(lang),
                        "label": name,
                        "is_auto": is_auto,
                        "ext": str(chosen.get("ext") or "vtt"),
                        "url": str(chosen.get("url") or ""),
                    }
                )
        tracks.sort(key=lambda t: (1 if t["is_auto"] else 0, t["lang"].lower()))
        return tracks

    def fetch_subtitle_lines(self, sub_url: str, ext: str = "vtt") -> list[tuple[str, str]]:
        """Download and parse VTT/SRT/JSON3 subtitles into deduplicated (time_str, text) rows."""
        import html
        import requests

        resp = requests.get(sub_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        resp.raise_for_status()
        raw = resp.text

        rows: list[tuple[str, str]] = []
        last_line = ""

        if ext == "json3" or raw.lstrip().startswith("{"):
            import json
            data = json.loads(raw)
            for ev in data.get("events") or []:
                segs = ev.get("segs") or []
                txt = "".join(str(s.get("utf8") or "") for s in segs).strip()
                txt = re.sub(r"\s+", " ", html.unescape(txt))
                if not txt or txt == last_line:
                    continue
                last_line = txt
                ms = int(ev.get("tStartMs") or 0)
                ts = format_duration(ms // 1000) or "0:00"
                rows.append((ts, txt))
            return rows

        cur_time = "0:00"
        buf: list[str] = []

        def _flush() -> None:
            nonlocal last_line
            if not buf:
                return
            joined = re.sub(r"<[^>]+>", "", " ".join(buf))
            joined = re.sub(r"\s+", " ", html.unescape(joined)).strip()
            buf.clear()
            if joined and joined != last_line:
                last_line = joined
                rows.append((cur_time, joined))

        for raw_line in raw.splitlines():
            line = raw_line.strip()
            if not line:
                _flush()
                continue
            if line.startswith("WEBVTT") or line.startswith(("Kind:", "Language:", "NOTE")) or re.fullmatch(r"\d+", line):
                continue
            tm = re.match(r"^(?:(\d+):)?(\d{2}):(\d{2})[.,]\d+\s*-->", line)
            if tm:
                _flush()
                h = int(tm.group(1) or 0)
                m = int(tm.group(2))
                s = int(tm.group(3))
                cur_time = f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"
                continue
            buf.append(line)
        _flush()
        return rows

    def _extract_info_fast_then_full(self, url: str, base_opts: dict[str, Any]) -> dict[str, Any]:
        fast_opts = dict(base_opts)
        fast_opts.pop("cookiefile", None)
        fast_opts.pop("remote_components", None)
        fast_opts["js_runtimes"] = {}

        candidates: list[dict[str, Any]] = [fast_opts, base_opts]
        if "cookiefile" in base_opts:
            full_no_ck = dict(base_opts)
            full_no_ck.pop("cookiefile", None)
            candidates.append(full_no_ck)

        last_exc: Exception | None = None
        for attempt_opts in candidates:
            try:
                with yt_dlp.YoutubeDL(attempt_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                if info:
                    return info
            except Exception as exc:
                last_exc = exc
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("No stream information returned.")

    def _audio_selector(self, audio_format_id: str | None = None) -> str:
        if audio_format_id:
            return f"{audio_format_id}/bestaudio"
        pref = str(self.config.get("playback", "audio_track_pref", default="original") or "original").lower()
        if pref == "lang":
            lang = re.sub(r"[^a-zA-Z0-9_-]", "", str(self.config.get("playback", "audio_track_lang", default="") or "").strip())
            if lang:
                return f"bestaudio[language^={lang}]/bestaudio[format_note*=original]/bestaudio"
        if pref == "original":
            return "bestaudio[format_note*=original]/bestaudio"
        return "bestaudio"

    def get_audio_tracks(self, url: str) -> list[dict[str, Any]]:
        """List distinct audio language tracks (Original vs Dubbed/Translated) for a video."""
        opts = self._build_base_opts()
        opts["skip_download"] = True
        info = self._extract_info_fast_then_full(url, opts)
        formats = info.get("formats") or []
        by_lang: dict[str, dict[str, Any]] = {}
        for f in formats:
            if f.get("acodec") in (None, "none") or f.get("vcodec") not in (None, "none"):
                continue
            fid = str(f.get("format_id") or "")
            if not fid:
                continue
            lang = str(f.get("language") or "").strip() or "default"
            note = str(f.get("format_note") or "").strip()
            pref = f.get("language_preference")
            is_orig = bool((isinstance(pref, (int, float)) and pref >= 0) or "original" in note.lower())
            abr = float(f.get("abr") or 0.0)
            score = (1 if is_orig else 0, abr)
            existing = by_lang.get(lang)
            if existing is None or score > existing["_score"]:
                by_lang[lang] = {
                    "format_id": fid,
                    "language": lang,
                    "note": note,
                    "is_original": is_orig,
                    "abr": abr,
                    "_score": score,
                }
        tracks = list(by_lang.values())
        tracks.sort(key=lambda t: (0 if t["is_original"] else 1, t["language"].lower()))
        for t in tracks:
            t.pop("_score", None)
        return tracks

    def resolve_stream_urls(
        self,
        url: str,
        audio_only: bool = False,
        max_height: int | None = None,
        audio_format_id: str | None = None,
    ) -> tuple[str, str | None, dict[str, str], str]:
        """Resolve playable stream URL(s) for mpv.

        Returns: (primary_url, separate_audio_url, http_headers, resolved_title)
        """
        max_height = max_height or int(self.config.get("playback", "max_video_height", default=1080) or 1080)
        full_opts = self._build_base_opts()
        full_opts["skip_download"] = True

        audio_sel = self._audio_selector(audio_format_id)
        if audio_only:
            fmt_selector = f"{audio_sel}/best"
        else:
            fmt_selector = f"bestvideo[height<={max_height}]+{audio_sel}/best[height<={max_height}]/best"
        full_opts["format"] = fmt_selector

        info = self._extract_info_fast_then_full(url, full_opts)

        title = str(info.get("title") or "")
        headers: dict[str, str] = {}
        req_formats = info.get("requested_formats")

        if isinstance(req_formats, list) and len(req_formats) >= 2 and not audio_only:
            video_fmt = req_formats[0]
            audio_fmt = req_formats[1]
            v_url = str(video_fmt.get("url") or "")
            a_url = str(audio_fmt.get("url") or "")
            headers = dict(video_fmt.get("http_headers") or info.get("http_headers") or {})
            if v_url and a_url:
                return v_url, a_url, headers, title

        direct_url = str(info.get("url") or "")
        if not direct_url and isinstance(req_formats, list) and req_formats:
            direct_url = str(req_formats[0].get("url") or "")
            headers = dict(req_formats[0].get("http_headers") or {})
        else:
            headers = dict(info.get("http_headers") or {})

        if not direct_url:
            raise RuntimeError("Could not resolve direct media URL.")

        return direct_url, None, headers, title

    def download_media(
        self,
        url: str,
        mode: str,  # "audio" | "video"
        progress_cb: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
        allow_playlist: bool = False,
        subfolder: str = "",
        filename_prefix: str = "",
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> str:
        dl_cfg = self.config.get("download", default={}) or {}
        folder = resolve_download_folder(str(dl_cfg.get("folder") or "downloads"))
        if subfolder:
            safe_sub = re.sub(r'[<>:"/\\|?*]+', "_", subfolder).strip(". ")[:80]
            if safe_sub:
                folder = folder / safe_sub
        folder.mkdir(parents=True, exist_ok=True)

        opts = self._build_base_opts()
        if bool(dl_cfg.get("skip_downloaded", True)) and start_sec is None and end_sec is None:
            opts["download_archive"] = str(DATA_DIR / "download_archive.txt")
        num_mode = str(dl_cfg.get("playlist_numbering") or "none").lower()
        safe_prefix = re.sub(r'[<>:"/\\|?*]+', "_", filename_prefix) if filename_prefix else ""
        if start_sec is not None or end_sec is not None:
            s_val = float(start_sec or 0.0)
            e_val = float(end_sec) if end_sec is not None else None
            if hasattr(yt_dlp, "utils") and hasattr(yt_dlp.utils, "download_range_func"):
                opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [(s_val, e_val)])
                opts["force_keyframes_at_cuts"] = True
        if allow_playlist:
            pl_tpl = {
                "dot": "%(playlist_index)02d. %(title).150B.%(ext)s",
                "dash": "%(playlist_index)02d - %(title).150B.%(ext)s",
                "bracket": "[%(playlist_index)02d] %(title).150B.%(ext)s",
            }.get(num_mode, "%(title).150B.%(ext)s")
            opts["outtmpl"] = str(folder / "%(playlist_title,channel,uploader).80B" / pl_tpl)
            opts["noplaylist"] = False
            opts["ignoreerrors"] = True
        else:
            opts["outtmpl"] = str(folder / f"{safe_prefix}%(title).150B.%(ext)s")
            opts["noplaylist"] = True

        audio_sel = self._audio_selector()
        if mode == "audio":
            audio_fmt = str(dl_cfg.get("audio_format") or "mp3").lower()
            mp3_bitrate = str(dl_cfg.get("mp3_bitrate") or "192")
            opts["format"] = f"{audio_sel}/best"
            pps: list[dict[str, Any]] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": audio_fmt,
                    "preferredquality": mp3_bitrate,
                }
            ]
            if bool(dl_cfg.get("embed_metadata_thumbnail", False)):
                opts["writethumbnail"] = True
                pps.append({"key": "FFmpegMetadata", "add_metadata": True})
                if audio_fmt in ("mp3", "m4a", "flac", "opus"):
                    pps.append({"key": "EmbedThumbnail"})
            opts["postprocessors"] = pps
        else:
            video_fmt = str(dl_cfg.get("video_format") or "mp4").lower()
            quality = str(dl_cfg.get("video_quality") or "1080").lower()
            if quality == "best":
                opts["format"] = f"bestvideo+{audio_sel}/best"
            else:
                opts["format"] = f"bestvideo[height<={quality}]+{audio_sel}/best[height<={quality}]/best"
            opts["merge_output_format"] = video_fmt
            if bool(dl_cfg.get("download_subtitles", False)):
                raw_langs = str(dl_cfg.get("subtitle_langs") or "ru,en,tr,az")
                langs = [x.strip() for x in raw_langs.split(",") if x.strip()] or ["en"]
                opts["writesubtitles"] = True
                opts["writeautomaticsub"] = True
                opts["subtitlesformat"] = "srt/vtt/best"
                opts["subtitleslangs"] = langs

        final_path = {"value": ""}

        def _hook(d: dict[str, Any]) -> None:
            if cancel_event and cancel_event.is_set():
                raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
            status = d.get("status")
            total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
            downloaded = int(d.get("downloaded_bytes") or 0)
            speed = float(d.get("speed") or 0.0)
            eta = d.get("eta")
            info_dict = d.get("info_dict") or {}
            pl_idx = int(info_dict.get("playlist_index") or 0)
            pl_cnt = int(info_dict.get("n_entries") or info_dict.get("playlist_count") or 0)
            if status == "downloading":
                pct = (downloaded * 100.0 / total) if total > 0 else 0.0
                if progress_cb:
                    progress_cb(
                        {
                            "status": "downloading",
                            "percent": pct,
                            "downloaded_bytes": downloaded,
                            "total_bytes": total,
                            "speed": speed,
                            "eta": int(eta) if eta is not None else None,
                            "item_index": pl_idx,
                            "item_total": pl_cnt,
                        }
                    )
            elif status == "finished":
                if d.get("filename"):
                    final_path["value"] = str(d["filename"])
                if progress_cb:
                    progress_cb(
                        {
                            "status": "converting",
                            "percent": 100.0,
                            "downloaded_bytes": total or downloaded,
                            "total_bytes": total or downloaded,
                            "speed": 0.0,
                            "eta": 0,
                            "item_index": pl_idx,
                            "item_total": pl_cnt,
                        }
                    )

        def _pp_hook(d: dict[str, Any]) -> None:
            if d.get("status") == "finished":
                info = d.get("info_dict") or {}
                if info.get("filepath"):
                    final_path["value"] = str(info["filepath"])

        opts["progress_hooks"] = [_hook]
        opts["postprocessor_hooks"] = [_pp_hook]

        def _run_dl(dl_opts: dict[str, Any]) -> None:
            with yt_dlp.YoutubeDL(dl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not final_path["value"] and info:
                    requested = info.get("requested_downloads")
                    if isinstance(requested, list) and requested:
                        final_path["value"] = str(requested[0].get("filepath") or "")
                    if not final_path["value"]:
                        final_path["value"] = ydl.prepare_filename(info)

        fast_opts = dict(opts)
        fast_opts.pop("cookiefile", None)
        fast_opts.pop("remote_components", None)
        fast_opts["js_runtimes"] = {}

        candidates: list[dict[str, Any]] = [fast_opts, opts]
        if "cookiefile" in opts:
            opts_no_ck = dict(opts)
            opts_no_ck.pop("cookiefile", None)
            candidates.append(opts_no_ck)

        last_exc: Exception | None = None
        for dl_opts in candidates:
            try:
                _run_dl(dl_opts)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if cancel_event and cancel_event.is_set():
                    raise
        if last_exc is not None:
            raise last_exc

        return final_path["value"] or str(folder)

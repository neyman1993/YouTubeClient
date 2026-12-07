from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from app.i18n import i18n
from app.paths import APP_DIR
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


def _check_app_updates_web_fallback(channel: str, timeout: int) -> AppUpdateResult:
    """Fallback updater using github.com web endpoints (not subject to api.github.com 60/hr limit)."""
    import xml.etree.ElementTree as ET

    headers = {"User-Agent": f"YouTubeClient/{APP_VERSION}"}
    tag = ""
    raw_notes = ""

    if channel != "beta":
        try:
            r_lat = requests.get(
                f"https://github.com/{GITHUB_REPO}/releases/latest",
                headers=headers,
                allow_redirects=True,
                timeout=timeout,
            )
            if r_lat.ok and "/releases/tag/" in r_lat.url:
                tag = r_lat.url.rstrip("/").split("/")[-1]
        except Exception:
            tag = ""

    if not tag or channel == "beta":
        r_atom = requests.get(f"https://github.com/{GITHUB_REPO}/releases.atom", headers=headers, timeout=timeout)
        r_atom.raise_for_status()
        root = ET.fromstring(r_atom.text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        candidates: list[str] = []
        for entry in root.findall("a:entry", ns):
            link = entry.find("a:link", ns)
            href = (link.attrib.get("href") if link is not None else "") or ""
            t = href.rstrip("/").split("/")[-1] if "/releases/tag/" in href else ""
            if not t:
                continue
            is_pre = any(x in t.lower() for x in ("beta", "alpha", "rc", "-dev"))
            if channel != "beta" and is_pre:
                continue
            candidates.append(t)
        if candidates:
            tag = max(candidates, key=_parse_ver)

    if not tag:
        return AppUpdateResult(
            current_version=APP_VERSION,
            latest_version=APP_VERSION,
            channel=channel,
            update_available=False,
            release_url=f"https://github.com/{GITHUB_REPO}/releases",
            download_url="",
            notes="",
        )

    latest = tag.lstrip("vV")
    release_url = f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"
    dl_url = ""
    try:
        r_assets = requests.get(
            f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{tag}",
            headers=headers,
            timeout=timeout,
        )
        if r_assets.ok:
            for m in re.finditer(r'href="([^"]+/releases/download/[^"]+)"', r_assets.text):
                href = m.group(1)
                low = href.lower()
                if low.endswith(".zip") or low.endswith(".exe"):
                    dl_url = href if href.startswith("http") else f"https://github.com{href}"
                    break
    except Exception:
        pass
    if not dl_url:
        dl_url = f"https://github.com/{GITHUB_REPO}/releases/download/{tag}/YouTubeClient-windows-x64.zip"

    try:
        r_notes = requests.get(
            f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/RELEASE_NOTES.md",
            headers=headers,
            timeout=min(10, timeout),
        )
        if r_notes.ok:
            raw_notes = r_notes.text
    except Exception:
        raw_notes = ""

    notes = extract_localized_notes(raw_notes)
    return AppUpdateResult(
        current_version=APP_VERSION,
        latest_version=latest,
        channel=channel,
        update_available=_parse_ver(latest) > _parse_ver(APP_VERSION),
        release_url=release_url,
        download_url=dl_url,
        notes=notes,
    )


def check_app_updates(channel: str = "stable", timeout: int = 15) -> AppUpdateResult:
    headers = {"User-Agent": f"YouTubeClient/{APP_VERSION}", "Accept": "application/vnd.github+json"}
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=10"
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        releases = resp.json()
    except requests.HTTPError as exc:
        status = getattr(exc.response, "status_code", 0)
        if status in (403, 429):
            return _check_app_updates_web_fallback(channel=channel, timeout=timeout)
        raise
    except requests.RequestException:
        return _check_app_updates_web_fallback(channel=channel, timeout=timeout)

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


def _find_extracted_app_root(extract_dir: Path) -> Path:
    """Locate the folder containing YouTubeClient.exe inside an unpacked release archive."""
    if (extract_dir / "YouTubeClient.exe").is_file():
        return extract_dir
    for child in extract_dir.iterdir():
        if child.is_dir() and (child / "YouTubeClient.exe").is_file():
            return child
    raise RuntimeError("Invalid release archive: YouTubeClient.exe not found inside package.")


def build_self_update_script(
    pid: int,
    src_root: Path,
    app_dir: Path,
    exe_path: Path,
    temp_root: Path,
    relaunch: bool = True,
) -> Path:
    """Create a detached Windows cmd script to apply portable update after app exit."""
    script_path = Path(tempfile.gettempdir()) / f"ytclient_selfupdate_{pid}.cmd"
    wait_block = [
        ":waitloop",
        'tasklist /FI "PID eq %PID%" 2>nul | find /I "%PID%" >nul',
        "if not errorlevel 1 (",
    ]
    if relaunch:
        wait_block.extend([
            "  set /a TRIES+=1",
            "  if %TRIES% GEQ 30 goto do_copy",
            "  timeout /t 1 /nobreak >nul",
        ])
    else:
        wait_block.append("  timeout /t 2 /nobreak >nul")
    wait_block.extend([
        "  goto waitloop",
        ")",
    ])

    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f'set "PID={pid}"',
        f'set "SRC={src_root}"',
        f'set "DST={app_dir}"',
        f'set "EXE={exe_path}"',
        f'set "TMPDIR={temp_root}"',
        "set /a TRIES=0",
        *wait_block,
        ":do_copy",
        'if exist "%SRC%\\_internal" robocopy "%SRC%\\_internal" "%DST%\\_internal" /MIR /R:5 /W:1 >nul',
        'robocopy "%SRC%" "%DST%" /E /XD _internal data downloads ytdlp_ext _update_tmp /R:5 /W:1 >nul',
        'if exist "%TMPDIR%" rmdir /S /Q "%TMPDIR%" >nul 2>&1',
    ]
    if relaunch:
        lines.extend([
            "timeout /t 1 /nobreak >nul",
            'start "" "%EXE%"',
        ])
    lines.extend([
        '(goto) 2>nul & del "%~f0"',
        "",
    ])
    script_path.write_text("\r\n".join(lines), encoding="utf-8")
    return script_path


def download_and_extract_app_update(
    download_url: str,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> tuple[Path, Path]:
    """Download portable ZIP release, validate it, and return (extracted_root, temp_root)."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("FROZEN_ONLY")
    if not download_url:
        raise RuntimeError("No downloadable release asset URL found.")

    tmp_root = APP_DIR / "_update_tmp"
    if tmp_root.exists():
        shutil.rmtree(tmp_root, ignore_errors=True)
    zip_path = tmp_root / "update.zip"
    extract_dir = tmp_root / "extracted"
    extract_dir.mkdir(parents=True, exist_ok=True)

    headers = {"User-Agent": f"YouTubeClient/{APP_VERSION}"}
    with requests.get(download_url, headers=headers, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with zip_path.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=131072):
                if not chunk:
                    continue
                fh.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total, "downloading")

    if progress_cb:
        progress_cb(done, total or done, "extracting")

    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_dir)

    src_root = _find_extracted_app_root(extract_dir)
    return src_root, tmp_root


def download_and_prepare_app_update(
    download_url: str,
    progress_cb: Callable[[int, int, str], None] | None = None,
    relaunch: bool = True,
) -> Path:
    """Download the portable ZIP release, validate it, and return the updater script path to run on exit."""
    src_root, tmp_root = download_and_extract_app_update(download_url, progress_cb=progress_cb)
    return build_self_update_script(
        pid=os.getpid(),
        src_root=src_root,
        app_dir=APP_DIR,
        exe_path=Path(sys.executable).resolve(),
        temp_root=tmp_root,
        relaunch=relaunch,
    )


def launch_self_update_script(script_path: Path) -> None:
    """Launch the detached self-update cmd script and detach from current process."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    subprocess.Popen(
        ["cmd.exe", "/c", str(script_path)],
        close_fds=True,
        creationflags=flags,
    )

from __future__ import annotations

import importlib
import shutil
import sys
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from app.paths import YTDLP_EXT_DIR

STABLE_API_URL = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
NIGHTLY_API_URL = "https://api.github.com/repos/yt-dlp/yt-dlp-nightly-builds/releases/latest"
RELEASES_LIST_URL = "https://api.github.com/repos/yt-dlp/yt-dlp/releases?per_page=10"


@dataclass
class UpdateCheckResult:
    current_version: str
    latest_version: str
    channel: str
    update_available: bool
    download_url: str
    release_name: str
    source_location: str


def get_current_ytdlp_info() -> tuple[str, str]:
    import yt_dlp

    version = getattr(yt_dlp.version, "__version__", "unknown")
    pkg_path = Path(yt_dlp.__file__).resolve()
    try:
        pkg_path.relative_to(YTDLP_EXT_DIR.resolve())
        source = f"Portable external ({YTDLP_EXT_DIR})"
    except ValueError:
        source = f"Bundled ({pkg_path.parent})"
    return version, source


def _parse_ver_tuple(ver: str) -> tuple[int, ...]:
    cleaned = ver.lstrip("vV").strip()
    parts: list[int] = []
    for chunk in cleaned.replace("-", ".").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts)


def _pick_wheel_or_zip(release_json: dict) -> str:
    assets = release_json.get("assets") or []
    # 1. Pure-Python wheel (available on stable releases)
    for asset in assets:
        name = str(asset.get("name", ""))
        if name.endswith(".whl") and "yt_dlp-" in name:
            return str(asset.get("browser_download_url", ""))
    # 2. Pure-Python zipapp 'yt-dlp' (available on both stable and nightly-builds)
    for asset in assets:
        name = str(asset.get("name", ""))
        if name == "yt-dlp":
            return str(asset.get("browser_download_url", ""))
    # 3. Source tarball 'yt-dlp.tar.gz'
    for asset in assets:
        name = str(asset.get("name", ""))
        if name == "yt-dlp.tar.gz":
            return str(asset.get("browser_download_url", ""))
    return str(release_json.get("zipball_url", ""))


def check_for_updates(channel: str = "stable", timeout: int = 15) -> UpdateCheckResult:
    current_version, source_location = get_current_ytdlp_info()
    headers = {"User-Agent": "PortableYouTubeClient/1.0", "Accept": "application/vnd.github+json"}

    if channel == "beta":
        # Compare nightly builds and pre-releases, pick the newest
        candidates: list[dict] = []
        try:
            r_nightly = requests.get(NIGHTLY_API_URL, headers=headers, timeout=timeout)
            if r_nightly.ok:
                candidates.append(r_nightly.json())
        except Exception:
            pass
        try:
            r_list = requests.get(RELEASES_LIST_URL, headers=headers, timeout=timeout)
            if r_list.ok and isinstance(r_list.json(), list):
                candidates.extend(r_list.json()[:5])
        except Exception:
            pass
        if not candidates:
            raise RuntimeError("Could not reach GitHub releases API.")
        best = max(candidates, key=lambda rel: _parse_ver_tuple(str(rel.get("tag_name", "0"))))
    else:
        resp = requests.get(STABLE_API_URL, headers=headers, timeout=timeout)
        resp.raise_for_status()
        best = resp.json()

    latest_version = str(best.get("tag_name", "")).lstrip("vV")
    dl_url = _pick_wheel_or_zip(best)
    if not dl_url:
        raise RuntimeError("No downloadable package found in release.")

    update_available = _parse_ver_tuple(latest_version) > _parse_ver_tuple(current_version)
    return UpdateCheckResult(
        current_version=current_version,
        latest_version=latest_version,
        channel=channel,
        update_available=update_available,
        download_url=dl_url,
        release_name=str(best.get("name") or latest_version),
        source_location=source_location,
    )


def install_update(
    download_url: str,
    progress_cb: Callable[[int], None] | None = None,
    timeout: int = 60,
) -> Path:
    """Download yt-dlp wheel/zip and extract pure-Python yt_dlp package to YTDLP_EXT_DIR."""
    YTDLP_EXT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = YTDLP_EXT_DIR / "_tmp_update"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    archive_path = tmp_dir / "yt_dlp_pkg.bin"
    headers = {"User-Agent": "PortableYouTubeClient/1.0"}
    with requests.get(download_url, headers=headers, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        with archive_path.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                fh.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total > 0:
                    progress_cb(min(100, int(downloaded * 100 / total)))

    extract_root = tmp_dir / "extracted"
    extract_root.mkdir(parents=True, exist_ok=True)
    extract_base = extract_root.resolve()

    if zipfile.is_zipfile(archive_path):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                member_path = Path(member.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    continue
                target = (extract_root / member_path).resolve()
                if not str(target).startswith(str(extract_base)):
                    continue
                zf.extract(member, extract_root)
    else:
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                member_path = Path(member.name)
                if member_path.is_absolute() or ".." in member_path.parts:
                    continue
                target = (extract_root / member_path).resolve()
                if not str(target).startswith(str(extract_base)):
                    continue
                tf.extract(member, extract_root)

    # Locate yt_dlp/__init__.py inside extracted wheel or source zipball
    found_init = next(extract_root.rglob("yt_dlp/__init__.py"), None)
    if found_init is None:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise RuntimeError("Invalid yt-dlp package: yt_dlp/__init__.py not found.")

    src_pkg = found_init.parent
    dest_pkg = YTDLP_EXT_DIR / "yt_dlp"
    backup_pkg = YTDLP_EXT_DIR / "yt_dlp_old"

    if backup_pkg.exists():
        shutil.rmtree(backup_pkg, ignore_errors=True)
    if dest_pkg.exists():
        dest_pkg.rename(backup_pkg)

    try:
        shutil.copytree(src_pkg, dest_pkg)
    except Exception:
        if backup_pkg.exists() and not dest_pkg.exists():
            backup_pkg.rename(dest_pkg)
        raise
    finally:
        shutil.rmtree(backup_pkg, ignore_errors=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)

    reload_ytdlp()
    return dest_pkg


def reload_ytdlp() -> tuple[str, str]:
    """Hot-reload yt_dlp in-process from YTDLP_EXT_DIR so no restart is needed."""
    ext_init = YTDLP_EXT_DIR / "yt_dlp" / "__init__.py"
    if ext_init.is_file():
        ext_str = str(YTDLP_EXT_DIR)
        if ext_str in sys.path:
            sys.path.remove(ext_str)
        sys.path.insert(0, ext_str)

    for mod_name in [k for k in list(sys.modules) if k == "yt_dlp" or k.startswith("yt_dlp.")]:
        sys.modules.pop(mod_name, None)

    importlib.invalidate_caches()
    new_ytdlp = importlib.import_module("yt_dlp")
    ys_mod = sys.modules.get("app.youtube_service")
    if ys_mod is not None and hasattr(ys_mod, "yt_dlp"):
        setattr(ys_mod, "yt_dlp", new_ytdlp)

    return get_current_ytdlp_info()

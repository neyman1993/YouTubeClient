from __future__ import annotations

import os
import sys
from pathlib import Path


def get_app_dir() -> Path:
    """Return the portable application root directory."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_DIR = get_app_dir()
BIN_DIR = APP_DIR / "bin"
DATA_DIR = APP_DIR / "data"
YTDLP_EXT_DIR = BIN_DIR / "ytdlp_ext"
LOCALES_DIR = Path(__file__).resolve().parent / "locales"
USER_LOCALES_DIR = APP_DIR / "locales"
DATA_LOCALES_DIR = DATA_DIR / "locales"
DOCS_DIR = APP_DIR / "docs" if (APP_DIR / "docs").is_dir() else (Path(__file__).resolve().parent / "docs")
DEFAULT_DOWNLOADS_DIR = APP_DIR / "downloads"


def resolve_download_folder(configured: str | None) -> Path:
    """Resolve download folder cleanly, keeping default 'downloads' portable across moves."""
    raw = (configured or "").strip()
    if not raw or raw.lower() == "downloads":
        return APP_DIR / "downloads"
    p = Path(raw)
    if not p.is_absolute():
        return APP_DIR / p
    # If config carried an old build folder's ...\YouTubeClient\downloads path that no longer matches APP_DIR
    parts_low = [part.lower() for part in p.parts]
    if parts_low[-2:] == ["youtubeclient", "downloads"] and p.parent.resolve() != APP_DIR.resolve():
        return APP_DIR / "downloads"
    return p


def resolve_cookies_file(configured: str | None) -> str:
    """Resolve cookies.txt cleanly across portable folder moves."""
    raw = (configured or "").strip()
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            p = APP_DIR / p
        if p.is_file():
            return str(p)
    fallback = DATA_DIR / "cookies.txt"
    if fallback.is_file():
        return str(fallback)
    return ""


def ensure_portable_dirs() -> None:
    """Create required portable directories if missing."""
    for d in (BIN_DIR, DATA_DIR, YTDLP_EXT_DIR, USER_LOCALES_DIR, DEFAULT_DOWNLOADS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def setup_portable_environment() -> None:
    """Configure PATH, DLL directories, and external yt-dlp override before imports."""
    ensure_portable_dirs()

    # Migrate legacy APP_DIR/ytdlp_ext into BIN_DIR/ytdlp_ext cleanly
    legacy_ext = APP_DIR / "ytdlp_ext"
    if legacy_ext.is_dir() and legacy_ext.resolve() != YTDLP_EXT_DIR.resolve():
        import shutil

        for child in list(legacy_ext.iterdir()):
            dst = YTDLP_EXT_DIR / child.name
            try:
                if dst.exists():
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink(missing_ok=True)
                else:
                    shutil.move(str(child), str(dst))
            except OSError:
                pass
        try:
            legacy_ext.rmdir()
        except OSError:
            pass

    # Finalize any staged binary replacements (e.g. libmpv-2.dll.new downloaded during previous run)
    if BIN_DIR.is_dir():
        for staged in BIN_DIR.glob("*.new"):
            target = staged.with_name(staged.stem)
            try:
                staged.replace(target)
            except OSError:
                pass

    # Allow live-updated external packages (yt_dlp, yt_dlp_ejs) to take precedence over frozen/site-packages
    has_ext_pkg = any(
        (YTDLP_EXT_DIR / pkg / "__init__.py").exists()
        for pkg in ("yt_dlp", "yt_dlp_ejs")
    )
    if has_ext_pkg:
        ext_str = str(YTDLP_EXT_DIR)
        if ext_str in sys.path:
            sys.path.remove(ext_str)
        sys.path.insert(0, ext_str)

    # Ensure libmpv-2.dll, ffmpeg.exe, ffprobe.exe, qjs.exe are discoverable
    search_dirs = [str(BIN_DIR), str(APP_DIR)]
    current_path = os.environ.get("PATH", "")
    os.environ["PATH"] = os.pathsep.join(search_dirs + ([current_path] if current_path else []))

    if hasattr(os, "add_dll_directory"):
        for d in search_dirs:
            if os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except OSError:
                    pass

    # Ensure TLS CA bundle points to a valid existing cacert.pem (for requests & curl_cffi)
    try:
        import certifi
        import shutil

        ca_path = Path(certifi.where())
        if not ca_path.is_file():
            alt = APP_DIR / "_internal" / "certifi" / "cacert.pem"
            if alt.is_file():
                ca_path = alt
        backup_ca = DATA_DIR / "cacert.pem"
        if ca_path.is_file():
            if not backup_ca.is_file() or backup_ca.stat().st_size != ca_path.stat().st_size:
                try:
                    shutil.copy2(ca_path, backup_ca)
                except OSError:
                    pass
        elif backup_ca.is_file():
            ca_path = backup_ca
        if ca_path.is_file():
            ca_str = str(ca_path)
            os.environ["SSL_CERT_FILE"] = ca_str
            os.environ["REQUESTS_CA_BUNDLE"] = ca_str
            os.environ["CURL_CA_BUNDLE"] = ca_str
    except Exception:
        pass


def find_binary(name: str) -> str | None:
    """Locate a bundled binary inside bin/ or app root, falling back to PATH."""
    for base in (BIN_DIR, APP_DIR):
        candidate = base / name
        if candidate.is_file():
            return str(candidate)
    import shutil

    return shutil.which(name)

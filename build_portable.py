"""Build a self-contained portable Windows folder in dist/YouTubeClient."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_APP = ROOT / "dist" / "YouTubeClient"


def main() -> None:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "YouTubeClient",
        "--add-data",
        f"{ROOT / 'app' / 'locales'};app/locales",
        "--add-data",
        f"{ROOT / 'app' / 'docs'};app/docs",
        "--collect-all",
        "accessible_output2",
        "--collect-all",
        "yt_dlp",
        "--collect-all",
        "googleapiclient",
        "--collect-data",
        "certifi",
        "--hidden-import",
        "mpv",
        str(ROOT / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    # Copy portable bin/ directory right next to YouTubeClient.exe
    src_bin = ROOT / "bin"
    dst_bin = DIST_APP / "bin"
    if dst_bin.exists():
        shutil.rmtree(dst_bin)
    shutil.copytree(src_bin, dst_bin)

    # Create empty portable runtime folders
    for sub in ("data", "downloads", "ytdlp_ext"):
        (DIST_APP / sub).mkdir(parents=True, exist_ok=True)

    print("Portable build ready at:", DIST_APP)


if __name__ == "__main__":
    main()

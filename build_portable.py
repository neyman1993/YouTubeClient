"""Build a self-contained portable Windows folder in dist/AccessTube."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_APP = ROOT / "dist" / "AccessTube"


def _write_version_file(target_path: Path) -> None:
    """Generate PyInstaller Win32 VS_VERSION_INFO file from app.version.APP_VERSION."""
    sys.path.insert(0, str(ROOT))
    from app.version import APP_VERSION

    nums = [int(p) for p in APP_VERSION.split(".") if p.isdigit()]
    while len(nums) < 4:
        nums.append(0)
    ver_tuple = tuple(nums[:4])
    ver_str = f"{ver_tuple[0]}.{ver_tuple[1]}.{ver_tuple[2]}.{ver_tuple[3]}"
    content = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver_tuple},
    prodvers={ver_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', 'Neyman Agayev'),
            StringStruct('FileDescription', 'AccessTube - Accessible Portable YouTube & Music Client'),
            StringStruct('FileVersion', '{ver_str}'),
            StringStruct('InternalName', 'AccessTube'),
            StringStruct('LegalCopyright', 'Neyman Agayev (neyman.agayev@gmail.com)'),
            StringStruct('OriginalFilename', 'AccessTube.exe'),
            StringStruct('ProductName', 'AccessTube'),
            StringStruct('ProductVersion', '{APP_VERSION}'),
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    target_path.write_text(content, encoding="utf-8")


def main() -> None:
    ver_file = ROOT / "_pyi_version_info.txt"
    _write_version_file(ver_file)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "AccessTube",
        "--version-file",
        str(ver_file),
        "--add-data",
        f"{ROOT / 'app' / 'locales'};app/locales",
        "--add-data",
        f"{ROOT / 'app' / 'docs'};app/docs",
        "--collect-all",
        "accessible_output2",
        "--collect-all",
        "yt_dlp",
        "--collect-all",
        "yt_dlp_ejs",
        "--collect-all",
        "googleapiclient",
        "--collect-data",
        "certifi",
        "--hidden-import",
        "mpv",
        str(ROOT / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    try:
        subprocess.run(cmd, cwd=str(ROOT), check=True)
    finally:
        ver_file.unlink(missing_ok=True)

    # Copy portable bin/, docs/, and all built-in locales/ JSON files right next to AccessTube.exe
    for folder_name, src_dir in (
        ("bin", ROOT / "bin"),
        ("docs", ROOT / "app" / "docs"),
        ("locales", ROOT / "app" / "locales"),
    ):
        dst_dir = DIST_APP / folder_name
        if dst_dir.exists():
            shutil.rmtree(dst_dir)
        shutil.copytree(src_dir, dst_dir)

    # Create empty portable runtime folders
    for sub in ("data", "downloads", "bin/ytdlp_ext"):
        (DIST_APP / sub).mkdir(parents=True, exist_ok=True)

    print("Portable build ready at:", DIST_APP)


if __name__ == "__main__":
    main()

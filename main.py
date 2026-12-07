from __future__ import annotations

from app.paths import setup_portable_environment

# Must run before importing mpv or yt_dlp so libmpv-2.dll and external yt_dlp updates are resolved
setup_portable_environment()

import wx  # noqa: E402

from app.config import ConfigManager  # noqa: E402
from app.error_logger import error_logger  # noqa: E402
from app.i18n import i18n  # noqa: E402
from app.ui.details_dialogs import ensure_license_accepted  # noqa: E402
from app.ui.main_frame import MainFrame  # noqa: E402


def main() -> None:
    config = ConfigManager()
    error_logger.apply_config(config)
    error_logger.install_hooks()
    i18n.set_language(str(config.get("language", default="system") or "system"))

    app = wx.App(False)
    if not ensure_license_accepted(config):
        app.Destroy()
        return
    frame = MainFrame(config)
    frame.Show()
    app.MainLoop()


if __name__ == "__main__":
    main()

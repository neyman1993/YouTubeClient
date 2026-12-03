from __future__ import annotations

import logging
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler

from app.paths import DATA_DIR

ERROR_LOG_FILE = DATA_DIR / "error.log"


class TechnicalErrorLogger:
    """Optional opt-in logger capturing ONLY technical errors and tracebacks."""

    def __init__(self) -> None:
        self.enabled: bool = False
        self._lock = threading.Lock()
        self._handler: RotatingFileHandler | None = None
        self._logger = logging.getLogger("youtube_client.errors")
        self._logger.setLevel(logging.ERROR)
        self._logger.propagate = False
        self._hooks_installed = False

    def apply_config(self, config) -> None:
        self.enabled = bool(config.get("logging", "error_log_enabled", default=False))

    def _ensure_handler(self) -> None:
        if self._handler is not None:
            return
        ERROR_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            ERROR_LOG_FILE,
            maxBytes=1_048_576,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        self._logger.addHandler(handler)
        self._handler = handler

    def log_error(self, context: str, exc: BaseException | str) -> None:
        if not self.enabled:
            return
        with self._lock:
            try:
                self._ensure_handler()
                if isinstance(exc, BaseException):
                    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
                    self._logger.error("%s: %s\n%s", context, exc, tb)
                else:
                    self._logger.error("%s: %s", context, str(exc))
            except Exception:
                pass

    def install_hooks(self) -> None:
        if self._hooks_installed:
            return
        self._hooks_installed = True
        orig_sys_hook = sys.excepthook
        orig_thread_hook = getattr(threading, "excepthook", None)

        def _sys_hook(exc_type, exc_value, exc_tb) -> None:
            if issubclass(exc_type, Exception):
                try:
                    self.log_error("Unhandled exception", exc_value)
                except Exception:
                    pass
            orig_sys_hook(exc_type, exc_value, exc_tb)

        sys.excepthook = _sys_hook

        if orig_thread_hook is not None:
            def _thread_hook(args) -> None:
                if args.exc_value and isinstance(args.exc_value, Exception):
                    tname = getattr(args.thread, "name", "thread")
                    self.log_error(f"Thread error ({tname})", args.exc_value)
                orig_thread_hook(args)

            threading.excepthook = _thread_hook


error_logger = TechnicalErrorLogger()

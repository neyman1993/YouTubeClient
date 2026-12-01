from __future__ import annotations

import threading


class Speaker:
    """Thread-safe screen reader announcement helper using accessible_output2."""

    def __init__(self) -> None:
        self.enabled = True
        self._speaker = None
        self._lock = threading.Lock()
        try:
            from accessible_output2.outputs.auto import Auto

            self._speaker = Auto()
        except Exception:
            self._speaker = None

    def say(self, text: str, interrupt: bool = True) -> None:
        if not self.enabled or not text or self._speaker is None:
            return
        with self._lock:
            try:
                self._speaker.speak(text, interrupt=interrupt)
            except Exception:
                pass


speaker = Speaker()

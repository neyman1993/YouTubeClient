from __future__ import annotations

import threading
from typing import Callable

import mpv

from app.config import EQ_BANDS, EQ_PRESETS, ConfigManager


def build_audio_filter_string(preset: str, bands: list[int] | None, normalize: bool) -> str:
    """Build an mpv libavfilter graph string for 10-band EQ presets and dynamic normalization."""
    p = (preset or "flat").lower()
    if p == "custom":
        gains = [max(-12, min(12, int(g))) for g in (bands or [0] * len(EQ_BANDS))[: len(EQ_BANDS)]]
    else:
        gains = list(EQ_PRESETS.get(p, EQ_PRESETS["flat"]))
    while len(gains) < len(EQ_BANDS):
        gains.append(0)

    filters: list[str] = []
    for freq, gain in zip(EQ_BANDS, gains):
        if gain != 0:
            filters.append(f"equalizer=f={freq}:t=q:w=1.4:g={gain}")
    if normalize:
        filters.append("dynaudnorm=f=150:g=15:p=0.9:m=6")
    return f"lavfi=[{','.join(filters)}]" if filters else ""


class MpvPlayer:
    """Thread-safe wrapper over python-mpv / libmpv-2.dll."""

    def __init__(
        self,
        config: ConfigManager,
        wid: int | None = None,
        on_state_change: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.on_state_change = on_state_change
        self._lock = threading.RLock()
        self._active = False
        self._paused = False
        self._audio_only = False
        self._current_title = ""
        self._muted = False

        hwdec = str(self.config.get("playback", "hwdec", default="auto") or "auto")
        max_vol = self._max_volume()
        volume = max(0, min(max_vol, int(self.config.get("playback", "volume", default=80) or 80)))
        speed = float(self.config.get("playback", "speed", default=1.0) or 1.0)

        mpv_kwargs: dict = {
            "ytdl": False,
            "input_default_bindings": False,
            "input_vo_keyboard": False,
            "osc": False,
            "keep_open": "no",
            "hwdec": hwdec,
            "volume": volume,
            "volume-max": max_vol,
            "speed": speed,
            "force_window": "no",
        }
        if wid:
            mpv_kwargs["wid"] = str(int(wid))

        self._mpv = mpv.MPV(**mpv_kwargs)
        self.apply_settings()

        @self._mpv.event_callback("end-file")
        def _on_end_file(event) -> None:
            # reason 0 = eof, 2 = stop/replaced, 4 = error
            reason = getattr(getattr(event, "data", None), "reason", None)
            if reason == 0:
                with self._lock:
                    self._active = False
                    self._paused = False
                if self.on_state_change:
                    self.on_state_change("eof")
            elif reason == 4:
                with self._lock:
                    self._active = False
                    self._paused = False
                if self.on_state_change:
                    self.on_state_change("idle")

    def has_media(self) -> bool:
        with self._lock:
            return self._active

    def is_paused(self) -> bool:
        with self._lock:
            return self._active and self._paused

    def get_current_title(self) -> str:
        with self._lock:
            return self._current_title

    def is_audio_only(self) -> bool:
        with self._lock:
            return self._audio_only

    def play_stream(
        self,
        primary_url: str,
        audio_url: str | None = None,
        headers: dict[str, str] | None = None,
        title: str = "",
        audio_only: bool = False,
        start_pos: float | None = None,
    ) -> None:
        with self._lock:
            self._current_title = title
            self._audio_only = audio_only
            self._paused = False
            self._active = True

            self._mpv["user-agent"] = (headers.get("User-Agent") if headers else None) or "Mozilla/5.0"
            ref = headers.get("Referer") if headers else None
            self._mpv["referrer"] = ref or ""
            extra_headers = [
                f"{k}: {v}"
                for k, v in (headers or {}).items()
                if k and v is not None and k.lower() not in ("user-agent", "referer")
            ]
            self._mpv["http-header-fields"] = extra_headers

            self._mpv["vid"] = "no" if audio_only else "auto"
            self._mpv["audio-files"] = [audio_url] if (audio_url and not audio_only) else []
            self._mpv["start"] = f"{start_pos:.1f}" if (start_pos is not None and start_pos > 1.0) else "none"
            self._mpv["pause"] = False
            self._mpv.play(primary_url)

        if self.on_state_change:
            self.on_state_change("playing")

    def toggle_pause(self) -> bool | None:
        """Toggle pause ONLY if media is currently active.

        Returns new paused state (True/False), or None if stopped (does nothing).
        """
        with self._lock:
            if not self._active:
                return None
            new_state = not self._paused
            self._paused = new_state
            self._mpv["pause"] = new_state

        if self.on_state_change:
            self.on_state_change("paused" if new_state else "playing")
        return new_state

    def stop(self) -> None:
        """Completely stop and unload playback."""
        with self._lock:
            self._active = False
            self._paused = False
            self._current_title = ""
            try:
                self._mpv.command("stop")
                self._mpv["audio-files"] = []
            except Exception:
                pass
        if self.on_state_change:
            self.on_state_change("idle")

    def seek(self, seconds: float) -> float | None:
        with self._lock:
            if not self._active:
                return None
            try:
                self._mpv.seek(seconds, reference="relative")
                return self.get_position()
            except Exception:
                return None

    def seek_absolute(self, seconds: float) -> None:
        with self._lock:
            if not self._active:
                return
            try:
                self._mpv.seek(max(0.0, seconds), reference="absolute")
            except Exception:
                pass

    def _max_volume(self) -> int:
        return 120 if bool(self.config.get("playback", "volume_boost", default=False)) else 100

    def change_volume(self, delta: int) -> int:
        with self._lock:
            max_vol = self._max_volume()
            cur = int(float(self._mpv.volume or 80))
            nxt = max(0, min(max_vol, cur + delta))
            self._mpv.volume = nxt
            self.config.set("playback", "volume", nxt)
            return nxt

    def set_volume(self, vol: int) -> int:
        with self._lock:
            nxt = max(0, min(self._max_volume(), int(vol)))
            self._mpv.volume = nxt
            return nxt

    def get_volume(self) -> int:
        with self._lock:
            try:
                return int(float(self._mpv.volume or 80))
            except Exception:
                return 80

    def toggle_mute(self) -> bool:
        with self._lock:
            self._muted = not self._muted
            self._mpv.mute = self._muted
            return self._muted

    def change_speed(self, delta: float) -> float:
        with self._lock:
            cur = float(self._mpv.speed or 1.0)
            nxt = round(max(0.25, min(4.0, cur + delta)), 2)
            self._mpv.speed = nxt
            return nxt

    def reset_speed(self) -> float:
        with self._lock:
            self._mpv.speed = 1.0
            return 1.0

    def set_speed(self, spd: float) -> float:
        with self._lock:
            nxt = round(max(0.25, min(4.0, float(spd))), 2)
            self._mpv.speed = nxt
            return nxt

    def get_speed(self) -> float:
        with self._lock:
            try:
                return float(self._mpv.speed or 1.0)
            except Exception:
                return 1.0

    def get_position(self) -> float:
        with self._lock:
            if not self._active:
                return 0.0
            try:
                return float(self._mpv.time_pos or 0.0)
            except Exception:
                return 0.0

    def get_duration(self) -> float:
        with self._lock:
            if not self._active:
                return 0.0
            try:
                return float(self._mpv.duration or 0.0)
            except Exception:
                return 0.0

    def get_audio_devices(self) -> list[tuple[str, str]]:
        """Return available audio output devices as [(mpv_device_name, human_label), ...]."""
        with self._lock:
            devices: list[tuple[str, str]] = [("auto", "Autoselect device")]
            try:
                raw = self._mpv.audio_device_list or []
                for entry in raw:
                    if not isinstance(entry, dict):
                        continue
                    name = str(entry.get("name") or "").strip()
                    desc = str(entry.get("description") or name).strip()
                    if not name:
                        continue
                    if name == "auto":
                        devices[0] = ("auto", desc)
                    else:
                        devices.append((name, desc))
            except Exception:
                pass
            return devices

    def apply_audio_effects(
        self,
        preset: str | None = None,
        bands: list[int] | None = None,
        normalize: bool | None = None,
    ) -> None:
        with self._lock:
            p = preset if preset is not None else str(self.config.get("playback", "eq_preset", default="flat") or "flat")
            b = bands if bands is not None else self.config.get("playback", "eq_bands", default=[0] * 10)
            n = normalize if normalize is not None else bool(self.config.get("playback", "normalize_audio", default=False))
            af_val = build_audio_filter_string(p, b, n)
            try:
                self._mpv["af"] = af_val
            except Exception:
                pass

    def apply_settings(self) -> None:
        with self._lock:
            try:
                self._mpv["hwdec"] = str(self.config.get("playback", "hwdec", default="auto") or "auto")
            except Exception:
                pass
            try:
                max_vol = self._max_volume()
                self._mpv["volume-max"] = max_vol
                cfg_vol = int(self.config.get("playback", "volume", default=80) or 80)
                clamped = max(0, min(max_vol, cfg_vol))
                self._mpv.volume = clamped
            except Exception:
                pass
            try:
                audio_dev = str(self.config.get("playback", "audio_device", default="auto") or "auto")
                self._mpv["audio-device"] = audio_dev
            except Exception:
                try:
                    self._mpv["audio-device"] = "auto"
                except Exception:
                    pass
            self.apply_audio_effects()

    def shutdown(self) -> None:
        with self._lock:
            self._active = False
            try:
                self._mpv.terminate()
            except Exception:
                pass

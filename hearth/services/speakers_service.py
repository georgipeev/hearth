"""Google Home / Chromecast speaker discovery and live Now Playing service.

Uses `pychromecast` + `zeroconf` on the local LAN (zero cloud setup required).
Maintains persistent Cast connections in background threads so `/api/speakers`
responds instantaneously from memory and picks up track changes in real time.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from hearth.config import get_config

try:
    import pychromecast
    from pychromecast.const import CAST_TYPE_AUDIO, CAST_TYPE_GROUP
    from pychromecast.discovery import CastBrowser, SimpleCastListener
    from zeroconf import Zeroconf

    PYCHROMECAST_AVAILABLE = True
except ImportError:
    PYCHROMECAST_AVAILABLE = False


def _speakers_cfg() -> dict[str, Any]:
    cfg = get_config()
    raw = (cfg.get("integrations") or {}).get("google_home") or {}
    names = raw.get("speakers") or []
    if not isinstance(names, list):
        names = []
    return {
        "enabled": bool(raw.get("enabled", False)),
        "speakers": [str(n).strip().lower() for n in names if str(n).strip()],
        "include_video": bool(raw.get("include_video_devices", False)),
    }


class _StatusListener:
    def __init__(self, manager: "SpeakerManager", uuid_str: str):
        self.manager = manager
        self.uuid_str = uuid_str

    def new_cast_status(self, status: Any) -> None:
        self.manager.mark_updated(self.uuid_str)

    def new_media_status(self, status: Any) -> None:
        self.manager.mark_updated(self.uuid_str)

    def load_media_failed(self, queue_item_id: Any, error_code: Any) -> None:
        self.manager.mark_updated(self.uuid_str)


class SpeakerManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._started = False
        self._zconf: Any = None
        self._browser: Any = None
        self._casts: dict[str, Any] = {}  # uuid_str -> Chromecast
        self._services: dict[str, Any] = {}  # uuid_str -> CastInfo
        self._last_event_iso: str | None = None
        self._last_error: str | None = None
        self._started_at: float = 0.0

    def ensure_started(self) -> None:
        cfg = _speakers_cfg()
        if not cfg["enabled"] or not PYCHROMECAST_AVAILABLE:
            return
        with self._lock:
            if self._started:
                return
            self._started = True
            self._started_at = time.monotonic()
            t = threading.Thread(target=self._start_discovery_bg, name="hearth-cast-discovery", daemon=True)
            t.start()

    def _start_discovery_bg(self) -> None:
        try:
            zconf = Zeroconf()
            listener = SimpleCastListener(
                add_callback=self._on_add,
                remove_callback=self._on_remove,
                update_callback=self._on_update,
            )
            browser = CastBrowser(listener, zconf)
            with self._lock:
                self._zconf = zconf
                self._browser = browser
            browser.start_discovery()
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
                self._started = False

    def _should_track(self, info: Any) -> bool:
        cfg = _speakers_cfg()
        if cfg["speakers"]:
            fname = str(getattr(info, "friendly_name", "") or "").strip().lower()
            if fname not in cfg["speakers"]:
                return False
        if not cfg["include_video"]:
            ctype = str(getattr(info, "cast_type", "") or "").lower()
            if ctype not in {CAST_TYPE_AUDIO, CAST_TYPE_GROUP}:
                return False
        return True

    def _on_add(self, uuid_obj: Any, service_name: str) -> None:
        self._sync_service(uuid_obj)

    def _on_update(self, uuid_obj: Any, service_name: str) -> None:
        self._sync_service(uuid_obj)

    def _on_remove(self, uuid_obj: Any, service_name: str, cast_info: Any) -> None:
        uid = str(uuid_obj)
        with self._lock:
            self._services.pop(uid, None)
            cast = self._casts.pop(uid, None)
        if cast is not None:
            try:
                cast.disconnect(timeout=2)
            except Exception:
                pass

    def _sync_service(self, uuid_obj: Any) -> None:
        uid = str(uuid_obj)
        with self._lock:
            browser = self._browser
            zconf = self._zconf
        if browser is None or zconf is None:
            return
        info = browser.devices.get(uuid_obj)
        if info is None or not self._should_track(info):
            return

        with self._lock:
            self._services[uid] = info
            if uid in self._casts:
                return

        # Connect in a worker thread so mDNS callbacks never block
        threading.Thread(
            target=self._connect_cast,
            args=(uid, info, zconf),
            name=f"hearth-cast-{uid[:8]}",
            daemon=True,
        ).start()

    def _connect_cast(self, uid: str, info: Any, zconf: Any) -> None:
        try:
            cast = pychromecast.get_chromecast_from_cast_info(info, zconf)
            listener = _StatusListener(self, uid)
            cast.register_status_listener(listener)
            cast.media_controller.register_status_listener(listener)
            cast.start()
            cast.wait(timeout=8)
            try:
                cast.media_controller.update_status()
            except Exception:
                pass
            with self._lock:
                self._casts[uid] = cast
                self._last_event_iso = datetime.now(timezone.utc).isoformat()
                self._last_error = None
        except Exception as exc:
            with self._lock:
                self._last_error = f"{getattr(info, 'friendly_name', uid)}: {exc}"

    def mark_updated(self, uid: str) -> None:
        with self._lock:
            self._last_event_iso = datetime.now(timezone.utc).isoformat()

    def force_refresh(self) -> None:
        self.ensure_started()
        with self._lock:
            casts = list(self._casts.values())
            browser = self._browser
            zconf = self._zconf
        if browser is not None and zconf is not None:
            for uid_obj in list(browser.devices.keys()):
                self._sync_service(uid_obj)
        for cast in casts:
            try:
                cast.media_controller.update_status()
            except Exception:
                pass

    def _serialize_cast(self, uid: str, cast: Any) -> dict[str, Any]:
        cstatus = cast.status
        mc = cast.media_controller
        mstatus = mc.status

        player_state = str(getattr(mstatus, "player_state", None) or "IDLE").upper()
        title = getattr(mstatus, "title", None) or ""
        artist = getattr(mstatus, "artist", None) or getattr(mstatus, "album_artist", None) or ""
        album = getattr(mstatus, "album_name", None) or ""

        # Some radio / podcast apps put subtitle or metadata in media_metadata
        meta = getattr(mstatus, "media_metadata", None) or {}
        if not title and isinstance(meta, dict):
            title = str(meta.get("title") or meta.get("subtitle") or "")
        if not artist and isinstance(meta, dict):
            artist = str(meta.get("artist") or meta.get("subtitle") or "")

        images = getattr(mstatus, "images", None) or []
        art_url = None
        if images:
            first_img = images[0]
            art_url = getattr(first_img, "url", None) or (first_img.get("url") if isinstance(first_img, dict) else None)

        duration = getattr(mstatus, "duration", None)
        current_time = getattr(mstatus, "adjusted_current_time", None)
        if current_time is None:
            current_time = getattr(mstatus, "current_time", None)

        app_name = getattr(cstatus, "display_name", None) if cstatus else None
        if app_name == "Backdrop":
            app_name = None
        vol_level = getattr(cstatus, "volume_level", None) if cstatus else None
        vol_muted = bool(getattr(cstatus, "volume_muted", False)) if cstatus else False

        is_active = player_state in {"PLAYING", "PAUSED", "BUFFERING"} and bool(title or artist or app_name)

        return {
            "id": uid,
            "name": str(getattr(cast, "name", None) or getattr(cast.cast_info, "friendly_name", "Speaker")),
            "model": str(getattr(cast, "model_name", None) or getattr(cast.cast_info, "model_name", "Google Home")),
            "cast_type": str(getattr(cast, "cast_type", "audio")),
            "state": player_state if is_active else "IDLE",
            "is_playing": player_state in {"PLAYING", "BUFFERING"} and is_active,
            "is_active": is_active,
            "app_name": app_name or "",
            "title": str(title).strip(),
            "artist": str(artist).strip(),
            "album": str(album).strip(),
            "art_url": art_url,
            "current_time": round(float(current_time), 1) if isinstance(current_time, (int, float)) and current_time >= 0 else None,
            "duration": round(float(duration), 1) if isinstance(duration, (int, float)) and duration > 0 else None,
            "volume": round(float(vol_level), 2) if isinstance(vol_level, (int, float)) else None,
            "muted": vol_muted,
            "supports_pause": bool(getattr(mstatus, "supports_pause", True)),
            "supports_next": bool(getattr(mstatus, "supports_queue_next", False) or getattr(mstatus, "supports_skip_forward", False)),
            "supports_prev": bool(getattr(mstatus, "supports_queue_prev", False) or getattr(mstatus, "supports_skip_backward", False)),
        }

    def get_snapshot(self) -> dict[str, Any]:
        cfg = _speakers_cfg()
        if not cfg["enabled"]:
            return {
                "ok": True,
                "configured": False,
                "discovering": False,
                "speakers": [],
                "error": None,
            }
        if not PYCHROMECAST_AVAILABLE:
            return {
                "ok": False,
                "configured": True,
                "discovering": False,
                "speakers": [],
                "error": "pychromecast is not installed. Run: pip install pychromecast",
            }

        self.ensure_started()
        with self._lock:
            entries = list(self._casts.items())
            discovering = (len(entries) == 0) and (time.monotonic() - self._started_at < 8)
            err = self._last_error

        speakers = [self._serialize_cast(uid, cast) for uid, cast in entries]
        # Sort actively playing first, then paused, then alphabetical
        speakers.sort(key=lambda s: (not s["is_playing"], not s["is_active"], s["name"].lower()))

        return {
            "ok": True,
            "configured": True,
            "discovering": discovering,
            "speakers": speakers,
            "error": err if not speakers else None,
            "updated_at": self._last_event_iso,
        }

    def control(self, uid: str, action: str, value: float | None = None) -> dict[str, Any]:
        self.ensure_started()
        with self._lock:
            cast = self._casts.get(uid)
        if cast is None:
            raise KeyError("Speaker not connected")

        mc = cast.media_controller
        if action == "play_pause":
            state = str(getattr(mc.status, "player_state", "") or "").upper()
            if state in {"PLAYING", "BUFFERING"}:
                mc.pause()
            else:
                mc.play()
        elif action == "play":
            mc.play()
        elif action == "pause":
            mc.pause()
        elif action == "next":
            mc.queue_next()
        elif action == "prev":
            mc.queue_prev()
        elif action == "stop":
            mc.stop()
        elif action == "volume_up":
            cast.volume_up(delta=0.05)
        elif action == "volume_down":
            cast.volume_down(delta=0.05)
        elif action == "mute":
            cur_muted = bool(getattr(cast.status, "volume_muted", False)) if cast.status else False
            cast.set_volume_muted(not cur_muted)
        elif action == "volume" and value is not None:
            cast.set_volume(max(0.0, min(1.0, float(value))))
        else:
            raise ValueError(f"Unsupported action: {action}")

        time.sleep(0.18)
        return self.get_snapshot()

    def get_health(self) -> dict[str, Any]:
        cfg = _speakers_cfg()
        if not cfg["enabled"]:
            return {"ok": None, "configured": False, "updated_at": None, "message": "Not configured in config.yaml"}
        if not PYCHROMECAST_AVAILABLE:
            return {"ok": False, "configured": True, "updated_at": None, "message": "pychromecast missing"}
        self.ensure_started()
        with self._lock:
            entries = list(self._casts.items())
            err = self._last_error
            updated = self._last_event_iso
            starting = time.monotonic() - self._started_at < 8

        if not entries:
            if err:
                return {"ok": False, "configured": True, "updated_at": updated, "message": err}
            return {
                "ok": None if starting else False,
                "configured": True,
                "updated_at": updated,
                "message": "Scanning Wi-Fi for speakers…" if starting else "No Cast speakers found on LAN",
            }

        serialized = [self._serialize_cast(uid, c) for uid, c in entries]
        playing = [s for s in serialized if s["is_playing"]]
        if playing:
            p = playing[0]
            msg = f"{p['name']}: {p['title'] or 'Playing'}"
        else:
            names = ", ".join(s["name"] for s in serialized[:2])
            extra = f" +{len(serialized) - 2}" if len(serialized) > 2 else ""
            msg = f"{names}{extra} • Ready"
        return {"ok": True, "configured": True, "updated_at": updated, "message": msg}


_manager = SpeakerManager()


def get_speakers_data(force: bool = False) -> dict[str, Any]:
    if force:
        _manager.force_refresh()
    return _manager.get_snapshot()


def control_speaker(uid: str, action: str, value: float | None = None) -> dict[str, Any]:
    return _manager.control(uid, action, value)


def get_speakers_health() -> dict[str, Any]:
    return _manager.get_health()

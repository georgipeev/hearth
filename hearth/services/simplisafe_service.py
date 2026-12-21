"""SimpliSafe security system & sensor status service for Hearth.

Uses `simplisafe-python` (`simplipy`) with Auth0 PKCE login and automatic
rotating refresh token persistence in `data/simplisafe_tokens.json`.
Read-only display of alarm state, base station health, doors/windows,
locks, cameras, motion/smoke/CO/leak/temp sensors, and battery/offline alerts.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from hearth.config import get_config
from hearth.db import DATA_DIR

try:
    import simplipy
    from simplipy.errors import InvalidCredentialsError, SimplipyError
    from simplipy.util.auth import (
        get_auth0_code_challenge,
        get_auth0_code_verifier,
        get_auth_url,
    )

    SIMPLIPY_AVAILABLE = True
except ImportError:
    SIMPLIPY_AVAILABLE = False

TOKEN_FILE = DATA_DIR / "simplisafe_tokens.json"
PKCE_FILE = DATA_DIR / "simplisafe_pkce.json"
CACHE_TTL_SECONDS = 60

_api_lock = asyncio.Lock()
_cache: dict[str, Any] = {
    "ts": 0.0,
    "systems": [],
    "updated_at": None,
}
_health: dict[str, Any] = {
    "ok": None,
    "configured": False,
    "authorized": False,
    "updated_at": None,
    "message": "Not connected",
}


def _ss_cfg() -> dict[str, Any]:
    cfg = get_config()
    raw = (cfg.get("integrations") or {}).get("simplisafe") or {}
    return {
        "enabled": bool(raw.get("enabled", True)),
        "refresh_token": str(raw.get("refresh_token") or "").strip(),
    }


def _load_saved_tokens() -> dict[str, Any]:
    if not TOKEN_FILE.is_file():
        return {}
    try:
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_refresh_token(refresh_token: str) -> None:
    if not refresh_token:
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "refresh_token": refresh_token,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    TOKEN_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _get_refresh_token() -> str:
    saved = _load_saved_tokens()
    if saved.get("refresh_token"):
        return str(saved["refresh_token"]).strip()
    return _ss_cfg()["refresh_token"]


def start_auth() -> dict[str, Any]:
    if not SIMPLIPY_AVAILABLE:
        raise RuntimeError("simplisafe-python is not installed.")
    verifier = get_auth0_code_verifier()
    challenge = get_auth0_code_challenge(verifier)
    auth_url = get_auth_url(challenge)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PKCE_FILE.write_text(
        json.dumps({"code_verifier": verifier, "created_at": datetime.now(timezone.utc).isoformat()}),
        encoding="utf-8",
    )
    return {"auth_url": auth_url}


def _extract_code(code_or_url: str) -> str:
    raw = code_or_url.strip()
    if "code=" in raw:
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        if qs.get("code"):
            return qs["code"][0].strip()
        # Fallback regex-free split for custom URL schemes
        after = raw.split("code=", 1)[1]
        return after.split("&", 1)[0].strip()
    return raw


async def complete_auth(code_or_url: str) -> dict[str, Any]:
    if not SIMPLIPY_AVAILABLE:
        raise RuntimeError("simplisafe-python is not installed.")
    code = _extract_code(code_or_url)
    if not code:
        raise ValueError("Please paste the SimpliSafe redirect URL or authorization code.")
    if not PKCE_FILE.is_file():
        raise ValueError("No pending login session found. Click 'Open SimpliSafe Login' first.")
    pkce = json.loads(PKCE_FILE.read_text(encoding="utf-8"))
    verifier = str(pkce.get("code_verifier") or "").strip()
    if not verifier:
        raise ValueError("Login session expired. Click 'Open SimpliSafe Login' again.")

    async with _api_lock:
        async with aiohttp.ClientSession() as session:
            api = await simplipy.API.async_from_auth(code, verifier, session=session)
            if api.refresh_token:
                _save_refresh_token(api.refresh_token)
            try:
                PKCE_FILE.unlink(missing_ok=True)
            except OSError:
                pass
            _cache["ts"] = 0.0

    return await get_simplisafe_data(force=True)


def _device_category(dev_type_name: str) -> tuple[str, str]:
    """Return (category, icon) for a SimpliSafe DeviceTypes name."""
    t = dev_type_name.upper()
    if t == "ENTRY":
        return "doors", "🚪"
    if t in {"LOCK", "LOCK_KEYPAD"}:
        return "locks", "🔒"
    if t in {"CAMERA", "OUTDOOR_CAMERA", "DOORBELL"}:
        return "cameras", "📷"
    if t in {"MOTION", "MOTION_V2"}:
        return "sensors", "🏃"
    if t == "GLASS_BREAK":
        return "sensors", "🪟"
    if t in {"SMOKE", "CARBON_MONOXIDE", "SMOKE_AND_CARBON_MONOXIDE"}:
        return "safety", "🚨"
    if t == "LEAK":
        return "safety", "💧"
    if t == "TEMPERATURE":
        return "safety", "🌡️"
    if t in {"KEYPAD", "SIREN", "PANIC_BUTTON", "REMOTE", "KEYCHAIN", "OUTDOOR_ALARM_SECURITY_BELL_BOX"}:
        return "system", "📟"
    return "system", "📡"


def _safe_attr(obj: Any, name: str, default: Any = None) -> Any:
    try:
        val = getattr(obj, name)
        return default if val is None else val
    except Exception:
        return default


def _serialize_system(sys_obj: Any) -> dict[str, Any]:
    raw_state = _safe_attr(sys_obj, "state")
    state_name = raw_state.name.upper() if hasattr(raw_state, "name") else str(raw_state or "UNKNOWN").upper()

    devices: list[dict[str, Any]] = []

    # 1. Sensors
    sensors = _safe_attr(sys_obj, "sensors", {}) or {}
    for serial, s in sensors.items():
        dtype = _safe_attr(s, "type")
        type_name = dtype.name if hasattr(dtype, "name") else str(dtype or "UNKNOWN")
        cat, icon = _device_category(type_name)
        triggered = bool(_safe_attr(s, "triggered", False))
        offline = bool(_safe_attr(s, "offline", False))
        low_bat = bool(_safe_attr(s, "low_battery", False))
        err = bool(_safe_attr(s, "error", False))
        temp = _safe_attr(s, "temperature")

        if offline or err:
            status_label = "Offline"
            severity = "red"
        elif triggered:
            if type_name == "ENTRY":
                status_label = "Open"
                severity = "amber"
            elif type_name in {"MOTION", "MOTION_V2"}:
                status_label = "Motion"
                severity = "amber"
            else:
                status_label = "Triggered"
                severity = "red"
        elif type_name == "ENTRY":
            status_label = "Closed"
            severity = "green"
        elif type_name == "TEMPERATURE" and isinstance(temp, (int, float)):
            status_label = f"{round(temp)}°F"
            severity = "green"
        else:
            status_label = "OK"
            severity = "green"

        if low_bat and severity == "green":
            severity = "amber"

        devices.append(
            {
                "serial": str(serial),
                "name": str(_safe_attr(s, "name") or type_name.replace("_", " ").title()),
                "type": type_name,
                "category": cat,
                "icon": icon,
                "status": status_label,
                "severity": severity,
                "triggered": triggered,
                "offline": offline,
                "low_battery": low_bat,
                "temperature": round(float(temp), 1) if isinstance(temp, (int, float)) else None,
            }
        )

    # 2. Smart Locks
    locks = _safe_attr(sys_obj, "locks", {}) or {}
    for serial, lk in locks.items():
        lk_state = _safe_attr(lk, "state")
        lk_name = lk_state.name.upper() if hasattr(lk_state, "name") else str(lk_state or "UNKNOWN").upper()
        offline = bool(_safe_attr(lk, "offline", False))
        low_bat = bool(_safe_attr(lk, "low_battery", False) or _safe_attr(lk, "lock_low_battery", False))
        if offline:
            status_label, severity = "Offline", "red"
        elif lk_name == "LOCKED":
            status_label, severity = "Locked", ("amber" if low_bat else "green")
        elif lk_name == "UNLOCKED":
            status_label, severity = "Unlocked", "amber"
        elif lk_name == "JAMMED":
            status_label, severity = "Jammed", "red"
        else:
            status_label, severity = lk_name.title(), "amber"

        devices.append(
            {
                "serial": str(serial),
                "name": str(_safe_attr(lk, "name") or "Smart Lock"),
                "type": "LOCK",
                "category": "locks",
                "icon": "🔒" if lk_name == "LOCKED" else "🔓",
                "status": status_label,
                "severity": severity,
                "triggered": lk_name != "LOCKED",
                "offline": offline,
                "low_battery": low_bat,
            }
        )

    # 3. Cameras (Camera status lives in camera_data, not sensor_data)
    cameras = _safe_attr(sys_obj, "cameras", {}) or {}
    for serial, cam in cameras.items():
        cam_status = str(_safe_attr(cam, "status", "online")).lower()
        offline = cam_status not in {"online", "connected", "active"}
        devices.append(
            {
                "serial": str(serial),
                "name": str(_safe_attr(cam, "name") or "Camera"),
                "type": "CAMERA",
                "category": "cameras",
                "icon": "📷",
                "status": "Offline" if offline else "Online",
                "severity": "red" if offline else "green",
                "triggered": False,
                "offline": offline,
                "low_battery": False,
            }
        )

    # Sort alerts/open/offline/low-battery to the top, then doors/locks, then alphabetical
    sev_rank = {"red": 0, "amber": 1, "green": 2}
    cat_rank = {"doors": 0, "locks": 1, "safety": 2, "sensors": 3, "cameras": 4, "system": 5}
    devices.sort(key=lambda d: (sev_rank.get(d["severity"], 2), cat_rank.get(d["category"], 5), d["name"].lower()))

    notifs = []
    for n in (getattr(sys_obj, "notifications", None) or [])[:5]:
        msg = getattr(n, "text", None) or getattr(n, "message", None) or str(n)
        if msg:
            notifs.append(str(msg))

    return {
        "system_id": str(getattr(sys_obj, "system_id", "")),
        "address": str(getattr(sys_obj, "address", None) or "Home"),
        "state": state_name,
        "alarm_going_off": bool(getattr(sys_obj, "alarm_going_off", False)),
        "offline": bool(getattr(sys_obj, "offline", False)),
        "power_outage": bool(getattr(sys_obj, "power_outage", False)),
        "connection_type": str(getattr(sys_obj, "connection_type", None) or "Wi-Fi"),
        "notifications": notifs,
        "devices": devices,
        "counts": {
            "total": len(devices),
            "alerts": sum(1 for d in devices if d["severity"] != "green"),
            "open_doors": sum(1 for d in devices if d["category"] == "doors" and d["triggered"]),
            "unlocked": sum(1 for d in devices if d["category"] == "locks" and d["triggered"]),
            "low_battery": sum(1 for d in devices if d["low_battery"]),
            "offline": sum(1 for d in devices if d["offline"]),
        },
    }


async def get_simplisafe_data(force: bool = False) -> dict[str, Any]:
    if not SIMPLIPY_AVAILABLE:
        return {
            "ok": False,
            "configured": False,
            "authorized": False,
            "systems": [],
            "error": "simplisafe-python is not installed.",
        }

    refresh_token = _get_refresh_token()
    if not refresh_token:
        _health.update(
            {
                "ok": None,
                "configured": False,
                "authorized": False,
                "updated_at": None,
                "message": "Click Connect SimpliSafe in widget",
            }
        )
        return {
            "ok": True,
            "configured": False,
            "authorized": False,
            "systems": [],
        }

    now_mono = time.monotonic()
    if not force and _cache["systems"] and (now_mono - _cache["ts"] < CACHE_TTL_SECONDS):
        return {
            "ok": True,
            "configured": True,
            "authorized": True,
            "systems": _cache["systems"],
            "updated_at": _cache["updated_at"],
        }

    async with _api_lock:
        # Re-check cache inside lock
        now_mono = time.monotonic()
        if not force and _cache["systems"] and (now_mono - _cache["ts"] < CACHE_TTL_SECONDS):
            return {
                "ok": True,
                "configured": True,
                "authorized": True,
                "systems": _cache["systems"],
                "updated_at": _cache["updated_at"],
            }

        latest_token = _get_refresh_token()
        try:
            async with aiohttp.ClientSession() as session:
                api = await simplipy.API.async_from_refresh_token(latest_token, session=session)
                api.add_refresh_token_callback(_save_refresh_token)
                if api.refresh_token and api.refresh_token != latest_token:
                    _save_refresh_token(api.refresh_token)

                systems_map = await api.async_get_systems()
                serialized: list[dict[str, Any]] = []
                for sys_obj in systems_map.values():
                    await sys_obj.async_update(cached=False)
                    serialized.append(_serialize_system(sys_obj))

            updated_iso = datetime.now(timezone.utc).isoformat()
            _cache.update({"ts": time.monotonic(), "systems": serialized, "updated_at": updated_iso})

            if serialized:
                s0 = serialized[0]
                c0 = s0["counts"]
                state_lbl = s0["state"].replace("_", " ").title()
                if s0["alarm_going_off"]:
                    msg = f"ALARM ACTIVE ({s0['address']})"
                elif c0["alerts"] > 0:
                    msg = f"{state_lbl} • {c0['alerts']} alert{'s' if c0['alerts'] != 1 else ''}"
                else:
                    msg = f"{state_lbl} • {c0['total']} devices OK"
            else:
                msg = "Connected (no systems found)"

            _health.update(
                {
                    "ok": True,
                    "configured": True,
                    "authorized": True,
                    "updated_at": updated_iso,
                    "message": msg,
                }
            )
            return {
                "ok": True,
                "configured": True,
                "authorized": True,
                "systems": serialized,
                "updated_at": updated_iso,
            }
        except InvalidCredentialsError as exc:
            _health.update(
                {
                    "ok": False,
                    "configured": True,
                    "authorized": False,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "message": "Session expired — reconnect SimpliSafe",
                }
            )
            return {
                "ok": False,
                "configured": True,
                "authorized": False,
                "systems": _cache["systems"],
                "error": f"SimpliSafe token expired ({exc}). Please reconnect.",
            }
        except Exception as exc:
            _health.update(
                {
                    "ok": False,
                    "configured": True,
                    "authorized": True,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "message": str(exc),
                }
            )
            return {
                "ok": False,
                "configured": True,
                "authorized": True,
                "systems": _cache["systems"],
                "error": str(exc),
            }


def get_simplisafe_health() -> dict[str, Any]:
    if not _get_refresh_token():
        return {
            "ok": None,
            "configured": False,
            "authorized": False,
            "updated_at": None,
            "message": "Connect in SimpliSafe widget",
        }
    return dict(_health)

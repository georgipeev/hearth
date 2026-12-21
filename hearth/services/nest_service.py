"""Google Nest Thermostat integration via Smart Device Management (SDM) API.

Handles:
- One-click OAuth2 authorization URL generation & callback token exchange
- Automatic access token refresh (stored locally in `data/nest_tokens.json` or `config.yaml`)
- Live reading of Nest thermostats (ambient temp, humidity, HVAC status, mode, eco, setpoints)
- Touchscreen controls (SetHeat, SetCool, SetRange, SetMode, SetEco)
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

from hearth.config import get_config
from hearth.db import DATA_DIR

TOKEN_FILE = DATA_DIR / "nest_tokens.json"
SDM_BASE = "https://smartdevicemanagement.googleapis.com/v1"
OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
SDM_SCOPE = "https://www.googleapis.com/auth/sdm.service"
CACHE_TTL_SECONDS = 45

_token_mem: dict[str, Any] = {
    "access_token": None,
    "expires_at": 0.0,
}

_device_cache: dict[str, Any] = {
    "ts": 0.0,
    "thermostats": [],
    "updated_at": None,
}

_health: dict[str, Any] = {
    "ok": None,
    "configured": False,
    "authorized": False,
    "updated_at": None,
    "message": "Not configured",
}


def _nest_cfg() -> dict[str, Any]:
    cfg = get_config()
    raw = (cfg.get("integrations") or {}).get("nest") or {}
    return {
        "enabled": bool(raw.get("enabled", False)),
        "project_id": str(raw.get("project_id") or "").strip(),
        "client_id": str(raw.get("client_id") or "").strip(),
        "client_secret": str(raw.get("client_secret") or "").strip(),
        "refresh_token": str(raw.get("refresh_token") or "").strip(),
        "redirect_uri": str(raw.get("redirect_uri") or "http://localhost:8000/api/nest/oauth/callback").strip(),
    }


def _load_saved_tokens() -> dict[str, Any]:
    if not TOKEN_FILE.is_file():
        return {}
    try:
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_tokens(payload: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _get_refresh_token(cfg: dict[str, Any]) -> str:
    if cfg["refresh_token"]:
        return cfg["refresh_token"]
    saved = _load_saved_tokens()
    return str(saved.get("refresh_token") or "").strip()


def is_configured(cfg: dict[str, Any] | None = None) -> bool:
    c = cfg or _nest_cfg()
    return bool(c["project_id"] and c["client_id"] and c["client_secret"])


def build_auth_url(redirect_uri_override: str | None = None) -> str:
    cfg = _nest_cfg()
    if not is_configured(cfg):
        raise ValueError("Set project_id, client_id, and client_secret under integrations.nest in config.yaml first.")
    redirect_uri = redirect_uri_override or cfg["redirect_uri"]
    params = urlencode(
        {
            "redirect_uri": redirect_uri,
            "access_type": "offline",
            "prompt": "consent",
            "client_id": cfg["client_id"],
            "response_type": "code",
            "scope": SDM_SCOPE,
        }
    )
    return f"https://nestservices.google.com/partnerconnections/{cfg['project_id']}/auth?{params}"


async def exchange_auth_code(code: str, redirect_uri_override: str | None = None) -> dict[str, Any]:
    cfg = _nest_cfg()
    if not is_configured(cfg):
        raise ValueError("Nest credentials missing in config.yaml")
    redirect_uri = redirect_uri_override or cfg["redirect_uri"]
    form = {
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "code": code.strip(),
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(OAUTH_TOKEN_URL, data=form) as resp:
            data = await resp.json()
            if resp.status != 200 or "access_token" not in data:
                err = data.get("error_description") or data.get("error") or f"HTTP {resp.status}"
                raise RuntimeError(f"Google OAuth token exchange failed: {err}")

    now = time.time()
    saved = _load_saved_tokens()
    refresh_token = data.get("refresh_token") or saved.get("refresh_token") or cfg["refresh_token"]
    expires_in = int(data.get("expires_in", 3600))

    token_record = {
        "refresh_token": refresh_token,
        "access_token": data["access_token"],
        "expires_at": now + expires_in - 90,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_tokens(token_record)
    _token_mem["access_token"] = data["access_token"]
    _token_mem["expires_at"] = token_record["expires_at"]
    _device_cache["ts"] = 0.0
    return token_record


async def _ensure_access_token(cfg: dict[str, Any], force_refresh: bool = False) -> str:
    now = time.time()
    if not force_refresh and _token_mem.get("access_token") and now < float(_token_mem.get("expires_at", 0)):
        return str(_token_mem["access_token"])

    saved = _load_saved_tokens()
    if not force_refresh and saved.get("access_token") and now < float(saved.get("expires_at", 0)):
        _token_mem["access_token"] = saved["access_token"]
        _token_mem["expires_at"] = float(saved["expires_at"])
        return str(saved["access_token"])

    refresh_token = _get_refresh_token(cfg)
    if not refresh_token:
        raise PermissionError("Nest account not authorized yet. Click 'Connect Nest Account'.")

    form = {
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(OAUTH_TOKEN_URL, data=form) as resp:
            data = await resp.json()
            if resp.status != 200 or "access_token" not in data:
                err = data.get("error_description") or data.get("error") or f"HTTP {resp.status}"
                raise RuntimeError(f"Token refresh failed: {err}")

    expires_in = int(data.get("expires_in", 3600))
    _token_mem["access_token"] = data["access_token"]
    _token_mem["expires_at"] = now + expires_in - 90
    saved.update(
        {
            "refresh_token": refresh_token,
            "access_token": data["access_token"],
            "expires_at": _token_mem["expires_at"],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    _save_tokens(saved)
    return str(data["access_token"])


def _c_to_f(c: float | None) -> float | None:
    if c is None:
        return None
    return round((c * 9.0 / 5.0) + 32.0, 1)


def _f_to_c(f: float) -> float:
    return round((f - 32.0) * 5.0 / 9.0, 2)


def _parse_thermostat(dev: dict[str, Any]) -> dict[str, Any]:
    traits = dev.get("traits") or {}
    full_name = str(dev.get("name") or "")
    device_id = full_name.split("/")[-1] if full_name else ""

    info = traits.get("sdm.devices.traits.Info") or {}
    custom_name = str(info.get("customName") or "").strip()
    parents = dev.get("parentRelations") or []
    room_name = str(parents[0].get("displayName") or "").strip() if parents and isinstance(parents[0], dict) else ""
    display_name = custom_name or room_name or "Nest Thermostat"

    temp_c = (traits.get("sdm.devices.traits.Temperature") or {}).get("ambientTemperatureCelsius")
    humidity = (traits.get("sdm.devices.traits.Humidity") or {}).get("ambientHumidityPercent")
    mode_trait = traits.get("sdm.devices.traits.ThermostatMode") or {}
    eco_trait = traits.get("sdm.devices.traits.ThermostatEco") or {}
    hvac_trait = traits.get("sdm.devices.traits.ThermostatHvac") or {}
    setpoint = traits.get("sdm.devices.traits.ThermostatTemperatureSetpoint") or {}
    conn = (traits.get("sdm.devices.traits.Connectivity") or {}).get("status") or "ONLINE"

    heat_c = setpoint.get("heatCelsius")
    cool_c = setpoint.get("coolCelsius")
    eco_mode = str(eco_trait.get("mode") or "OFF")
    mode = str(mode_trait.get("mode") or "OFF")
    hvac = str(hvac_trait.get("status") or "OFF")

    return {
        "id": device_id,
        "resource_name": full_name,
        "name": display_name,
        "room": room_name,
        "online": conn == "ONLINE",
        "mode": mode,
        "available_modes": list(mode_trait.get("availableModes") or ["HEAT", "COOL", "HEATCOOL", "OFF"]),
        "eco_mode": eco_mode,
        "hvac_status": hvac,
        "ambient_c": round(float(temp_c), 1) if isinstance(temp_c, (int, float)) else None,
        "ambient_f": _c_to_f(float(temp_c)) if isinstance(temp_c, (int, float)) else None,
        "humidity": int(round(humidity)) if isinstance(humidity, (int, float)) else None,
        "heat_c": round(float(heat_c), 1) if isinstance(heat_c, (int, float)) else None,
        "heat_f": _c_to_f(float(heat_c)) if isinstance(heat_c, (int, float)) else None,
        "cool_c": round(float(cool_c), 1) if isinstance(cool_c, (int, float)) else None,
        "cool_f": _c_to_f(float(cool_c)) if isinstance(cool_c, (int, float)) else None,
        "eco_heat_f": _c_to_f(float(eco_trait["heatCelsius"])) if isinstance(eco_trait.get("heatCelsius"), (int, float)) else None,
        "eco_cool_f": _c_to_f(float(eco_trait["coolCelsius"])) if isinstance(eco_trait.get("coolCelsius"), (int, float)) else None,
    }


async def get_nest_data(force: bool = False) -> dict[str, Any]:
    cfg = _nest_cfg()
    configured = is_configured(cfg)
    has_refresh = bool(_get_refresh_token(cfg))

    if not configured:
        _health.update(
            {
                "ok": None,
                "configured": False,
                "authorized": False,
                "updated_at": None,
                "message": "Add credentials in config.yaml",
            }
        )
        return {
            "ok": True,
            "configured": False,
            "authorized": False,
            "thermostats": [],
            "redirect_uri": cfg["redirect_uri"],
        }

    if not has_refresh:
        _health.update(
            {
                "ok": None,
                "configured": True,
                "authorized": False,
                "updated_at": None,
                "message": "Ready to authorize Nest account",
            }
        )
        return {
            "ok": True,
            "configured": True,
            "authorized": False,
            "thermostats": [],
            "auth_url": build_auth_url(),
            "redirect_uri": cfg["redirect_uri"],
        }

    now_mono = time.monotonic()
    if not force and _device_cache["thermostats"] and (now_mono - _device_cache["ts"] < CACHE_TTL_SECONDS):
        return {
            "ok": True,
            "configured": True,
            "authorized": True,
            "thermostats": _device_cache["thermostats"],
            "updated_at": _device_cache["updated_at"],
        }

    try:
        token = await _ensure_access_token(cfg)
        url = f"{SDM_BASE}/enterprises/{cfg['project_id']}/devices"
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers={"Authorization": f"Bearer {token}"}) as resp:
                if resp.status == 401:
                    token = await _ensure_access_token(cfg, force_refresh=True)
                    async with session.get(url, headers={"Authorization": f"Bearer {token}"}) as resp2:
                        if resp2.status != 200:
                            raise RuntimeError(f"SDM API HTTP {resp2.status}: {(await resp2.text())[:200]}")
                        payload = await resp2.json()
                elif resp.status != 200:
                    raise RuntimeError(f"SDM API HTTP {resp.status}: {(await resp.text())[:200]}")
                else:
                    payload = await resp.json()

        devices = payload.get("devices") or []
        thermostats = [
            _parse_thermostat(d)
            for d in devices
            if str(d.get("type") or "") == "sdm.devices.types.THERMOSTAT"
        ]
        updated_iso = datetime.now(timezone.utc).isoformat()
        _device_cache.update({"ts": now_mono, "thermostats": thermostats, "updated_at": updated_iso})

        if thermostats:
            t0 = thermostats[0]
            temp_str = f"{round(t0['ambient_f'])}°F" if t0.get("ambient_f") is not None else ""
            msg = f"{t0['name']} {temp_str} ({t0['hvac_status'].title()})"
        else:
            msg = "Connected (no thermostats shared)"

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
            "thermostats": thermostats,
            "updated_at": updated_iso,
        }
    except Exception as exc:
        _health.update(
            {
                "ok": False,
                "configured": True,
                "authorized": has_refresh,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "message": str(exc),
            }
        )
        return {
            "ok": False,
            "configured": True,
            "authorized": has_refresh,
            "thermostats": _device_cache["thermostats"],
            "error": str(exc),
            "auth_url": build_auth_url(),
        }


async def control_thermostat(
    device_id: str,
    action: str,
    temp: float | None = None,
    unit: str = "F",
    mode: str | None = None,
    heat_temp: float | None = None,
    cool_temp: float | None = None,
) -> dict[str, Any]:
    cfg = _nest_cfg()
    if not is_configured(cfg):
        raise ValueError("Nest not configured")

    data = await get_nest_data(force=False)
    target = next((t for t in data.get("thermostats") or [] if t["id"] == device_id), None)
    if target is None:
        data = await get_nest_data(force=True)
        target = next((t for t in data.get("thermostats") or [] if t["id"] == device_id), None)
    if target is None:
        raise KeyError("Thermostat not found")

    is_c = str(unit).upper() == "C"
    to_c = (lambda v: round(float(v), 2)) if is_c else (lambda v: _f_to_c(float(v)))

    cmd = ""
    params: dict[str, Any] = {}

    if action == "set_mode" and mode:
        m = mode.upper()
        if m == "ECO":
            cmd = "sdm.devices.commands.ThermostatEco.SetMode"
            params = {"mode": "MANUAL_ECO"}
        else:
            # If currently in ECO and user picks HEAT/COOL/HEATCOOL, exit ECO first
            if target.get("eco_mode") == "MANUAL_ECO" and m != "OFF":
                await _execute_sdm_command(
                    cfg, target["resource_name"], "sdm.devices.commands.ThermostatEco.SetMode", {"mode": "OFF"}
                )
            cmd = "sdm.devices.commands.ThermostatMode.SetMode"
            params = {"mode": m}
    elif action == "set_eco" and mode:
        cmd = "sdm.devices.commands.ThermostatEco.SetMode"
        params = {"mode": "MANUAL_ECO" if mode.upper() in {"ECO", "MANUAL_ECO", "ON"} else "OFF"}
    elif action == "set_temp":
        if target.get("eco_mode") == "MANUAL_ECO":
            await _execute_sdm_command(
                cfg, target["resource_name"], "sdm.devices.commands.ThermostatEco.SetMode", {"mode": "OFF"}
            )
        cur_mode = target.get("mode", "HEAT")
        if cur_mode == "HEAT" and temp is not None:
            cmd = "sdm.devices.commands.ThermostatTemperatureSetpoint.SetHeat"
            params = {"heatCelsius": max(9.0, min(32.0, to_c(temp)))}
        elif cur_mode == "COOL" and temp is not None:
            cmd = "sdm.devices.commands.ThermostatTemperatureSetpoint.SetCool"
            params = {"coolCelsius": max(10.0, min(32.0, to_c(temp)))}
        elif cur_mode == "HEATCOOL":
            hc = to_c(heat_temp) if heat_temp is not None else (target.get("heat_c") or 20.0)
            cc = to_c(cool_temp) if cool_temp is not None else (target.get("cool_c") or 24.0)
            if cc - hc < 1.5:
                cc = round(hc + 1.5, 2)
            cmd = "sdm.devices.commands.ThermostatTemperatureSetpoint.SetRange"
            params = {"heatCelsius": max(9.0, min(30.5, hc)), "coolCelsius": max(10.5, min(32.0, cc))}
        else:
            raise ValueError(f"Cannot set temperature while thermostat mode is {cur_mode}")
    else:
        raise ValueError(f"Unsupported Nest action: {action}")

    await _execute_sdm_command(cfg, target["resource_name"], cmd, params)
    _device_cache["ts"] = 0.0
    return await get_nest_data(force=True)


async def _execute_sdm_command(
    cfg: dict[str, Any], resource_name: str, command: str, params: dict[str, Any]
) -> None:
    token = await _ensure_access_token(cfg)
    url = f"{SDM_BASE}/{resource_name}:executeCommand"
    body = {"command": command, "params": params}
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=body, headers={"Authorization": f"Bearer {token}"}) as resp:
            if resp.status == 401:
                token = await _ensure_access_token(cfg, force_refresh=True)
                async with session.post(url, json=body, headers={"Authorization": f"Bearer {token}"}) as resp2:
                    if resp2.status != 200:
                        raise RuntimeError(f"Nest command failed ({resp2.status}): {(await resp2.text())[:220]}")
            elif resp.status != 200:
                raise RuntimeError(f"Nest command failed ({resp.status}): {(await resp.text())[:220]}")


def get_nest_health() -> dict[str, Any]:
    cfg = _nest_cfg()
    if not is_configured(cfg):
        return {
            "ok": None,
            "configured": False,
            "authorized": False,
            "updated_at": None,
            "message": "Add credentials in config.yaml",
        }
    if not _get_refresh_token(cfg):
        return {
            "ok": None,
            "configured": True,
            "authorized": False,
            "updated_at": None,
            "message": "Click Connect Nest in widget",
        }
    return dict(_health)

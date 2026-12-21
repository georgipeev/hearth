"""YAML configuration loader for Hearth (`config.yaml`).

Automatically reloads when `config.yaml` changes on disk so edits to
branding, calendars, or integration settings take effect immediately.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.yaml"

_LOCK = threading.RLock()
_cached_mtime: float | None = None
_cached_config: dict[str, Any] = {}

DEFAULT_CONFIG: dict[str, Any] = {
    "auth": {
        "password": "",
        "bypass_localhost": False,
    },
    "branding": {
        "title": "Stony Ln",
        "subtitle": "Hearth",
        "logo_path": "",
        "accent_color": "#f59e0b",
    },
    "clock": {
        "time_format": "12h",
        "show_seconds": False,
    },
    "weather": {
        "city": "Boston, MA",
        "lat": 42.3601,
        "lon": -71.0589,
        "temp_unit": "F",
    },
    "calendars": [],
    "countdowns": {
        "auto_from_calendar": True,
        "lookahead_days": 365,
        "min_days": 3,
        "max_days": 30,
        "keywords": [
            "trip",
            "vacation",
            "flight",
            "cruise",
            "resort",
            "getaway",
            "dominican",
            "vegas",
            "disney",
            "europe",
            "ski",
            "beach",
        ],
        "exclude_keywords": ["trash", "recycling", "out of office", "hold"],
    },
    "integrations": {},
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def get_config() -> dict[str, Any]:
    global _cached_mtime, _cached_config
    with _LOCK:
        if not CONFIG_PATH.is_file():
            _cached_mtime = None
            _cached_config = _deep_merge(DEFAULT_CONFIG, {})
            return _cached_config
        try:
            mtime = CONFIG_PATH.stat().st_mtime
        except OSError:
            return _cached_config or _deep_merge(DEFAULT_CONFIG, {})

        if _cached_mtime == mtime and _cached_config:
            return _cached_config

        try:
            raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
            if not isinstance(raw, dict):
                raw = {}
        except Exception as exc:
            print(f"[hearth] Warning: failed to parse config.yaml: {exc}")
            raw = {}

        _cached_config = _deep_merge(DEFAULT_CONFIG, raw)
        _cached_mtime = mtime
        return _cached_config


def resolve_config_logo_path() -> Path | None:
    cfg = get_config()
    raw = str((cfg.get("branding") or {}).get("logo_path") or "").strip()
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        p = (BASE_DIR / p).resolve()
    if p.is_file():
        return p
    return None


def get_enabled_calendars() -> list[dict[str, Any]]:
    cfg = get_config()
    raw_list = cfg.get("calendars") or []
    result: list[dict[str, Any]] = []
    if not isinstance(raw_list, list):
        return result
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            continue
        if item.get("enabled", True) is False:
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        if url.startswith("webcal://"):
            url = "https://" + url[len("webcal://") :]
        result.append(
            {
                "id": f"cal-{idx}",
                "name": str(item.get("name") or f"Calendar {idx + 1}").strip(),
                "url": url,
                "color": str(item.get("color") or "#38bdf8").strip(),
            }
        )
    return result

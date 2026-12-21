"""Compact host & integration health reporting for Hearth."""

from __future__ import annotations

import os
import platform
import shutil
import time
from pathlib import Path
from typing import Any

from hearth.services.calendar_service import get_calendar_health
from hearth.services.nest_service import get_nest_health
from hearth.services.photos_service import get_photos_health
from hearth.services.simplisafe_service import get_simplisafe_health
from hearth.services.speakers_service import get_speakers_health
from hearth.services.weather import get_weather_health

START_TIME = time.monotonic()


def _read_pi_cpu_temp() -> float | None:
    thermal = Path("/sys/class/thermal/thermal_zone0/temp")
    try:
        if thermal.is_file():
            raw = thermal.read_text(encoding="utf-8").strip()
            return round(int(raw) / 1000.0, 1)
    except Exception:
        pass
    return None


def _format_uptime(seconds: float) -> str:
    mins = int(seconds // 60)
    hours, mins = divmod(mins, 60)
    days, hours = divmod(hours, 24)
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def get_system_status() -> dict[str, Any]:
    uptime_sec = time.monotonic() - START_TIME
    cpu_temp = _read_pi_cpu_temp()

    disk_free_pct: int | None = None
    try:
        usage = shutil.disk_usage(os.path.abspath(os.sep))
        disk_free_pct = round((usage.free / usage.total) * 100)
    except Exception:
        pass

    host_level = "green"
    host_detail = f"{platform.system()} • Up {_format_uptime(uptime_sec)}"
    if cpu_temp is not None:
        host_detail = f"{cpu_temp:.0f}°C • Up {_format_uptime(uptime_sec)}"
        if cpu_temp >= 78:
            host_level = "red"
        elif cpu_temp >= 67:
            host_level = "amber"
    elif disk_free_pct is not None and disk_free_pct < 10:
        host_level = "amber"

    weather = get_weather_health()
    if weather["ok"] is True:
        weather_level = "green"
    elif weather["ok"] is False:
        weather_level = "red"
    else:
        weather_level = "amber"

    cal = get_calendar_health()
    if not cal.get("configured"):
        cal_level = "idle"
    elif cal.get("ok") is True:
        cal_level = "green"
    elif cal.get("ok") is False:
        cal_level = "red"
    else:
        cal_level = "amber"

    photos = get_photos_health()
    if not photos.get("configured"):
        photos_level = "idle"
    elif photos.get("ok") is True:
        photos_level = "green"
    elif photos.get("ok") is False:
        photos_level = "red"
    else:
        photos_level = "amber"

    speakers = get_speakers_health()
    if not speakers.get("configured"):
        spk_level = "idle"
    elif speakers.get("ok") is True:
        spk_level = "green"
    elif speakers.get("ok") is False:
        spk_level = "red"
    else:
        spk_level = "amber"

    nest = get_nest_health()
    if not nest.get("configured"):
        nest_level = "idle"
    elif nest.get("ok") is True:
        nest_level = "green"
    elif nest.get("ok") is False:
        nest_level = "red"
    else:
        nest_level = "amber"

    ss = get_simplisafe_health()
    if not ss.get("configured"):
        ss_level = "idle"
    elif ss.get("ok") is True:
        ss_level = "green"
    elif ss.get("ok") is False:
        ss_level = "red"
    else:
        ss_level = "amber"

    items = [
        {"id": "host", "label": "Host", "level": host_level, "detail": host_detail},
        {"id": "weather", "label": "Weather", "level": weather_level, "detail": weather["message"]},
        {"id": "calendar", "label": "Calendar", "level": cal_level, "detail": cal["message"]},
        {"id": "photos", "label": "Photos", "level": photos_level, "detail": photos["message"]},
        {"id": "nest", "label": "Nest", "level": nest_level, "detail": nest["message"]},
        {"id": "speakers", "label": "Speakers", "level": spk_level, "detail": speakers["message"]},
        {"id": "simplisafe", "label": "SimpliSafe", "level": ss_level, "detail": ss["message"]},
        {"id": "lights", "label": "Lights", "level": "idle", "detail": "Phase 2"},
    ]

    overall = "green"
    if any(i["level"] == "red" for i in items):
        overall = "red"
    elif any(i["level"] == "amber" for i in items):
        overall = "amber"

    return {
        "overall": overall,
        "uptime": _format_uptime(uptime_sec),
        "cpu_temp_c": cpu_temp,
        "disk_free_pct": disk_free_pct,
        "items": items,
    }

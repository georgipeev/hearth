"""Read-only iCal (.ics) calendar & automatic trip countdown service."""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any

import aiohttp
import icalendar
import recurring_ical_events

from hearth.config import get_config, get_enabled_calendars

CALENDAR_TTL_SECONDS = 300  # 5 minutes

_cache: dict[str, Any] = {
    "key": None,
    "ts": 0.0,
    "events": [],
    "trips": [],
    "calendars": [],
}

_health: dict[str, Any] = {
    "ok": None,
    "configured": False,
    "updated_at": None,
    "message": "Not configured",
}


def get_calendar_health() -> dict[str, Any]:
    cals = get_enabled_calendars()
    if not cals:
        return {
            "ok": None,
            "configured": False,
            "updated_at": None,
            "message": "No calendars in config.yaml",
        }
    return dict(_health)


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _to_local_dt(val: Any) -> tuple[datetime, bool]:
    """Normalize an icalendar date or datetime into (local_datetime, is_all_day)."""
    tz = _local_tz()
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=tz), False
        return val.astimezone(tz), False
    if isinstance(val, date):
        return datetime.combine(val, dt_time.min, tzinfo=tz), True
    return datetime.now(tz), False


def _pick_trip_icon(title: str) -> str:
    t = title.lower()
    if any(w in t for w in ("vegas", "las vegas", "casino", "aria ")):
        return "🎲"
    if any(w in t for w in ("dominican", "punta cana", "beach", "island", "hawaii", "cancun", "caribbean", "resort", "bahamas", "aruba", "mexico")):
        return "🏝️"
    if any(w in t for w in ("ski", "snowboard", "mountain", "alps", "aspen", "stowe", "vermont", "berkshire")):
        return "🏔️"
    if any(w in t for w in ("cruise", "ship", "sail")):
        return "🚢"
    if any(w in t for w in ("disney", "universal", "orlando")):
        return "🎢"
    if any(w in t for w in ("camp", "cabin", "national park", "hike")):
        return "🏕️"
    if any(w in t for w in ("europe", "italy", "france", "spain", "bulgaria", "london", "paris", "rome", "greece", "tokyo", "japan")):
        return "🌍"
    return "✈️"


def _format_time_label(dt: datetime, time_format: str = "12h") -> str:
    if time_format == "24h":
        return dt.strftime("%H:%M")
    hour = dt.hour % 12 or 12
    ampm = "PM" if dt.hour >= 12 else "AM"
    if dt.minute == 0:
        return f"{hour} {ampm}"
    return f"{hour}:{dt.minute:02d} {ampm}"


def _parse_ics_events(
    raw_bytes: bytes,
    cal_meta: dict[str, Any],
    window_start: datetime,
    window_end: datetime,
) -> list[dict[str, Any]]:
    cal = icalendar.Calendar.from_ical(raw_bytes)
    components = recurring_ical_events.of(cal).between(window_start, window_end)

    tz = _local_tz()
    events: list[dict[str, Any]] = []

    for comp in components:
        if comp.name != "VEVENT":
            continue
        status = str(comp.get("STATUS") or "").upper()
        if status == "CANCELLED":
            continue

        dtstart_prop = comp.get("DTSTART")
        if dtstart_prop is None:
            continue

        start_dt, all_day = _to_local_dt(dtstart_prop.dt)
        dtend_prop = comp.get("DTEND")
        if dtend_prop is not None:
            end_dt, end_all_day = _to_local_dt(dtend_prop.dt)
        else:
            duration_prop = comp.get("DURATION")
            if duration_prop is not None:
                end_dt = start_dt + duration_prop.dt
            elif all_day:
                end_dt = start_dt + timedelta(days=1)
            else:
                end_dt = start_dt + timedelta(hours=1)
            end_all_day = all_day

        if end_dt < start_dt:
            end_dt = start_dt + (timedelta(days=1) if all_day else timedelta(hours=1))

        # Compute inclusive calendar day span
        if all_day and end_all_day:
            duration_days = max(1, (end_dt.date() - start_dt.date()).days)
            inclusive_end_date = end_dt.date() - timedelta(days=1)
        else:
            span_seconds = (end_dt - start_dt).total_seconds()
            duration_days = max(1, int((span_seconds + 86399) // 86400))
            inclusive_end_date = end_dt.date()

        title = str(comp.get("SUMMARY") or "(No Title)").strip()
        location = str(comp.get("LOCATION") or "").strip()
        uid = str(comp.get("UID") or "")

        stable_key = hashlib.sha1(
            f"{cal_meta['name']}|{uid}|{start_dt.date().isoformat()}|{title.lower()}".encode("utf-8")
        ).hexdigest()[:12]

        start_min = start_dt.hour * 60 + start_dt.minute
        if end_dt.date() == start_dt.date():
            end_min = max(start_min + 30, end_dt.hour * 60 + end_dt.minute)
        else:
            end_min = 24 * 60

        events.append(
            {
                "id": f"cal-{stable_key}",
                "title": title,
                "location": location,
                "calendar": cal_meta["name"],
                "color": cal_meta["color"],
                "all_day": all_day,
                "start_iso": start_dt.isoformat(),
                "end_iso": end_dt.isoformat(),
                "start_date": start_dt.date().isoformat(),
                "end_date": max(start_dt.date(), inclusive_end_date).isoformat(),
                "start_min": start_min,
                "end_min": min(24 * 60, end_min),
                "duration_days": duration_days,
                "start_ts": start_dt.timestamp(),
                "end_ts": end_dt.timestamp(),
                "time_12h": "All day" if all_day else _format_time_label(start_dt, "12h"),
                "time_24h": "All day" if all_day else _format_time_label(start_dt, "24h"),
                "_tz": str(tz),
            }
        )

    return events


def _detect_trips(events: list[dict[str, Any]], countdown_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    if not countdown_cfg.get("auto_from_calendar", True):
        return []

    min_days = max(1, int(countdown_cfg.get("min_days", 3)))
    max_days = max(min_days, int(countdown_cfg.get("max_days", 30)))
    keywords = [str(k).strip().lower() for k in (countdown_cfg.get("keywords") or []) if str(k).strip()]
    excludes = [str(k).strip().lower() for k in (countdown_cfg.get("exclude_keywords") or []) if str(k).strip()]

    today = date.today()
    trips: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for ev in events:
        title = ev["title"]
        t_low = title.lower()

        if any(ex in t_low for ex in excludes):
            continue

        is_multiday = min_days <= ev["duration_days"] <= max_days
        is_keyword = any(re.search(rf"\b{re.escape(kw)}", t_low) for kw in keywords)
        if not (is_multiday or is_keyword):
            continue

        # Skip events that have already ended before today
        try:
            ev_end = date.fromisoformat(ev["end_date"])
            ev_start = date.fromisoformat(ev["start_date"])
        except ValueError:
            continue
        if ev_end < today:
            continue

        dedup_key = (ev["start_date"], re.sub(r"\s+", " ", t_low).strip())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        trips.append(
            {
                "id": ev["id"],
                "title": title,
                "target_date": ev["start_date"],
                "end_date": ev["end_date"],
                "duration_days": ev["duration_days"],
                "icon": _pick_trip_icon(title),
                "source": "calendar",
                "calendar": ev["calendar"],
                "in_progress": ev_start <= today <= ev_end,
            }
        )

    trips.sort(key=lambda t: (t["target_date"], t["title"].lower()))
    return trips


async def _fetch_feed(session: aiohttp.ClientSession, cal_meta: dict[str, Any]) -> tuple[dict[str, Any], bytes | None, str | None]:
    try:
        async with session.get(cal_meta["url"], headers={"User-Agent": "HearthDashboard/1.0"}) as resp:
            if resp.status != 200:
                return cal_meta, None, f"HTTP {resp.status}"
            data = await resp.read()
            return cal_meta, data, None
    except Exception as exc:
        return cal_meta, None, str(exc)


async def get_calendar_data(force: bool = False) -> dict[str, Any]:
    cfg = get_config()
    calendars = get_enabled_calendars()
    countdown_cfg = cfg.get("countdowns") or {}
    lookahead_days = max(30, min(730, int(countdown_cfg.get("lookahead_days", 365))))

    if not calendars:
        _health.update(
            {
                "ok": None,
                "configured": False,
                "updated_at": None,
                "message": "No calendars in config.yaml",
            }
        )
        return {
            "ok": True,
            "configured": False,
            "calendars": [],
            "events": [],
            "trips": [],
            "updated_at": None,
        }

    cache_key = (
        tuple((c["name"], c["url"], c["color"]) for c in calendars),
        lookahead_days,
        int(countdown_cfg.get("min_days", 3)),
        int(countdown_cfg.get("max_days", 30)),
        tuple(countdown_cfg.get("keywords") or []),
        tuple(countdown_cfg.get("exclude_keywords") or []),
        bool(countdown_cfg.get("auto_from_calendar", True)),
    )

    now_mono = time.monotonic()
    if not force and _cache["key"] == cache_key and (now_mono - _cache["ts"] < CALENDAR_TTL_SECONDS):
        return {
            "ok": True,
            "configured": True,
            "calendars": _cache["calendars"],
            "events": _cache["events"],
            "trips": _cache["trips"],
            "refresh_seconds": CALENDAR_TTL_SECONDS,
            "updated_at": _cache.get("updated_at"),
        }

    tz = _local_tz()
    today = date.today()
    # Start 7 days before the 1st of the current month so Sun-Sat week grids are always complete
    month_start = datetime.combine(today.replace(day=1) - timedelta(days=7), dt_time.min, tzinfo=tz)
    today_start = datetime.combine(today, dt_time.min, tzinfo=tz)
    horizon_days = max(lookahead_days, 380)
    window_end = today_start + timedelta(days=horizon_days)

    timeout = aiohttp.ClientTimeout(total=15)
    errors: list[str] = []
    all_events: list[dict[str, Any]] = []
    cal_summaries: list[dict[str, Any]] = []

    async with aiohttp.ClientSession(timeout=timeout) as session:
        results = await asyncio.gather(*[_fetch_feed(session, c) for c in calendars])

    for cal_meta, raw_bytes, err in results:
        if err or not raw_bytes:
            errors.append(f"{cal_meta['name']}: {err or 'Empty feed'}")
            cal_summaries.append({"name": cal_meta["name"], "color": cal_meta["color"], "ok": False, "error": err})
            continue
        try:
            parsed = await asyncio.to_thread(
                _parse_ics_events, raw_bytes, cal_meta, month_start, window_end
            )
            all_events.extend(parsed)
            cal_summaries.append(
                {"name": cal_meta["name"], "color": cal_meta["color"], "ok": True, "count": len(parsed)}
            )
        except Exception as exc:
            errors.append(f"{cal_meta['name']}: parse error ({exc})")
            cal_summaries.append({"name": cal_meta["name"], "color": cal_meta["color"], "ok": False, "error": str(exc)})

    all_events.sort(key=lambda e: (e["start_date"], not e["all_day"], e["start_ts"], e["title"].lower()))

    upcoming_14d_end = (today_start + timedelta(days=14)).timestamp()
    upcoming_count = sum(
        1 for ev in all_events
        if ev["end_ts"] >= today_start.timestamp() and ev["start_ts"] <= upcoming_14d_end
    )

    trips = _detect_trips(all_events, countdown_cfg)
    updated_iso = datetime.now(timezone.utc).isoformat()

    if errors and not any(c["ok"] for c in cal_summaries):
        _health.update(
            {
                "ok": False,
                "configured": True,
                "updated_at": updated_iso,
                "message": "; ".join(errors),
            }
        )
        if _cache["key"] == cache_key:
            return {
                "ok": True,
                "stale": True,
                "configured": True,
                "calendars": _cache["calendars"],
                "events": _cache["events"],
                "trips": _cache["trips"],
                "refresh_seconds": CALENDAR_TTL_SECONDS,
                "error": "; ".join(errors),
                "updated_at": _cache.get("updated_at"),
            }
        return {
            "ok": False,
            "configured": True,
            "calendars": cal_summaries,
            "events": [],
            "trips": [],
            "refresh_seconds": CALENDAR_TTL_SECONDS,
            "error": "; ".join(errors),
            "updated_at": updated_iso,
        }

    ok_names = ", ".join(c["name"] for c in cal_summaries if c["ok"])
    _health.update(
        {
            "ok": len(errors) == 0,
            "configured": True,
            "updated_at": updated_iso,
            "message": f"{ok_names} OK ({upcoming_count} in 14d)" if not errors else "; ".join(errors),
        }
    )

    _cache.update(
        {
            "key": cache_key,
            "ts": now_mono,
            "events": all_events,
            "trips": trips,
            "calendars": cal_summaries,
            "updated_at": updated_iso,
        }
    )

    return {
        "ok": True,
        "configured": True,
        "calendars": cal_summaries,
        "events": all_events,
        "trips": trips,
        "refresh_seconds": CALENDAR_TTL_SECONDS,
        "updated_at": updated_iso,
    }

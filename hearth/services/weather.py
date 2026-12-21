"""Open-Meteo weather, forecast, and air quality service with caching."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

import aiohttp

WEATHER_TTL_SECONDS = 600  # 10 minutes
_cache: dict[tuple[float, float, str], tuple[float, dict[str, Any]]] = {}
_last_status: dict[str, Any] = {"ok": None, "updated_at": None, "message": "Not fetched yet"}

WMO_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear Sky", "☀️"),
    1: ("Mainly Clear", "🌤️"),
    2: ("Partly Cloudy", "⛅"),
    3: ("Overcast", "☁️"),
    45: ("Fog", "🌫️"),
    48: ("Rime Fog", "🌫️"),
    51: ("Light Drizzle", "🌦️"),
    53: ("Drizzle", "🌦️"),
    55: ("Dense Drizzle", "🌧️"),
    56: ("Freezing Drizzle", "🌧️"),
    57: ("Heavy Freezing Drizzle", "🌧️"),
    61: ("Light Rain", "🌦️"),
    63: ("Rain", "🌧️"),
    65: ("Heavy Rain", "🌧️"),
    66: ("Freezing Rain", "🌧️"),
    67: ("Heavy Freezing Rain", "🌧️"),
    71: ("Light Snow", "🌨️"),
    73: ("Snow", "❄️"),
    75: ("Heavy Snow", "❄️"),
    77: ("Snow Grains", "🌨️"),
    80: ("Rain Showers", "🌦️"),
    81: ("Showers", "🌧️"),
    82: ("Heavy Showers", "⛈️"),
    85: ("Snow Showers", "🌨️"),
    86: ("Heavy Snow Showers", "❄️"),
    95: ("Thunderstorm", "⛈️"),
    96: ("Thunderstorm w/ Hail", "⛈️"),
    99: ("Severe Thunderstorm", "⛈️"),
}


def _aqi_level(aqi: int | None) -> dict[str, str]:
    if aqi is None:
        return {"label": "N/A", "color": "muted"}
    if aqi <= 50:
        return {"label": "Good", "color": "green"}
    if aqi <= 100:
        return {"label": "Moderate", "color": "amber"}
    if aqi <= 150:
        return {"label": "Sensitive", "color": "orange"}
    return {"label": "Unhealthy", "color": "red"}


def _uv_level(uv: float | None) -> str:
    if uv is None:
        return "N/A"
    if uv < 3:
        return "Low"
    if uv < 6:
        return "Moderate"
    if uv < 8:
        return "High"
    if uv < 11:
        return "Very High"
    return "Extreme"


def get_weather_health() -> dict[str, Any]:
    return dict(_last_status)


async def search_locations(query: str) -> list[dict[str, Any]]:
    q = query.strip()
    if len(q) < 2:
        return []
    url = "https://geocoding-api.open-meteo.com/v1/search"
    params = {"name": q, "count": 6, "language": "en", "format": "json"}
    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, params=params) as resp:
            if resp.status != 200:
                return []
            payload = await resp.json()
    results = []
    for item in payload.get("results") or []:
        parts = [item.get("name")]
        if item.get("admin1"):
            parts.append(item["admin1"])
        if item.get("country_code") and item.get("country_code") != "US":
            parts.append(item["country_code"])
        label = ", ".join(p for p in parts if p)
        results.append(
            {
                "label": label,
                "lat": round(float(item["latitude"]), 4),
                "lon": round(float(item["longitude"]), 4),
                "country": item.get("country") or "",
            }
        )
    return results


async def get_weather(
    lat: float,
    lon: float,
    city: str,
    unit: str = "F",
    force: bool = False,
) -> dict[str, Any]:
    unit_key = "C" if str(unit).upper() == "C" else "F"
    cache_key = (round(float(lat), 3), round(float(lon), 3), unit_key)
    now = time.monotonic()

    if not force and cache_key in _cache:
        ts, cached = _cache[cache_key]
        if now - ts < WEATHER_TTL_SECONDS:
            return cached

    temp_unit_param = "celsius" if unit_key == "C" else "fahrenheit"
    wind_unit_param = "kmh" if unit_key == "C" else "mph"

    forecast_url = "https://api.open-meteo.com/v1/forecast"
    forecast_params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,uv_index_max",
        "temperature_unit": temp_unit_param,
        "wind_speed_unit": wind_unit_param,
        "timezone": "auto",
        "forecast_days": 5,
    }

    aqi_url = "https://air-quality-api.open-meteo.com/v1/air-quality"
    aqi_params = {
        "latitude": lat,
        "longitude": lon,
        "current": "us_aqi,pm2_5,uv_index",
        "timezone": "auto",
    }

    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async def _fetch(u: str, p: dict[str, Any]) -> dict[str, Any]:
                async with session.get(u, params=p) as r:
                    r.raise_for_status()
                    return await r.json()

            forecast_data, aqi_data = await asyncio.gather(
                _fetch(forecast_url, forecast_params),
                _fetch(aqi_url, aqi_params),
                return_exceptions=True,
            )

        if isinstance(forecast_data, Exception):
            raise forecast_data

        cur = forecast_data.get("current", {})
        daily = forecast_data.get("daily", {})
        code = int(cur.get("weather_code", 0))
        cond_label, cond_icon = WMO_CODES.get(code, ("Fair", "🌤️"))
        if code == 0 and cur.get("is_day") == 0:
            cond_icon = "🌙"

        aqi_cur = aqi_data.get("current", {}) if isinstance(aqi_data, dict) else {}
        us_aqi = aqi_cur.get("us_aqi")
        us_aqi_int = int(round(us_aqi)) if isinstance(us_aqi, (int, float)) else None
        pm25 = aqi_cur.get("pm2_5")
        uv_cur = aqi_cur.get("uv_index")
        uv_max_list = daily.get("uv_index_max") or []
        uv_val = uv_cur if isinstance(uv_cur, (int, float)) else (uv_max_list[0] if uv_max_list else None)

        days = []
        dates = daily.get("time") or []
        codes = daily.get("weather_code") or []
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        precip = daily.get("precipitation_probability_max") or []
        for idx, d_str in enumerate(dates[:5]):
            d_code = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else 0
            d_label, d_icon = WMO_CODES.get(d_code, ("Fair", "🌤️"))
            try:
                dt = datetime.strptime(d_str, "%Y-%m-%d")
                day_name = "Today" if idx == 0 else dt.strftime("%a")
            except ValueError:
                day_name = d_str
            days.append(
                {
                    "date": d_str,
                    "day": day_name,
                    "icon": d_icon,
                    "condition": d_label,
                    "high": round(highs[idx]) if idx < len(highs) and highs[idx] is not None else None,
                    "low": round(lows[idx]) if idx < len(lows) and lows[idx] is not None else None,
                    "precip": int(precip[idx]) if idx < len(precip) and precip[idx] is not None else 0,
                }
            )

        updated_iso = datetime.now(timezone.utc).isoformat()
        result = {
            "ok": True,
            "city": city,
            "unit": unit_key,
            "wind_unit": "km/h" if unit_key == "C" else "mph",
            "current": {
                "temp": round(cur["temperature_2m"]) if cur.get("temperature_2m") is not None else None,
                "feels_like": round(cur["apparent_temperature"]) if cur.get("apparent_temperature") is not None else None,
                "humidity": int(round(cur["relative_humidity_2m"])) if cur.get("relative_humidity_2m") is not None else None,
                "wind": round(cur["wind_speed_10m"]) if cur.get("wind_speed_10m") is not None else None,
                "condition": cond_label,
                "icon": cond_icon,
            },
            "air_quality": {
                "us_aqi": us_aqi_int,
                "level": _aqi_level(us_aqi_int),
                "pm25": round(float(pm25), 1) if isinstance(pm25, (int, float)) else None,
                "uv_index": round(float(uv_val), 1) if isinstance(uv_val, (int, float)) else None,
                "uv_level": _uv_level(float(uv_val)) if isinstance(uv_val, (int, float)) else "N/A",
            },
            "forecast": days,
            "updated_at": updated_iso,
        }
        _cache[cache_key] = (now, result)
        _last_status.update({"ok": True, "updated_at": updated_iso, "message": f"Open-Meteo OK ({city})"})
        return result
    except Exception as exc:
        _last_status.update({"ok": False, "updated_at": datetime.now(timezone.utc).isoformat(), "message": str(exc)})
        if cache_key in _cache:
            stale = dict(_cache[cache_key][1])
            stale["stale"] = True
            return stale
        return {
            "ok": False,
            "city": city,
            "unit": unit_key,
            "error": "Could not reach Open-Meteo right now.",
        }

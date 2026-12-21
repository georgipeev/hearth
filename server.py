"""Hearth — Family Touchscreen Dashboard (FastAPI server).

Works both standalone (`python server.py`) and auto-mounted under Stony Ln Labs Web Hub (`/hearth/`).
"""

from __future__ import annotations

import asyncio
import copy
import os
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn

from hearth import auth as hearth_auth
from hearth import db
from hearth.config import resolve_config_logo_path
from hearth.registry import DEFAULT_LAYOUT, WIDGET_CATALOG
from hearth.services.calendar_service import get_calendar_data
from hearth.services.daily import get_daily_content
from hearth.services.nest_service import (
    control_thermostat,
    exchange_auth_code,
    get_nest_data,
)
from hearth.services.photos_service import get_cached_photo_path, get_photos_data
from hearth.services.simplisafe_service import (
    complete_auth as simplisafe_complete_auth,
    get_simplisafe_data,
    start_auth as simplisafe_start_auth,
)
from hearth.services.speakers_service import control_speaker, get_speakers_data
from hearth.services.system_status import get_system_status
from hearth.services.weather import get_weather, search_locations

COOKIE_NAME = "hearth_profile"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365 * 10  # 10 years
ALLOWED_LOGO_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
MAX_LOGO_BYTES = 4 * 1024 * 1024  # 4 MB

db.init_db()

app = FastAPI(title="Hearth", description="Stony Ln Family Dashboard")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

PUBLIC_PATHS = {
    "/api/auth/login",
    "/api/auth/logout",
    "/api/health",
    "/api/branding/logo",
    "/api/nest/oauth/callback",
    "/privacy",
    "/terms",
}


def _relative_request_path(request: Request) -> str:
    path = request.url.path or "/"
    root_path = str(request.scope.get("root_path") or "").rstrip("/")
    if root_path and path.startswith(root_path):
        path = path[len(root_path) :] or "/"
    return path


@app.middleware("http")
async def password_gate_middleware(request: Request, call_next):
    if not hearth_auth.is_auth_enabled():
        return await call_next(request)

    rel = _relative_request_path(request)
    if rel in PUBLIC_PATHS or rel.startswith("/static/"):
        return await call_next(request)

    if hearth_auth.is_request_authenticated(request):
        return await call_next(request)

    # Unauthenticated root page -> render Unlock screen directly (works under / and /hearth/)
    if rel in {"", "/"} and request.method == "GET":
        s = db.get_settings()
        return HTMLResponse(
            hearth_auth.render_login_page(
                s.get("brand_title", "Stony Ln"),
                s.get("brand_subtitle", "Hearth"),
                s.get("accent_color", "#f59e0b"),
            ),
            headers={"Cache-Control": "no-store"},
        )

    return JSONResponse({"detail": "Authentication required"}, status_code=401)


def _set_profile_cookie(response: Response, profile_id: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=profile_id,
        max_age=COOKIE_MAX_AGE,
        path="/",
        samesite="lax",
        httponly=False,
    )


def _resolve_profile(request: Request, explicit_profile: str | None = None) -> dict[str, Any]:
    candidate = (
        db.sanitize_profile_id(explicit_profile)
        or db.sanitize_profile_id(request.query_params.get("profile"))
        or db.sanitize_profile_id(request.cookies.get(COOKIE_NAME))
    )
    return db.get_or_create_profile(candidate)


# --- Pydantic Models ---

class LayoutPayload(BaseModel):
    layout: list[dict[str, Any]]


class RenameProfilePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=48)


class SwitchProfilePayload(BaseModel):
    profile_id: str = Field(..., min_length=1, max_length=48)


class CloneProfilePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=48)
    profile_id: str | None = None


class NotePayload(BaseModel):
    text: str = Field(..., min_length=1, max_length=400)
    author: str = Field(default="", max_length=32)
    color: str = Field(default="amber", max_length=16)


class TodoPayload(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)


class CountdownPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=80)
    target_date: str = Field(..., min_length=10, max_length=10)
    icon: str = Field(default="✈️", max_length=4)


class SpeakerControlPayload(BaseModel):
    action: str = Field(..., min_length=1, max_length=24)
    value: float | None = None


class NestControlPayload(BaseModel):
    action: str = Field(..., min_length=1, max_length=24)
    temp: float | None = None
    heat_temp: float | None = None
    cool_temp: float | None = None
    unit: str = Field(default="F", max_length=2)
    mode: str | None = None


class SimpliSafeAuthCompletePayload(BaseModel):
    code_or_url: str = Field(..., min_length=4, max_length=2000)


class LoginPayload(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


# --- Main HTML Entry ---

@app.get("/")
async def index(request: Request):
    profile = _resolve_profile(request)
    resp = FileResponse(
        str(BASE_DIR / "static" / "index.html"),
        headers={"Cache-Control": "no-store"},
    )
    _set_profile_cookie(resp, profile["id"])
    return resp


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": "hearth"}


@app.post("/api/auth/login")
async def auth_login(request: Request, body: LoginPayload):
    ip = hearth_auth.client_ip(request)
    if hearth_auth.is_rate_limited(ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Wait a minute and try again.")
    if not hearth_auth.verify_password(body.password):
        hearth_auth.record_failure(ip)
        await asyncio.sleep(0.4)
        raise HTTPException(status_code=401, detail="Incorrect password.")
    hearth_auth.clear_failures(ip)
    resp = JSONResponse({"ok": True})
    hearth_auth.set_auth_cookie(resp)
    return resp


@app.post("/api/auth/logout")
async def auth_logout():
    resp = JSONResponse({"ok": True})
    hearth_auth.clear_auth_cookie(resp)
    return resp


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_policy():
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Hearth — Privacy Policy</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #0c1017; color: #f3f6fb; max-width: 720px; margin: 0 auto; padding: 48px 24px; line-height: 1.65; }
    h1 { color: #f59e0b; margin-bottom: 6px; }
    h2 { color: #e2e8f0; margin-top: 28px; font-size: 1.15rem; }
    p, li { color: #a6b3c7; }
    a { color: #f59e0b; }
    .meta { font-size: 0.9rem; color: #8493ab; margin-bottom: 28px; }
  </style>
</head>
<body>
  <h1>Hearth Privacy Policy</h1>
  <div class="meta">Stony Ln Family Dashboard &bull; Effective December 2026</div>
  <p>Hearth is a private, self-hosted family dashboard operated exclusively for personal household use at Stony Ln. It is not a commercial service and is not offered to the general public.</p>
  <h2>Data Accessed</h2>
  <p>When explicitly authorized by the household owner, Hearth accesses Google Nest Smart Device Management (SDM) thermostat data (indoor temperature, humidity, HVAC mode, and setpoints) solely to display climate information and adjust thermostat settings from the family's home dashboard.</p>
  <h2>Data Storage &amp; Sharing</h2>
  <ul>
    <li>OAuth tokens and configuration are stored exclusively on the household's own private server.</li>
    <li>Hearth does not sell, share, rent, or transmit personal or Google Nest device data to any third party.</li>
    <li>Hearth does not use Google user data for advertising, profiling, or training AI/ML models.</li>
  </ul>
  <h2>Revoking Access</h2>
  <p>You may revoke Hearth's access to your Google Nest devices at any time from your <a href="https://myaccount.google.com/permissions">Google Account Permissions</a> page or by deleting the local token file on the Hearth server.</p>
  <p style="margin-top:32px;"><a href="./">&larr; Back to Hearth</a></p>
</body>
</html>"""
    )


@app.get("/terms", response_class=HTMLResponse)
async def terms_of_service():
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Hearth — Terms of Service</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #0c1017; color: #f3f6fb; max-width: 720px; margin: 0 auto; padding: 48px 24px; line-height: 1.65; }
    h1 { color: #f59e0b; margin-bottom: 6px; }
    h2 { color: #e2e8f0; margin-top: 28px; font-size: 1.15rem; }
    p { color: #a6b3c7; }
    a { color: #f59e0b; }
    .meta { font-size: 0.9rem; color: #8493ab; margin-bottom: 28px; }
  </style>
</head>
<body>
  <h1>Hearth Terms of Service</h1>
  <div class="meta">Stony Ln Family Dashboard &bull; Effective December 2026</div>
  <p>Hearth is a private, non-commercial personal home automation and organization dashboard operated solely for the Stony Ln household.</p>
  <h2>Personal Use Only</h2>
  <p>Access to this application and its connected smart home integrations (including Google Nest thermostats, family calendars, and local speakers) is restricted to authorized household members.</p>
  <h2>Disclaimer</h2>
  <p>This software is provided "as is" for personal domestic use without warranty of any kind.</p>
  <p style="margin-top:32px;"><a href="./">&larr; Back to Hearth</a></p>
</body>
</html>"""
    )


# --- Bootstrap & Profiles ---

@app.get("/api/bootstrap")
async def bootstrap(request: Request, profile: str | None = Query(default=None)):
    active = _resolve_profile(request, explicit_profile=profile)
    payload = {
        "profile": active,
        "profiles": db.list_profiles(),
        "settings": db.get_settings(),
        "auth_enabled": hearth_auth.is_auth_enabled(),
        "catalog": WIDGET_CATALOG,
        "notes": db.list_notes(),
        "todos": db.list_todos(),
        "countdowns": db.list_countdowns(),
    }
    resp = JSONResponse(payload, headers={"Cache-Control": "no-store"})
    _set_profile_cookie(resp, active["id"])
    return resp


@app.put("/api/profile/layout")
async def save_layout(request: Request, body: LayoutPayload, profile: str | None = Query(default=None)):
    active = _resolve_profile(request, explicit_profile=profile)
    updated = db.update_profile_layout(active["id"], body.layout)
    resp = JSONResponse({"profile": updated, "profiles": db.list_profiles()})
    _set_profile_cookie(resp, updated["id"])
    return resp


@app.post("/api/profile/reset")
async def reset_layout(request: Request, profile: str | None = Query(default=None)):
    active = _resolve_profile(request, explicit_profile=profile)
    updated = db.update_profile_layout(active["id"], copy.deepcopy(DEFAULT_LAYOUT))
    resp = JSONResponse({"profile": updated, "profiles": db.list_profiles()})
    _set_profile_cookie(resp, updated["id"])
    return resp


@app.patch("/api/profile")
async def rename_active_profile(
    request: Request, body: RenameProfilePayload, profile: str | None = Query(default=None)
):
    active = _resolve_profile(request, explicit_profile=profile)
    updated = db.rename_profile(active["id"], body.name)
    resp = JSONResponse({"profile": updated, "profiles": db.list_profiles()})
    _set_profile_cookie(resp, updated["id"])
    return resp


@app.post("/api/profiles/switch")
async def switch_profile(body: SwitchProfilePayload):
    pid = db.sanitize_profile_id(body.profile_id)
    if not pid:
        raise HTTPException(status_code=400, detail="Invalid profile ID")
    target = db.get_or_create_profile(pid)
    resp = JSONResponse({"profile": target, "profiles": db.list_profiles()})
    _set_profile_cookie(resp, target["id"])
    return resp


@app.post("/api/profiles/clone")
async def clone_profile(request: Request, body: CloneProfilePayload, profile: str | None = Query(default=None)):
    active = _resolve_profile(request, explicit_profile=profile)
    created = db.clone_profile(active["id"], body.name, body.profile_id)
    resp = JSONResponse({"profile": created, "profiles": db.list_profiles()})
    _set_profile_cookie(resp, created["id"])
    return resp


@app.delete("/api/profiles/{profile_id}")
async def delete_profile(request: Request, profile_id: str):
    if not db.delete_profile(profile_id):
        raise HTTPException(status_code=400, detail="Cannot delete profile (must keep at least one).")
    remaining = db.list_profiles()
    next_profile = db.get_or_create_profile(remaining[0]["id"]) if remaining else db.get_or_create_profile(None)
    resp = JSONResponse({"profile": next_profile, "profiles": db.list_profiles()})
    if request.cookies.get(COOKIE_NAME) == profile_id:
        _set_profile_cookie(resp, next_profile["id"])
    return resp


# --- Settings & Branding ---

@app.get("/api/settings")
async def get_settings():
    return db.get_settings()


@app.patch("/api/settings")
async def patch_settings(patch: dict[str, Any]):
    return db.update_settings(patch)


@app.get("/api/branding/logo")
async def get_branding_logo():
    # 1. Prefer local logo path configured in config.yaml
    cfg_logo = resolve_config_logo_path()
    if cfg_logo is not None:
        return FileResponse(str(cfg_logo), headers={"Cache-Control": "no-store"})

    # 2. Next check logo uploaded through Settings UI
    settings = db.get_settings()
    logo_name = settings.get("logo_filename")
    if isinstance(logo_name, str) and logo_name:
        candidate = (db.DATA_DIR / logo_name).resolve()
        try:
            if candidate.is_relative_to(db.DATA_DIR.resolve()) and candidate.is_file():
                return FileResponse(str(candidate), headers={"Cache-Control": "no-store"})
        except ValueError:
            pass

    # 3. Default Hearth SVG emblem
    return FileResponse(
        str(BASE_DIR / "static" / "assets" / "default-logo.svg"),
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/branding/logo")
async def upload_branding_logo(file: UploadFile = File(...)):
    orig_name = file.filename or "logo.png"
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_LOGO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported logo format '{ext}'. Use PNG, JPG, WEBP, or SVG.",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file.")
    if len(content) > MAX_LOGO_BYTES:
        raise HTTPException(status_code=400, detail="Logo file must be under 4 MB.")

    db.DATA_DIR.mkdir(parents=True, exist_ok=True)
    for old in db.DATA_DIR.glob("custom_logo.*"):
        try:
            old.unlink()
        except OSError:
            pass

    target_name = f"custom_logo{ext}"
    (db.DATA_DIR / target_name).write_bytes(content)
    updated = db.update_settings({"logo_filename": target_name})
    return {"ok": True, "settings": updated}


@app.delete("/api/branding/logo")
async def reset_branding_logo():
    for old in db.DATA_DIR.glob("custom_logo.*"):
        try:
            old.unlink()
        except OSError:
            pass
    updated = db.update_settings({"logo_filename": None})
    return {"ok": True, "settings": updated}


# --- Weather (Open-Meteo) ---

@app.get("/api/weather")
async def weather(force: bool = Query(default=False)):
    settings = db.get_settings()
    return await get_weather(
        lat=float(settings.get("weather_lat", 42.3601)),
        lon=float(settings.get("weather_lon", -71.0589)),
        city=str(settings.get("weather_city", "Boston, MA")),
        unit=str(settings.get("temp_unit", "F")),
        force=force,
    )


@app.get("/api/weather/search")
async def weather_search(q: str = Query(default="")):
    return {"results": await search_locations(q)}


# --- Sticky Notes ---

@app.get("/api/notes")
async def list_notes():
    return {"notes": db.list_notes()}


@app.post("/api/notes")
async def create_note(body: NotePayload):
    note = db.add_note(body.text, body.author, body.color)
    return {"note": note, "notes": db.list_notes()}


@app.post("/api/notes/{note_id}/pin")
async def pin_note(note_id: str):
    if not db.toggle_note_pin(note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"notes": db.list_notes()}


@app.delete("/api/notes/{note_id}")
async def remove_note(note_id: str):
    if not db.delete_note(note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"notes": db.list_notes()}


# --- To-Do List ---

@app.get("/api/todos")
async def list_todos():
    return {"todos": db.list_todos()}


@app.post("/api/todos")
async def create_todo(body: TodoPayload):
    todo = db.add_todo(body.text)
    return {"todo": todo, "todos": db.list_todos()}


@app.post("/api/todos/{todo_id}/toggle")
async def toggle_todo(todo_id: str):
    if not db.toggle_todo(todo_id):
        raise HTTPException(status_code=404, detail="To-do not found")
    return {"todos": db.list_todos()}


@app.delete("/api/todos/{todo_id}")
async def remove_todo(todo_id: str):
    if not db.delete_todo(todo_id):
        raise HTTPException(status_code=404, detail="To-do not found")
    return {"todos": db.list_todos()}


@app.post("/api/todos/clear-completed")
async def clear_todos():
    removed = db.clear_completed_todos()
    return {"removed": removed, "todos": db.list_todos()}


# --- Calendar & Countdowns ---

async def _merged_countdowns(force_calendar: bool = False) -> dict[str, Any]:
    manual = db.list_countdowns()
    dismissed = db.list_dismissed_countdown_ids()
    cal_data = await get_calendar_data(force=force_calendar)
    cal_trips = [t for t in (cal_data.get("trips") or []) if t["id"] not in dismissed]
    hidden_count = sum(1 for t in (cal_data.get("trips") or []) if t["id"] in dismissed)

    merged = cal_trips + manual
    merged.sort(key=lambda item: (item.get("target_date", "9999-99-99"), item.get("title", "").lower()))
    return {
        "countdowns": merged,
        "hidden_count": hidden_count,
    }


@app.get("/api/calendar")
async def calendar_events(force: bool = Query(default=False)):
    return await get_calendar_data(force=force)


# --- Apple Shared Album Photos ---

@app.get("/api/photos")
async def photos_list(force: bool = Query(default=False)):
    return await get_photos_data(force=force)


@app.get("/api/photos/image/{photo_id}")
async def photo_image(photo_id: str):
    path = await get_cached_photo_path(photo_id)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(
        str(path),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/countdowns")
async def list_countdowns(force: bool = Query(default=False)):
    return await _merged_countdowns(force_calendar=force)


@app.post("/api/countdowns")
async def create_countdown(body: CountdownPayload):
    item = db.add_countdown(body.title, body.target_date, body.icon)
    merged = await _merged_countdowns(force_calendar=False)
    return {"countdown": item, **merged}


@app.delete("/api/countdowns/{countdown_id}")
async def remove_countdown(countdown_id: str):
    if countdown_id.startswith("cal-"):
        db.dismiss_countdown(countdown_id)
    elif not db.delete_countdown(countdown_id):
        raise HTTPException(status_code=404, detail="Countdown not found")
    return await _merged_countdowns(force_calendar=False)


@app.post("/api/countdowns/restore-hidden")
async def restore_hidden_countdowns():
    restored = db.restore_dismissed_countdowns()
    merged = await _merged_countdowns(force_calendar=False)
    return {"restored": restored, **merged}


# --- Google Nest Thermostat (SDM API) ---

@app.get("/api/nest")
async def nest_status(force: bool = Query(default=False)):
    return await get_nest_data(force=force)


@app.get("/api/nest/oauth/callback", response_class=HTMLResponse)
async def nest_oauth_callback(
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
):
    if error or not code:
        return HTMLResponse(
            f"""<!DOCTYPE html><html><body style="font-family:system-ui;background:#0c1017;color:#f3f6fb;padding:40px;text-align:center;">
            <h2>Nest Authorization Cancelled</h2>
            <p style="color:#9aa7bc;">{error or "No authorization code received."}</p>
            <p><a href="../../../" style="color:#f59e0b;">Return to Hearth</a></p>
            </body></html>""",
            status_code=400,
        )
    try:
        await exchange_auth_code(code)
    except Exception as exc:
        return HTMLResponse(
            f"""<!DOCTYPE html><html><body style="font-family:system-ui;background:#0c1017;color:#f3f6fb;padding:40px;text-align:center;">
            <h2>Nest Token Exchange Failed</h2>
            <p style="color:#f87171;">{exc}</p>
            <p><a href="../../../" style="color:#f59e0b;">Return to Hearth</a></p>
            </body></html>""",
            status_code=400,
        )
    return HTMLResponse(
        """<!DOCTYPE html><html><head><meta http-equiv="refresh" content="1;url=../../../"></head>
        <body style="font-family:system-ui;background:#0c1017;color:#f3f6fb;padding:48px;text-align:center;">
        <h2 style="color:#4ade80;">✓ Nest Thermostat Connected!</h2>
        <p style="color:#9aa7bc;">Returning to Hearth…</p>
        <p><a href="../../../" style="color:#f59e0b;">Open Hearth now</a></p>
        </body></html>"""
    )


@app.post("/api/nest/{device_id}/control")
async def nest_control(device_id: str, body: NestControlPayload):
    try:
        return await control_thermostat(
            device_id=device_id,
            action=body.action,
            temp=body.temp,
            unit=body.unit,
            mode=body.mode,
            heat_temp=body.heat_temp,
            cool_temp=body.cool_temp,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Thermostat not found")
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


# --- SimpliSafe Security & Sensors ---

@app.get("/api/simplisafe")
async def simplisafe_status(force: bool = Query(default=False)):
    return await get_simplisafe_data(force=force)


@app.post("/api/simplisafe/auth/start")
async def simplisafe_auth_start():
    try:
        return simplisafe_start_auth()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/simplisafe/auth/complete")
async def simplisafe_auth_complete(body: SimpliSafeAuthCompletePayload):
    try:
        return await simplisafe_complete_auth(body.code_or_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


# --- Google Home / Cast Speakers (Now Playing) ---

@app.get("/api/speakers")
async def speakers_status(force: bool = Query(default=False)):
    return await asyncio.to_thread(get_speakers_data, force)


@app.post("/api/speakers/{speaker_id}/control")
async def speakers_control(speaker_id: str, body: SpeakerControlPayload):
    try:
        return await asyncio.to_thread(control_speaker, speaker_id, body.action, body.value)
    except KeyError:
        raise HTTPException(status_code=404, detail="Speaker not connected")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Daily Joke & Trivia ---

@app.get("/api/daily")
async def daily(refresh: bool = Query(default=False)):
    return await get_daily_content(refresh=refresh)


# --- System Status ---

@app.get("/api/system-status")
async def system_status():
    return get_system_status()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)

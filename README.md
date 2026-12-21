# Hearth — Family Touchscreen Dashboard

A self-hosted family organization dashboard designed to run on a Raspberry Pi touchscreen in kiosk mode while remaining accessible from phones, tablets, and laptops on your home network.

## Features (Phase 1)
- **Touchscreen Window Manager**: Unlock **Edit Layout** to drag, resize, add, and remove app windows with touch or mouse.
- **Per-Client Persistent Layouts**: Each browser automatically keeps its own layout via a long-lived `hearth_profile` cookie backed by SQLite, with `?profile=<name>` URL pinning for Raspberry Pi kiosks.
- **Custom Branding**: Upload a custom **Stony Ln** logo (PNG, SVG, JPG, WEBP), edit the family title, and pick an accent color directly from Settings.
- **Live Built-In Apps & Integrations**:
  - **Clock** (12h/24h, optional seconds, time-of-day greeting)
  - **Weather & Air Quality** (live Open-Meteo conditions, 5-day forecast, US AQI, PM2.5, UV index, city search)
  - **Family Calendar** (read-only Google/Apple `.ics` feeds with Day / 7-column Week time-grid / Month / 12-month Year zoom views)
  - **Countdowns** (auto-detects upcoming multi-day vacations & trips from Calendar plus custom milestones)
  - **Family Photos** (Apple iCloud Shared Album slideshow with local JPEG caching & Fit/Fill toggle)
  - **Now Playing** (local LAN Google Home / Cast speaker discovery via `pychromecast` with playback & volume slider controls)
  - **Nest Thermostat** (Google SDM API with built-in OAuth callback, live temp/humidity, modes, and touch controls)
  - **Sticky Notes** (shared family note board with color tags & pinning)
  - **Daily Joke & Trivia** (family-friendly daily fetch + offline bank, tap-to-reveal)
  - **To-Do List** (optional toggleable checklist—add from a phone, tap to check off on the wall)
  - **System Status** (compact color-coded dots for host health, Pi CPU temperature, and integration sync)
- **Web Hub Ready**: Includes `webapp.json` and uses relative URLs so it auto-mounts under **Stony Ln Labs Web Hub** (`/hearth/`).

## Configuration (`config.yaml`)
Copy `config.example.yaml` to `config.yaml` in the project root (`config.yaml` is gitignored so your secret URLs and credentials stay local).

- **Branding**: set `branding.title`, `branding.subtitle`, `branding.accent_color`, and `branding.logo_path` (path to a local PNG/SVG/JPG/WEBP graphic for your Stony Ln logo).
- **Calendars**: add one or more Google/Apple `.ics` feed URLs under `calendars:`.
- **Automatic Trip Countdowns**: configure `countdowns.min_days` and `countdowns.keywords` to auto-detect upcoming vacations from your calendars.

## Quick Start

### Standalone
```bash
cd hearth
pip install -r requirements.txt
python server.py
```
Then open `http://localhost:8000/`.

### Via Stony Ln Labs Web Hub
Run `webhub/hub.py` from the parent directory (`e:\python`) or `webhub/` — Hearth is auto-discovered at `/hearth/`.

### Raspberry Pi Kiosk Tip
Launch Chromium with a pinned profile URL so the wall display always loads its dedicated layout even if browser cookies are reset:
```bash
chromium-browser --kiosk "http://localhost:8000/?profile=kitchen-kiosk"
```

## Phase 2 Roadmap (Integrations)
- Apple iCloud Calendar (read-only) + automatic Vacation Countdown detection
- Apple iCloud Shared Photo Album slideshow with local caching
- Google Home speakers "Now Playing" (local LAN via `pychromecast`)
- Google Nest Thermostat (Google SDM API)
- SimpliSafe alarm & sensor status
- Smart Lights quick controls

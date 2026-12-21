"""SQLite persistence layer for Hearth."""

from __future__ import annotations

import copy
import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hearth.config import get_config, resolve_config_logo_path
from hearth.registry import DEFAULT_LAYOUT, WIDGET_BY_TYPE

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "hearth.db"

_LOCK = threading.RLock()

DEFAULT_SETTINGS: dict[str, Any] = {
    "brand_title": "Stony Ln",
    "brand_subtitle": "Hearth",
    "accent_color": "#f59e0b",
    "time_format": "12h",
    "show_seconds": False,
    "temp_unit": "F",
    "weather_city": "Boston, MA",
    "weather_lat": 42.3601,
    "weather_lon": -71.0589,
    "weather_configured": False,
    "logo_filename": None,
}

DEFAULT_NOTES: list[dict[str, str]] = [
    {
        "text": "Welcome to Hearth! Tap 'Edit Layout' in the top bar to drag, resize, or add apps.",
        "author": "Hearth",
        "color": "amber",
    },
    {
        "text": "Open Hearth from your phone to post notes or check off to-dos from anywhere in the house.",
        "author": "Tip",
        "color": "sky",
    },
]

DEFAULT_COUNTDOWNS: list[dict[str, str]] = [
    {
        "title": "Spring Vacation",
        "target_date": "2027-04-15",
        "icon": "🏝️",
        "source": "manual",
    },
    {
        "title": "Fall Trip",
        "target_date": "2027-10-12",
        "icon": "✈️",
        "source": "manual",
    },
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with _LOCK:
        with _connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS profiles (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    layout_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sticky_notes (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    author TEXT NOT NULL DEFAULT '',
                    color TEXT NOT NULL DEFAULT 'amber',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS todos (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS countdowns (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    target_date TEXT NOT NULL,
                    icon TEXT NOT NULL DEFAULT '✈️',
                    source TEXT NOT NULL DEFAULT 'manual',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dismissed_countdowns (
                    id TEXT PRIMARY KEY,
                    dismissed_at TEXT NOT NULL
                );
                """
            )

            # Seed starter notes only on brand-new database
            note_count = conn.execute("SELECT COUNT(*) FROM sticky_notes").fetchone()[0]
            initialized = conn.execute(
                "SELECT value FROM settings WHERE key = '_seeded'"
            ).fetchone()
            if initialized is None:
                if note_count == 0:
                    for item in DEFAULT_NOTES:
                        conn.execute(
                            """
                            INSERT INTO sticky_notes (id, text, author, color, pinned, created_at)
                            VALUES (?, ?, ?, ?, 0, ?)
                            """,
                            (
                                uuid.uuid4().hex[:10],
                                item["text"],
                                item["author"],
                                item["color"],
                                _now_iso(),
                            ),
                        )
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES ('_seeded', 'true')"
                )


def sanitize_profile_id(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip()).strip("-").lower()
    if not cleaned:
        return None
    return cleaned[:48]


def sanitize_layout(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return copy.deepcopy(DEFAULT_LAYOUT)
    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        wtype = str(raw.get("type") or "")
        meta = WIDGET_BY_TYPE.get(wtype)
        if not meta:
            continue
        wid = str(raw.get("id") or f"w-{wtype}-{uuid.uuid4().hex[:6]}")
        if wid in seen_ids:
            wid = f"{wid}-{uuid.uuid4().hex[:4]}"
        seen_ids.add(wid)

        w = max(meta["min_w"], min(12, int(raw.get("w", meta["default_w"]))))
        h = max(meta["min_h"], min(12, int(raw.get("h", meta["default_h"]))))
        x = max(0, min(12 - w, int(raw.get("x", 0))))
        y = max(0, min(40, int(raw.get("y", 0))))
        cleaned.append({"id": wid, "type": wtype, "x": x, "y": y, "w": w, "h": h})
    return cleaned


# --- Settings ---

def get_settings() -> dict[str, Any]:
    cfg = get_config()
    branding = cfg.get("branding") or {}
    clock = cfg.get("clock") or {}
    weather = cfg.get("weather") or {}

    result = dict(DEFAULT_SETTINGS)
    # Layer config.yaml values on top of defaults
    if branding.get("title"):
        result["brand_title"] = str(branding["title"])
    if branding.get("subtitle"):
        result["brand_subtitle"] = str(branding["subtitle"])
    if branding.get("accent_color"):
        result["accent_color"] = str(branding["accent_color"])
    if clock.get("time_format") in {"12h", "24h"}:
        result["time_format"] = clock["time_format"]
    if isinstance(clock.get("show_seconds"), bool):
        result["show_seconds"] = clock["show_seconds"]
    if weather.get("city"):
        result["weather_city"] = str(weather["city"])
    if isinstance(weather.get("lat"), (int, float)):
        result["weather_lat"] = float(weather["lat"])
    if isinstance(weather.get("lon"), (int, float)):
        result["weather_lon"] = float(weather["lon"])
    if weather.get("temp_unit") in {"F", "C"}:
        result["temp_unit"] = weather["temp_unit"]

    # Layer explicit UI overrides saved in SQLite
    with _LOCK, _connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    for row in rows:
        if row["key"].startswith("_"):
            continue
        try:
            result[row["key"]] = json.loads(row["value"])
        except json.JSONDecodeError:
            result[row["key"]] = row["value"]

    result["config_logo_path"] = str(branding.get("logo_path") or "")
    result["config_logo_active"] = resolve_config_logo_path() is not None
    return result


def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    allowed = set(DEFAULT_SETTINGS.keys())
    with _LOCK, _connect() as conn:
        for k, v in patch.items():
            if k not in allowed:
                continue
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (k, json.dumps(v)),
            )
    return get_settings()


# --- Profiles ---

def _row_to_profile(row: sqlite3.Row) -> dict[str, Any]:
    try:
        layout = json.loads(row["layout_json"])
    except json.JSONDecodeError:
        layout = copy.deepcopy(DEFAULT_LAYOUT)
    return {
        "id": row["id"],
        "name": row["name"],
        "layout": sanitize_layout(layout),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_or_create_profile(profile_id: str | None = None, default_name: str | None = None) -> dict[str, Any]:
    pid = sanitize_profile_id(profile_id)
    with _LOCK, _connect() as conn:
        if pid:
            row = conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
            if row:
                return _row_to_profile(row)
        else:
            pid = f"device-{uuid.uuid4().hex[:8]}"

        existing_count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
        if default_name:
            name = default_name.strip()[:48] or pid
        elif pid in {"kiosk", "kitchen-kiosk", "wall", "pi"}:
            name = "Kitchen Wall"
        elif existing_count == 0:
            name = "Main Display"
        else:
            name = f"Display {existing_count + 1}"

        now = _now_iso()
        layout = copy.deepcopy(DEFAULT_LAYOUT)
        conn.execute(
            """
            INSERT INTO profiles (id, name, layout_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, name, json.dumps(layout), now, now),
        )
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
        return _row_to_profile(row)


def list_profiles() -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT id, name, updated_at, created_at FROM profiles ORDER BY created_at ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def update_profile_layout(profile_id: str, layout: list[dict[str, Any]]) -> dict[str, Any]:
    profile = get_or_create_profile(profile_id)
    clean_layout = sanitize_layout(layout)
    now = _now_iso()
    with _LOCK, _connect() as conn:
        conn.execute(
            "UPDATE profiles SET layout_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(clean_layout), now, profile["id"]),
        )
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile["id"],)).fetchone()
        return _row_to_profile(row)


def rename_profile(profile_id: str, name: str) -> dict[str, Any]:
    profile = get_or_create_profile(profile_id)
    clean_name = name.strip()[:48] or profile["name"]
    now = _now_iso()
    with _LOCK, _connect() as conn:
        conn.execute(
            "UPDATE profiles SET name = ?, updated_at = ? WHERE id = ?",
            (clean_name, now, profile["id"]),
        )
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile["id"],)).fetchone()
        return _row_to_profile(row)


def clone_profile(source_id: str, new_name: str, new_id: str | None = None) -> dict[str, Any]:
    src = get_or_create_profile(source_id)
    pid = sanitize_profile_id(new_id) or f"device-{uuid.uuid4().hex[:8]}"
    clean_name = new_name.strip()[:48] or f"{src['name']} Copy"
    now = _now_iso()
    with _LOCK, _connect() as conn:
        # Ensure unique ID
        if conn.execute("SELECT 1 FROM profiles WHERE id = ?", (pid,)).fetchone():
            pid = f"{pid}-{uuid.uuid4().hex[:4]}"
        conn.execute(
            """
            INSERT INTO profiles (id, name, layout_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, clean_name, json.dumps(src["layout"]), now, now),
        )
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
        return _row_to_profile(row)


def delete_profile(profile_id: str) -> bool:
    pid = sanitize_profile_id(profile_id)
    if not pid:
        return False
    with _LOCK, _connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
        if count <= 1:
            return False
        cur = conn.execute("DELETE FROM profiles WHERE id = ?", (pid,))
        return cur.rowcount > 0


# --- Sticky Notes ---

def list_notes() -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM sticky_notes ORDER BY pinned DESC, created_at DESC"
        ).fetchall()
    return [
        {
            "id": r["id"],
            "text": r["text"],
            "author": r["author"],
            "color": r["color"],
            "pinned": bool(r["pinned"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def add_note(text: str, author: str = "", color: str = "amber") -> dict[str, Any]:
    allowed_colors = {"amber", "sky", "sage", "coral", "lavender"}
    safe_color = color if color in allowed_colors else "amber"
    nid = uuid.uuid4().hex[:10]
    now = _now_iso()
    with _LOCK, _connect() as conn:
        conn.execute(
            """
            INSERT INTO sticky_notes (id, text, author, color, pinned, created_at)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (nid, text.strip()[:400], author.strip()[:32], safe_color, now),
        )
    return {
        "id": nid,
        "text": text.strip()[:400],
        "author": author.strip()[:32],
        "color": safe_color,
        "pinned": False,
        "created_at": now,
    }


def toggle_note_pin(note_id: str) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute(
            "UPDATE sticky_notes SET pinned = CASE WHEN pinned = 1 THEN 0 ELSE 1 END WHERE id = ?",
            (note_id,),
        )
        return cur.rowcount > 0


def delete_note(note_id: str) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM sticky_notes WHERE id = ?", (note_id,))
        return cur.rowcount > 0


# --- To-Do List ---

def list_todos() -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM todos ORDER BY done ASC, created_at DESC"
        ).fetchall()
    return [
        {
            "id": r["id"],
            "text": r["text"],
            "done": bool(r["done"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def add_todo(text: str) -> dict[str, Any]:
    tid = uuid.uuid4().hex[:10]
    now = _now_iso()
    clean = text.strip()[:200]
    with _LOCK, _connect() as conn:
        conn.execute(
            "INSERT INTO todos (id, text, done, created_at) VALUES (?, ?, 0, ?)",
            (tid, clean, now),
        )
    return {"id": tid, "text": clean, "done": False, "created_at": now}


def toggle_todo(todo_id: str) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute(
            "UPDATE todos SET done = CASE WHEN done = 1 THEN 0 ELSE 1 END WHERE id = ?",
            (todo_id,),
        )
        return cur.rowcount > 0


def delete_todo(todo_id: str) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
        return cur.rowcount > 0


def clear_completed_todos() -> int:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM todos WHERE done = 1")
        return cur.rowcount


# --- Countdowns ---

def list_countdowns() -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM countdowns ORDER BY target_date ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def add_countdown(title: str, target_date: str, icon: str = "✈️") -> dict[str, Any]:
    cid = uuid.uuid4().hex[:10]
    now = _now_iso()
    clean_title = title.strip()[:80]
    clean_icon = (icon or "✈️").strip()[:4] or "✈️"
    with _LOCK, _connect() as conn:
        conn.execute(
            """
            INSERT INTO countdowns (id, title, target_date, icon, source, created_at)
            VALUES (?, ?, ?, ?, 'manual', ?)
            """,
            (cid, clean_title, target_date.strip()[:10], clean_icon, now),
        )
    return {
        "id": cid,
        "title": clean_title,
        "target_date": target_date.strip()[:10],
        "icon": clean_icon,
        "source": "manual",
        "created_at": now,
    }


def delete_countdown(countdown_id: str) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM countdowns WHERE id = ?", (countdown_id,))
        return cur.rowcount > 0


def list_dismissed_countdown_ids() -> set[str]:
    with _LOCK, _connect() as conn:
        rows = conn.execute("SELECT id FROM dismissed_countdowns").fetchall()
    return {r["id"] for r in rows}


def dismiss_countdown(countdown_id: str) -> None:
    with _LOCK, _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO dismissed_countdowns (id, dismissed_at) VALUES (?, ?)",
            (countdown_id, _now_iso()),
        )


def restore_dismissed_countdowns() -> int:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM dismissed_countdowns")
        return cur.rowcount

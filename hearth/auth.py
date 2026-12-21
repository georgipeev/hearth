"""Simple single-password cookie authentication for Hearth."""

from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import time
from collections import defaultdict
from typing import Any

from fastapi import Request, Response

from hearth.config import get_config
from hearth.db import DATA_DIR

AUTH_COOKIE_NAME = "hearth_auth"
AUTH_COOKIE_MAX_AGE = 60 * 60 * 24 * 365 * 10  # 10 years
SECRET_FILE = DATA_DIR / "auth_secret.key"

_cached_secret: bytes | None = None
_failed_attempts: dict[str, list[float]] = defaultdict(list)
RATE_WINDOW_SEC = 60.0
MAX_FAILS_PER_WINDOW = 12


def _get_secret_key() -> bytes:
    global _cached_secret
    if _cached_secret is not None:
        return _cached_secret
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if SECRET_FILE.is_file():
        raw = SECRET_FILE.read_text(encoding="utf-8").strip()
        if raw:
            _cached_secret = raw.encode("utf-8")
            return _cached_secret
    generated = secrets.token_hex(32)
    SECRET_FILE.write_text(generated, encoding="utf-8")
    _cached_secret = generated.encode("utf-8")
    return _cached_secret


def get_auth_config() -> dict[str, Any]:
    cfg = get_config()
    raw = cfg.get("auth") or {}
    return {
        "password": str(raw.get("password") or ""),
        "bypass_localhost": bool(raw.get("bypass_localhost", False)),
    }


def is_auth_enabled() -> bool:
    return bool(get_auth_config()["password"])


def _expected_token(password: str) -> str:
    key = _get_secret_key()
    pw_hash = hashlib.sha256(password.encode("utf-8")).hexdigest().encode("utf-8")
    return hmac.new(key, pw_hash, hashlib.sha256).hexdigest()


def verify_password(candidate: str) -> bool:
    password = get_auth_config()["password"]
    if not password:
        return True
    return hmac.compare_digest(candidate.encode("utf-8"), password.encode("utf-8"))


def is_request_authenticated(request: Request) -> bool:
    ac = get_auth_config()
    password = ac["password"]
    if not password:
        return True
    if ac["bypass_localhost"]:
        host = request.client.host if request.client else ""
        if host in {"127.0.0.1", "::1", "localhost"} and not request.headers.get("x-forwarded-for"):
            return True
    cookie_val = request.cookies.get(AUTH_COOKIE_NAME) or ""
    if not cookie_val:
        return False
    expected = _expected_token(password)
    return hmac.compare_digest(cookie_val, expected)


def set_auth_cookie(response: Response) -> None:
    password = get_auth_config()["password"]
    if not password:
        return
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=_expected_token(password),
        max_age=AUTH_COOKIE_MAX_AGE,
        path="/",
        samesite="lax",
        httponly=True,
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(key=AUTH_COOKIE_NAME, path="/")


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_rate_limited(ip: str) -> bool:
    now = time.monotonic()
    recent = [t for t in _failed_attempts[ip] if now - t < RATE_WINDOW_SEC]
    _failed_attempts[ip] = recent
    return len(recent) >= MAX_FAILS_PER_WINDOW


def record_failure(ip: str) -> None:
    _failed_attempts[ip].append(time.monotonic())


def clear_failures(ip: str) -> None:
    _failed_attempts.pop(ip, None)


def render_login_page(brand_title: str, brand_subtitle: str, accent_color: str) -> str:
    title_esc = html.escape(brand_title or "Stony Ln")
    sub_esc = html.escape(brand_subtitle or "Hearth")
    accent_esc = html.escape(accent_color or "#f59e0b")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Unlock {sub_esc} — {title_esc}</title>
  <link rel="icon" type="image/svg+xml" href="static/assets/default-logo.svg" />
  <link rel="stylesheet" href="static/css/keyboard.css" />
  <style>
    :root {{
      --bg-0: #0c1017;
      --bg-1: #131924;
      --accent: {accent_esc};
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      min-height: 100vh;
      display: grid;
      place-items: center;
      padding: 20px;
      font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
      color: #f3f6fb;
      background:
        radial-gradient(circle at 25% 20%, color-mix(in srgb, var(--accent) 18%, transparent), transparent 48%),
        radial-gradient(circle at 80% 80%, rgba(56, 189, 248, 0.14), transparent 45%),
        linear-gradient(155deg, var(--bg-0), var(--bg-1));
    }}
    .card {{
      width: min(390px, 100%);
      background: rgba(22, 29, 41, 0.88);
      border: 1px solid rgba(255, 255, 255, 0.11);
      border-radius: 22px;
      padding: 32px 28px;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.52);
      backdrop-filter: blur(18px);
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 18px;
      text-align: center;
    }}
    .logo-box {{
      width: 68px;
      height: 68px;
      border-radius: 18px;
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid rgba(255, 255, 255, 0.14);
      display: grid;
      place-items: center;
      overflow: hidden;
      padding: 4px;
    }}
    .logo-box img {{
      width: 100%;
      height: 100%;
      object-fit: contain;
    }}
    h1 {{
      font-size: 24px;
      font-weight: 800;
      letter-spacing: -0.02em;
      color: #fff;
    }}
    .sub {{
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--accent);
      margin-top: 3px;
    }}
    .hint {{
      font-size: 13.5px;
      color: #a6b3c7;
      line-height: 1.45;
    }}
    form {{
      width: 100%;
      display: flex;
      flex-direction: column;
      gap: 11px;
    }}
    input[type="password"] {{
      width: 100%;
      padding: 13px 15px;
      border-radius: 12px;
      border: 1px solid rgba(255, 255, 255, 0.16);
      background: rgba(0, 0, 0, 0.34);
      color: #fff;
      font-size: 15px;
      outline: none;
    }}
    input[type="password"]:focus {{
      border-color: var(--accent);
      box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent);
    }}
    form button {{
      width: 100%;
      padding: 13px;
      border-radius: 12px;
      border: none;
      background: var(--accent);
      color: #111827;
      font-size: 15px;
      font-weight: 800;
      cursor: pointer;
    }}
    form button:hover {{ filter: brightness(1.07); }}
    form button:disabled {{ opacity: 0.6; cursor: wait; }}
    .err {{
      min-height: 18px;
      font-size: 13px;
      font-weight: 600;
      color: #fca5a5;
    }}
  </style>
</head>
<body>
  <main class="card">
    <div class="logo-box">
      <img src="api/branding/logo" alt="{title_esc}" />
    </div>
    <div>
      <h1>{title_esc}</h1>
      <div class="sub">{sub_esc}</div>
    </div>
    <p class="hint">Enter the family password to unlock this device.</p>
    <form id="loginForm">
      <input id="pwInput" type="password" placeholder="Password" autocomplete="current-password" autofocus required />
      <button id="submitBtn" type="submit">Unlock {sub_esc}</button>
      <div class="err" id="errMsg"></div>
    </form>
  </main>
  <script>
    const form = document.getElementById("loginForm");
    const pw = document.getElementById("pwInput");
    const btn = document.getElementById("submitBtn");
    const err = document.getElementById("errMsg");
    form.addEventListener("submit", async (e) => {{
      e.preventDefault();
      err.textContent = "";
      btn.disabled = true;
      try {{
        const res = await fetch("api/auth/login", {{
          method: "POST",
          credentials: "same-origin",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ password: pw.value }}),
        }});
        if (res.ok) {{
          window.location.reload();
          return;
        }}
        const data = await res.json().catch(() => ({{}}));
        err.textContent = data.detail || "Incorrect password.";
        pw.select();
      }} catch (_) {{
        err.textContent = "Could not reach Hearth server.";
      }} finally {{
        btn.disabled = false;
      }}
    }});
  </script>
  <script type="module" src="static/js/keyboard.js"></script>
</body>
</html>"""

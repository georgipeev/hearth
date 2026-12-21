"""Apple iCloud Shared Album photo fetcher & local disk cache for Hearth.

Supports:
1. Modern Apple CloudKit Shared Album links (`https://photos.icloud.com/shared/album/<shortGUID>`
   or `https://www.icloud.com/photos/#<shortGUID>`) via CloudKit anonymousPublicAccess.
2. Classic iCloud Shared Streams links (`https://www.icloud.com/sharedalbum/#<token>`)
   via Apple's webstream + webasseturls endpoints.

Downloaded JPEGs are cached on disk under `data/photos_cache/` so the Raspberry Pi
serves them quickly and avoids broken signed CDN links.
"""

from __future__ import annotations

import base64
import hashlib
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

from hearth.config import get_config
from hearth.db import DATA_DIR

CACHE_DIR = DATA_DIR / "photos_cache"
CK_PUBLIC_BASE = "https://ckdatabasews.icloud.com/database/1/com.apple.photos.cloud/production/public"

_cache: dict[str, Any] = {
    "key": None,
    "ts": 0.0,
    "album_title": "",
    "photos": [],
    "url_map": {},  # photo_id -> current signed download URL
    "expires_at": None,
    "updated_at": None,
}

_health: dict[str, Any] = {
    "ok": None,
    "configured": False,
    "updated_at": None,
    "message": "Not configured",
}


def _photos_cfg() -> dict[str, Any]:
    cfg = get_config()
    raw = (cfg.get("integrations") or {}).get("photos") or {}
    return {
        "enabled": bool(raw.get("enabled", False)),
        "url": str(raw.get("icloud_shared_album_url") or "").strip(),
        "refresh_minutes": max(2, min(240, int(raw.get("refresh_minutes", 15)))),
        "slide_seconds": max(4, min(300, int(raw.get("slide_seconds", 15)))),
        "shuffle": bool(raw.get("shuffle", False)),
    }


def get_photos_health() -> dict[str, Any]:
    pc = _photos_cfg()
    if not pc["enabled"] or not pc["url"]:
        return {
            "ok": None,
            "configured": False,
            "updated_at": None,
            "message": "Not configured in config.yaml",
        }
    return dict(_health)


def _parse_album_url(url: str) -> tuple[str, str]:
    """Return (kind, token) where kind is 'cloudkit' or 'webstream'."""
    u = url.strip()
    # Modern: https://photos.icloud.com/shared/album/<shortGUID>
    m = re.search(r"photos\.icloud\.com/shared/album/([A-Za-z0-9_-]+)", u)
    if m:
        return "cloudkit", m.group(1)
    # Modern share link: https://www.icloud.com/photos/#<shortGUID>
    m = re.search(r"icloud\.com/photos/#([A-Za-z0-9_-]+)", u)
    if m:
        return "cloudkit", m.group(1)
    # Classic shared album: https://www.icloud.com/sharedalbum/#<token>
    m = re.search(r"icloud\.com/sharedalbum/(?:[^#]*)#([A-Za-z0-9_-]+)", u)
    if m:
        return "webstream", m.group(1)
    # Fallback: last path or hash segment
    seg = u.split("#")[-1].rstrip("/").split("/")[-1]
    kind = "cloudkit" if len(seg) >= 20 else "webstream"
    return kind, seg


def _decode_b64_text(val: Any) -> str:
    if not isinstance(val, str) or not val:
        return ""
    try:
        return base64.b64decode(val).decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""


def _pick_ck_jpeg_derivative(fields: dict[str, Any]) -> tuple[str | None, int | None, int | None]:
    """Pick the best browser-friendly JPEG derivative URL from a CloudKit record."""
    # Prefer MedRes (crisp 1080p-2048px, fast on Pi) or FullRes, fallback to ThumbRes
    candidates = [
        ("resJPEGMedRes", "resJPEGMedWidth", "resJPEGMedHeight"),
        ("resJPEGFullRes", "resJPEGFullWidth", "resJPEGFullHeight"),
        ("resJPEGThumbRes", "resJPEGThumbWidth", "resJPEGThumbHeight"),
        ("resOriginalRes", "resOriginalWidth", "resOriginalHeight"),
    ]
    for res_key, w_key, h_key in candidates:
        res_field = fields.get(res_key)
        if not isinstance(res_field, dict):
            continue
        val = res_field.get("value")
        if not isinstance(val, dict):
            continue
        dl_url = val.get("downloadURL")
        if not dl_url:
            continue
        # Avoid HEIC original if we can, unless it's literally the only resource
        if res_key == "resOriginalRes":
            item_type = str((fields.get("itemType") or {}).get("value") or "").lower()
            if "heic" in item_type or "heif" in item_type or "quicktime" in item_type or "movie" in item_type:
                continue
        w = (fields.get(w_key) or {}).get("value")
        h = (fields.get(h_key) or {}).get("value")
        return str(dl_url), (int(w) if isinstance(w, (int, float)) else None), (int(h) if isinstance(h, (int, float)) else None)
    return None, None, None


async def _fetch_cloudkit_album(session: aiohttp.ClientSession, short_guid: str) -> dict[str, Any]:
    # 1. Resolve shortGUID to zone + anonymousPublicAccess token + partition URL
    resolve_url = f"{CK_PUBLIC_BASE}/records/resolve"
    resolve_params = {"sharing_url_key": short_guid}
    resolve_body = {"shortGUIDs": [{"value": short_guid, "shouldFetchRootRecord": True}]}

    async with session.post(resolve_url, params=resolve_params, json=resolve_body) as resp:
        if resp.status != 200:
            raise RuntimeError(f"iCloud resolve returned HTTP {resp.status}")
        data = await resp.json()

    results = data.get("results") or []
    if not results:
        raise RuntimeError("Album not found or link expired")
    info = results[0]
    if info.get("serverErrorCode"):
        raise RuntimeError(f"{info.get('serverErrorCode')}: {info.get('reason', 'Album unavailable')}")

    apa = info.get("anonymousPublicAccess")
    if not isinstance(apa, dict) or not apa.get("token") or not apa.get("databasePartition"):
        raise RuntimeError("Album is not set to 'Anyone with link' (anonymous access unavailable)")

    zone_id = info["zoneID"]
    token = apa["token"]
    partition = str(apa["databasePartition"]).rstrip("/")

    share_fields = (info.get("share") or {}).get("fields") or {}
    album_title = str((share_fields.get("cloudkit.title") or {}).get("value") or "Family Photos")
    expiry_ms = (share_fields.get("expiryDate") or {}).get("value")
    expires_at = (
        datetime.fromtimestamp(expiry_ms / 1000.0, tz=timezone.utc).isoformat()
        if isinstance(expiry_ms, (int, float))
        else None
    )

    # 2. Query CPLAsset + CPLMaster records (with pagination)
    query_url = f"{partition}/database/1/com.apple.photos.cloud/production/shared/records/query"
    query_params = {
        "remapEnums": "true",
        "sharing_url_key": short_guid,
        "publicAccessAuthToken": token,
    }

    masters: dict[str, dict[str, Any]] = {}
    assets: list[dict[str, Any]] = []
    marker: str | None = None

    for _ in range(12):  # Up to ~600 records safely
        q_body: dict[str, Any] = {
            "zoneID": zone_id,
            "query": {
                "recordType": "CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted",
                "filterBy": [
                    {
                        "fieldName": "direction",
                        "comparator": "EQUALS",
                        "fieldValue": {"value": "DESCENDING", "type": "STRING"},
                    }
                ],
            },
            "resultsLimit": 50,
        }
        if marker:
            q_body["continuationMarker"] = marker

        async with session.post(query_url, params=query_params, json=q_body) as r2:
            if r2.status != 200:
                raise RuntimeError(f"iCloud query returned HTTP {r2.status}")
            qdata = await r2.json()

        for rec in qdata.get("records") or []:
            rt = rec.get("recordType")
            if rt == "CPLMaster":
                masters[rec["recordName"]] = rec
            elif rt == "CPLAsset":
                assets.append(rec)

        marker = qdata.get("continuationMarker")
        if not marker:
            break

    photos: list[dict[str, Any]] = []
    url_map: dict[str, str] = {}
    seen_ids: set[str] = set()

    # Pair each CPLAsset with its CPLMaster (fallback to unpaired masters if needed)
    paired_masters: set[str] = set()
    for asset in assets:
        af = asset.get("fields") or {}
        if (af.get("isDeleted") or {}).get("value") == 1 or (af.get("isHidden") or {}).get("value") == 1:
            continue
        master_ref = ((af.get("masterRef") or {}).get("value") or {}).get("recordName")
        master = masters.get(master_ref) if master_ref else None
        mf = (master or {}).get("fields") or {}
        if master_ref:
            paired_masters.add(master_ref)

        # Prefer edited JPEG on asset, otherwise master JPEG
        dl_url, width, height = _pick_ck_jpeg_derivative(af)
        if not dl_url:
            dl_url, width, height = _pick_ck_jpeg_derivative(mf)
        if not dl_url:
            continue

        raw_id = asset.get("recordName") or master_ref or dl_url
        pid = hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:16]
        if pid in seen_ids:
            continue
        seen_ids.add(pid)

        ts_ms = (af.get("assetDate") or {}).get("value") or (mf.get("importDate") or {}).get("value")
        date_iso = (
            datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).date().isoformat()
            if isinstance(ts_ms, (int, float))
            else None
        )
        caption = _decode_b64_text((af.get("captionEnc") or {}).get("value"))

        url_map[pid] = dl_url
        photos.append(
            {
                "id": pid,
                "caption": caption,
                "date": date_iso,
                "width": width,
                "height": height,
                "image_url": f"api/photos/image/{pid}",
            }
        )

    for m_name, master in masters.items():
        if m_name in paired_masters:
            continue
        mf = master.get("fields") or {}
        dl_url, width, height = _pick_ck_jpeg_derivative(mf)
        if not dl_url:
            continue
        pid = hashlib.sha1(m_name.encode("utf-8")).hexdigest()[:16]
        if pid in seen_ids:
            continue
        seen_ids.add(pid)
        url_map[pid] = dl_url
        photos.append(
            {
                "id": pid,
                "caption": "",
                "date": None,
                "width": width,
                "height": height,
                "image_url": f"api/photos/image/{pid}",
            }
        )

    return {
        "album_title": album_title,
        "photos": photos,
        "url_map": url_map,
        "expires_at": expires_at,
    }


async def _fetch_webstream_album(session: aiohttp.ClientSession, token: str) -> dict[str, Any]:
    host = "p23-sharedstreams.icloud.com"
    headers = {"Content-Type": "application/json", "Origin": "https://www.icloud.com"}

    for _ in range(3):
        url = f"https://{host}/{token}/sharedstreams/webstream"
        async with session.post(url, json={"streamCtag": None}, headers=headers) as resp:
            if resp.status == 330:
                new_host = resp.headers.get("X-Apple-MMe-Host")
                if not new_host:
                    try:
                        new_host = (await resp.json()).get("X-Apple-MMe-Host")
                    except Exception:
                        pass
                if new_host:
                    host = new_host
                    continue
            if resp.status != 200:
                raise RuntimeError(f"iCloud webstream returned HTTP {resp.status}")
            stream_data = await resp.json()
            break
    else:
        raise RuntimeError("Too many iCloud host redirects")

    raw_photos = stream_data.get("photos") or []
    guids = [p["photoGuid"] for p in raw_photos if p.get("photoGuid")]
    if not guids:
        return {
            "album_title": stream_data.get("streamName") or "Family Photos",
            "photos": [],
            "url_map": {},
            "expires_at": None,
        }

    asset_url = f"https://{host}/{token}/sharedstreams/webasseturls"
    async with session.post(asset_url, json={"photoGuids": guids}, headers=headers) as r2:
        if r2.status != 200:
            raise RuntimeError(f"iCloud webasseturls returned HTTP {r2.status}")
        asset_data = await r2.json()

    items_map = asset_data.get("items") or {}
    photos: list[dict[str, Any]] = []
    url_map: dict[str, str] = {}

    for p in raw_photos:
        if p.get("mediaAssetType") == "video":
            continue
        derivs = p.get("derivatives") or {}
        best_checksum = None
        best_w = 0
        best_h = 0
        for d in derivs.values():
            if not isinstance(d, dict) or not d.get("checksum"):
                continue
            w = int(d.get("width") or 0)
            h = int(d.get("height") or 0)
            if w > best_w and w <= 2200:
                best_w, best_h, best_checksum = w, h, d["checksum"]
        if not best_checksum:
            for d in derivs.values():
                if isinstance(d, dict) and d.get("checksum"):
                    best_checksum = d["checksum"]
                    best_w = int(d.get("width") or 0)
                    best_h = int(d.get("height") or 0)
                    break
        if not best_checksum or best_checksum not in items_map:
            continue
        item = items_map[best_checksum]
        loc = item.get("url_location")
        path = item.get("url_path")
        if not loc or not path:
            continue
        dl_url = f"https://{loc}{path}"
        pid = hashlib.sha1(str(p.get("photoGuid") or best_checksum).encode("utf-8")).hexdigest()[:16]
        url_map[pid] = dl_url
        date_str = str(p.get("dateCreated") or "")[:10] or None
        photos.append(
            {
                "id": pid,
                "caption": str(p.get("caption") or "").strip(),
                "date": date_str,
                "width": best_w or None,
                "height": best_h or None,
                "image_url": f"api/photos/image/{pid}",
            }
        )

    return {
        "album_title": stream_data.get("streamName") or "Family Photos",
        "photos": photos,
        "url_map": url_map,
        "expires_at": None,
    }


def _cleanup_stale_cache(valid_ids: set[str]) -> None:
    if not CACHE_DIR.is_dir():
        return
    for p in CACHE_DIR.glob("*.jpg"):
        if p.stem not in valid_ids:
            try:
                p.unlink()
            except OSError:
                pass


async def get_photos_data(force: bool = False) -> dict[str, Any]:
    pc = _photos_cfg()
    if not pc["enabled"] or not pc["url"]:
        _health.update(
            {
                "ok": None,
                "configured": False,
                "updated_at": None,
                "message": "Not configured in config.yaml",
            }
        )
        return {
            "ok": True,
            "configured": False,
            "album_title": "Family Photos",
            "photos": [],
            "slide_seconds": pc["slide_seconds"],
            "shuffle": pc["shuffle"],
            "expires_at": None,
            "updated_at": None,
        }

    ttl = pc["refresh_minutes"] * 60
    cache_key = pc["url"]
    now_mono = time.monotonic()

    if not force and _cache["key"] == cache_key and (now_mono - _cache["ts"] < ttl):
        return {
            "ok": True,
            "configured": True,
            "album_title": _cache["album_title"],
            "photos": _cache["photos"],
            "slide_seconds": pc["slide_seconds"],
            "shuffle": pc["shuffle"],
            "expires_at": _cache["expires_at"],
            "updated_at": _cache["updated_at"],
        }

    kind, token = _parse_album_url(pc["url"])
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            if kind == "cloudkit":
                result = await _fetch_cloudkit_album(session, token)
            else:
                result = await _fetch_webstream_album(session, token)

        updated_iso = datetime.now(timezone.utc).isoformat()
        _cache.update(
            {
                "key": cache_key,
                "ts": now_mono,
                "album_title": result["album_title"],
                "photos": result["photos"],
                "url_map": result["url_map"],
                "expires_at": result["expires_at"],
                "updated_at": updated_iso,
            }
        )

        _cleanup_stale_cache(set(result["url_map"].keys()))

        count = len(result["photos"])
        _health.update(
            {
                "ok": True,
                "configured": True,
                "updated_at": updated_iso,
                "message": f"{result['album_title']} OK ({count} photo{'s' if count != 1 else ''})",
            }
        )

        return {
            "ok": True,
            "configured": True,
            "album_title": result["album_title"],
            "photos": result["photos"],
            "slide_seconds": pc["slide_seconds"],
            "shuffle": pc["shuffle"],
            "expires_at": result["expires_at"],
            "updated_at": updated_iso,
        }
    except Exception as exc:
        _health.update(
            {
                "ok": False,
                "configured": True,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "message": str(exc),
            }
        )
        if _cache["key"] == cache_key and _cache["photos"]:
            return {
                "ok": True,
                "stale": True,
                "configured": True,
                "album_title": _cache["album_title"],
                "photos": _cache["photos"],
                "slide_seconds": pc["slide_seconds"],
                "shuffle": pc["shuffle"],
                "expires_at": _cache["expires_at"],
                "updated_at": _cache["updated_at"],
                "error": str(exc),
            }
        return {
            "ok": False,
            "configured": True,
            "album_title": "Family Photos",
            "photos": [],
            "slide_seconds": pc["slide_seconds"],
            "shuffle": pc["shuffle"],
            "error": str(exc),
        }


async def get_cached_photo_path(photo_id: str) -> Path | None:
    if not re.fullmatch(r"[a-f0-9]{16}", photo_id):
        return None
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    local_file = CACHE_DIR / f"{photo_id}.jpg"
    if local_file.is_file() and local_file.stat().st_size > 0:
        return local_file

    # Ensure album metadata is loaded
    if photo_id not in _cache["url_map"]:
        await get_photos_data(force=False)
    dl_url = _cache["url_map"].get(photo_id)
    if not dl_url:
        await get_photos_data(force=True)
        dl_url = _cache["url_map"].get(photo_id)
    if not dl_url:
        return None

    timeout = aiohttp.ClientTimeout(total=25)
    headers = {"User-Agent": "Mozilla/5.0"}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(dl_url) as resp:
            if resp.status != 200:
                # Signed URL may have expired; refresh album metadata once and retry
                await get_photos_data(force=True)
                retry_url = _cache["url_map"].get(photo_id)
                if not retry_url:
                    return None
                async with session.get(retry_url) as resp2:
                    if resp2.status != 200:
                        return None
                    raw = await resp2.read()
            else:
                raw = await resp.read()

    if not raw:
        return None
    tmp_file = CACHE_DIR / f"{photo_id}.tmp"
    tmp_file.write_bytes(raw)
    tmp_file.replace(local_file)
    return local_file

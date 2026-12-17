#!/usr/bin/env python3
"""Local Shadow SQLite Replica of Content Hub Server (~/.contenthub_bridge/local_hub.db).
Mirrors Content Hub's core content tables 1-to-1 so work continues smoothly offline:
  - profiles, posts, platform_skills, knowledge_categories, knowledge_items,
    workspace_notes, ops_products, profile_bindings
  - outbox_queue (durable offline write queue -> auto-flushes when server returns)
  - sync_meta (tracks last_pull_at, last_push_at, server_online)
"""
import datetime as dt
import hashlib
import io
import json
import mimetypes
import os
import shutil
import sqlite3
import struct
import urllib.error
import urllib.request
import uuid

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "local_hub.db")
MEDIA_CACHE_DIR = os.path.join(BASE_DIR, "media_cache")
os.makedirs(MEDIA_CACHE_DIR, exist_ok=True)


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_local_db() -> None:
    with get_db() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                chrome_profile_dir TEXT DEFAULT '',
                chrome_profile_name TEXT DEFAULT '',
                eagle_tag TEXT DEFAULT '',
                brand_voice TEXT DEFAULT '',
                accounts_json TEXT DEFAULT '{}',
                urls_json TEXT DEFAULT '{}',
                channels_json TEXT DEFAULT '[]',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS posts (
                id TEXT PRIMARY KEY,
                profile_id TEXT DEFAULT '',
                platform TEXT DEFAULT '',
                title TEXT DEFAULT '',
                caption TEXT DEFAULT '',
                status TEXT DEFAULT 'draft',
                scheduled_date TEXT DEFAULT '',
                scheduled_time TEXT DEFAULT '',
                media_json TEXT DEFAULT '[]',
                post_url TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                sync_state TEXT DEFAULT 'synced',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS platform_skills (
                id TEXT PRIMARY KEY,
                platform TEXT DEFAULT '',
                name TEXT DEFAULT '',
                category TEXT DEFAULT '',
                content TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS knowledge_categories (
                id TEXT PRIMARY KEY,
                name TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS knowledge_items (
                id TEXT PRIMARY KEY,
                category_id TEXT DEFAULT '',
                profile_id TEXT DEFAULT '',
                title TEXT DEFAULT '',
                content TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS workspace_notes (
                id TEXT PRIMARY KEY,
                profile_id TEXT DEFAULT '',
                title TEXT DEFAULT '',
                category TEXT DEFAULT '',
                content TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS ops_products (
                id TEXT PRIMARY KEY,
                name TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS profile_bindings (
                device_id TEXT PRIMARY KEY,
                machine_name TEXT DEFAULT '',
                chrome_profile_dir TEXT DEFAULT '',
                chrome_profile_name TEXT DEFAULT '',
                channels_json TEXT DEFAULT '[]',
                notifications_json TEXT DEFAULT '{}',
                metrics_json TEXT DEFAULT '{}',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS outbox_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                method TEXT NOT NULL DEFAULT 'POST',
                path TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                auth_token TEXT DEFAULT '',
                note TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                retries INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_meta (
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS dom_drift_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                action TEXT NOT NULL,
                missing_key TEXT DEFAULT '',
                url TEXT DEFAULT '',
                snapshot_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS anti_tasks (
                id TEXT PRIMARY KEY,
                server_task_id TEXT DEFAULT '',
                post_id TEXT DEFAULT '',
                ref_code TEXT DEFAULT '',
                profile_id TEXT DEFAULT '',
                channel_id TEXT DEFAULT '',
                source TEXT DEFAULT 'xeon',
                brief TEXT DEFAULT '',
                media_type TEXT DEFAULT 'image',
                candidates_json TEXT DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'pending',
                result_json TEXT DEFAULT '{}',
                reply_text TEXT DEFAULT '',
                beeped INTEGER NOT NULL DEFAULT 0,
                trigger_sig TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS media_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_token TEXT UNIQUE NOT NULL,
                post_id TEXT DEFAULT '',
                eagle_id TEXT DEFAULT '',
                filename TEXT NOT NULL,
                cache_path TEXT NOT NULL,
                mime_type TEXT DEFAULT 'image/jpeg',
                uploaded_url TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                retries INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS hot_threads (
                id TEXT PRIMARY KEY,
                profile_id TEXT DEFAULT '',
                status TEXT DEFAULT 'new',
                author_handle TEXT DEFAULT '',
                content TEXT DEFAULT '',
                post_url TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS agent_messages (
                id TEXT PRIMARY KEY,
                sender TEXT DEFAULT '',
                recipient TEXT DEFAULT '',
                topic TEXT DEFAULT '',
                post_id TEXT DEFAULT '',
                content TEXT DEFAULT '',
                raw_json TEXT DEFAULT '{}',
                created_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS sync_conflicts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT NOT NULL,
                reason TEXT DEFAULT '',
                local_json TEXT DEFAULT '{}',
                server_json TEXT DEFAULT '{}',
                resolved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )
        # Safe schema migration for existing local_hub.db
        cols = {r["name"] for r in db.execute("PRAGMA table_info(posts)").fetchall()}
        if "base_updated_at" not in cols:
            db.execute("ALTER TABLE posts ADD COLUMN base_updated_at TEXT DEFAULT ''")


DEFAULT_SELECTORS = {
    "version": "2026.12.06-default",
    "fb": {
        "composer_open_texts": ["tạo bài viết", "create post", "bạn đang nghĩ gì"],
        "textbox_selectors": [
            'div[role="dialog"] div[role="textbox"][contenteditable="true"]',
            'div[role="textbox"][contenteditable="true"]',
            'div[contenteditable="true"]',
        ],
        "file_input": 'input[type="file"]',
        "schedule_texts": ["đặt ngày và giờ", "set date and time", "lên lịch", "schedule"],
        "reply_texts": ["phản hồi", "trả lời", "reply"],
    },
    "threads": {
        "composer_open_texts": ["what’s new?", "what's new?", "có gì mới?", "new thread", "post"],
        "textbox_selectors": [
            'div[role="dialog"] div[role="textbox"][contenteditable="true"]',
            'div[role="textbox"][contenteditable="true"]',
            'div[contenteditable="true"]',
        ],
        "file_input": 'input[type="file"]',
    },
    "ig": {
        "composer_open_texts": ["create", "tạo", "new post", "bài viết mới"],
        "textbox_selectors": [
            'div[aria-label*="Write a caption"]',
            'div[aria-label*="Viết chú thích"]',
            'div[role="textbox"][contenteditable="true"]',
            "textarea",
        ],
        "file_input": 'input[type="file"]',
    },
    "tiktok": {
        "composer_open_texts": ["tải lên", "upload"],
        "textbox_selectors": [
            'div.public-DraftEditor-content[contenteditable="true"]',
            'div[role="textbox"][contenteditable="true"]',
            'div[contenteditable="true"]',
        ],
        "file_input": 'input[type="file"]',
    },
}


def get_selectors() -> dict:
    raw = get_meta("platform_selectors", "")
    if raw:
        try:
            remote = json.loads(raw)
            if isinstance(remote, dict):
                merged = dict(DEFAULT_SELECTORS)
                for k, v in remote.items():
                    if isinstance(v, dict) and isinstance(merged.get(k), dict):
                        merged[k] = {**merged[k], **v}
                    else:
                        merged[k] = v
                return merged
        except Exception:
            pass
    return dict(DEFAULT_SELECTORS)


def record_dom_drift(platform: str, action: str, missing_key: str, url: str, snapshot: dict, auth_token: str = "") -> dict:
    now = _now()
    with get_db() as db:
        cur = db.execute(
            "INSERT INTO dom_drift_logs(platform, action, missing_key, url, snapshot_json, created_at) VALUES(?,?,?,?,?,?)",
            (platform, action, missing_key, url[:400], json.dumps(snapshot or {}, ensure_ascii=False), now),
        )
        db.execute("DELETE FROM dom_drift_logs WHERE id NOT IN (SELECT id FROM dom_drift_logs ORDER BY id DESC LIMIT 100)")
    enqueue_outbox(
        method="POST",
        path="/api/dom-drift",
        payload={
            "platform": platform,
            "action": action,
            "missing_key": missing_key,
            "url": url[:400],
            "snapshot": snapshot or {},
            "reported_at": now,
        },
        auth_token=auth_token,
        note=f"DOM_DRIFT:{platform}:{action}:{missing_key}",
    )
    return {"ok": True, "drift_id": cur.lastrowid, "queued_for_server": True}


def set_meta(key: str, value: str) -> None:
    with get_db() as db:
        db.execute(
            "INSERT INTO sync_meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def get_meta(key: str, default: str = "") -> str:
    with get_db() as db:
        row = db.execute("SELECT value FROM sync_meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def save_auth_token(token: str) -> None:
    if token:
        set_meta("auth_token", token)


def get_effective_auth_token(override: str = "") -> str:
    """Resolve best auth token: explicit override -> permanent ch_pat_ from bridge_config.json -> stored session token."""
    if override and str(override).strip():
        return str(override).strip()
    try:
        cfg_p = os.path.join(BASE_DIR, "bridge_config.json")
        if os.path.isfile(cfg_p):
            cfg = json.load(open(cfg_p, "r", encoding="utf-8"))
            pat = str(cfg.get("api_token") or cfg.get("inverter_token") or "").strip()
            if pat:
                return pat
    except Exception:
        pass
    return get_meta("auth_token", "")


def enqueue_outbox(method: str, path: str, payload: dict, auth_token: str = "", note: str = "") -> dict:
    if auth_token:
        save_auth_token(auth_token)
    now = _now()
    with get_db() as db:
        # Collapse duplicate pending /api/devices/sync for same device_id to avoid queue bloat
        if path == "/api/devices/sync" and isinstance(payload, dict) and payload.get("device_id"):
            did = str(payload["device_id"])
            existing = db.execute(
                "SELECT id, payload_json FROM outbox_queue WHERE status='pending' AND path='/api/devices/sync' ORDER BY id DESC LIMIT 10"
            ).fetchall()
            for row in existing:
                try:
                    prev = json.loads(row["payload_json"] or "{}")
                    if prev.get("device_id") == did:
                        db.execute(
                            "UPDATE outbox_queue SET payload_json=?, auth_token=?, note=?, created_at=? WHERE id=?",
                            (json.dumps(payload, ensure_ascii=False), auth_token, note, now, row["id"]),
                        )
                        pcount = int(db.execute("SELECT COUNT(*) AS c FROM outbox_queue WHERE status='pending'").fetchone()["c"])
                        return {"queued": True, "id": row["id"], "deduped": True, "pending_count": pcount}
                except Exception:
                    pass

        # Mirror local post status update immediately into local_hub.db so offline UI reflects it!
        if path.startswith("/api/posts/") and path.endswith("/done"):
            pid = path.split("/")[3]
            db.execute(
                "UPDATE posts SET status='posted', post_url=?, sync_state='pending', updated_at=? WHERE id=?",
                (str(payload.get("post_url") or ""), now, pid),
            )
        elif path.startswith("/api/posts/") and method.upper() == "PATCH":
            pid = path.split("/")[3]
            if payload.get("status"):
                db.execute(
                    "UPDATE posts SET status=?, sync_state='pending', updated_at=? WHERE id=?",
                    (str(payload["status"]), now, pid),
                )

        cur = db.execute(
            "INSERT INTO outbox_queue(method, path, payload_json, auth_token, note, status, retries, created_at) VALUES(?,?,?,?,?,'pending',0,?)",
            (method.upper(), path, json.dumps(payload or {}, ensure_ascii=False), auth_token, note, now),
        )
        # Keep outbox bounded to 200 items max
        db.execute(
            "DELETE FROM outbox_queue WHERE status='pending' AND id NOT IN (SELECT id FROM outbox_queue WHERE status='pending' ORDER BY id DESC LIMIT 200)"
        )
        pcount = int(db.execute("SELECT COUNT(*) AS c FROM outbox_queue WHERE status='pending'").fetchone()["c"])
        return {"queued": True, "id": cur.lastrowid, "pending_count": pcount}


def count_pending_outbox() -> int:
    with get_db() as db:
        row = db.execute("SELECT COUNT(*) AS c FROM outbox_queue WHERE status='pending'").fetchone()
        return int(row["c"]) if row else 0


def _http_json(base_url: str, method: str, path: str, token: str = "", body: dict | None = None, timeout: float = 8.0):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{base_url.rstrip('/')}{path}", data=data, headers=headers, method=method.upper())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, (json.loads(raw) if raw.strip() else {})


def _http_multipart_upload(base_url: str, file_path: str, filename: str, token: str = "", timeout: float = 25.0) -> tuple[int, dict]:
    """Upload a local media binary to Xeon POST /api/media/upload using pure stdlib multipart/form-data."""
    boundary = f"----ContentHubBoundary{uuid.uuid4().hex}"
    mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with open(file_path, "rb") as f:
        file_bytes = f.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
        f"Content-Type: {mime_type}\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
        "User-Agent": "ContentHub-MacCompanion/3.7",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/media/upload",
        data=body,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, (json.loads(raw) if raw.strip() else {})


def count_pending_media_outbox() -> int:
    with get_db() as db:
        row = db.execute("SELECT COUNT(*) AS c FROM media_outbox WHERE status='pending'").fetchone()
        return int(row["c"]) if row else 0


def _rewrite_media_token_in_local_state(local_token: str, cache_preview_url: str, real_url: str) -> None:
    """After uploading a queued offline binary to Xeon, replace its placeholder token & cache URL in outbox_queue and local posts."""
    with get_db() as db:
        qrows = db.execute("SELECT id, payload_json FROM outbox_queue WHERE status='pending'").fetchall()
        for qr in qrows:
            raw = qr["payload_json"] or ""
            if local_token in raw or cache_preview_url in raw:
                updated = raw.replace(local_token, real_url).replace(cache_preview_url, real_url)
                db.execute("UPDATE outbox_queue SET payload_json=? WHERE id=?", (updated, qr["id"]))
        prows = db.execute("SELECT id, media_json, raw_json FROM posts WHERE media_json LIKE ? OR raw_json LIKE ?", (f"%{local_token}%", f"%{cache_preview_url}%")).fetchall()
        for pr in prows:
            mj = (pr["media_json"] or "").replace(local_token, real_url).replace(cache_preview_url, real_url)
            rj = (pr["raw_json"] or "").replace(local_token, real_url).replace(cache_preview_url, real_url)
            db.execute("UPDATE posts SET media_json=?, raw_json=? WHERE id=?", (mj, rj, pr["id"]))


_SAN_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


def _strip_png_chunks_local(content: bytes) -> tuple[bytes, bool]:
    sig = b"\x89PNG\r\n\x1a\n"
    if not content.startswith(sig):
        return content, False
    keep = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"bKGD"}
    out = bytearray(sig)
    pos, n, stripped = 8, len(content), False
    while pos + 12 <= n:
        length, ctype = struct.unpack(">I4s", content[pos:pos + 8])
        end = pos + 12 + length
        if end > n:
            return content, False
        if ctype in keep:
            out.extend(content[pos:end])
        else:
            stripped = True
        pos = end
        if ctype == b"IEND":
            break
    return (bytes(out), True) if stripped and len(out) > 32 else (content, False)


def _strip_jpeg_segments_local(content: bytes) -> tuple[bytes, bool]:
    if not content.startswith(b"\xff\xd8"):
        return content, False
    out = bytearray(b"\xff\xd8")
    pos, n, stripped = 2, len(content), False
    while pos + 2 <= n:
        if content[pos] != 0xFF:
            return content, False
        while pos < n and content[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = content[pos]
        pos += 1
        if marker == 0xD9:
            out.extend(b"\xff\xd9")
            break
        if marker == 0x01 or (0xD0 <= marker <= 0xD7):
            out.extend(bytes([0xFF, marker]))
            continue
        if marker == 0xDA:
            out.extend(b"\xff\xda")
            out.extend(content[pos:])
            break
        if pos + 2 > n:
            return content, False
        seg_len = struct.unpack(">H", content[pos:pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            return content, False
        seg_payload = content[pos + 2:pos + seg_len]
        drop = marker in (0xE1, 0xEB, 0xEC, 0xED, 0xFE)
        if marker == 0xE2 and (b"jumb" in seg_payload[:64].lower() or b"c2pa" in seg_payload[:64].lower()):
            drop = True
        if drop:
            stripped = True
        else:
            out.extend(bytes([0xFF, marker]))
            out.extend(content[pos:pos + seg_len])
        pos += seg_len
    return (bytes(out), True) if stripped and len(out) > 64 else (content, False)


def _read_bytes_cloud_safe(file_path: str, retries: int = 3) -> bytes:
    """Read local or macOS Google Drive FileProvider cloud-placeholder file cleanly (retries transient EDEADLK/EAGAIN/ETIMEDOUT)."""
    import time as _t
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            with open(file_path, "rb") as f:
                data = f.read()
            if data:
                return data
        except OSError as exc:
            last_exc = exc
            if exc.errno in (11, 35, 60, 5):  # EDEADLK, EAGAIN, ETIMEDOUT, EIO (macOS FileProvider hydrating)
                _t.sleep(0.4 * (attempt + 1))
                continue
            raise
    if last_exc:
        raise last_exc
    raise OSError(f"File rỗng hoặc chưa tải từ Google Drive: {file_path}")


def sanitize_image_to_clean_web(file_path: str, max_dim: int = 2048, jpeg_quality: int = 92) -> tuple[bytes, str, dict]:
    """
    Decode pure pixels via Pillow into a fresh Image (stripping 100% of C2PA/caBX, IPTC, XMP, EXIF, GPS metadata)
    and re-encode crisp web JPEG (or clean PNG if truly transparent). Leaves original Eagle file untouched.
    """
    ext = os.path.splitext(file_path)[1].lower()
    raw = _read_bytes_cloud_safe(file_path)
    orig_size = len(raw)
    if ext not in _SAN_IMAGE_EXTS:
        return raw, ext, {"sanitized": False, "method": "passthrough"}

    try:
        try:
            import pillow_heif  # type: ignore
            pillow_heif.register_heif_opener()
        except Exception:
            pass
        from PIL import Image, ImageOps  # type: ignore

        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            if max_dim and max(im.size) > max_dim:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            has_real_alpha = False
            rgba = None
            if im.mode in ("RGBA", "LA") or ("transparency" in im.info):
                rgba = im.convert("RGBA")
                a_min, _ = rgba.getchannel("A").getextrema()
                has_real_alpha = a_min < 250
            out = io.BytesIO()
            if has_real_alpha and rgba is not None:
                clean_im = Image.frombytes("RGBA", rgba.size, rgba.tobytes())
                clean_im.save(out, format="PNG", optimize=True)
                new_ext = ".png"
            else:
                rgb = im.convert("RGB")
                clean_im = Image.frombytes("RGB", rgb.size, rgb.tobytes())
                clean_im.save(out, format="JPEG", quality=jpeg_quality, subsampling=0, optimize=True)
                new_ext = ".jpg"
            clean_bytes = out.getvalue()
            if clean_bytes:
                return clean_bytes, new_ext, {
                    "sanitized": True,
                    "method": "pillow_pixel_reencode",
                    "orig_size": orig_size,
                    "new_size": len(clean_bytes),
                }
    except Exception:
        pass

    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        cleaned, did = _strip_png_chunks_local(raw)
        return cleaned, ".png", {"sanitized": did, "method": "pure_png_chunk_strip", "orig_size": orig_size, "new_size": len(cleaned)}
    if raw.startswith(b"\xff\xd8"):
        cleaned, did = _strip_jpeg_segments_local(raw)
        return cleaned, ".jpg", {"sanitized": did, "method": "pure_jpeg_segment_strip", "orig_size": orig_size, "new_size": len(cleaned)}
    return raw, ext, {"sanitized": False, "method": "passthrough"}


def stage_local_media_file(file_path: str, post_id: str = "", eagle_id: str = "", clean_name: str = "") -> dict:
    """Copy/sanitize a local Eagle image/video into ~/.contenthub_bridge/media_cache/ and register a durable media_outbox item."""
    if not file_path or not os.path.isfile(file_path):
        raise FileNotFoundError(f"Không tìm thấy file media cục bộ: {file_path}")
    orig_base = os.path.basename(file_path)
    orig_ext = os.path.splitext(orig_base)[1].lower() or ".jpg"
    safe_stem = "".join(c if (c.isalnum() or c in "-_") else "-" for c in (clean_name or os.path.splitext(orig_base)[0])).strip("-")[:48] or "media"
    tok = f"localmedia_{uuid.uuid4().hex[:12]}"

    san_info = {"sanitized": False, "method": "copy"}
    if orig_ext in _SAN_IMAGE_EXTS:
        clean_bytes, final_ext, san_info = sanitize_image_to_clean_web(file_path)
        cached_filename = f"{tok}_{safe_stem}{final_ext}"
        cache_path = os.path.join(MEDIA_CACHE_DIR, cached_filename)
        with open(cache_path, "wb") as f:
            f.write(clean_bytes)
    else:
        final_ext = orig_ext
        cached_filename = f"{tok}_{safe_stem}{final_ext}"
        cache_path = os.path.join(MEDIA_CACHE_DIR, cached_filename)
        shutil.copy2(file_path, cache_path)

    mime_type = mimetypes.guess_type(cached_filename)[0] or "image/jpeg"
    now = _now()
    with get_db() as db:
        cur = db.execute(
            """
            INSERT INTO media_outbox(local_token, post_id, eagle_id, filename, cache_path, mime_type, uploaded_url, status, retries, last_error, created_at)
            VALUES(?,?,?,?,?,?,?,'pending',0,'',?)
            """,
            (tok, post_id, eagle_id, f"{safe_stem}{final_ext}", cache_path, mime_type, "", now),
        )
        mid = cur.lastrowid
    return {
        "id": mid,
        "local_token": tok,
        "filename": f"{safe_stem}{final_ext}",
        "cached_filename": cached_filename,
        "cache_path": cache_path,
        "preview_url": f"http://127.0.0.1:8897/_local/media/cache/{cached_filename}",
        "mime_type": mime_type,
        "kind": "video" if mime_type.startswith("video/") else "image",
        "sanitized": bool(san_info.get("sanitized")),
        "sanitize_info": san_info,
    }


def flush_media_outbox(base_url: str, token: str = "") -> dict:
    """Upload all pending cached media binaries to Xeon FIRST, then rewrite queued outbox payloads with canonical /api/media/... URLs."""
    tok = get_effective_auth_token(token)
    uploaded = 0
    failed = 0
    with get_db() as db:
        rows = db.execute("SELECT * FROM media_outbox WHERE status='pending' ORDER BY id ASC LIMIT 25").fetchall()
    for row in rows:
        cpath = row["cache_path"]
        if not cpath or not os.path.isfile(cpath):
            with get_db() as db:
                db.execute("UPDATE media_outbox SET status='failed', last_error='missing_cache_file' WHERE id=?", (row["id"],))
            continue
        try:
            st, res = _http_multipart_upload(base_url, cpath, row["filename"], token=tok, timeout=30.0)
            items = res.get("items") or []
            if 200 <= st < 300 and items:
                real_url = str(items[0].get("url") or "")
                cached_fn = os.path.basename(cpath)
                preview_url = f"http://127.0.0.1:8897/_local/media/cache/{cached_fn}"
                with get_db() as db:
                    db.execute(
                        "UPDATE media_outbox SET status='uploaded', uploaded_url=?, last_error='' WHERE id=?",
                        (real_url, row["id"]),
                    )
                if real_url:
                    _rewrite_media_token_in_local_state(row["local_token"], preview_url, real_url)
                uploaded += 1
            else:
                failed += 1
                break
        except Exception as exc:
            with get_db() as db:
                db.execute(
                    "UPDATE media_outbox SET retries=retries+1, last_error=? WHERE id=?",
                    (str(exc)[:200], row["id"]),
                )
            failed += 1
            break
    if uploaded:
        set_meta("last_push_at", _now())
    return {"uploaded": uploaded, "failed": failed, "pending_media_count": count_pending_media_outbox()}


def _find_local_post_row(post_id_or_ref: str):
    q = (post_id_or_ref or "").strip()
    if not q:
        return None
    with get_db() as db:
        row = db.execute("SELECT * FROM posts WHERE id=?", (q,)).fetchone()
        if row:
            return row
        clean_ref = q.lstrip("#").upper()
        for r in db.execute("SELECT * FROM posts ORDER BY updated_at DESC LIMIT 200").fetchall():
            try:
                raw = json.loads(r["raw_json"] or "{}")
                if str(raw.get("ref_code") or "").upper() == clean_ref:
                    return r
            except Exception:
                pass
    return None


def attach_media_to_post_local_first(
    base_url: str,
    post_id: str,
    file_path: str,
    eagle_id: str = "",
    clean_name: str = "",
    status: str = "review",
    next_actor: str = "human",
    handoff_note: str = "",
    reply_text: str = "",
    server_task_id: str = "",
    local_task_id: str = "",
    token: str = "",
    force_offline: bool = False,
) -> dict:
    """
    LOCAL-FIRST MEDIA ATTACH (Works BOTH Online & Offline):
      1) Copies Eagle binary into ~/.contenthub_bridge/media_cache/ and registers media_outbox.
      2) If Xeon is online (and not force_offline): uploads binary immediately -> gets canonical /api/media/... URL ->
         PATCHes post on Xeon + posts reply message to Gemini + completes Xeon anti_task + updates local_hub.db as synced!
      3) If Xeon is offline (or upload fails): writes local cache preview URL into local_hub.db immediately
         (sync_state='pending') and queues PATCH + message + anti_task completion in outbox_queue;
         the moment Xeon returns, flush_media_outbox() uploads binary FIRST, rewrites URLs, and flushes outbox_queue!
    """
    tok = get_effective_auth_token(token)
    local_row = _find_local_post_row(post_id)
    eff_post_id = local_row["id"] if local_row else post_id
    staged = stage_local_media_file(file_path, post_id=eff_post_id, eagle_id=eagle_id, clean_name=clean_name)
    now = _now()
    note_txt = handoff_note.strip() or f"📸 Anti đã chọn & gắn ảnh Eagle ({eagle_id or staged['filename']}) — sẵn sàng duyệt đăng."
    reply_msg = reply_text.strip() or note_txt

    uploaded_url = ""
    synced_online = False
    upload_err = ""

    if not force_offline and base_url:
        try:
            st, up_res = _http_multipart_upload(base_url, staged["cache_path"], staged["filename"], token=tok, timeout=25.0)
            up_items = up_res.get("items") or []
            if 200 <= st < 300 and up_items:
                uploaded_url = str(up_items[0].get("url") or "")
                with get_db() as db:
                    db.execute("UPDATE media_outbox SET status='uploaded', uploaded_url=?, last_error='' WHERE id=?", (uploaded_url, staged["id"]))
        except Exception as exc:
            upload_err = str(exc)[:200]

    media_url_final = uploaded_url or staged["preview_url"]
    media_item = {
        "kind": staged["kind"],
        "url": media_url_final,
        "name": staged["filename"],
        "eagle_id": eagle_id,
        "local_token": staged["local_token"] if not uploaded_url else "",
    }
    patch_payload = {
        "media": [media_item],
        "image_path": media_url_final,
        "eagle_id": eagle_id,
        "status": status,
        "next_actor": next_actor,
        "handoff_note": note_txt,
    }
    msg_payload = {
        "sender": "anti",
        "recipient": "gpt",
        "topic": "media_attached",
        "post_id": eff_post_id,
        "content": f"[Anti OK] Đã gắn ảnh Eagle ({eagle_id or staged['filename']}) cho bài {eff_post_id}: {reply_msg} | URL: {media_url_final}",
    }

    if uploaded_url and not force_offline:
        try:
            st_p, updated_post = _http_json(base_url, "PATCH", f"/api/posts/{eff_post_id}", token=tok, body=patch_payload, timeout=12.0)
            if 200 <= st_p < 300:
                synced_online = True
                try:
                    _http_json(base_url, "POST", "/api/messages", token=tok, body=msg_payload, timeout=8.0)
                except Exception:
                    pass
                if server_task_id:
                    try:
                        _http_json(
                            base_url,
                            "POST",
                            f"/api/anti-tasks/{server_task_id}/complete",
                            token=tok,
                            body={
                                "status": "done",
                                "reply_text": reply_msg,
                                "result": {"eagle_id": eagle_id, "media_url": uploaded_url, "filename": staged["filename"]},
                            },
                            timeout=8.0,
                        )
                    except Exception:
                        pass
                # Mirror canonical updated post into local_hub.db immediately
                if isinstance(updated_post, dict) and updated_post.get("id"):
                    upsert_local_post_mirror(updated_post, sync_state="synced")
                set_meta("last_push_at", now)
        except Exception as exc:
            upload_err = str(exc)[:200]
            synced_online = False

    if not synced_online:
        # Offline fallback: save immediately to local_hub.db & durable outbox_queue!
        outbox_patch = json.loads(json.dumps(patch_payload, ensure_ascii=False))
        if not uploaded_url:
            # Store local_token inside outbox payload so flush_media_outbox rewrites it cleanly before flush_outbox runs
            outbox_patch["media"][0]["url"] = staged["local_token"]
            outbox_patch["image_path"] = staged["local_token"]
        enqueue_outbox("PATCH", f"/api/posts/{eff_post_id}", outbox_patch, auth_token=tok, note=f"ATTACH_MEDIA:{eff_post_id}")
        outbox_msg = dict(msg_payload)
        if not uploaded_url:
            outbox_msg["content"] = outbox_msg["content"].replace(media_url_final, staged["local_token"])
        enqueue_outbox("POST", "/api/messages", outbox_msg, auth_token=tok, note=f"ANTI_REPLY:{eff_post_id}")
        if server_task_id:
            enqueue_outbox(
                "POST",
                f"/api/anti-tasks/{server_task_id}/complete",
                {
                    "status": "done",
                    "reply_text": reply_msg,
                    "result": {"eagle_id": eagle_id, "media_url": uploaded_url or staged["local_token"], "filename": staged["filename"]},
                },
                auth_token=tok,
                note=f"ANTI_TASK_DONE:{server_task_id}",
            )
        # Update local posts row immediately so local Hub & Extension reflect the attached image offline!
        with get_db() as db:
            cur_r = db.execute("SELECT raw_json FROM posts WHERE id=?", (eff_post_id,)).fetchone()
            raw_obj = json.loads(cur_r["raw_json"] or "{}") if cur_r else {"id": eff_post_id}
            raw_obj.update({
                "media": [media_item],
                "image_path": media_url_final,
                "eagle_id": eagle_id,
                "status": status,
                "next_actor": next_actor,
                "handoff_note": note_txt,
                "updated_at": now,
            })
            if cur_r:
                db.execute(
                    "UPDATE posts SET status=?, media_json=?, raw_json=?, sync_state='pending', updated_at=? WHERE id=?",
                    (status, json.dumps([media_item], ensure_ascii=False), json.dumps(raw_obj, ensure_ascii=False), now, eff_post_id),
                )
            else:
                db.execute(
                    "INSERT INTO posts(id, status, media_json, raw_json, sync_state, updated_at, base_updated_at) VALUES(?,?,?,?,'pending',?,?)",
                    (eff_post_id, status, json.dumps([media_item], ensure_ascii=False), json.dumps(raw_obj, ensure_ascii=False), now, now),
                )

    if local_task_id:
        complete_local_anti_task(
            local_task_id,
            status="done",
            reply_text=reply_msg,
            result={"eagle_id": eagle_id, "media_url": media_url_final, "synced_online": synced_online, "filename": staged["filename"]},
        )

    return {
        "ok": True,
        "post_id": eff_post_id,
        "eagle_id": eagle_id,
        "media_url": media_url_final,
        "preview_url": staged["preview_url"],
        "local_token": staged["local_token"],
        "synced_online": synced_online,
        "queued_offline": not synced_online,
        "upload_error": upload_err,
        "pending_media_outbox": count_pending_media_outbox(),
        "pending_outbox": count_pending_outbox(),
        "sanitized": staged.get("sanitized", False),
        "sanitize_info": staged.get("sanitize_info", {}),
    }


def upsert_local_post_mirror(post: dict, sync_state: str = "synced") -> bool:
    """Mirror a single post from Xeon (via SSE or pull) into local_hub.db with conflict protection."""
    pid = str(post.get("id") or "")
    if not pid:
        return False
    now = _now()
    srv_upd = str(post.get("updated_at") or now)
    with get_db() as db:
        cur_row = db.execute("SELECT sync_state, base_updated_at, raw_json FROM posts WHERE id=?", (pid,)).fetchone()
        if cur_row and cur_row["sync_state"] == "pending":
            # Protect unsynced local edits; log conflict if server also diverged from base_updated_at
            if cur_row["base_updated_at"] and srv_upd != cur_row["base_updated_at"]:
                exists_c = db.execute(
                    "SELECT 1 FROM sync_conflicts WHERE post_id=? AND resolved=0 AND server_json=?",
                    (pid, json.dumps(post, ensure_ascii=False)),
                ).fetchone()
                if not exists_c:
                    db.execute(
                        "INSERT INTO sync_conflicts(post_id, reason, local_json, server_json, resolved, created_at) VALUES(?,?,?,?,0,?)",
                        (pid, "concurrent_edit_while_offline", cur_row["raw_json"] or "{}", json.dumps(post, ensure_ascii=False), now),
                    )
            return False
        db.execute(
            """
            INSERT INTO posts(id, profile_id, platform, title, caption, status, scheduled_date, scheduled_time, media_json, post_url, raw_json, sync_state, updated_at, base_updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                profile_id=excluded.profile_id, platform=excluded.platform, title=excluded.title,
                caption=excluded.caption, status=excluded.status, scheduled_date=excluded.scheduled_date,
                scheduled_time=excluded.scheduled_time, media_json=excluded.media_json,
                post_url=excluded.post_url, raw_json=excluded.raw_json, sync_state=excluded.sync_state,
                updated_at=excluded.updated_at, base_updated_at=excluded.base_updated_at
            """,
            (
                pid,
                str(post.get("profile_id") or ""),
                str(post.get("platform") or ""),
                str(post.get("title") or ""),
                str(post.get("caption") or ""),
                str(post.get("status") or "draft"),
                str(post.get("scheduled_date") or ""),
                str(post.get("scheduled_time") or ""),
                json.dumps(post.get("media") or [], ensure_ascii=False),
                str(post.get("post_url") or ""),
                json.dumps(post, ensure_ascii=False),
                sync_state,
                srv_upd,
                srv_upd,
            ),
        )
    return True


def upsert_local_anti_task(
    post_id: str,
    brief: str,
    ref_code: str = "",
    profile_id: str = "",
    channel_id: str = "",
    media_type: str = "image",
    source: str = "xeon",
    server_task_id: str = "",
    trigger_sig: str = "",
    candidates: list | None = None,
) -> tuple[dict, bool]:
    """Register or update an Anti inbox task in local_hub.db; returns (task_dict, is_new_for_beep)."""
    now = _now()
    sig = trigger_sig or hashlib.sha1(f"{server_task_id}|{post_id}|{brief[:120]}".encode("utf-8")).hexdigest()[:16]
    tid = server_task_id or f"latask_{sig}"
    with get_db() as db:
        existing = db.execute(
            "SELECT * FROM anti_tasks WHERE id=? OR (trigger_sig=? AND trigger_sig != '')",
            (tid, sig),
        ).fetchone()
        if existing:
            if candidates is not None:
                db.execute(
                    "UPDATE anti_tasks SET candidates_json=?, updated_at=? WHERE id=?",
                    (json.dumps(candidates, ensure_ascii=False), now, existing["id"]),
                )
            row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (existing["id"],)).fetchone()
            return _local_anti_task_dict(row), False
        db.execute(
            """
            INSERT INTO anti_tasks(id, server_task_id, post_id, ref_code, profile_id, channel_id, source, brief, media_type, candidates_json, status, result_json, reply_text, beeped, trigger_sig, created_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,'pending','{}','',0,?,?,?)
            """,
            (
                tid, server_task_id, post_id, ref_code, profile_id, channel_id, source,
                brief, media_type, json.dumps(candidates or [], ensure_ascii=False), sig, now, now,
            ),
        )
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (tid,)).fetchone()
    return _local_anti_task_dict(row), True


def _local_anti_task_dict(row) -> dict:
    d = dict(row)
    try:
        d["candidates"] = json.loads(d.pop("candidates_json", "[]") or "[]")
    except Exception:
        d["candidates"] = []
    try:
        d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
    except Exception:
        d["result"] = {}
    return d


def mark_local_anti_task_beeped(task_id: str, candidates: list | None = None) -> None:
    now = _now()
    with get_db() as db:
        if candidates is not None:
            db.execute(
                "UPDATE anti_tasks SET beeped=1, candidates_json=?, updated_at=? WHERE id=?",
                (json.dumps(candidates, ensure_ascii=False), now, task_id),
            )
        else:
            db.execute("UPDATE anti_tasks SET beeped=1, updated_at=? WHERE id=?", (now, task_id))


def list_local_anti_tasks(status: str = "", limit: int = 30) -> list[dict]:
    lim = min(max(int(limit or 30), 1), 100)
    with get_db() as db:
        if status and status != "all":
            rows = db.execute("SELECT * FROM anti_tasks WHERE status=? ORDER BY created_at DESC LIMIT ?", (status, lim)).fetchall()
        else:
            rows = db.execute("SELECT * FROM anti_tasks ORDER BY created_at DESC LIMIT ?", (lim,)).fetchall()
    return [_local_anti_task_dict(r) for r in rows]


def get_local_anti_task(task_id: str) -> dict | None:
    with get_db() as db:
        row = db.execute("SELECT * FROM anti_tasks WHERE id=? OR server_task_id=? OR post_id=? ORDER BY created_at DESC LIMIT 1", (task_id, task_id, task_id)).fetchone()
    return _local_anti_task_dict(row) if row else None


def claim_local_anti_task(task_id: str) -> dict | None:
    now = _now()
    with get_db() as db:
        db.execute("UPDATE anti_tasks SET status='claimed', updated_at=? WHERE id=?", (now, task_id))
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (task_id,)).fetchone()
    return _local_anti_task_dict(row) if row else None


def complete_local_anti_task(task_id: str, status: str = "done", reply_text: str = "", result: dict | None = None) -> dict | None:
    st = status if status in ("done", "failed") else "done"
    now = _now()
    with get_db() as db:
        db.execute(
            "UPDATE anti_tasks SET status=?, reply_text=?, result_json=?, updated_at=? WHERE id=?",
            (st, reply_text, json.dumps(result or {}, ensure_ascii=False), now, task_id),
        )
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (task_id,)).fetchone()
    return _local_anti_task_dict(row) if row else None


def list_sync_conflicts(only_unresolved: bool = True) -> list[dict]:
    with get_db() as db:
        if only_unresolved:
            rows = db.execute("SELECT * FROM sync_conflicts WHERE resolved=0 ORDER BY id DESC LIMIT 50").fetchall()
        else:
            rows = db.execute("SELECT * FROM sync_conflicts ORDER BY id DESC LIMIT 50").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["local"] = json.loads(d.pop("local_json", "{}") or "{}")
            d["server"] = json.loads(d.pop("server_json", "{}") or "{}")
        except Exception:
            pass
        out.append(d)
    return out


def flush_outbox(base_url: str) -> dict:
    """Push all pending offline writes to the central Content Hub Server in FIFO order (uploading queued media FIRST!)."""
    media_res = flush_media_outbox(base_url)
    fallback_token = get_effective_auth_token()
    flushed = 0
    failed = 0
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM outbox_queue WHERE status='pending' ORDER BY id ASC LIMIT 50"
        ).fetchall()

    for row in rows:
        token = row["auth_token"] or fallback_token
        raw_payload_txt = row["payload_json"] or "{}"
        # Do not flush a post PATCH that still references an un-uploaded localmedia_ token!
        if "localmedia_" in raw_payload_txt:
            failed += 1
            break
        try:
            payload = json.loads(raw_payload_txt)
            status, _ = _http_json(base_url, row["method"], row["path"], token=token, body=payload, timeout=8.0)
            if 200 <= status < 300:
                with get_db() as db:
                    db.execute("DELETE FROM outbox_queue WHERE id=?", (row["id"],))
                    # Mark corresponding local post as synced once PATCH/POST succeeds
                    if row["path"].startswith("/api/posts/"):
                        pid = row["path"].split("/")[3]
                        db.execute("UPDATE posts SET sync_state='synced' WHERE id=?", (pid,))
                flushed += 1
            else:
                failed += 1
                break
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 422):
                # Drop permanently invalid item so queue doesn't stall forever
                with get_db() as db:
                    db.execute(
                        "UPDATE outbox_queue SET status='failed', last_error=?, retries=retries+1 WHERE id=?",
                        (f"HTTP {e.code}", row["id"]),
                    )
            else:
                with get_db() as db:
                    db.execute(
                        "UPDATE outbox_queue SET last_error=?, retries=retries+1 WHERE id=?",
                        (f"HTTP {e.code}", row["id"]),
                    )
                failed += 1
                break
        except Exception as e:
            with get_db() as db:
                db.execute(
                    "UPDATE outbox_queue SET last_error=?, retries=retries+1 WHERE id=?",
                    (str(e)[:200], row["id"]),
                )
            failed += 1
            break

    if flushed:
        set_meta("last_push_at", _now())
    return {
        "flushed": flushed,
        "failed": failed,
        "pending_count": count_pending_outbox(),
        "media": media_res,
    }


def pull_server_snapshot(base_url: str, token: str = "") -> dict:
    """Pull latest profiles, posts, skills, knowledge, notes, products from Server into local_hub.db."""
    tok = get_effective_auth_token(token)
    if not tok:
        return {"ok": False, "reason": "no_auth_token"}

    now = _now()
    counts = {}

    # 1. /api/state (profiles, all_posts, devices)
    try:
        _, st = _http_json(base_url, "GET", "/api/state", token=tok, timeout=10.0)
        with get_db() as db:
            for p in st.get("profiles") or []:
                db.execute(
                    """
                    INSERT INTO profiles(id, name, chrome_profile_dir, chrome_profile_name, eagle_tag, brand_voice, accounts_json, urls_json, channels_json, updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name, chrome_profile_dir=excluded.chrome_profile_dir,
                        chrome_profile_name=excluded.chrome_profile_name, eagle_tag=excluded.eagle_tag,
                        brand_voice=excluded.brand_voice, accounts_json=excluded.accounts_json,
                        urls_json=excluded.urls_json, channels_json=excluded.channels_json, updated_at=excluded.updated_at
                    """,
                    (
                        str(p.get("id") or ""),
                        str(p.get("name") or ""),
                        str(p.get("chrome_profile_dir") or ""),
                        str(p.get("chrome_profile_name") or ""),
                        str(p.get("eagle_tag") or ""),
                        str(p.get("brand_voice") or ""),
                        json.dumps(p.get("accounts") or {}, ensure_ascii=False),
                        json.dumps(p.get("urls") or {}, ensure_ascii=False),
                        json.dumps(p.get("channels") or [], ensure_ascii=False),
                        str(p.get("updated_at") or now),
                    ),
                )
            counts["profiles"] = len(st.get("profiles") or [])

            posts = st.get("all_posts") or st.get("posts") or []
            counts["posts"] = len(posts)
            counts["new_anti_tasks"] = []
            # Mirror messages from /api/state too
            for m in (st.get("messages") or [])[:60]:
                mid = str(m.get("id") or "")
                if not mid:
                    continue
                db.execute(
                    "INSERT INTO agent_messages(id, sender, recipient, topic, post_id, content, raw_json, created_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                    (mid, str(m.get("sender") or ""), str(m.get("recipient") or ""), str(m.get("topic") or ""), str(m.get("post_id") or ""), str(m.get("content") or ""), json.dumps(m, ensure_ascii=False), str(m.get("created_at") or now)),
                )
        for post in posts:
            upsert_local_post_mirror(post, sync_state="synced")
            # Auto-detect posts handed off to Anti (works immediately even before Xeon deploys /api/anti-tasks!)
            if (
                str(post.get("next_actor") or "").lower() == "anti"
                and str(post.get("status") or "").lower() in ("draft", "review")
                and not (post.get("media") or post.get("image_path"))
            ):
                pmeta = post.get("platform_meta") or {}
                brief = str(post.get("handoff_note") or pmeta.get("photo_brief") or post.get("title") or "").strip()
                sig = f"post:{post.get('id')}:{post.get('updated_at') or ''}"
                t_obj, is_new = upsert_local_anti_task(
                    post_id=str(post.get("id") or ""),
                    brief=brief,
                    ref_code=str(post.get("ref_code") or ""),
                    profile_id=str(post.get("profile_id") or ""),
                    channel_id=str(post.get("channel_id") or ""),
                    media_type="video" if post.get("post_format") == "video" else "image",
                    source="poll_post",
                    trigger_sig=sig,
                )
                if is_new:
                    counts["new_anti_tasks"].append(t_obj)
        set_meta("auth_expired", "0")
    except urllib.error.HTTPError as e:
        if e.code == 401:
            set_meta("auth_expired", "1")
        return {"ok": False, "error": f"HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}

    # 2. /api/skills
    try:
        _, sk_data = _http_json(base_url, "GET", "/api/skills", token=tok, timeout=8.0)
        skills = sk_data.get("skills") if isinstance(sk_data, dict) else (sk_data if isinstance(sk_data, list) else [])
        with get_db() as db:
            for s in skills or []:
                sid = str(s.get("id") or "")
                if not sid:
                    continue
                db.execute(
                    """
                    INSERT INTO platform_skills(id, platform, name, category, content, raw_json, updated_at)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        platform=excluded.platform, name=excluded.name, category=excluded.category,
                        content=excluded.content, raw_json=excluded.raw_json, updated_at=excluded.updated_at
                    """,
                    (
                        sid,
                        str(s.get("platform") or ""),
                        str(s.get("name") or s.get("title") or ""),
                        str(s.get("category") or ""),
                        str(s.get("content") or s.get("instructions") or ""),
                        json.dumps(s, ensure_ascii=False),
                        str(s.get("updated_at") or now),
                    ),
                )
        counts["skills"] = len(skills or [])
    except Exception:
        pass

    # 3. /api/knowledge/categories & /api/knowledge
    try:
        _, kc_data = _http_json(base_url, "GET", "/api/knowledge/categories", token=tok, timeout=8.0)
        cats = kc_data.get("categories") if isinstance(kc_data, dict) else (kc_data if isinstance(kc_data, list) else [])
        with get_db() as db:
            for c in cats or []:
                cid = str(c.get("id") or "")
                if not cid:
                    continue
                db.execute(
                    "INSERT INTO knowledge_categories(id, name, raw_json, updated_at) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, raw_json=excluded.raw_json, updated_at=excluded.updated_at",
                    (cid, str(c.get("name") or ""), json.dumps(c, ensure_ascii=False), str(c.get("updated_at") or now)),
                )
        _, ki_data = _http_json(base_url, "GET", "/api/knowledge", token=tok, timeout=8.0)
        items = ki_data.get("items") if isinstance(ki_data, dict) else (ki_data if isinstance(ki_data, list) else [])
        with get_db() as db:
            for it in items or []:
                iid = str(it.get("id") or "")
                if not iid:
                    continue
                db.execute(
                    """
                    INSERT INTO knowledge_items(id, category_id, profile_id, title, content, raw_json, updated_at)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        category_id=excluded.category_id, profile_id=excluded.profile_id,
                        title=excluded.title, content=excluded.content, raw_json=excluded.raw_json, updated_at=excluded.updated_at
                    """,
                    (
                        iid,
                        str(it.get("category_id") or ""),
                        str(it.get("profile_id") or ""),
                        str(it.get("title") or ""),
                        str(it.get("content") or ""),
                        json.dumps(it, ensure_ascii=False),
                        str(it.get("updated_at") or now),
                    ),
                )
        counts["knowledge"] = len(items or [])
    except Exception:
        pass

    # 4. /api/notes
    try:
        _, n_data = _http_json(base_url, "GET", "/api/notes", token=tok, timeout=8.0)
        notes = n_data.get("notes") if isinstance(n_data, dict) else (n_data if isinstance(n_data, list) else [])
        with get_db() as db:
            for n in notes or []:
                nid = str(n.get("id") or "")
                if not nid:
                    continue
                db.execute(
                    """
                    INSERT INTO workspace_notes(id, profile_id, title, category, content, raw_json, updated_at)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        profile_id=excluded.profile_id, title=excluded.title, category=excluded.category,
                        content=excluded.content, raw_json=excluded.raw_json, updated_at=excluded.updated_at
                    """,
                    (
                        nid,
                        str(n.get("profile_id") or ""),
                        str(n.get("title") or ""),
                        str(n.get("category") or ""),
                        str(n.get("content") or ""),
                        json.dumps(n, ensure_ascii=False),
                        str(n.get("updated_at") or now),
                    ),
                )
        counts["notes"] = len(notes or [])
    except Exception:
        pass

    # 5. /api/selectors (hot-update remote DOM selectors for all 4 platforms)
    try:
        _, sel_data = _http_json(base_url, "GET", "/api/selectors", token=tok, timeout=6.0)
        if isinstance(sel_data, dict) and (sel_data.get("fb") or sel_data.get("selectors")):
            sel_obj = sel_data.get("selectors") if isinstance(sel_data.get("selectors"), dict) else sel_data
            set_meta("platform_selectors", json.dumps(sel_obj, ensure_ascii=False))
            counts["selectors_version"] = sel_obj.get("version", "remote")
    except Exception:
        pass

    # 6. /api/threads/hot-feed (mirror top 40 hot threads for offline inspection)
    try:
        _, ht_data = _http_json(base_url, "GET", "/api/threads/hot-feed?limit=40", token=tok, timeout=6.0)
        ht_items = ht_data.get("items") if isinstance(ht_data, dict) else []
        with get_db() as db:
            for h in ht_items or []:
                hid = str(h.get("id") or "")
                if not hid:
                    continue
                db.execute(
                    """
                    INSERT INTO hot_threads(id, profile_id, status, author_handle, content, post_url, raw_json, updated_at)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        status=excluded.status, raw_json=excluded.raw_json, updated_at=excluded.updated_at
                    """,
                    (hid, str(h.get("profile_id") or ""), str(h.get("status") or "new"), str(h.get("author_handle") or ""), str(h.get("content") or ""), str(h.get("post_url") or ""), json.dumps(h, ensure_ascii=False), str(h.get("scraped_at") or now)),
                )
        counts["hot_threads"] = len(ht_items or [])
    except Exception:
        pass

    # 7. /api/anti-tasks (pull dedicated Anti tasks when Xeon has upgraded)
    try:
        _, at_data = _http_json(base_url, "GET", "/api/anti-tasks?status=pending&limit=20", token=tok, timeout=5.0)
        at_items = at_data.get("items") if isinstance(at_data, dict) else []
        for at in at_items or []:
            t_obj, is_new = upsert_local_anti_task(
                post_id=str(at.get("post_id") or ""),
                brief=str(at.get("brief") or ""),
                ref_code=str(at.get("ref_code") or ""),
                profile_id=str(at.get("profile_id") or ""),
                channel_id=str(at.get("channel_id") or ""),
                media_type=str(at.get("media_type") or "image"),
                source="xeon_task",
                server_task_id=str(at.get("id") or ""),
                trigger_sig=f"xeon_task:{at.get('id')}",
            )
            if is_new:
                counts.setdefault("new_anti_tasks", []).append(t_obj)
    except Exception:
        pass

    set_meta("last_pull_at", now)
    set_meta("server_online", "1")
    return {"ok": True, "pulled_at": now, "counts": counts}


def get_local_status() -> dict:
    with get_db() as db:
        def cnt(tbl: str, where: str = "") -> int:
            q = f"SELECT COUNT(*) AS c FROM {tbl}" + (f" WHERE {where}" if where else "")
            return int(db.execute(q).fetchone()["c"])
        return {
            "db_path": DB_PATH,
            "media_cache_dir": MEDIA_CACHE_DIR,
            "server_online": get_meta("server_online", "0") == "1",
            "sse_connected": get_meta("sse_connected", "0") == "1",
            "auth_expired": get_meta("auth_expired", "0") == "1",
            "vision_mcp_online": get_meta("vision_mcp_online", "0") == "1",
            "last_pull_at": get_meta("last_pull_at", ""),
            "last_push_at": get_meta("last_push_at", ""),
            "last_beep_at": get_meta("last_beep_at", ""),
            "pending_outbox": count_pending_outbox(),
            "pending_media_outbox": count_pending_media_outbox(),
            "pending_anti_tasks": cnt("anti_tasks", "status IN ('pending','claimed')"),
            "conflicts_count": cnt("sync_conflicts", "resolved=0"),
            "counts": {
                "profiles": cnt("profiles"),
                "posts": cnt("posts"),
                "skills": cnt("platform_skills"),
                "knowledge": cnt("knowledge_items"),
                "notes": cnt("workspace_notes"),
                "hot_threads": cnt("hot_threads"),
                "anti_tasks": cnt("anti_tasks"),
            },
        }


def get_local_state() -> dict:
    """Serve full offline Content Hub state (same shape as Server /api/state + skills + knowledge + notes)."""
    with get_db() as db:
        profiles = []
        for r in db.execute("SELECT * FROM profiles").fetchall():
            profiles.append({
                "id": r["id"],
                "name": r["name"],
                "chrome_profile_dir": r["chrome_profile_dir"],
                "chrome_profile_name": r["chrome_profile_name"],
                "eagle_tag": r["eagle_tag"],
                "brand_voice": r["brand_voice"],
                "accounts": json.loads(r["accounts_json"] or "{}"),
                "urls": json.loads(r["urls_json"] or "{}"),
                "channels": json.loads(r["channels_json"] or "[]"),
                "updated_at": r["updated_at"],
            })
        posts = [json.loads(r["raw_json"] or "{}") | {"status": r["status"], "sync_state": r["sync_state"]} for r in db.execute("SELECT * FROM posts ORDER BY scheduled_date DESC, scheduled_time DESC").fetchall()]
        skills = [json.loads(r["raw_json"] or "{}") for r in db.execute("SELECT * FROM platform_skills").fetchall()]
        knowledge_categories = [json.loads(r["raw_json"] or "{}") for r in db.execute("SELECT * FROM knowledge_categories").fetchall()]
        knowledge_items = [json.loads(r["raw_json"] or "{}") for r in db.execute("SELECT * FROM knowledge_items").fetchall()]
        notes = [json.loads(r["raw_json"] or "{}") for r in db.execute("SELECT * FROM workspace_notes").fetchall()]
    return {
        "offline_replica": True,
        "status": get_local_status(),
        "profiles": profiles,
        "all_posts": posts,
        "skills": skills,
        "knowledge_categories": knowledge_categories,
        "knowledge_items": knowledge_items,
        "notes": notes,
    }


init_local_db()

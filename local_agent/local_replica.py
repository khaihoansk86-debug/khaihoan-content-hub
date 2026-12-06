#!/usr/bin/env python3
"""Local Shadow SQLite Replica of Content Hub Server (~/.contenthub_bridge/local_hub.db).
Mirrors Content Hub's core content tables 1-to-1 so work continues smoothly offline:
  - profiles, posts, platform_skills, knowledge_categories, knowledge_items,
    workspace_notes, ops_products, profile_bindings
  - outbox_queue (durable offline write queue -> auto-flushes when server returns)
  - sync_meta (tracks last_pull_at, last_push_at, server_online)
"""
import datetime as dt
import json
import os
import sqlite3
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "local_hub.db")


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
            """
        )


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


def flush_outbox(base_url: str) -> dict:
    """Push all pending offline writes to the central Content Hub Server in FIFO order."""
    fallback_token = get_meta("auth_token", "")
    flushed = 0
    failed = 0
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM outbox_queue WHERE status='pending' ORDER BY id ASC LIMIT 50"
        ).fetchall()

    for row in rows:
        token = row["auth_token"] or fallback_token
        try:
            payload = json.loads(row["payload_json"] or "{}")
            status, _ = _http_json(base_url, row["method"], row["path"], token=token, body=payload, timeout=8.0)
            if 200 <= status < 300:
                with get_db() as db:
                    db.execute("DELETE FROM outbox_queue WHERE id=?", (row["id"],))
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
    return {"flushed": flushed, "failed": failed, "pending_count": count_pending_outbox()}


def pull_server_snapshot(base_url: str, token: str = "") -> dict:
    """Pull latest profiles, posts, skills, knowledge, notes, products from Server into local_hub.db."""
    tok = token or get_meta("auth_token", "")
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
            for post in posts:
                pid = str(post.get("id") or "")
                if not pid:
                    continue
                # Don't overwrite a locally modified post waiting to flush
                cur_row = db.execute("SELECT sync_state FROM posts WHERE id=?", (pid,)).fetchone()
                if cur_row and cur_row["sync_state"] == "pending":
                    continue
                db.execute(
                    """
                    INSERT INTO posts(id, profile_id, platform, title, caption, status, scheduled_date, scheduled_time, media_json, post_url, raw_json, sync_state, updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,'synced',?)
                    ON CONFLICT(id) DO UPDATE SET
                        profile_id=excluded.profile_id, platform=excluded.platform, title=excluded.title,
                        caption=excluded.caption, status=excluded.status, scheduled_date=excluded.scheduled_date,
                        scheduled_time=excluded.scheduled_time, media_json=excluded.media_json,
                        post_url=excluded.post_url, raw_json=excluded.raw_json, sync_state='synced', updated_at=excluded.updated_at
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
                        str(post.get("updated_at") or now),
                    ),
                )
            counts["posts"] = len(posts)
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

    set_meta("last_pull_at", now)
    set_meta("server_online", "1")
    return {"ok": True, "pulled_at": now, "counts": counts}


def get_local_status() -> dict:
    with get_db() as db:
        def cnt(tbl: str) -> int:
            return int(db.execute(f"SELECT COUNT(*) AS c FROM {tbl}").fetchone()["c"])
        return {
            "db_path": DB_PATH,
            "server_online": get_meta("server_online", "0") == "1",
            "last_pull_at": get_meta("last_pull_at", ""),
            "last_push_at": get_meta("last_push_at", ""),
            "pending_outbox": count_pending_outbox(),
            "counts": {
                "profiles": cnt("profiles"),
                "posts": cnt("posts"),
                "skills": cnt("platform_skills"),
                "knowledge": cnt("knowledge_items"),
                "notes": cnt("workspace_notes"),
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

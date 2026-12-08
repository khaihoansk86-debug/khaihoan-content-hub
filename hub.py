#!/usr/bin/env python3
"""
Content Hub macOS — Core Engine.
- Uses REAL macOS Google Chrome profiles (~/Library/Application Support/Google/Chrome) via Local State discovery + CDP/Playwright.
- SQLite Notion-like planning board (profiles, posts, agent_messages for Anti <-> GPT collaboration).
- Eagle DAM local HTTP API (localhost:41595) using stdlib urllib.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import platform
import random
import re
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import auth

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("CONTENT_HUB_DB", str(BASE_DIR / "content_hub.sqlite")))
EAGLE_BASE_URL = os.environ.get("EAGLE_BASE_URL", "http://localhost:41595").rstrip("/")
CDP_PORT = int(os.environ.get("CHROME_CDP_PORT", "9222"))
POSTED_TAG = "Da_Dang"

# Real macOS Google Chrome paths
MAC_CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
MAC_CHROME_USER_DATA = Path.home() / "Library" / "Application Support" / "Google" / "Chrome"

# ponytail: hardcoded DOM selectors; update this map when Meta changes UI
PLATFORMS: dict[str, dict[str, Any]] = {
    "fb": {
        "label": "Facebook",
        "composer_url": "https://business.facebook.com/latest/composer",
        "home_url": "https://www.facebook.com/",
        "selectors": {
            "file_input": 'input[type="file"]',
            "textbox": 'div[role="textbox"][contenteditable="true"]',
            "publish_btn": 'div[role="button"]:has-text("Đăng"), div[role="button"]:has-text("Publish")',
        },
    },
    "ig": {
        "label": "Instagram",
        "composer_url": "https://www.instagram.com/",
        "home_url": "https://www.instagram.com/",
        "selectors": {
            "new_post_btn": 'svg[aria-label="New post"], svg[aria-label="Bài viết mới"], span:has-text("Create"), span:has-text("Tạo")',
            "file_input": 'input[type="file"]',
            "textbox": 'div[role="textbox"][contenteditable="true"], textarea[aria-label]',
            "publish_btn": 'div[role="button"]:has-text("Share"), div[role="button"]:has-text("Chia sẻ")',
        },
    },
    "threads": {
        "label": "Threads",
        "composer_url": "https://www.threads.net/",
        "home_url": "https://www.threads.net/",
        "selectors": {
            "new_post_btn": 'div[role="button"]:has-text("Đăng"), div[role="button"]:has-text("Post"), svg[aria-label="Create"], svg[aria-label="Tạo"]',
            "file_input": 'input[type="file"]',
            "textbox": 'div[role="textbox"][contenteditable="true"]',
            "publish_btn": 'div[role="button"]:has-text("Đăng"), div[role="button"]:has-text("Post")',
        },
    },
    "tiktok": {
        "label": "TikTok",
        "composer_url": "https://www.tiktok.com/creator-center/upload",
        "home_url": "https://www.tiktok.com/",
        "selectors": {
            "file_input": 'input[type="file"]',
            "textbox": 'div[contenteditable="true"]',
            "publish_btn": 'button:has-text("Đăng"), button:has-text("Post")',
        },
    },
    "web": {
        "label": "Website",
        "composer_url": "https://khaihoanskincare.com/admin",
        "home_url": "https://khaihoanskincare.com/",
        "selectors": {},
    },
}

VALID_STATUSES = ("idea", "draft", "review", "approved", "filled", "posted")
VALID_FORMATS = ("single_image", "carousel", "video_reels", "text_only", "seo_article")
VALID_NEXT_ACTORS = ("human", "anti", "gpt", "done")
KNOWLEDGE_CATEGORIES = ("eeat", "planning", "voice", "sop")
VALID_DEV_STATUSES = ("backlog", "in_progress", "testing", "done")
VALID_DEV_TYPES = ("feature", "bug", "automation", "infra")
VALID_DEV_PRIORITIES = ("high", "medium", "low")
VALID_NOTE_CATEGORIES = ("note", "structure", "checklist", "sop")


# ---------------------------------------------------------------------------
# SQLite Database (Single source of truth: Social Content Board + Auth + Logs)
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def get_db(db_path: Path = DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS profiles (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            chrome_profile_dir TEXT NOT NULL,
            chrome_profile_name TEXT DEFAULT '',
            eagle_tag TEXT DEFAULT '',
            brand_voice TEXT DEFAULT '',
            accounts_json TEXT DEFAULT '{}',
            urls_json TEXT DEFAULT '{}',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS posts (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            title TEXT DEFAULT '',
            caption TEXT DEFAULT '',
            pillar TEXT DEFAULT 'knowledge',
            post_format TEXT DEFAULT 'single_image',
            eagle_id TEXT DEFAULT '',
            image_path TEXT DEFAULT '',
            media_json TEXT DEFAULT '[]',
            scheduled_date TEXT NOT NULL,
            scheduled_time TEXT DEFAULT '09:00',
            status TEXT NOT NULL DEFAULT 'draft',
            owner_agent TEXT DEFAULT 'human',
            assignee_id TEXT DEFAULT '',
            post_url TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            deleted_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS agent_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender TEXT NOT NULL,
            recipient TEXT NOT NULL,
            topic TEXT DEFAULT '',
            post_id TEXT DEFAULT '',
            content TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS post_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id TEXT NOT NULL,
            user_id TEXT DEFAULT '',
            author_name TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT DEFAULT '',
            actor_name TEXT NOT NULL,
            action TEXT NOT NULL,
            target_type TEXT DEFAULT '',
            target_id TEXT DEFAULT '',
            detail TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dev_tasks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            module TEXT DEFAULT 'Content Hub',
            task_type TEXT DEFAULT 'feature',
            priority TEXT DEFAULT 'medium',
            status TEXT DEFAULT 'backlog',
            assignee_id TEXT DEFAULT '',
            due_date TEXT DEFAULT '',
            git_link TEXT DEFAULT '',
            description TEXT DEFAULT '',
            test_notes TEXT DEFAULT '',
            created_by TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS workspace_notes (
            id TEXT PRIMARY KEY,
            scope TEXT NOT NULL DEFAULT 'personal',
            owner_user_id TEXT NOT NULL,
            profile_id TEXT DEFAULT '',
            title TEXT NOT NULL DEFAULT 'Ghi chú mới',
            category TEXT DEFAULT 'note',
            content TEXT DEFAULT '',
            is_pinned INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS profile_bindings (
            device_id TEXT PRIMARY KEY,
            profile_id TEXT DEFAULT '',
            user_id TEXT DEFAULT '',
            staff_name TEXT DEFAULT '',
            machine_label TEXT DEFAULT '',
            accounts_json TEXT DEFAULT '{}',
            active_platform TEXT DEFAULT '',
            active_url TEXT DEFAULT '',
            auth_state TEXT DEFAULT 'ok',
            last_action TEXT DEFAULT '',
            notifications_json TEXT DEFAULT '{}',
            metrics_json TEXT DEFAULT '{}',
            telemetry_updated_at TEXT DEFAULT '',
            last_seen_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ops_products (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'web_derma',
            sku_or_price TEXT DEFAULT '',
            insight_hook TEXT DEFAULT '',
            content_body TEXT DEFAULT '',
            media_link TEXT DEFAULT '',
            live_url TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'content_writing',
            assignee TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_by TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS git_connections (
            id TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT 'github',
            username_or_org TEXT DEFAULT '',
            token TEXT DEFAULT '',
            last_synced_at TEXT DEFAULT '',
            repo_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dev_repos (
            id TEXT PRIMARY KEY,
            connection_id TEXT DEFAULT '',
            name TEXT NOT NULL,
            full_name TEXT DEFAULT '',
            project_group TEXT DEFAULT 'Chung',
            html_url TEXT DEFAULT '',
            clone_url TEXT DEFAULT '',
            default_branch TEXT DEFAULT 'main',
            language TEXT DEFAULT '',
            is_private INTEGER NOT NULL DEFAULT 0,
            description TEXT DEFAULT '',
            deploy_url TEXT DEFAULT '',
            linked_repos_json TEXT DEFAULT '[]',
            architecture_doc TEXT DEFAULT '',
            pushed_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ext_commands (
            id TEXT PRIMARY KEY,
            device_id TEXT DEFAULT '',
            profile_id TEXT DEFAULT '',
            action TEXT NOT NULL,
            payload_json TEXT DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            result_json TEXT DEFAULT '{}',
            error TEXT DEFAULT '',
            created_by TEXT DEFAULT 'agent',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS remote_kv_config (
            key TEXT PRIMARY KEY,
            value_json TEXT DEFAULT '{}',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dom_drift_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            action TEXT NOT NULL,
            missing_key TEXT DEFAULT '',
            url TEXT DEFAULT '',
            staff_name TEXT DEFAULT '',
            snapshot_json TEXT DEFAULT '{}',
            status TEXT DEFAULT 'open',
            created_at TEXT NOT NULL
        );
        """
    )
    # Lightweight schema migrations for existing databases
    for alter_sql in (
        "ALTER TABLE posts ADD COLUMN pillar TEXT DEFAULT 'knowledge'",
        "ALTER TABLE posts ADD COLUMN post_format TEXT DEFAULT 'single_image'",
        "ALTER TABLE posts ADD COLUMN media_json TEXT DEFAULT '[]'",
        "ALTER TABLE posts ADD COLUMN assignee_id TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN deleted_at TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN channel_id TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN ops_handoff TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN ops_status TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN ops_notes TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN next_actor TEXT DEFAULT 'human'",
        "ALTER TABLE posts ADD COLUMN handoff_note TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN angle_note TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN revisions_json TEXT DEFAULT '[]'",
        "ALTER TABLE posts ADD COLUMN ref_code TEXT DEFAULT ''",
        "ALTER TABLE profiles ADD COLUMN channels_json TEXT DEFAULT '[]'",
        "ALTER TABLE profiles ADD COLUMN owner_user_ids_json TEXT DEFAULT '[]'",
        "ALTER TABLE profiles ADD COLUMN code_prefix TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN repo_id TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN branch_name TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN checklist_json TEXT DEFAULT '[]'",
        "ALTER TABLE dev_tasks ADD COLUMN env_commands TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN notifications_json TEXT DEFAULT '{}'",
        "ALTER TABLE profile_bindings ADD COLUMN metrics_json TEXT DEFAULT '{}'",
        "ALTER TABLE profile_bindings ADD COLUMN telemetry_updated_at TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN machine_name TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN machine_info_json TEXT DEFAULT '{}'",
        "ALTER TABLE profile_bindings ADD COLUMN chrome_profile_dir TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN chrome_profile_name TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN channels_json TEXT DEFAULT '[]'",
    ):
        try:
            conn.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    auth.init_auth_tables(conn)
    _seed_default_platform_skills(conn)
    _seed_default_knowledge(conn)
    _backfill_ref_codes(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _derive_code_prefix(profile_id: str, name: str = "", used: set[str] | None = None) -> str:
    import re
    import unicodedata

    def _ascii_words(txt: str) -> list[str]:
        norm = unicodedata.normalize("NFD", (txt or "").replace("đ", "d").replace("Đ", "D"))
        clean = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
        return [w for w in re.split(r"[^A-Za-z0-9]+", clean.upper()) if w]

    words = _ascii_words(name) or _ascii_words(profile_id)
    if not words:
        base = "PRJ"
    elif len(words) == 1:
        base = words[0][:3] if len(words[0]) >= 2 else (words[0] + "P")
    else:
        # Take initials of up to first 3 words (or 2 words for clean 2-letter call-sign like KH)
        initials = "".join(w[0] for w in words[:2])
        if used and initials in used and len(words) >= 3:
            initials = "".join(w[0] for w in words[:3])
        base = initials
    cand = base
    idx = 2
    while used and cand in used:
        cand = f"{base}{idx}"
        idx += 1
    return cand


def _ensure_profile_prefix(conn: sqlite3.Connection, profile_id: str) -> str:
    row = conn.execute("SELECT id, name, code_prefix FROM profiles WHERE id=?", (profile_id,)).fetchone()
    if not row:
        return "POST"
    cur = (row["code_prefix"] or "").strip().upper()
    if cur:
        return cur
    existing_rows = conn.execute("SELECT id, code_prefix FROM profiles WHERE id != ?", (profile_id,)).fetchall()
    used = {(r["code_prefix"] or "").strip().upper() for r in existing_rows if (r["code_prefix"] or "").strip()}
    prefix = _derive_code_prefix(row["id"], row["name"] or "", used)
    conn.execute("UPDATE profiles SET code_prefix=? WHERE id=?", (prefix, profile_id))
    return prefix


def _next_ref_code(conn: sqlite3.Connection, profile_id: str) -> str:
    prefix = _ensure_profile_prefix(conn, profile_id)
    rows = conn.execute("SELECT ref_code FROM posts WHERE profile_id=? AND COALESCE(ref_code, '') != ''", (profile_id,)).fetchall()
    max_num = 0
    tag = f"{prefix}-"
    for r in rows:
        rc = (r["ref_code"] or "").strip().upper()
        if rc.startswith(tag):
            tail = rc[len(tag):]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return f"{prefix}-{max_num + 1:03d}"


def _backfill_ref_codes(conn: sqlite3.Connection) -> None:
    need_prof = conn.execute("SELECT 1 FROM profiles WHERE COALESCE(code_prefix, '') = '' LIMIT 1").fetchone()
    need_post = conn.execute("SELECT 1 FROM posts WHERE COALESCE(ref_code, '') = '' LIMIT 1").fetchone()
    if not need_prof and not need_post:
        return
    for pr in conn.execute("SELECT id FROM profiles ORDER BY id").fetchall():
        _ensure_profile_prefix(conn, pr["id"])
    empty_posts = conn.execute(
        "SELECT id, profile_id FROM posts WHERE COALESCE(ref_code, '') = '' ORDER BY scheduled_date ASC, scheduled_time ASC, id ASC"
    ).fetchall()
    for p in empty_posts:
        code = _next_ref_code(conn, p["profile_id"])
        conn.execute("UPDATE posts SET ref_code=? WHERE id=?", (code, p["id"]))


def _resolve_profile_id(conn: sqlite3.Connection, ref_or_id: str) -> str:
    raw = (ref_or_id or "").strip()
    if not raw:
        return ""
    exact = conn.execute("SELECT id FROM profiles WHERE id=?", (raw,)).fetchone()
    if exact:
        return exact["id"]
    norm = raw.lstrip("#").strip().upper()
    by_code = conn.execute("SELECT id FROM profiles WHERE UPPER(code_prefix)=?", (norm,)).fetchone()
    return by_code["id"] if by_code else raw


def _resolve_post_id(conn: sqlite3.Connection, ref_or_id: str) -> str:
    import re

    raw = (ref_or_id or "").strip()
    if not raw:
        return ""
    exact = conn.execute("SELECT id FROM posts WHERE id=?", (raw,)).fetchone()
    if exact:
        return exact["id"]
    norm = raw.lstrip("#").strip().upper()
    candidates = [norm]
    m_hyph = re.match(r"^([A-Z0-9]{2,6})-(\d+)$", norm)
    if m_hyph:
        candidates.append(f"{m_hyph.group(1)}-{int(m_hyph.group(2)):03d}")
    else:
        m_compact = re.match(r"^([A-Z]{2,5})(\d+)$", norm)
        if m_compact:
            candidates.append(f"{m_compact.group(1)}-{int(m_compact.group(2)):03d}")
    for cand in dict.fromkeys(candidates):
        row = conn.execute("SELECT id FROM posts WHERE UPPER(ref_code)=?", (cand,)).fetchone()
        if row:
            return row["id"]
    return raw


# ---------------------------------------------------------------------------
# Real macOS Google Chrome Profile Discovery & Management
# ---------------------------------------------------------------------------

def get_chrome_user_data_dir() -> Path:
    env = os.environ.get("CHROME_USER_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    sys_name = platform.system()
    if sys_name == "Darwin":
        return MAC_CHROME_USER_DATA
    if sys_name == "Windows":
        return Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data"
    return Path.home() / ".config" / "google-chrome"


def discover_chrome_profiles(user_data_dir: Path | None = None) -> list[dict[str, str]]:
    """Read real Chrome's Local State to map Profile directory <-> display name & Google email."""
    root = user_data_dir or get_chrome_user_data_dir()
    local_state = root / "Local State"
    if not local_state.is_file():
        return []
    data = json.loads(local_state.read_text(encoding="utf-8", errors="ignore"))
    cache = data.get("profile", {}).get("info_cache", {})
    found = []
    for dir_name, info in cache.items():
        found.append({
            "chrome_profile_dir": dir_name,
            "chrome_profile_name": info.get("name") or dir_name,
            "gaia_name": info.get("gaia_name", ""),
            "email": info.get("user_name", ""),
        })
    found.sort(key=lambda x: x["chrome_profile_dir"])
    return found


def _hydrate_profile(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    accounts = json.loads(d.pop("accounts_json", "{}") or "{}")
    urls = json.loads(d.pop("urls_json", "{}") or "{}")
    raw_channels = d.pop("channels_json", "[]") or "[]"
    try:
        channels = json.loads(raw_channels)
        if not isinstance(channels, list):
            channels = []
    except Exception:
        channels = []
    # Auto-hydrate channels from legacy accounts map if channels is empty
    if not channels and accounts:
        for plat, acc_name in accounts.items():
            if plat in PLATFORMS and str(acc_name).strip():
                channels.append({
                    "id": f"ch_{plat}_main",
                    "platform": plat,
                    "name": str(acc_name).strip(),
                    "url": urls.get(plat) or PLATFORMS[plat]["composer_url"],
                    "active": True,
                })
    # Keep accounts dict synced from channels for backwards compatibility
    if channels:
        synced_accs = dict(accounts)
        for ch in channels:
            p = ch.get("platform", "")
            if p in PLATFORMS and ch.get("name"):
                synced_accs[p] = ch["name"]
        accounts = synced_accs
    raw_owners = d.pop("owner_user_ids_json", "[]") or "[]"
    try:
        owners = json.loads(raw_owners)
        d["owner_user_ids"] = [str(x).strip() for x in owners if str(x).strip()] if isinstance(owners, list) else []
    except Exception:
        d["owner_user_ids"] = []
    d["code_prefix"] = (d.get("code_prefix") or "").strip().upper() or _derive_code_prefix(d.get("id", ""), d.get("name", ""))
    d["channels"] = channels
    d["accounts"] = accounts
    d["urls"] = urls
    return d


def list_profiles(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM profiles ORDER BY name").fetchall()
    return [_hydrate_profile(r) for r in rows]


def upsert_profile(
    profile_id: str,
    name: str,
    chrome_profile_dir: str,
    chrome_profile_name: str = "",
    eagle_tag: str = "",
    brand_voice: str = "",
    accounts: dict[str, str] | None = None,
    urls: dict[str, str] | None = None,
    channels: list[dict[str, Any]] | None = None,
    owner_user_ids: list[str] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    pid = profile_id.strip()
    if not pid:
        raise ValueError("profile_id không được rỗng")
    default_urls = {k: v["composer_url"] for k, v in PLATFORMS.items()}
    merged_urls = {**default_urls, **(urls or {})}
    with get_db(db_path) as db:
        existing = db.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone()
        prev_accounts = json.loads(existing["accounts_json"]) if existing else {}
        prev_urls = json.loads(existing["urls_json"]) if existing else default_urls
        prev_channels = json.loads(existing["channels_json"] or "[]") if existing and "channels_json" in existing.keys() else []
        prev_owners = json.loads(existing["owner_user_ids_json"] or "[]") if existing and "owner_user_ids_json" in existing.keys() else []
        final_accounts = {**prev_accounts, **(accounts or {})}
        final_urls = {**prev_urls, **(urls or {})} if existing else merged_urls
        final_owners = [str(u).strip() for u in owner_user_ids if str(u).strip()] if isinstance(owner_user_ids, list) else prev_owners
        if channels is not None:
            clean_channels = []
            for idx, ch in enumerate(channels):
                plat = str(ch.get("platform", "")).strip().lower()
                if plat not in PLATFORMS:
                    continue
                cname = str(ch.get("name", "")).strip() or PLATFORMS[plat]["label"]
                cid = str(ch.get("id", "")).strip() or f"ch_{plat}_{int(time.time()*1000)}_{idx}"
                clean_channels.append({
                    "id": cid,
                    "platform": plat,
                    "name": cname,
                    "url": str(ch.get("url", "")).strip() or PLATFORMS[plat]["composer_url"],
                    "active": bool(ch.get("active", True)),
                })
                final_accounts[plat] = cname
            final_channels = clean_channels
        else:
            final_channels = prev_channels
        db.execute(
            """
            INSERT INTO profiles(id, name, chrome_profile_dir, chrome_profile_name, eagle_tag, brand_voice, accounts_json, urls_json, channels_json, owner_user_ids_json, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                chrome_profile_dir=excluded.chrome_profile_dir,
                chrome_profile_name=excluded.chrome_profile_name,
                eagle_tag=excluded.eagle_tag,
                brand_voice=excluded.brand_voice,
                accounts_json=excluded.accounts_json,
                urls_json=excluded.urls_json,
                channels_json=excluded.channels_json,
                owner_user_ids_json=excluded.owner_user_ids_json,
                updated_at=excluded.updated_at
            """,
            (
                pid,
                name.strip() or pid,
                chrome_profile_dir.strip(),
                chrome_profile_name.strip() or chrome_profile_dir.strip(),
                eagle_tag.strip() or pid,
                brand_voice.strip(),
                json.dumps(final_accounts, ensure_ascii=False),
                json.dumps(final_urls, ensure_ascii=False),
                json.dumps(final_channels, ensure_ascii=False),
                json.dumps(final_owners, ensure_ascii=False),
                _now(),
            ),
        )
    return get_profile(pid, db_path)


def set_profile_owners(profile_id: str, owner_user_ids: list[str], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Assign responsible Content staff accounts to a project and 2-way sync their allowed_profiles scope."""
    pid = profile_id.strip()
    clean_uids = list(dict.fromkeys(str(u).strip() for u in (owner_user_ids or []) if str(u).strip()))
    now = _now()
    with get_db(db_path) as db:
        prow = db.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone()
        if not prow:
            raise KeyError(f"Không tìm thấy dự án '{pid}'")
        prev_owners = set(json.loads(prow["owner_user_ids_json"] or "[]") if "owner_user_ids_json" in prow.keys() else [])
        db.execute("UPDATE profiles SET owner_user_ids_json=?, updated_at=? WHERE id=?", (json.dumps(clean_uids, ensure_ascii=False), now, pid))

        # Two-way sync allowed_profiles_json for non-admin/non-manager staff
        all_p_rows = db.execute("SELECT id, owner_user_ids_json FROM profiles").fetchall()
        owned_by_user: dict[str, list[str]] = {}
        for pr in all_p_rows:
            for uid in json.loads(pr["owner_user_ids_json"] or "[]"):
                owned_by_user.setdefault(uid, []).append(pr["id"])

        affected_uids = prev_owners | set(clean_uids)
        try:
            for uid in affected_uids:
                u_row = db.execute("SELECT id, role, allowed_profiles_json FROM users WHERE id=?", (uid,)).fetchone()
                if not u_row or u_row["role"] in ("admin", "manager"):
                    continue
                try:
                    cur_allowed = list(json.loads(u_row["allowed_profiles_json"] or "[]"))
                except Exception:
                    cur_allowed = []
                if uid in clean_uids:
                    if not cur_allowed:
                        cur_allowed = list(dict.fromkeys(owned_by_user.get(uid, [pid])))
                    elif pid not in cur_allowed:
                        cur_allowed.append(pid)
                else:
                    cur_allowed = [x for x in cur_allowed if x != pid]
                    if not cur_allowed and owned_by_user.get(uid):
                        cur_allowed = list(dict.fromkeys(owned_by_user[uid]))
                db.execute(
                    "UPDATE users SET allowed_profiles_json=?, updated_at=? WHERE id=?",
                    (json.dumps(cur_allowed, ensure_ascii=False), now, uid),
                )
        except sqlite3.OperationalError:
            pass
    prof = get_profile(pid, db_path)
    prof["newly_assigned"] = [u for u in clean_uids if u not in prev_owners]
    return prof


def get_profile(profile_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        resolved = _resolve_profile_id(db, profile_id)
        row = db.execute("SELECT * FROM profiles WHERE id=?", (resolved,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy profile '{profile_id}'")
    return _hydrate_profile(row)


def delete_profile(profile_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    pid = profile_id.strip()
    now = _now()
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM profiles WHERE id=?", (pid,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dự án '{pid}'")
        db.execute("DELETE FROM post_comments WHERE post_id IN (SELECT id FROM posts WHERE profile_id=?)", (pid,))
        deleted_posts = db.execute("DELETE FROM posts WHERE profile_id=?", (pid,)).rowcount
        try:
            db.execute("DELETE FROM workspace_notes WHERE scope='shop' AND profile_id=?", (pid,))
        except sqlite3.OperationalError:
            pass
        db.execute("UPDATE profile_bindings SET profile_id='', updated_at=? WHERE profile_id=?", (now, pid))
        try:
            for u_row in db.execute("SELECT id, allowed_profiles_json FROM users").fetchall():
                try:
                    allowed = json.loads(u_row["allowed_profiles_json"] or "[]")
                except Exception:
                    allowed = []
                if pid in allowed:
                    next_allowed = [x for x in allowed if x != pid]
                    db.execute("UPDATE users SET allowed_profiles_json=?, updated_at=? WHERE id=?", (json.dumps(next_allowed, ensure_ascii=False), now, u_row["id"]))
        except sqlite3.OperationalError:
            pass
    return {"deleted": pid, "deleted_posts": deleted_posts}


def dispatch_anti_task(
    mode: str,
    actor_user_id: str,
    actor_name: str,
    profile_id: str = "",
    post_id: str = "",
    post_ids: list[str] | None = None,
    instruction: str = "",
    days: int = 7,
    target_platforms: list[str] | None = None,
    device_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Direct UI-to-Anti workflow dispatcher for Content staff (fill missing, plan week, batch write, revise, smart clone, push Chrome)."""
    today_str = dt.date.today().isoformat()
    note = (instruction or "").strip()

    if mode in ("fill_missing_today", "plan_week"):
        prof = get_profile(profile_id, db_path)
        active_chs = [c for c in (prof.get("channels") or []) if c.get("active", True)]
        if not active_chs:
            active_chs = [{"id": "", "platform": "fb", "name": prof["name"]}]
        existing_today = list_posts(date_str=today_str, profile_id=profile_id, db_path=db_path)
        created = []
        if mode == "fill_missing_today":
            for ch in active_chs:
                has_post = any(
                    (p.get("channel_id") and p.get("channel_id") == ch.get("id"))
                    or (not p.get("channel_id") and p.get("platform") == ch["platform"])
                    for p in existing_today
                )
                if not has_post:
                    created.append(
                        upsert_post(
                            profile_id=profile_id,
                            platform_name=ch["platform"],
                            channel_id=ch.get("id", ""),
                            title=f"[Giao Anti] {ch['name']} ({today_str})",
                            caption="",
                            scheduled_date=today_str,
                            status="idea",
                            owner_agent="anti",
                            assignee_id=actor_user_id,
                            next_actor="anti",
                            handoff_note=note or f"Viết bài hôm nay cho kênh {ch['name']} chuẩn Brand Voice & E-E-A-T của dự án {prof['name']}.",
                            angle_note=note,
                            db_path=db_path,
                        )
                    )
        else:
            span = min(max(int(days or 7), 1), 14)
            plats_filter = set(target_platforms or [])
            chs = [c for c in active_chs if not plats_filter or c["platform"] in plats_filter] or active_chs[:3]
            for d_off in range(span):
                d_str = (dt.date.today() + dt.timedelta(days=d_off)).isoformat()
                ch = chs[d_off % len(chs)]
                created.append(
                    upsert_post(
                        profile_id=profile_id,
                        platform_name=ch["platform"],
                        channel_id=ch.get("id", ""),
                        title=f"[Khung ngày {d_off + 1}] {ch['name']}",
                        caption="",
                        scheduled_date=d_str,
                        status="idea",
                        owner_agent="anti",
                        assignee_id=actor_user_id,
                        next_actor="anti",
                        handoff_note=note or f"Lên nội dung chiến dịch tuần cho dự án {prof['name']}.",
                        angle_note=note,
                        db_path=db_path,
                    )
                )
        msg = post_agent_message(
            sender=actor_name,
            recipient="anti",
            topic=mode,
            content=f"[{prof['name']}] Đã tạo {len(created)} khung bài giao Anti xử lý. Yêu cầu: {note or 'Bám sát Kho Tri Thức & Brand Voice dự án.'}",
            db_path=db_path,
        )
        return {"ok": True, "mode": mode, "created_count": len(created), "posts": created, "message": msg}

    if mode == "write_selected":
        pids = [str(x).strip() for x in (post_ids or ([post_id] if post_id else [])) if str(x).strip()]
        if not pids:
            raise ValueError("Chưa chọn bài viết nào để giao Anti.")
        updated = []
        h_note = note or "Viết hoàn thiện nội dung bài này theo Brand Voice & chuẩn E-E-A-T của dự án."
        for pid in pids:
            p = handoff_work(post_id=pid, next_actor="anti", handoff_note=h_note, owner_agent="anti", db_path=db_path)
            add_comment(pid, f"🤖 Giao Anti viết: {h_note}", user_id=actor_user_id, author_name=actor_name, db_path=db_path)
            updated.append(p)
        post_agent_message(sender=actor_name, recipient="anti", topic="write_selected", post_id=pids[0], content=f"Giao Anti viết {len(updated)} bài: {h_note}", db_path=db_path)
        return {"ok": True, "mode": mode, "updated_count": len(updated), "posts": updated}

    if mode == "revise_post":
        if not post_id:
            raise ValueError("Thiếu post_id cần sửa.")
        h_note = note or "Chỉnh sửa lại bài viết mạch lạc, thu hút và chuẩn nền tảng hơn."
        add_comment(post_id, f"🤖 Yêu cầu Anti sửa bài: {h_note}", user_id=actor_user_id, author_name=actor_name, db_path=db_path)
        p = handoff_work(post_id=post_id, next_actor="anti", handoff_note=h_note, db_path=db_path)
        post_agent_message(sender=actor_name, recipient="anti", topic="revise_post", post_id=post_id, content=f"Yêu cầu sửa bài '{p.get('title') or post_id}': {h_note}", db_path=db_path)
        return {"ok": True, "mode": mode, "post": p}

    if mode == "smart_clone":
        if not post_id:
            raise ValueError("Thiếu post_id gốc để nhân bản chuyển thể.")
        orig = get_post(post_id, db_path)
        plats = [pl for pl in (target_platforms or ["threads", "tiktok", "ig"]) if pl in PLATFORMS and pl != orig["platform"]]
        if not plats:
            plats = [pl for pl in ("threads", "fb") if pl != orig["platform"]][:1]
        cloned = []
        for pl in plats:
            dup = duplicate_post(post_id=post_id, target_platform=pl, target_profile_id=orig["profile_id"], db_path=db_path)
            c_note = f"Chuyển thể thông minh từ bài gốc ({orig['platform'].upper()}) sang văn phong & độ dài chuẩn {PLATFORMS[pl]['label']}. {note}".strip()
            dup = handoff_work(post_id=dup["id"], next_actor="anti", handoff_note=c_note, owner_agent="anti", db_path=db_path)
            cloned.append(dup)
        post_agent_message(sender=actor_name, recipient="anti", topic="smart_clone", post_id=post_id, content=f"Nhân bản chuyển thể {len(cloned)} kênh ({', '.join(plats)}) từ bài {post_id}.", db_path=db_path)
        return {"ok": True, "mode": mode, "created_count": len(cloned), "posts": cloned}

    if mode == "push_chrome":
        if not post_id:
            raise ValueError("Thiếu post_id để đẩy sang Chrome.")
        post = get_post(post_id, db_path)
        target_dev = device_id.strip()
        if not target_dev:
            devs = list_device_bindings(profile_id=post["profile_id"], db_path=db_path)
            online = [d for d in devs if d.get("is_online")]
            if not online:
                all_online = [d for d in list_device_bindings(db_path=db_path) if d.get("is_online")]
                online = all_online
            if not online:
                raise ValueError("Hiện không có Chrome Profile nào đang Online để nhận bài. Hãy mở Chrome có gắn Extension trước.")
            target_dev = online[0]["device_id"]
        cmd = enqueue_ext_command(
            action="inject_post",
            payload={"post_id": post_id},
            device_id=target_dev,
            profile_id=post["profile_id"],
            created_by=actor_name,
            db_path=db_path,
        )
        return {"ok": True, "mode": mode, "command": cmd, "device_id": target_dev}

    raise ValueError(f"Chế độ điều khiển Anti '{mode}' không hợp lệ.")


def launch_real_chrome(chrome_profile_dir: str, url: str = "https://www.facebook.com/", cdp_port: int = CDP_PORT) -> dict[str, Any]:
    """Launch REAL macOS/Windows Google Chrome with the chosen profile directory, sidepanel extension & remote debugging port."""
    ext_dir = Path(__file__).parent / "chrome_sidepanel"
    args = [
        f"--profile-directory={chrome_profile_dir}",
        f"--remote-debugging-port={cdp_port}",
    ]
    if ext_dir.is_dir() and (ext_dir / "manifest.json").is_file():
        args.append(f"--load-extension={ext_dir.resolve()}")
    args.append(url)
    if platform.system() == "Darwin":
        cmd = ["open", "-a", "Google Chrome", "--args", *args]
    elif platform.system() == "Windows":
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        chrome_exe = next((p for p in candidates if Path(p).is_file()), "chrome")
        cmd = [chrome_exe, *args]
    else:
        cmd = ["google-chrome", *args]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"launched": True, "chrome_profile_dir": chrome_profile_dir, "url": url, "cdp_port": cdp_port}


def detect_active_social_accounts(cdp_port: int = CDP_PORT) -> dict[str, Any]:
    """Inspect open tabs in real Chrome (via CDP) to capture logged-in FB/IG/Threads account names."""
    from playwright.sync_api import sync_playwright

    detected: dict[str, str] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
        for ctx in browser.contexts:
            for tab in ctx.pages:
                url = tab.url or ""
                title = (tab.title() or "").strip()
                if "facebook.com" in url and "fb" not in detected:
                    detected["fb"] = title.replace(" | Facebook", "").strip()
                elif "instagram.com" in url and "ig" not in detected:
                    detected["ig"] = title.replace("• Instagram", "").strip()
                elif "threads.net" in url and "threads" not in detected:
                    detected["threads"] = title.replace("• Threads", "").strip()
    return detected


# ---------------------------------------------------------------------------
# Eagle Local HTTP Client (stdlib urllib)
# ---------------------------------------------------------------------------

def eagle_request(endpoint: str, payload: dict[str, Any] | None = None, base_url: str = EAGLE_BASE_URL) -> Any:
    url = f"{base_url}{endpoint}"
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("status") != "success":
        raise RuntimeError(f"Eagle API error on {endpoint}: {data}")
    return data.get("data")


def eagle_library_path(base_url: str = EAGLE_BASE_URL) -> Path:
    info = eagle_request("/api/library/info", base_url=base_url)
    lib_path = (info or {}).get("library", {}).get("path", "")
    if not lib_path:
        raise RuntimeError("Không lấy được đường dẫn thư viện đang mở từ Eagle.")
    return Path(lib_path)


def resolve_eagle_file(library_path: Path, item: dict[str, Any]) -> Path | None:
    info_dir = library_path / "images" / f"{item['id']}.info"
    if not info_dir.is_dir():
        return None
    ext = item.get("ext", "")
    exact = info_dir / f"{item.get('name', '')}.{ext}"
    if exact.is_file():
        return exact
    for candidate in info_dir.glob(f"*.{ext}" if ext else "*"):
        if candidate.is_file() and candidate.name != "metadata.json" and not candidate.name.endswith("_thumbnail.png"):
            return candidate
    return None


def resolve_eagle_thumb(library_path: Path, item: dict[str, Any]) -> Path | None:
    info_dir = library_path / "images" / f"{item['id']}.info"
    if not info_dir.is_dir():
        return None
    exact = info_dir / f"{item.get('name', '')}_thumbnail.png"
    if exact.is_file():
        return exact
    for candidate in info_dir.glob("*_thumbnail.png"):
        if candidate.is_file():
            return candidate
    return None


def _format_eagle_item_meta(lib_path: Path, it: dict[str, Any]) -> dict[str, Any]:
    ext = str(it.get("ext") or "").lower().lstrip(".")
    is_vid = ext in {"mp4", "mov", "webm", "m4v"}
    file_path = resolve_eagle_file(lib_path, it)
    thumb_path = resolve_eagle_thumb(lib_path, it)
    return {
        "eagle_id": it["id"],
        "eagle_link": f"eagle://item/{it['id']}",
        "name": it.get("name", ""),
        "ext": ext,
        "type": "video" if is_vid else "image",
        "duration": float(it.get("duration") or 0),
        "size": int(it.get("size") or 0),
        "tags": it.get("tags") or [],
        "annotation": it.get("annotation", ""),
        "file_path": str(file_path) if file_path else "",
        "thumb_path": str(thumb_path) if thumb_path else "",
    }


def eagle_item_info(eagle_id: str, base_url: str = EAGLE_BASE_URL) -> dict[str, Any]:
    clean_id = eagle_id.strip()
    if "eagle://item/" in clean_id:
        clean_id = clean_id.split("eagle://item/", 1)[1].split("?")[0].split("/")[0].strip()
    lib_path = eagle_library_path(base_url=base_url)
    it = eagle_request(f"/api/item/info?id={urllib.parse.quote(clean_id)}", base_url=base_url) or {}
    if not it or not it.get("id"):
        raise KeyError(f"Không tìm thấy Eagle ID '{clean_id}'")
    return _format_eagle_item_meta(lib_path, it)


def eagle_fetch_unused(tag: str = "", limit: int = 20, exclude_tag: str = POSTED_TAG, base_url: str = EAGLE_BASE_URL) -> list[dict[str, Any]]:
    lib_path = eagle_library_path(base_url=base_url)
    params: dict[str, Any] = {"limit": limit * 2}
    if tag:
        params["tags"] = tag
    items = eagle_request(f"/api/item/list?{urllib.parse.urlencode(params)}", base_url=base_url) or []
    results = []
    for it in items:
        tags = it.get("tags") or []
        if exclude_tag and exclude_tag in tags:
            continue
        results.append(_format_eagle_item_meta(lib_path, it))
        if len(results) >= limit:
            break
    return results


def eagle_mark_posted(eagle_id: str, post_url: str = "", posted_tag: str = POSTED_TAG, base_url: str = EAGLE_BASE_URL) -> dict[str, Any]:
    info = eagle_request(f"/api/item/info?id={urllib.parse.quote(eagle_id)}", base_url=base_url) or {}
    tags = list(info.get("tags") or [])
    if posted_tag not in tags:
        tags.append(posted_tag)
    annotation = info.get("annotation") or ""
    if post_url and post_url not in annotation:
        annotation = f"{annotation}\nPosted: {post_url}".strip()
    return eagle_request("/api/item/update", payload={"id": eagle_id, "tags": tags, "annotation": annotation}, base_url=base_url)


# ---------------------------------------------------------------------------
# Notion-like Planning Board (Posts CRUD + Morning Brief)
# ---------------------------------------------------------------------------

def _hydrate_post(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    raw_media = d.pop("media_json", "[]") or "[]"
    try:
        media_list = json.loads(raw_media)
        if not isinstance(media_list, list):
            media_list = []
    except Exception:
        media_list = []
    # Backwards compatibility: if media_list is empty but image_path is set, keep image_path synced
    if not media_list and d.get("image_path"):
        img_p = d["image_path"]
        media_list = [{
            "url": f"/api/image?path={urllib.parse.quote(img_p)}",
            "path": img_p,
            "filename": Path(img_p).name,
            "type": "video" if Path(img_p).suffix.lower() in {".mp4", ".mov", ".webm", ".m4v"} else "image",
            "eagle_id": d.get("eagle_id", ""),
        }]
    d["media"] = media_list
    d["post_format"] = d.get("post_format") or "single_image"
    d["assignee_id"] = d.get("assignee_id") or ""
    d["channel_id"] = d.get("channel_id") or ""
    d["deleted_at"] = d.get("deleted_at") or ""
    d["next_actor"] = d.get("next_actor") or ("done" if d.get("status") == "posted" else "human")
    d["handoff_note"] = d.get("handoff_note") or ""
    d["angle_note"] = d.get("angle_note") or ""
    raw_revs = d.pop("revisions_json", "[]") or "[]"
    try:
        revs = json.loads(raw_revs)
        if not isinstance(revs, list):
            revs = []
    except Exception:
        revs = []
    d["ref_code"] = (d.get("ref_code") or "").strip().upper()
    d["revisions"] = revs
    return d


def get_post(post_id: str, include_deleted: bool = False, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        row = db.execute("SELECT * FROM posts WHERE id=?", (resolved_id,)).fetchone()
    if not row or (not include_deleted and (row["deleted_at"] or "")):
        raise KeyError(f"Không tìm thấy bài viết '{post_id}'")
    return _hydrate_post(row)


def list_posts(
    date_str: str = "",
    profile_id: str = "",
    status: str = "",
    include_deleted: bool = False,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if not include_deleted:
        clauses.append("COALESCE(deleted_at, '') = ''")
    if date_str:
        clauses.append("scheduled_date = ?")
        params.append(date_str)
    if profile_id:
        with get_db(db_path) as _db:
            profile_id = _resolve_profile_id(_db, profile_id)
        clauses.append("profile_id = ?")
        params.append(profile_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM posts {where} ORDER BY scheduled_date, scheduled_time, updated_at DESC", params).fetchall()
    return [_hydrate_post(r) for r in rows]


def list_trashed_posts(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM posts WHERE COALESCE(deleted_at, '') != '' ORDER BY deleted_at DESC").fetchall()
    return [_hydrate_post(r) for r in rows]


def _append_revision(prev_row: sqlite3.Row | None, new_caption: str) -> str | None:
    """Snapshot previous non-empty caption if it meaningfully changed (keep last 8 revisions)."""
    if not prev_row:
        return None
    old_cap = (prev_row["caption"] or "").strip()
    if not old_cap or old_cap == (new_caption or "").strip():
        return None
    try:
        revs = json.loads(prev_row["revisions_json"] or "[]")
        if not isinstance(revs, list):
            revs = []
    except Exception:
        revs = []
    revs.insert(0, {
        "caption": prev_row["caption"] or "",
        "angle_note": prev_row["angle_note"] or "",
        "owner_agent": prev_row["owner_agent"] or "human",
        "saved_at": _now(),
    })
    return json.dumps(revs[:8], ensure_ascii=False)


def upsert_post(
    profile_id: str,
    platform_name: str,
    caption: str = "",
    title: str = "",
    pillar: str = "knowledge",
    post_format: str = "single_image",
    eagle_id: str = "",
    image_path: str = "",
    media: list[dict[str, Any]] | None = None,
    scheduled_date: str = "",
    scheduled_time: str = "09:00",
    status: str = "draft",
    owner_agent: str = "human",
    assignee_id: str = "",
    channel_id: str = "",
    notes: str = "",
    next_actor: str = "",
    handoff_note: str = "",
    angle_note: str = "",
    post_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    prof = get_profile(profile_id, db_path)
    profile_id = prof["id"]
    if platform_name not in PLATFORMS:
        raise ValueError(f"Nền tảng '{platform_name}' chưa hỗ trợ. Chọn: {list(PLATFORMS)}")
    if status not in VALID_STATUSES:
        raise ValueError(f"Trạng thái '{status}' không hợp lệ. Chọn: {VALID_STATUSES}")
    sdate = scheduled_date or dt.date.today().isoformat()
    pillar_val = pillar.strip() or "knowledge"
    if pillar_val == "promotion":
        pillar_val = "promo"
    fmt_val = post_format if post_format in VALID_FORMATS else "single_image"
    actor_val = next_actor if next_actor in VALID_NEXT_ACTORS else ("done" if status == "posted" else "human")
    media_list = media if isinstance(media, list) else []
    if media_list and not image_path:
        image_path = media_list[0].get("path", "") or media_list[0].get("url", "")
    media_json = json.dumps(media_list, ensure_ascii=False)
    with get_db(db_path) as db:
        resolved_existing = _resolve_post_id(db, post_id) if post_id else ""
        pid = resolved_existing or f"post_{int(time.time() * 1000)}_{random.randint(100, 999)}"
        prev_row = db.execute("SELECT caption, angle_note, owner_agent, revisions_json, ref_code FROM posts WHERE id=?", (pid,)).fetchone() if post_id else None
        ref_code_val = (prev_row["ref_code"] if prev_row and (prev_row["ref_code"] or "").strip() else _next_ref_code(db, profile_id))
        new_revs_json = _append_revision(prev_row, caption)
        revs_sql_val = new_revs_json if new_revs_json is not None else (prev_row["revisions_json"] if prev_row else "[]")
        db.execute(
            """
            INSERT INTO posts(id, ref_code, profile_id, platform, channel_id, title, caption, pillar, post_format, eagle_id, image_path, media_json, scheduled_date, scheduled_time, status, owner_agent, assignee_id, notes, next_actor, handoff_note, angle_note, revisions_json, deleted_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?)
            ON CONFLICT(id) DO UPDATE SET
                profile_id=excluded.profile_id,
                platform=excluded.platform,
                channel_id=excluded.channel_id,
                title=excluded.title,
                caption=excluded.caption,
                pillar=excluded.pillar,
                post_format=excluded.post_format,
                eagle_id=excluded.eagle_id,
                image_path=excluded.image_path,
                media_json=excluded.media_json,
                scheduled_date=excluded.scheduled_date,
                scheduled_time=excluded.scheduled_time,
                status=excluded.status,
                owner_agent=excluded.owner_agent,
                assignee_id=excluded.assignee_id,
                notes=excluded.notes,
                next_actor=excluded.next_actor,
                handoff_note=excluded.handoff_note,
                angle_note=excluded.angle_note,
                revisions_json=excluded.revisions_json,
                updated_at=excluded.updated_at
            """,
            (pid, ref_code_val, profile_id, platform_name, channel_id, title, caption, pillar_val, fmt_val, eagle_id, image_path, media_json, sdate, scheduled_time, status, owner_agent, assignee_id, notes, actor_val, handoff_note, angle_note, revs_sql_val, _now()),
        )
        row = db.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    return _hydrate_post(row)


def update_post(post_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as _rdb:
        post_id = _resolve_post_id(_rdb, post_id)
    allowed = {
        "title", "caption", "pillar", "post_format", "eagle_id", "image_path",
        "scheduled_date", "scheduled_time", "status", "owner_agent", "assignee_id",
        "post_url", "notes", "platform", "profile_id", "channel_id",
        "ops_handoff", "ops_status", "ops_notes", "next_actor", "handoff_note", "angle_note",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if "caption" in updates:
        with get_db(db_path) as _db:
            prev_row = _db.execute("SELECT caption, angle_note, owner_agent, revisions_json FROM posts WHERE id=?", (post_id,)).fetchone()
        new_revs = _append_revision(prev_row, updates["caption"])
        if new_revs is not None:
            updates["revisions_json"] = new_revs
    if "ops_handoff" in updates:
        if updates["ops_handoff"] and not updates.get("ops_status"):
            with get_db(db_path) as _db:
                cur_row = _db.execute("SELECT ops_status FROM posts WHERE id=?", (post_id,)).fetchone()
            if cur_row and not (cur_row["ops_status"] or ""):
                updates["ops_status"] = "pending"
        elif not updates["ops_handoff"]:
            updates["ops_status"] = ""
    if "media" in fields and isinstance(fields["media"], list):
        updates["media_json"] = json.dumps(fields["media"], ensure_ascii=False)
        if fields["media"]:
            updates["image_path"] = fields["media"][0].get("path", "") or fields["media"][0].get("url", "")
        elif "image_path" not in updates:
            updates["image_path"] = ""
    if "pillar" in updates and updates["pillar"] == "promotion":
        updates["pillar"] = "promo"
    if "status" in updates and updates["status"] not in VALID_STATUSES:
        raise ValueError(f"Trạng thái '{updates['status']}' không hợp lệ.")
    if "platform" in updates and updates["platform"] not in PLATFORMS:
        raise ValueError(f"Nền tảng '{updates['platform']}' chưa hỗ trợ.")
    if not updates:
        raise ValueError("Không có trường nào hợp lệ để cập nhật")
    updates["updated_at"] = _now()
    sets = ", ".join(f"{k}=?" for k in updates)
    with get_db(db_path) as db:
        cur = db.execute(f"UPDATE posts SET {sets} WHERE id=? AND COALESCE(deleted_at, '') = ''", [*updates.values(), post_id])
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy post_id='{post_id}'")
        row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    return _hydrate_post(row)


def batch_approve_posts(date_str: str = "", profile_id: str = "", only_review: bool = True, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Approve posts in 1 click."""
    clauses = ["COALESCE(deleted_at, '') = ''"]
    clauses.append("status = 'review'" if only_review else "status IN ('review', 'draft', 'idea')")
    params = []
    if date_str:
        clauses.append("scheduled_date = ?")
        params.append(date_str)
    if profile_id:
        with get_db(db_path) as _db:
            profile_id = _resolve_profile_id(_db, profile_id)
        clauses.append("profile_id = ?")
        params.append(profile_id)
    where = "WHERE " + " AND ".join(clauses)
    with get_db(db_path) as db:
        cur = db.execute(f"UPDATE posts SET status='approved', updated_at=? {where}", [_now(), *params])
        count = cur.rowcount
    return {"approved_count": count, "date": date_str, "profile_id": profile_id}


def duplicate_post(post_id: str, target_platform: str = "", target_date: str = "", target_profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """Duplicate an existing post, optionally targeting a different profile, platform, or date."""
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        row = db.execute("SELECT * FROM posts WHERE id=? AND COALESCE(deleted_at, '') = ''", (resolved_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy post_id='{post_id}'")
    orig = dict(row)
    new_pid = f"post_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    prof_id = target_profile_id.strip() if target_profile_id and target_profile_id.strip() else orig["profile_id"]
    plat = target_platform if target_platform in PLATFORMS else orig["platform"]
    sdate = target_date or orig["scheduled_date"]
    new_title = orig["title"]
    if not target_platform and not target_date and prof_id == orig["profile_id"]:
        new_title = f"{orig['title']} (Bản sao)"
    elif target_platform and target_platform != orig["platform"]:
        new_title = f"[{plat.upper()}] {orig['title']}"

    with get_db(db_path) as db:
        prof_id = _resolve_profile_id(db, prof_id)
        new_ref = _next_ref_code(db, prof_id)
        db.execute(
            """
            INSERT INTO posts(id, ref_code, profile_id, platform, title, caption, pillar, post_format, eagle_id, image_path, media_json, scheduled_date, scheduled_time, status, owner_agent, assignee_id, angle_note, notes, deleted_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?)
            """,
            (
                new_pid,
                new_ref,
                prof_id,
                plat,
                new_title,
                orig.get("caption", ""),
                orig.get("pillar", "knowledge"),
                orig.get("post_format", "single_image"),
                orig.get("eagle_id", ""),
                orig.get("image_path", ""),
                orig.get("media_json", "[]") or "[]",
                sdate,
                orig.get("scheduled_time", "09:00"),
                "draft",
                orig.get("owner_agent", "human"),
                orig.get("assignee_id", ""),
                orig.get("angle_note", ""),
                f"Sao chép từ {orig.get('ref_code') or orig['id']}",
                _now(),
            ),
        )
        new_row = db.execute("SELECT * FROM posts WHERE id=?", (new_pid,)).fetchone()
    return _hydrate_post(new_row)


def delete_post(post_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Soft-delete post into Trash so accidental deletes can be restored."""
    now = _now()
    with get_db(db_path) as db:
        cur = db.execute("UPDATE posts SET deleted_at=?, updated_at=? WHERE id=? AND COALESCE(deleted_at, '') = ''", (now, now, post_id))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy post_id='{post_id}'")
    return {"deleted": post_id, "trashed": True}


def restore_post(post_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("UPDATE posts SET deleted_at='', updated_at=? WHERE id=? AND COALESCE(deleted_at, '') != ''", (_now(), post_id))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy bài trong thùng rác: '{post_id}'")
        row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    return _hydrate_post(row)


def permanent_delete_post(post_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        db.execute("DELETE FROM post_comments WHERE post_id=?", (post_id,))
        cur = db.execute("DELETE FROM posts WHERE id=?", (post_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy post_id='{post_id}'")
    return {"permanently_deleted": post_id}


# ---------------------------------------------------------------------------
# Post Comments, Activity Logs & Automated SQLite Backups
# ---------------------------------------------------------------------------

def list_comments(post_id: str, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        rows = db.execute("SELECT * FROM post_comments WHERE post_id=? ORDER BY id ASC", (resolved_id,)).fetchall()
    return [dict(r) for r in rows]


def add_comment(post_id: str, content: str, user_id: str = "", author_name: str = "Hệ thống", db_path: Path = DB_PATH) -> dict[str, Any]:
    text = content.strip()
    if not text:
        raise ValueError("Nội dung bình luận không được rỗng.")
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        cur = db.execute(
            "INSERT INTO post_comments(post_id, user_id, author_name, content, created_at) VALUES(?,?,?,?,?)",
            (resolved_id, user_id, author_name.strip() or "User", text, _now()),
        )
        row = db.execute("SELECT * FROM post_comments WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def log_activity(
    actor_name: str,
    action: str,
    target_type: str = "",
    target_id: str = "",
    detail: str = "",
    user_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute(
            "INSERT INTO activity_logs(user_id, actor_name, action, target_type, target_id, detail, created_at) VALUES(?,?,?,?,?,?,?)",
            (user_id, actor_name, action, target_type, target_id, detail[:500], _now()),
        )
        row = db.execute("SELECT * FROM activity_logs WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_activity_logs(limit: int = 80, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def backup_database(db_path: Path = DB_PATH, keep: int = 14) -> dict[str, Any]:
    """Create a safe online SQLite backup into backups/content_hub_YYYY-MM-DD.sqlite."""
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    today_name = f"content_hub_{dt.date.today().isoformat()}.sqlite"
    dest = backup_dir / today_name
    src_conn = sqlite3.connect(str(db_path))
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    # Prune older backups beyond `keep`
    backups = sorted(backup_dir.glob("content_hub_*.sqlite"), reverse=True)
    for old in backups[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    return {"backup_file": str(dest), "size_bytes": dest.stat().st_size, "total_backups": min(len(backups), keep)}


# ---------------------------------------------------------------------------
# Dev & IT Hub (dev_tasks CRUD)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Operation Hub (Content <-> Dev/Ads Handoff & Product Listing Pipeline)
# ---------------------------------------------------------------------------

OPS_PRODUCT_CHANNELS = {
    "web_derma": "Web KhaiHoanDerma",
    "web_pharma": "Web KhaiHoanPharma",
    "shopee_chinh": "Shopee · dermaskin86 (Chính)",
    "shopee_backup": "Shopee · btderma.86 (Backup)",
    "shopee_daily": "Shopee · daily house",
}

OPS_PRODUCT_STATUSES = ("content_writing", "waiting_it", "it_processing", "published", "issue")


def list_ops_handoff_posts(ops_type: str = "", ops_status: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    clauses = ["(deleted_at IS NULL OR deleted_at = '')", "ops_handoff IS NOT NULL AND ops_handoff != ''"]
    params: list[Any] = []
    if ops_type:
        clauses.append("ops_handoff = ?")
        params.append(ops_type)
    if ops_status:
        clauses.append("ops_status = ?")
        params.append(ops_status)
    where = "WHERE " + " AND ".join(clauses)
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM posts {where} ORDER BY CASE ops_status WHEN 'pending' THEN 1 WHEN 'running' THEN 2 ELSE 3 END, updated_at DESC", params).fetchall()
    return [_hydrate_post(r) for r in rows]


def list_ops_products(channel: str = "", status: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    clauses, params = [], []
    if channel:
        clauses.append("channel = ?")
        params.append(channel)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM ops_products {where} ORDER BY CASE status WHEN 'waiting_it' THEN 1 WHEN 'it_processing' THEN 2 WHEN 'issue' THEN 3 WHEN 'content_writing' THEN 4 ELSE 5 END, updated_at DESC", params).fetchall()
    return [dict(r) for r in rows]


def upsert_ops_product(
    name: str,
    channel: str = "web_derma",
    sku_or_price: str = "",
    insight_hook: str = "",
    content_body: str = "",
    media_link: str = "",
    live_url: str = "",
    status: str = "content_writing",
    assignee: str = "",
    notes: str = "",
    created_by: str = "",
    product_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên sản phẩm không được để trống.")
    if status not in OPS_PRODUCT_STATUSES:
        status = "content_writing"
    pid = product_id or f"prod_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ops_products(id, name, channel, sku_or_price, insight_hook, content_body, media_link, live_url, status, assignee, notes, created_by, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                channel=excluded.channel,
                sku_or_price=excluded.sku_or_price,
                insight_hook=excluded.insight_hook,
                content_body=excluded.content_body,
                media_link=excluded.media_link,
                live_url=excluded.live_url,
                status=excluded.status,
                assignee=excluded.assignee,
                notes=excluded.notes,
                updated_at=excluded.updated_at
            """,
            (pid, clean_name, channel or "web_derma", sku_or_price.strip(), insight_hook.strip(), content_body, media_link.strip(), live_url.strip(), status, assignee.strip(), notes.strip(), created_by, _now()),
        )
        row = db.execute("SELECT * FROM ops_products WHERE id=?", (pid,)).fetchone()
    return dict(row)


def delete_ops_product(product_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM ops_products WHERE id=?", (product_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy sản phẩm '{product_id}'")
    return {"deleted": product_id}


def _hydrate_dev_task(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    raw_cl = d.pop("checklist_json", "[]") or "[]"
    try:
        d["checklist"] = json.loads(raw_cl) if isinstance(raw_cl, str) else []
    except Exception:
        d["checklist"] = []
    d.setdefault("repo_id", "")
    d.setdefault("branch_name", "")
    d.setdefault("env_commands", "")
    return d


def list_dev_tasks(status: str = "", module: str = "", task_type: str = "", repo_id: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    clauses, params = [], []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if module:
        clauses.append("module = ?")
        params.append(module)
    if task_type:
        clauses.append("task_type = ?")
        params.append(task_type)
    if repo_id:
        clauses.append("repo_id = ?")
        params.append(repo_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM dev_tasks {where} ORDER BY CASE priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, updated_at DESC", params).fetchall()
    return [_hydrate_dev_task(r) for r in rows]


def upsert_dev_task(
    title: str,
    module: str = "Content Hub",
    task_type: str = "feature",
    priority: str = "medium",
    status: str = "backlog",
    assignee_id: str = "",
    due_date: str = "",
    git_link: str = "",
    description: str = "",
    test_notes: str = "",
    created_by: str = "",
    task_id: str = "",
    repo_id: str = "",
    branch_name: str = "",
    checklist: list[dict[str, Any]] | None = None,
    env_commands: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    t_title = title.strip() or "Task kỹ thuật mới"
    if status not in VALID_DEV_STATUSES:
        raise ValueError(f"Trạng thái Dev '{status}' không hợp lệ.")
    if task_type not in VALID_DEV_TYPES:
        task_type = "feature"
    if priority not in VALID_DEV_PRIORITIES:
        priority = "medium"
    tid = task_id or f"dev_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    cl_json = json.dumps(checklist if isinstance(checklist, list) else [], ensure_ascii=False)
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO dev_tasks(id, title, module, task_type, priority, status, assignee_id, due_date, git_link, description, test_notes, created_by, repo_id, branch_name, checklist_json, env_commands, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                module=excluded.module,
                task_type=excluded.task_type,
                priority=excluded.priority,
                status=excluded.status,
                assignee_id=excluded.assignee_id,
                due_date=excluded.due_date,
                git_link=excluded.git_link,
                description=excluded.description,
                test_notes=excluded.test_notes,
                repo_id=excluded.repo_id,
                branch_name=excluded.branch_name,
                checklist_json=excluded.checklist_json,
                env_commands=excluded.env_commands,
                updated_at=excluded.updated_at
            """,
            (tid, t_title, module.strip() or "Content Hub", task_type, priority, status, assignee_id, due_date, git_link, description, test_notes, created_by, repo_id.strip(), branch_name.strip(), cl_json, env_commands, _now()),
        )
        row = db.execute("SELECT * FROM dev_tasks WHERE id=?", (tid,)).fetchone()
    return _hydrate_dev_task(row)


def update_dev_task(task_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    allowed = {"title", "module", "task_type", "priority", "status", "assignee_id", "due_date", "git_link", "description", "test_notes", "repo_id", "branch_name", "env_commands"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if "checklist" in fields and isinstance(fields["checklist"], list):
        updates["checklist_json"] = json.dumps(fields["checklist"], ensure_ascii=False)
    if "status" in updates and updates["status"] not in VALID_DEV_STATUSES:
        raise ValueError(f"Trạng thái Dev '{updates['status']}' không hợp lệ.")
    if not updates:
        raise ValueError("Không có trường nào hợp lệ để cập nhật.")
    updates["updated_at"] = _now()
    sets = ", ".join(f"{k}=?" for k in updates)
    with get_db(db_path) as db:
        cur = db.execute(f"UPDATE dev_tasks SET {sets} WHERE id=?", [*updates.values(), task_id])
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dev task '{task_id}'")
        row = db.execute("SELECT * FROM dev_tasks WHERE id=?", (task_id,)).fetchone()
    return _hydrate_dev_task(row)


def delete_dev_task(task_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM dev_tasks WHERE id=?", (task_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dev task '{task_id}'")
    return {"deleted": task_id}


# ---------------------------------------------------------------------------
# Git Connections & Linked Dev Repositories (Multi-GitHub Sync)
# ---------------------------------------------------------------------------

def _hydrate_dev_repo(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["linked_repos"] = json.loads(d.pop("linked_repos_json", "[]") or "[]")
    except Exception:
        d["linked_repos"] = []
    d["is_private"] = bool(d.get("is_private", 0))
    return d


def list_git_connections(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT id, label, provider, username_or_org, token, last_synced_at, repo_count, created_at FROM git_connections ORDER BY created_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        tok = d.pop("token", "") or ""
        d["has_token"] = bool(tok)
        d["token_preview"] = (tok[:8] + "..." + tok[-4:]) if len(tok) > 12 else ("***" if tok else "")
        out.append(d)
    return out


def upsert_git_connection(
    label: str,
    provider: str = "github",
    username_or_org: str = "",
    token: str = "",
    connection_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_label = (label or "").strip() or (username_or_org or "GitHub").strip()
    cid = connection_id or f"git_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO git_connections(id, label, provider, username_or_org, token, last_synced_at, repo_count, created_at)
            VALUES(?,?,?,?,?,'',0,?)
            ON CONFLICT(id) DO UPDATE SET
                label=excluded.label,
                provider=excluded.provider,
                username_or_org=excluded.username_or_org,
                token=CASE WHEN excluded.token != '' THEN excluded.token ELSE git_connections.token END
            """,
            (cid, clean_label, provider or "github", username_or_org.strip(), token.strip(), _now()),
        )
    return next(c for c in list_git_connections(db_path) if c["id"] == cid)


def delete_git_connection(connection_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM git_connections WHERE id=?", (connection_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy nguồn Git '{connection_id}'")
    return {"deleted": connection_id}


def list_dev_repos(project_group: str = "", connection_id: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    clauses, params = [], []
    if project_group:
        clauses.append("project_group = ?")
        params.append(project_group)
    if connection_id:
        clauses.append("connection_id = ?")
        params.append(connection_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM dev_repos {where} ORDER BY project_group ASC, pushed_at DESC, name ASC", params).fetchall()
    return [_hydrate_dev_repo(r) for r in rows]


def upsert_dev_repo(
    name: str,
    full_name: str = "",
    project_group: str = "Chung",
    html_url: str = "",
    clone_url: str = "",
    default_branch: str = "main",
    language: str = "",
    is_private: bool = False,
    description: str = "",
    deploy_url: str = "",
    linked_repos: list[str] | None = None,
    architecture_doc: str = "",
    connection_id: str = "",
    pushed_at: str = "",
    repo_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên Repo không được để trống.")
    rid = repo_id or f"repo_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    c_url = clone_url.strip() or (f"{html_url.rstrip('/')}.git" if html_url.strip() else "")
    lr_json = json.dumps(linked_repos if isinstance(linked_repos, list) else [], ensure_ascii=False)
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO dev_repos(id, connection_id, name, full_name, project_group, html_url, clone_url, default_branch, language, is_private, description, deploy_url, linked_repos_json, architecture_doc, pushed_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                full_name=excluded.full_name,
                project_group=excluded.project_group,
                html_url=excluded.html_url,
                clone_url=excluded.clone_url,
                default_branch=excluded.default_branch,
                language=excluded.language,
                is_private=excluded.is_private,
                description=excluded.description,
                deploy_url=excluded.deploy_url,
                linked_repos_json=excluded.linked_repos_json,
                architecture_doc=excluded.architecture_doc,
                pushed_at=CASE WHEN excluded.pushed_at != '' THEN excluded.pushed_at ELSE dev_repos.pushed_at END,
                updated_at=excluded.updated_at
            """,
            (rid, connection_id, clean_name, full_name.strip() or clean_name, project_group.strip() or "Chung", html_url.strip(), c_url, default_branch.strip() or "main", language.strip(), 1 if is_private else 0, description.strip(), deploy_url.strip(), lr_json, architecture_doc, pushed_at, _now()),
        )
        row = db.execute("SELECT * FROM dev_repos WHERE id=?", (rid,)).fetchone()
    return _hydrate_dev_repo(row)


def delete_dev_repo(repo_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM dev_repos WHERE id=?", (repo_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy Repo '{repo_id}'")
    return {"deleted": repo_id}


def sync_git_connection(connection_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        conn_row = db.execute("SELECT * FROM git_connections WHERE id=?", (connection_id,)).fetchone()
    if not conn_row:
        raise KeyError(f"Không tìm thấy nguồn Git '{connection_id}'")
    token = (conn_row["token"] or "").strip()
    user_or_org = (conn_row["username_or_org"] or "").strip()

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "KhaiHoan-ContentHub-DevOps",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
        url = "https://api.github.com/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member"
    elif user_or_org:
        url = f"https://api.github.com/users/{urllib.parse.quote(user_or_org)}/repos?per_page=100&sort=updated"
    else:
        raise ValueError("Cần nhập GitHub Token hoặc Username/Org để đồng bộ Repo.")

    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=20) as resp:
        repos_data = json.loads(resp.read().decode("utf-8"))

    synced = 0
    now = _now()
    with get_db(db_path) as db:
        for item in repos_data:
            full_name = item.get("full_name") or item.get("name") or ""
            if not full_name:
                continue
            rid = "gh_" + str(item.get("id") or full_name.replace("/", "_"))
            existing = db.execute("SELECT project_group, deploy_url, linked_repos_json, architecture_doc FROM dev_repos WHERE id=?", (rid,)).fetchone()
            p_group = existing["project_group"] if existing else (conn_row["label"] or "GitHub")
            deploy_u = existing["deploy_url"] if existing else (item.get("homepage") or "")
            linked_j = existing["linked_repos_json"] if existing else "[]"
            arch_doc = existing["architecture_doc"] if existing else ""
            db.execute(
                """
                INSERT INTO dev_repos(id, connection_id, name, full_name, project_group, html_url, clone_url, default_branch, language, is_private, description, deploy_url, linked_repos_json, architecture_doc, pushed_at, updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    connection_id=excluded.connection_id,
                    name=excluded.name,
                    full_name=excluded.full_name,
                    html_url=excluded.html_url,
                    clone_url=excluded.clone_url,
                    default_branch=excluded.default_branch,
                    language=excluded.language,
                    is_private=excluded.is_private,
                    description=excluded.description,
                    pushed_at=excluded.pushed_at,
                    updated_at=excluded.updated_at
                """,
                (
                    rid,
                    connection_id,
                    item.get("name") or full_name,
                    full_name,
                    p_group,
                    item.get("html_url") or "",
                    item.get("clone_url") or "",
                    item.get("default_branch") or "main",
                    item.get("language") or "",
                    1 if item.get("private") else 0,
                    item.get("description") or "",
                    deploy_u,
                    linked_j,
                    arch_doc,
                    item.get("pushed_at") or "",
                    now,
                ),
            )
            synced += 1
        db.execute("UPDATE git_connections SET last_synced_at=?, repo_count=? WHERE id=?", (now, synced, connection_id))
    return {"connection_id": connection_id, "synced": synced, "last_synced_at": now}


# ---------------------------------------------------------------------------
# Chrome Extension Remote Command Bus (AI Eyes, Ears & Hands via MCP)
# ---------------------------------------------------------------------------

def _hydrate_ext_cmd(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
    except Exception:
        d["payload"] = {}
    try:
        d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
    except Exception:
        d["result"] = {}
    return d


def enqueue_ext_command(
    action: str,
    payload: dict[str, Any] | None = None,
    device_id: str = "",
    profile_id: str = "",
    created_by: str = "agent",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    cid = f"cmd_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    now = _now()
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ext_commands(id, device_id, profile_id, action, payload_json, status, result_json, error, created_by, created_at, updated_at)
            VALUES(?,?,?,?,?,'pending','{}','',?,?,?)
            """,
            (cid, device_id.strip(), profile_id.strip(), action.strip(), json.dumps(payload or {}, ensure_ascii=False), created_by, now, now),
        )
        row = db.execute("SELECT * FROM ext_commands WHERE id=?", (cid,)).fetchone()
    return _hydrate_ext_cmd(row)


def claim_next_ext_command(device_id: str = "", profile_id: str = "", max_age_seconds: int = 180, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    now = _now()
    did = device_id.strip()
    pid = profile_id.strip()
    cutoff = (dt.datetime.now() - dt.timedelta(seconds=max(30, max_age_seconds))).isoformat(timespec="seconds")
    with get_db(db_path) as db:
        if did and (not pid or pid == did):
            b_row = db.execute("SELECT profile_id FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
            if b_row and b_row["profile_id"]:
                pid = b_row["profile_id"]
        db.execute(
            "UPDATE ext_commands SET status='timeout', error='Command expired before extension polled', updated_at=? WHERE status='pending' AND created_at < ?",
            (now, cutoff),
        )
        row = db.execute(
            """
            SELECT * FROM ext_commands
            WHERE status = 'pending'
              AND (
                (device_id != '' AND device_id = ?)
                OR (device_id = '' AND profile_id != '' AND profile_id = ?)
                OR (device_id = '' AND profile_id = '')
              )
            ORDER BY created_at ASC LIMIT 1
            """,
            (did, pid),
        ).fetchone()
        if not row:
            return None
        db.execute("UPDATE ext_commands SET status='running', updated_at=? WHERE id=?", (now, row["id"]))
        updated = db.execute("SELECT * FROM ext_commands WHERE id=?", (row["id"],)).fetchone()
    return _hydrate_ext_cmd(updated)


def expire_ext_command_if_pending(cmd_id: str, reason: str = "Timed out waiting for Chrome Extension", db_path: Path = DB_PATH) -> None:
    with get_db(db_path) as db:
        db.execute(
            "UPDATE ext_commands SET status='timeout', error=?, updated_at=? WHERE id=? AND status='pending'",
            (str(reason), _now(), cmd_id),
        )


def complete_ext_command(cmd_id: str, status: str = "done", result: dict[str, Any] | None = None, error: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    st = "done" if status == "done" else "error"
    with get_db(db_path) as db:
        cur = db.execute(
            "UPDATE ext_commands SET status=?, result_json=?, error=?, updated_at=? WHERE id=?",
            (st, json.dumps(result or {}, ensure_ascii=False), str(error or ""), _now(), cmd_id),
        )
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy command '{cmd_id}'")
        row = db.execute("SELECT * FROM ext_commands WHERE id=?", (cmd_id,)).fetchone()
    return _hydrate_ext_cmd(row)


def get_ext_command(cmd_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM ext_commands WHERE id=?", (cmd_id,)).fetchone()
    return _hydrate_ext_cmd(row) if row else None


# ---------------------------------------------------------------------------
# Workspace Notes (Private Personal Notes + Shop Profile Notes)
# ---------------------------------------------------------------------------

def list_notes(
    scope: str = "personal",
    owner_user_id: str = "",
    profile_id: str = "",
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = ["scope = ?"], [scope]
    if scope == "personal":
        clauses.append("owner_user_id = ?")
        params.append(owner_user_id)
    elif scope == "shop" and profile_id:
        clauses.append("profile_id = ?")
        params.append(profile_id)
    where = "WHERE " + " AND ".join(clauses)
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM workspace_notes {where} ORDER BY is_pinned DESC, updated_at DESC", params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["is_pinned"] = bool(d.get("is_pinned", 0))
        out.append(d)
    return out


def get_note(note_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM workspace_notes WHERE id=?", (note_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy ghi chú '{note_id}'")
    d = dict(row)
    d["is_pinned"] = bool(d.get("is_pinned", 0))
    return d


def upsert_note(
    scope: str,
    owner_user_id: str,
    title: str = "Ghi chú mới",
    content: str = "",
    category: str = "note",
    profile_id: str = "",
    is_pinned: bool = False,
    note_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    if scope not in ("personal", "shop"):
        raise ValueError("scope phải là 'personal' hoặc 'shop'")
    if scope == "shop" and not profile_id:
        raise ValueError("Ghi chú Tiệm cần có profile_id")
    cat = category if category in VALID_NOTE_CATEGORIES else "note"
    nid = note_id or f"note_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO workspace_notes(id, scope, owner_user_id, profile_id, title, category, content, is_pinned, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                category=excluded.category,
                content=excluded.content,
                is_pinned=excluded.is_pinned,
                updated_at=excluded.updated_at
            """,
            (nid, scope, owner_user_id, profile_id if scope == "shop" else "", title.strip() or "Ghi chú chưa đặt tên", cat, content, 1 if is_pinned else 0, _now()),
        )
        row = db.execute("SELECT * FROM workspace_notes WHERE id=?", (nid,)).fetchone()
    d = dict(row)
    d["is_pinned"] = bool(d.get("is_pinned", 0))
    return d


def delete_note(note_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM workspace_notes WHERE id=?", (note_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy ghi chú '{note_id}'")
    return {"deleted": note_id}


# ---------------------------------------------------------------------------
# Device / Chrome Profile Bindings & Live Heartbeat + Telemetry Tracking
# ---------------------------------------------------------------------------

_TELEMETRY_PLATFORM_ALIASES = {
    "fb": "fb",
    "facebook": "fb",
    "fb_pages": "fb",
    "meta": "fb",
    "ig": "ig",
    "instagram": "ig",
    "threads": "threads",
    "thread": "threads",
    "tiktok": "tiktok",
    "tt": "tiktok",
    "web": "web",
}


def _norm_telemetry_platform(key: str) -> str:
    return _TELEMETRY_PLATFORM_ALIASES.get(str(key or "").strip().lower(), "")


def _parse_metric_number(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(round(val)))
    s = str(val).strip().upper().replace(",", "").replace(" ", "")
    if not s:
        return 0
    mult = 1.0
    if s.endswith("K"):
        mult = 1_000.0
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1_000_000.0
        s = s[:-1]
    elif s.endswith("B"):
        mult = 1_000_000_000.0
        s = s[:-1]
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return 0
    try:
        return max(0, int(round(float(m.group(0)) * mult)))
    except Exception:
        return 0


def _summarize_device_telemetry(notifications: Any, metrics: Any) -> dict[str, Any]:
    notifs_raw = notifications if isinstance(notifications, dict) else {}
    metrics_raw = metrics if isinstance(metrics, dict) else {}

    unread_by_platform: dict[str, dict[str, int]] = {
        p: {"notifications": 0, "messages": 0, "total": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }

    def _add_unread(plat: str, n_cnt: int, m_cnt: int) -> None:
        if plat not in unread_by_platform:
            return
        unread_by_platform[plat]["notifications"] += max(0, n_cnt)
        unread_by_platform[plat]["messages"] += max(0, m_cnt)
        unread_by_platform[plat]["total"] = unread_by_platform[plat]["notifications"] + unread_by_platform[plat]["messages"]

    def _extract_notif_node(plat: str, node: Any) -> None:
        if isinstance(node, (int, float, str)):
            _add_unread(plat, _parse_metric_number(node), 0)
            return
        if isinstance(node, list):
            for item in node:
                if isinstance(item, dict):
                    _extract_notif_node(plat, item)
                else:
                    _add_unread(plat, 1, 0)
            return
        if not isinstance(node, dict):
            return
        n_val = _parse_metric_number(
            node.get("unread_notifications")
            if node.get("unread_notifications") is not None
            else (
                node.get("notifications")
                if not isinstance(node.get("notifications"), (dict, list)) and node.get("notifications") is not None
                else (node.get("notif_count") if node.get("notif_count") is not None else node.get("alerts"))
            )
        )
        m_val = _parse_metric_number(
            node.get("unread_messages")
            if node.get("unread_messages") is not None
            else (
                node.get("messages")
                if not isinstance(node.get("messages"), (dict, list)) and node.get("messages") is not None
                else (node.get("inbox") if node.get("inbox") is not None else (node.get("dms") if node.get("dms") is not None else node.get("msg_count")))
            )
        )
        if n_val == 0 and m_val == 0 and isinstance(node.get("pages"), list):
            for pg in node["pages"]:
                if isinstance(pg, dict):
                    _extract_notif_node(plat, pg)
            return
        if n_val == 0 and m_val == 0:
            fallback = _parse_metric_number(
                node.get("unread") if node.get("unread") is not None else (node.get("total") if node.get("total") is not None else node.get("count"))
            )
            n_val = fallback
        _add_unread(plat, n_val, m_val)

    notif_sources = [notifs_raw]
    for nested_key in ("platforms", "by_platform"):
        if isinstance(notifs_raw.get(nested_key), dict):
            notif_sources.append(notifs_raw[nested_key])
    for src in notif_sources:
        for k, v in src.items():
            plat = _norm_telemetry_platform(k)
            if plat:
                _extract_notif_node(plat, v)
    if isinstance(notifs_raw.get("pages"), list):
        for pg in notifs_raw["pages"]:
            if isinstance(pg, dict):
                plat = _norm_telemetry_platform(pg.get("platform") or "fb") or "fb"
                _extract_notif_node(plat, pg)

    total_n = sum(v["notifications"] for v in unread_by_platform.values())
    total_m = sum(v["messages"] for v in unread_by_platform.values())
    if total_n == 0 and total_m == 0:
        total_n = _parse_metric_number(notifs_raw.get("unread_notifications") or notifs_raw.get("notifications") or notifs_raw.get("unread") or 0)
        total_m = _parse_metric_number(notifs_raw.get("unread_messages") or notifs_raw.get("messages") or notifs_raw.get("inbox") or 0)

    metrics_by_platform: dict[str, dict[str, int]] = {
        p: {"followers": 0, "views": 0, "likes": 0, "pages_count": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }

    def _extract_metric_node(plat: str, node: Any) -> None:
        if plat not in metrics_by_platform or not isinstance(node, dict):
            return
        fol = _parse_metric_number(node.get("followers") if node.get("followers") is not None else node.get("fans"))
        vws = _parse_metric_number(node.get("views") if node.get("views") is not None else (node.get("reach") if node.get("reach") is not None else node.get("impressions")))
        lks = _parse_metric_number(node.get("likes") if node.get("likes") is not None else node.get("hearts"))
        pgs = node.get("pages") if isinstance(node.get("pages"), list) else []
        pg_cnt = _parse_metric_number(node.get("pages_count")) or len(pgs)
        if pgs and fol == 0 and vws == 0 and lks == 0:
            for pg in pgs:
                if isinstance(pg, dict):
                    fol += _parse_metric_number(pg.get("followers") if pg.get("followers") is not None else pg.get("fans"))
                    vws += _parse_metric_number(pg.get("views") if pg.get("views") is not None else pg.get("reach"))
                    lks += _parse_metric_number(pg.get("likes") if pg.get("likes") is not None else pg.get("hearts"))
        metrics_by_platform[plat]["followers"] += fol
        metrics_by_platform[plat]["views"] += vws
        metrics_by_platform[plat]["likes"] += lks
        metrics_by_platform[plat]["pages_count"] += pg_cnt

    metric_sources = [metrics_raw]
    for nested_key in ("platforms", "by_platform"):
        if isinstance(metrics_raw.get(nested_key), dict):
            metric_sources.append(metrics_raw[nested_key])
    for src in metric_sources:
        for k, v in src.items():
            plat = _norm_telemetry_platform(k)
            if plat:
                _extract_metric_node(plat, v)
    if isinstance(metrics_raw.get("pages"), list):
        for pg in metrics_raw["pages"]:
            if isinstance(pg, dict):
                plat = _norm_telemetry_platform(pg.get("platform") or "fb") or "fb"
                _extract_metric_node(plat, pg)
                metrics_by_platform[plat]["pages_count"] += 1

    total_followers = sum(v["followers"] for v in metrics_by_platform.values())
    total_views = sum(v["views"] for v in metrics_by_platform.values())
    total_likes = sum(v["likes"] for v in metrics_by_platform.values())
    total_pages = sum(v["pages_count"] for v in metrics_by_platform.values())
    if total_followers == 0 and total_views == 0 and total_likes == 0:
        total_followers = _parse_metric_number(metrics_raw.get("followers"))
        total_views = _parse_metric_number(metrics_raw.get("views") or metrics_raw.get("reach"))
        total_likes = _parse_metric_number(metrics_raw.get("likes"))

    return {
        "total_unread_notifications": total_n,
        "total_unread_messages": total_m,
        "total_unread": total_n + total_m,
        "unread_by_platform": {k: v for k, v in unread_by_platform.items() if v["total"] > 0},
        "total_followers": total_followers,
        "total_views": total_views,
        "total_likes": total_likes,
        "total_pages": total_pages,
        "metrics_by_platform": {k: v for k, v in metrics_by_platform.items() if (v["followers"] or v["views"] or v["likes"] or v["pages_count"])},
    }


def _hydrate_device(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["accounts"] = json.loads(d.pop("accounts_json", "{}") or "{}")
    except Exception:
        d["accounts"] = {}
    try:
        d["notifications"] = json.loads(d.pop("notifications_json", "{}") or "{}")
    except Exception:
        d["notifications"] = {}
    try:
        d["metrics"] = json.loads(d.pop("metrics_json", "{}") or "{}")
    except Exception:
        d["metrics"] = {}
    try:
        ch_list = json.loads(d.pop("channels_json", "[]") or "[]")
        d["channels"] = ch_list if isinstance(ch_list, list) else []
    except Exception:
        d["channels"] = []
    try:
        d["machine_info"] = json.loads(d.pop("machine_info_json", "{}") or "{}")
    except Exception:
        d["machine_info"] = {}
    d["machine_name"] = (d.get("machine_name") or "").strip() or (d["machine_info"].get("computer_name") or "").strip() or (d.get("machine_label") or "").split("·")[0].strip() or "Máy chưa đặt tên"
    d["chrome_profile_dir"] = (d.get("chrome_profile_dir") or "").strip()
    d["chrome_profile_name"] = (d.get("chrome_profile_name") or "").strip()
    d["telemetry_updated_at"] = d.get("telemetry_updated_at") or ""
    d["telemetry_summary"] = _summarize_device_telemetry(d["notifications"], d["metrics"])
    online = False
    try:
        seen = dt.datetime.fromisoformat(d["last_seen_at"])
        online = (dt.datetime.now() - seen).total_seconds() < 95
    except Exception:
        pass
    d["is_online"] = online
    return d


def sync_device_binding(
    device_id: str,
    profile_id: str = "",
    user_id: str = "",
    staff_name: str = "",
    machine_label: str = "",
    accounts: dict[str, str] | None = None,
    account_urls: dict[str, str] | None = None,
    active_platform: str = "",
    active_url: str = "",
    auth_state: str = "ok",
    last_action: str = "",
    notifications: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    machine_name: str = "",
    machine_info: dict[str, Any] | None = None,
    chrome_profile_dir: str = "",
    chrome_profile_name: str = "",
    discovered_channels: list[dict[str, Any]] | None = None,
    machine_profiles: list[dict[str, Any]] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    did = device_id.strip()
    if not did:
        raise ValueError("device_id không được rỗng")
    now = _now()
    channels_changed = False
    with get_db(db_path) as db:
        existing = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
        known_shops = {r["id"] for r in db.execute("SELECT id FROM profiles").fetchall()}
        prev_accs = json.loads(existing["accounts_json"]) if existing and existing["accounts_json"] else {}
        merged_accs = {**prev_accs, **{k: v for k, v in (accounts or {}).items() if v}}
        final_action = last_action.strip() or (existing["last_action"] if existing else "")
        clean_incoming_pid = profile_id if profile_id in known_shops else ""
        prev_pid = existing["profile_id"] if (existing and existing["profile_id"] in known_shops) else ""
        final_profile = clean_incoming_pid or prev_pid
        final_label = machine_label.strip() or (existing["machine_label"] if existing else did)

        prev_notifs = {}
        prev_metrics = {}
        prev_tel_at = ""
        if existing:
            try:
                prev_notifs = json.loads(existing["notifications_json"] or "{}") if "notifications_json" in existing.keys() else {}
            except Exception:
                prev_notifs = {}
            try:
                prev_metrics = json.loads(existing["metrics_json"] or "{}") if "metrics_json" in existing.keys() else {}
            except Exception:
                prev_metrics = {}
            prev_tel_at = (existing["telemetry_updated_at"] or "") if "telemetry_updated_at" in existing.keys() else ""

        tel_changed = False
        if notifications is not None and isinstance(notifications, dict):
            merged_notifs = {**prev_notifs, **notifications} if notifications else {}
            tel_changed = True
        else:
            merged_notifs = prev_notifs

        if metrics is not None and isinstance(metrics, dict):
            merged_metrics = {**prev_metrics, **metrics} if metrics else {}
            tel_changed = True
        else:
            merged_metrics = prev_metrics

        final_tel_at = now if tel_changed else prev_tel_at
        final_machine = (machine_name or "").strip() or ((existing["machine_name"] or "") if existing and "machine_name" in existing.keys() else "")
        prev_minfo = {}
        if existing and "machine_info_json" in existing.keys():
            try:
                prev_minfo = json.loads(existing["machine_info_json"] or "{}")
            except Exception:
                prev_minfo = {}
        final_minfo = {**prev_minfo, **(machine_info or {})} if isinstance(machine_info, dict) and machine_info else prev_minfo
        final_cdir = (chrome_profile_dir or "").strip() or ((existing["chrome_profile_dir"] or "") if existing and "chrome_profile_dir" in existing.keys() else "")
        final_cname = (chrome_profile_name or "").strip() or ((existing["chrome_profile_name"] or "") if existing and "chrome_profile_name" in existing.keys() else "")
        prev_channels = []
        if existing and "channels_json" in existing.keys():
            try:
                prev_channels = json.loads(existing["channels_json"] or "[]")
            except Exception:
                prev_channels = []
        final_channels = discovered_channels if isinstance(discovered_channels, list) and len(discovered_channels) > 0 else prev_channels

        db.execute(
            """
            INSERT INTO profile_bindings(device_id, profile_id, user_id, staff_name, machine_label, machine_name, machine_info_json, chrome_profile_dir, chrome_profile_name, channels_json, accounts_json, active_platform, active_url, auth_state, last_action, notifications_json, metrics_json, telemetry_updated_at, last_seen_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(device_id) DO UPDATE SET
                profile_id=excluded.profile_id,
                user_id=excluded.user_id,
                staff_name=excluded.staff_name,
                machine_label=excluded.machine_label,
                machine_name=excluded.machine_name,
                machine_info_json=excluded.machine_info_json,
                chrome_profile_dir=excluded.chrome_profile_dir,
                chrome_profile_name=excluded.chrome_profile_name,
                channels_json=excluded.channels_json,
                accounts_json=excluded.accounts_json,
                active_platform=excluded.active_platform,
                active_url=excluded.active_url,
                auth_state=excluded.auth_state,
                last_action=excluded.last_action,
                notifications_json=excluded.notifications_json,
                metrics_json=excluded.metrics_json,
                telemetry_updated_at=excluded.telemetry_updated_at,
                last_seen_at=excluded.last_seen_at,
                updated_at=excluded.updated_at
            """,
            (
                did,
                final_profile,
                user_id,
                staff_name,
                final_label,
                final_machine,
                json.dumps(final_minfo, ensure_ascii=False),
                final_cdir,
                final_cname,
                json.dumps(final_channels, ensure_ascii=False),
                json.dumps(merged_accs, ensure_ascii=False),
                active_platform,
                active_url[:400],
                auth_state if auth_state in ("ok", "login_required", "checkpoint") else "ok",
                final_action,
                json.dumps(merged_notifs, ensure_ascii=False),
                json.dumps(merged_metrics, ensure_ascii=False),
                final_tel_at,
                now,
                now,
            ),
        )
        # Auto-register all other Chrome Profiles discovered on the same machine (as Offline until opened)
        # so Admin immediately sees the full Machine -> Profiles roster across 20+ machines.
        if isinstance(machine_profiles, list):
            for mp in machine_profiles:
                if not isinstance(mp, dict):
                    continue
                mp_did = str(mp.get("stable_device_id") or "").strip()
                if not mp_did or mp_did == did:
                    continue
                mp_machine = str(mp.get("machine_name") or final_machine or "").strip()
                mp_cdir = str(mp.get("chrome_profile_dir") or "").strip()
                mp_cname = str(mp.get("chrome_profile_name") or mp_cdir).strip()
                mp_label = str(mp.get("machine_label") or f"{mp_machine} · {mp_cname}").strip()
                mp_channels = mp.get("channels") if isinstance(mp.get("channels"), list) else []
                mp_ch_json = json.dumps(mp_channels, ensure_ascii=False)
                exists = db.execute("SELECT device_id FROM profile_bindings WHERE device_id=?", (mp_did,)).fetchone()
                if not exists:
                    db.execute(
                        """
                        INSERT INTO profile_bindings(device_id, profile_id, user_id, staff_name, machine_label, machine_name, machine_info_json, chrome_profile_dir, chrome_profile_name, channels_json, accounts_json, active_platform, active_url, auth_state, last_action, notifications_json, metrics_json, telemetry_updated_at, last_seen_at, updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            mp_did,
                            "",
                            user_id,
                            staff_name,
                            mp_label,
                            mp_machine,
                            json.dumps(final_minfo, ensure_ascii=False),
                            mp_cdir,
                            mp_cname,
                            mp_ch_json,
                            "{}",
                            "",
                            "",
                            "ok",
                            f"Quét tự động từ máy ({len(mp_channels)} kênh)",
                            "{}",
                            "{}",
                            "",
                            "2000-01-01T00:00:00",
                            now,
                        ),
                    )
                else:
                    if mp_channels:
                        db.execute(
                            "UPDATE profile_bindings SET machine_name=?, machine_info_json=?, chrome_profile_dir=?, chrome_profile_name=?, machine_label=?, channels_json=?, updated_at=? WHERE device_id=?",
                            (mp_machine, json.dumps(final_minfo, ensure_ascii=False), mp_cdir, mp_cname, mp_label, mp_ch_json, now, mp_did),
                        )
                    else:
                        db.execute(
                            "UPDATE profile_bindings SET machine_name=?, machine_info_json=?, chrome_profile_dir=?, chrome_profile_name=?, machine_label=? WHERE device_id=?",
                            (mp_machine, json.dumps(final_minfo, ensure_ascii=False), mp_cdir, mp_cname, mp_label, mp_did),
                        )

        # Do NOT auto-append device heartbeat accounts into profiles.channels_json
        # (prevents third-party TikTok/Threads accounts viewed while browsing from polluting shop channels).
        row = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
    res = _hydrate_device(row)
    res["channels_updated"] = channels_changed
    return res


def list_device_bindings(profile_id: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        if profile_id:
            rows = db.execute("SELECT * FROM profile_bindings WHERE profile_id=? ORDER BY last_seen_at DESC", (profile_id,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM profile_bindings ORDER BY last_seen_at DESC").fetchall()
    return [_hydrate_device(r) for r in rows]


def update_device_binding(device_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Update a Chrome device binding (shop assignment, machine name, or cleaned channels) without overwriting staff/accounts."""
    allowed = {"profile_id", "machine_name", "machine_label", "chrome_profile_dir", "chrome_profile_name"}
    updates: dict[str, Any] = {k: str(v or "").strip() for k, v in fields.items() if k in allowed}
    if "channels" in fields and isinstance(fields["channels"], list):
        updates["channels_json"] = json.dumps(fields["channels"], ensure_ascii=False)
    if not updates:
        raise ValueError("Không có trường nào hợp lệ để cập nhật.")
    updates["updated_at"] = _now()
    sets = ", ".join(f"{k}=?" for k in updates)
    with get_db(db_path) as db:
        cur = db.execute(f"UPDATE profile_bindings SET {sets} WHERE device_id=?", [*updates.values(), device_id.strip()])
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy thiết bị '{device_id}'")
        row = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (device_id.strip(),)).fetchone()
    return _hydrate_device(row)


def delete_device_binding(device_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM profile_bindings WHERE device_id=?", (device_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy thiết bị '{device_id}'")
    return {"deleted": device_id}


def get_remote_selectors(db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT value_json, updated_at FROM remote_kv_config WHERE key='platform_selectors'").fetchone()
    if row:
        try:
            data = json.loads(row["value_json"] or "{}")
            data["updated_at"] = row["updated_at"]
            return data
        except Exception:
            pass
    return {"version": "default", "updated_at": ""}


def save_remote_selectors(selectors: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    now = _now()
    payload = dict(selectors or {})
    payload.setdefault("version", now)
    with get_db(db_path) as db:
        db.execute(
            "INSERT INTO remote_kv_config(key, value_json, updated_at) VALUES('platform_selectors', ?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (json.dumps(payload, ensure_ascii=False), now),
        )
    return {**payload, "updated_at": now}


def record_dom_drift_alert(
    platform: str, action: str, missing_key: str = "", url: str = "", staff_name: str = "", snapshot: dict[str, Any] | None = None, db_path: Path = DB_PATH
) -> dict[str, Any]:
    now = _now()
    with get_db(db_path) as db:
        cur = db.execute(
            "INSERT INTO dom_drift_alerts(platform, action, missing_key, url, staff_name, snapshot_json, status, created_at) VALUES(?,?,?,?,?,?,'open',?)",
            (platform, action, missing_key, url[:400], staff_name, json.dumps(snapshot or {}, ensure_ascii=False), now),
        )
        aid = cur.lastrowid
    return {"id": aid, "platform": platform, "action": action, "missing_key": missing_key, "created_at": now}


def list_dom_drift_alerts(limit: int = 30, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM dom_drift_alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["snapshot"] = json.loads(d.pop("snapshot_json", "{}") or "{}")
        except Exception:
            d["snapshot"] = {}
        out.append(d)
    return out


def get_telemetry_report(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """Aggregated AI-First telemetry report across Chrome Profiles: online/offline, auth, unread notifications/messages & channel metrics."""
    pid_filter = (profile_id or "").strip()
    all_profiles = list_profiles(db_path=db_path)
    if pid_filter:
        all_profiles = [p for p in all_profiles if p["id"] == pid_filter]
    devices = list_device_bindings(profile_id=pid_filter, db_path=db_path)

    total_unread_n = 0
    total_unread_m = 0
    unread_by_platform: dict[str, dict[str, int]] = {
        p: {"notifications": 0, "messages": 0, "total": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }
    metrics_by_platform: dict[str, dict[str, int]] = {
        p: {"followers": 0, "views": 0, "likes": 0, "pages_count": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }

    for d in devices:
        ts = d.get("telemetry_summary") or {}
        total_unread_n += int(ts.get("total_unread_notifications", 0) or 0)
        total_unread_m += int(ts.get("total_unread_messages", 0) or 0)
        for plat, u in (ts.get("unread_by_platform") or {}).items():
            if plat in unread_by_platform:
                unread_by_platform[plat]["notifications"] += int(u.get("notifications", 0) or 0)
                unread_by_platform[plat]["messages"] += int(u.get("messages", 0) or 0)
                unread_by_platform[plat]["total"] = unread_by_platform[plat]["notifications"] + unread_by_platform[plat]["messages"]
        for plat, m in (ts.get("metrics_by_platform") or {}).items():
            if plat in metrics_by_platform:
                metrics_by_platform[plat]["followers"] += int(m.get("followers", 0) or 0)
                metrics_by_platform[plat]["views"] += int(m.get("views", 0) or 0)
                metrics_by_platform[plat]["likes"] += int(m.get("likes", 0) or 0)
                metrics_by_platform[plat]["pages_count"] += int(m.get("pages_count", 0) or 0)

    def _pack_dev(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "device_id": d["device_id"],
            "profile_id": d.get("profile_id", ""),
            "machine_label": d.get("machine_label", ""),
            "staff_name": d.get("staff_name", ""),
            "is_online": bool(d.get("is_online")),
            "auth_state": d.get("auth_state", "ok"),
            "active_platform": d.get("active_platform", ""),
            "active_url": d.get("active_url", ""),
            "accounts": d.get("accounts") or {},
            "last_action": d.get("last_action", ""),
            "last_seen_at": d.get("last_seen_at", ""),
            "telemetry_updated_at": d.get("telemetry_updated_at", ""),
            "notifications": d.get("notifications") or {},
            "metrics": d.get("metrics") or {},
            "telemetry_summary": d.get("telemetry_summary") or {},
        }

    profile_reports = []
    bound_dev_ids = set()
    for p in all_profiles:
        p_devs = [d for d in devices if d.get("profile_id") == p["id"]]
        for d in p_devs:
            bound_dev_ids.add(d["device_id"])
        p_online = sum(1 for d in p_devs if d.get("is_online"))
        p_offline = len(p_devs) - p_online
        p_auth = "ok"
        if any(d.get("auth_state") == "checkpoint" for d in p_devs):
            p_auth = "checkpoint"
        elif any(d.get("auth_state") == "login_required" for d in p_devs):
            p_auth = "login_required"
        elif not p_devs:
            p_auth = "no_device"

        p_unread_n = sum(int((d.get("telemetry_summary") or {}).get("total_unread_notifications", 0) or 0) for d in p_devs)
        p_unread_m = sum(int((d.get("telemetry_summary") or {}).get("total_unread_messages", 0) or 0) for d in p_devs)
        p_unread_plat: dict[str, dict[str, int]] = {}
        p_metrics_plat: dict[str, dict[str, int]] = {}
        latest_tel_at = ""
        for d in p_devs:
            ts = d.get("telemetry_summary") or {}
            if (d.get("telemetry_updated_at") or "") > latest_tel_at:
                latest_tel_at = d.get("telemetry_updated_at") or ""
            for plat, u in (ts.get("unread_by_platform") or {}).items():
                cur = p_unread_plat.setdefault(plat, {"notifications": 0, "messages": 0, "total": 0})
                cur["notifications"] += int(u.get("notifications", 0) or 0)
                cur["messages"] += int(u.get("messages", 0) or 0)
                cur["total"] = cur["notifications"] + cur["messages"]
            for plat, m in (ts.get("metrics_by_platform") or {}).items():
                cur = p_metrics_plat.setdefault(plat, {"followers": 0, "views": 0, "likes": 0, "pages_count": 0})
                cur["followers"] += int(m.get("followers", 0) or 0)
                cur["views"] += int(m.get("views", 0) or 0)
                cur["likes"] += int(m.get("likes", 0) or 0)
                cur["pages_count"] += int(m.get("pages_count", 0) or 0)

        profile_reports.append({
            "profile_id": p["id"],
            "profile_name": p["name"],
            "chrome_profile_dir": p.get("chrome_profile_dir", ""),
            "channels_count": len([c for c in (p.get("channels") or []) if c.get("active", True)]),
            "online_count": p_online,
            "offline_count": p_offline,
            "status": "online" if p_online > 0 else "offline",
            "auth_state": p_auth,
            "unread_notifications": p_unread_n,
            "unread_messages": p_unread_m,
            "total_unread": p_unread_n + p_unread_m,
            "unread_by_platform": p_unread_plat,
            "metrics_by_platform": p_metrics_plat,
            "telemetry_updated_at": latest_tel_at,
            "devices": [_pack_dev(d) for d in p_devs],
        })

    unbound_devices = [_pack_dev(d) for d in devices if d["device_id"] not in bound_dev_ids]

    return {
        "generated_at": _now(),
        "filter_profile_id": pid_filter,
        "summary": {
            "total_profiles": len(profile_reports),
            "online_profiles": sum(1 for pr in profile_reports if pr["online_count"] > 0),
            "offline_profiles": sum(1 for pr in profile_reports if pr["online_count"] == 0),
            "total_devices": len(devices),
            "online_devices": sum(1 for d in devices if d.get("is_online")),
            "offline_devices": sum(1 for d in devices if not d.get("is_online")),
            "auth_warnings": sum(1 for d in devices if d.get("auth_state") in ("login_required", "checkpoint")),
            "total_unread_notifications": total_unread_n,
            "total_unread_messages": total_unread_m,
            "total_unread": total_unread_n + total_unread_m,
            "unread_by_platform": unread_by_platform,
            "channel_metrics_by_platform": metrics_by_platform,
        },
        "profiles": profile_reports,
        "unbound_devices": unbound_devices,
    }


# ---------------------------------------------------------------------------
# Platform Writing Skills & Bulk Multi-Page Post Creation
# ---------------------------------------------------------------------------

DEFAULT_PLATFORM_SKILLS: list[dict[str, Any]] = [
    {
        "id": "skill_fb_storytelling",
        "platform": "fb",
        "name": "FB · Case Study / Storytelling",
        "description": "Kể chuyện thực tế khách hàng, giữ chân người đọc trước nút 'Xem thêm' (125 ký tự đầu).",
        "template": "[HOOK 1-2 DÒNG ĐÁNH ĐÚNG NỖI ĐAU — DƯỚI 125 KÝ TỰ]\n\nTrước đây khách hàng gặp tình trạng...\n\nSau khi áp dụng phác đồ chuẩn:\n• Điểm cải thiện 1\n• Điểm cải thiện 2\n• Điểm cải thiện 3\n\n👉 Nhắn tin ngay để được chuyên gia soi da & tư vấn 1:1 miễn phí!\n\n#chamda #chuyengia",
        "rules": {"max_chars": 2200, "hook_limit": 125, "max_hashtags": 5, "require_cta": True},
        "prompt_guide": "Viết bài Facebook dạng Case Study chân thực: 2 dòng đầu là Hook gây tò mò < 125 ký tự để không bị cắt trước nút Xem thêm. Chia đoạn ngắn 2-3 dòng, dùng bullet rõ ràng, kết bằng 1 CTA nhắn tin tự nhiên, tối đa 3-5 hashtag.",
    },
    {
        "id": "skill_fb_knowledge",
        "platform": "fb",
        "name": "FB · Kiến thức chuyên gia (Listicle)",
        "description": "Bài chia sẻ giá trị giúp tăng lưu bài (Save) và chia sẻ (Share) tự nhiên.",
        "template": "3 SAI LẦM KHIẾN [VẤN ĐỀ] MÃI KHÔNG KHỎI 👇\n\n1️⃣ Sai lầm 1: ...\n→ Cách đúng: ...\n\n2️⃣ Sai lầm 2: ...\n→ Cách đúng: ...\n\n3️⃣ Sai lầm 3: ...\n→ Cách đúng: ...\n\n📌 Lưu lại ngay để tránh mắc phải, hoặc bình luận tình trạng của bạn bên dưới để được giải đáp nhé!",
        "rules": {"max_chars": 2200, "hook_limit": 125, "max_hashtags": 5, "require_cta": True},
        "prompt_guide": "Viết bài Facebook dạng Listicle 3-5 ý: mở đầu bằng con số cụ thể + nỗi đau, mỗi ý nêu rõ Sai → Đúng ngắn gọn dễ quét mắt, kết bằng CTA lưu bài hoặc bình luận.",
    },
    {
        "id": "skill_fb_promo",
        "platform": "fb",
        "name": "FB · Ưu đãi / Chuyển đổi Inbox (PAS)",
        "description": "Cấu trúc Problem → Agitate → Solution → Offer có giới hạn thời gian để kéo tin nhắn.",
        "template": "🔥 [TÊN ƯU ĐÃI NỔI BẬT — GIỚI HẠN SUẤT]\n\nBạn đang đau đầu vì [nỗi đau]?\n\nDuy nhất tuần này dành riêng cho khách đặt lịch sớm:\n✅ Quyền lợi 1\n✅ Quyền lợi 2\n✅ Cam kết an toàn / bảo hành\n\n⏰ Chỉ áp dụng đến hết [ngày].\n📩 Nhắn 'TƯ VẤN' ngay để giữ suất ưu đãi!",
        "rules": {"max_chars": 1500, "hook_limit": 120, "max_hashtags": 4, "require_cta": True},
        "prompt_guide": "Viết bài Facebook bán hàng/ưu đãi theo công thức PAS: nêu rõ ưu đãi ngay dòng đầu, liệt kê 3 quyền lợi dễ nhìn, tạo độ khan hiếm nhẹ, kết thúc bằng CTA nhắn từ khóa ngắn.",
    },
    {
        "id": "skill_threads_contrarian",
        "platform": "threads",
        "name": "Threads · Tư duy ngược / Hook gắt",
        "description": "Ngắn dưới 500 ký tự, đánh thẳng vào nhận thức phổ biến để kích thích tranh luận & reply.",
        "template": "Sự thật mất lòng về [chủ đề] mà ít ai nói cho bạn biết:\n\nKhông phải do [nguyên nhân ai cũng nghĩ], mà là do [góc nhìn mới].\n\nBạn từng gặp tình huống này chưa? 👇",
        "rules": {"max_chars": 500, "hook_limit": 90, "max_hashtags": 1, "require_cta": True},
        "prompt_guide": "Viết bài Threads dưới 450 ký tự, giọng tự nhiên như người thật trò chuyện, KHÔNG dùng icon sến, KHÔNG bán hàng lộ liễu, tối đa 0-1 hashtag. Câu đầu gây tò mò/tư duy ngược, kết bằng câu hỏi mở kéo comment.",
    },
    {
        "id": "skill_threads_quicktip",
        "platform": "threads",
        "name": "Threads · Mẹo nhanh 3 dòng",
        "description": "Đọc trong 5 giây, dễ ăn viral/repost trên Threads.",
        "template": "Ai đang gặp [tình trạng] thì nhớ đúng 3 việc này thôi:\n\n- Việc 1 (ngắn gọn)\n- Việc 2 (ngắn gọn)\n- Việc 3 (ngắn gọn)\n\nLàm đều 7 ngày thấy khác hẳn.",
        "rules": {"max_chars": 500, "hook_limit": 85, "max_hashtags": 1, "require_cta": False},
        "prompt_guide": "Viết mẹo nhanh Threads cực gọn dưới 350 ký tự, gạch đầu dòng thoáng mắt, câu chữ đời thường, không hashtag rườm rà.",
    },
    {
        "id": "skill_ig_carousel",
        "platform": "ig",
        "name": "IG · Carousel Giáo dục + Cụm Hashtag",
        "description": "Tối ưu cho bài lướt nhiều ảnh (Carousel), câu đầu < 125 ký tự + bộ 5-10 hashtag chuẩn.",
        "template": "[CÂU HOOK NGẮN < 125 KÝ TỰ TRƯỚC NÚT ...MORE] ✨\n\nLướt sang phải để xem chi tiết từng bước 👉\n\n• Slide 1: Vấn đề cốt lõi\n• Slide 2-4: Hướng dẫn từng bước\n• Slide cuối: Lưu lại để áp dụng\n\nLưu bài lại ngay nếu bạn thấy hữu ích nhé 🤍\n.\n.\n#skincare #lamdep #chamsocda #beautytips #reelsvn",
        "rules": {"max_chars": 2200, "hook_limit": 125, "max_hashtags": 15, "require_cta": True},
        "prompt_guide": "Viết caption Instagram cho bài Carousel: dòng đầu tiên cực gọn < 125 ký tự để hiện trọn trước nút more, gợi ý lướt ảnh + lưu bài, cuối bài tách riêng cụm 6-10 hashtag liên quan.",
    },
    {
        "id": "skill_ig_aesthetic",
        "platform": "ig",
        "name": "IG · Vibe ngắn thẩm mỹ",
        "description": "Caption ngắn 2-3 câu tinh tế cho ảnh đẹp / không gian / feedback.",
        "template": "[1 câu cảm xúc tinh tế về khoảnh khắc / làn da] ✨\n\nDành 60 phút cuối tuần để nâng niu bản thân một chút.\n\n📩 Inbox để đặt lịch riêng tư cho bạn.\n\n#spa #selfcare #aesthetic #skincareroutine",
        "rules": {"max_chars": 1000, "hook_limit": 110, "max_hashtags": 10, "require_cta": True},
        "prompt_guide": "Viết caption Instagram tối giản, tinh tế, giàu cảm xúc, tối đa 3-4 câu ngắn, kèm 5-8 hashtag thẩm mỹ.",
    },
    {
        "id": "skill_tiktok_script",
        "platform": "tiktok",
        "name": "TikTok · Kịch bản 30s + Caption ngắn",
        "description": "Tách rõ Visual 0-3s, Hook thoại, Nội dung chính và Caption ngắn tối ưu SEO TikTok.",
        "template": "🎬 [VISUAL 0-3s]: Cận cảnh tình trạng / hành động gây chú ý\n🎙️ [HOOK 0-3s]: \"Đừng làm điều này nếu bạn không muốn...\"\n📌 [THÂN BÀI 3-22s]:\n- Ý 1...\n- Ý 2...\n👉 [CTA 22-30s]: \"Follow và comment tình trạng của bạn nhé!\"\n\n--- CAPTION ĐĂNG ---\n[Caption ngắn < 150 ký tự chứa từ khóa chính] #tiktokvn #xuhuong",
        "rules": {"max_chars": 1200, "hook_limit": 100, "max_hashtags": 5, "require_cta": True},
        "prompt_guide": "Viết kịch bản TikTok 30s gồm Visual 0-3s, Hook thoại, 2-3 ý chính nhanh gọn, CTA cuối video, kèm 1 dòng Caption đăng dưới 150 ký tự có từ khóa SEO.",
    },
]


def _seed_default_platform_skills(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_skills (
            id TEXT PRIMARY KEY,
            platform TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            template TEXT DEFAULT '',
            rules_json TEXT DEFAULT '{}',
            prompt_guide TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    count = conn.execute("SELECT COUNT(*) FROM platform_skills").fetchone()[0]
    if count > 0:
        return
    now = _now()
    for sk in DEFAULT_PLATFORM_SKILLS:
        conn.execute(
            """
            INSERT OR IGNORE INTO platform_skills(id, platform, name, description, template, rules_json, prompt_guide, updated_at)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                sk["id"],
                sk["platform"],
                sk["name"],
                sk["description"],
                sk["template"],
                json.dumps(sk["rules"], ensure_ascii=False),
                sk["prompt_guide"],
                now,
            ),
        )


def list_platform_skills(platform_name: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        if platform_name:
            rows = db.execute("SELECT * FROM platform_skills WHERE platform=? ORDER BY name", (platform_name,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM platform_skills ORDER BY platform, name").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["rules"] = json.loads(d.pop("rules_json", "{}") or "{}")
        except Exception:
            d["rules"] = {}
        out.append(d)
    return out


def upsert_platform_skill(
    platform_name: str,
    name: str,
    description: str = "",
    template: str = "",
    rules: dict[str, Any] | None = None,
    prompt_guide: str = "",
    skill_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    if platform_name not in PLATFORMS:
        raise ValueError(f"Nền tảng '{platform_name}' không hợp lệ.")
    sid = skill_id.strip() or f"skill_{platform_name}_{int(time.time()*1000)}_{random.randint(10,99)}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO platform_skills(id, platform, name, description, template, rules_json, prompt_guide, updated_at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                platform=excluded.platform,
                name=excluded.name,
                description=excluded.description,
                template=excluded.template,
                rules_json=excluded.rules_json,
                prompt_guide=excluded.prompt_guide,
                updated_at=excluded.updated_at
            """,
            (sid, platform_name, name.strip() or "Skill mới", description.strip(), template, json.dumps(rules or {}, ensure_ascii=False), prompt_guide.strip(), _now()),
        )
        row = db.execute("SELECT * FROM platform_skills WHERE id=?", (sid,)).fetchone()
    d = dict(row)
    d["rules"] = json.loads(d.pop("rules_json", "{}") or "{}")
    return d


def delete_platform_skill(skill_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM platform_skills WHERE id=?", (skill_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy skill '{skill_id}'")
    return {"deleted": skill_id}


def batch_create_posts(
    items: list[dict[str, Any]],
    default_owner: str = "human",
    default_assignee: str = "",
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    created = []
    for it in items:
        res = upsert_post(
            profile_id=it["profile_id"],
            platform_name=it["platform"],
            channel_id=it.get("channel_id", ""),
            title=it.get("title", ""),
            caption=it.get("caption", ""),
            pillar=it.get("pillar", "knowledge"),
            post_format=it.get("post_format", "single_image"),
            image_path=it.get("image_path", ""),
            media=it.get("media"),
            scheduled_date=it.get("scheduled_date", ""),
            scheduled_time=it.get("scheduled_time", "09:00"),
            status=it.get("status", "draft"),
            owner_agent=it.get("owner_agent", default_owner),
            assignee_id=it.get("assignee_id", default_assignee),
            notes=it.get("notes", ""),
            next_actor=it.get("next_actor", ""),
            handoff_note=it.get("handoff_note", ""),
            angle_note=it.get("angle_note", ""),
            db_path=db_path,
        )
        created.append(res)
    return created


def restore_post_revision(post_id: str, rev_index: int = 0, db_path: Path = DB_PATH) -> dict[str, Any]:
    post = get_post(post_id, db_path=db_path)
    revs = post.get("revisions") or []
    if rev_index < 0 or rev_index >= len(revs):
        raise IndexError("Không tìm thấy phiên bản bản nháp này.")
    target = revs[rev_index]
    return update_post(
        post_id,
        {
            "caption": target.get("caption", ""),
            "angle_note": target.get("angle_note", post.get("angle_note", "")),
            "handoff_note": f"Đã khôi phục phiên bản lúc {target.get('saved_at', '')}",
        },
        db_path=db_path,
    )


FORBIDDEN_ADS_PHRASES = (
    "trị dứt điểm",
    "cam kết 100%",
    "hết sạch hoàn toàn",
    "khỏi vĩnh viễn",
    "cấp tốc 1 đêm",
    "bào mòn",
    "lột tẩy",
)

PLATFORM_DEFAULT_LIMITS: dict[str, dict[str, Any]] = {
    "fb": {"max_chars": 2200, "hook_limit": 125, "max_hashtags": 5, "require_cta": True},
    "threads": {"max_chars": 500, "hook_limit": 90, "max_hashtags": 1, "require_cta": True},
    "ig": {"max_chars": 2200, "hook_limit": 125, "max_hashtags": 15, "require_cta": True},
    "tiktok": {"max_chars": 1200, "hook_limit": 100, "max_hashtags": 5, "require_cta": True},
    "web": {"max_chars": 20000, "hook_limit": 160, "max_hashtags": 10, "require_cta": True},
}


def audit_post_content(caption: str, platform_name: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Auto-audit post text against platform skill limits and E-E-A-T/Ads safety phrases."""
    import re
    text = (caption or "").strip()
    skills = list_platform_skills(platform_name=platform_name, db_path=db_path)
    rules = dict(PLATFORM_DEFAULT_LIMITS.get(platform_name, {"max_chars": 2200, "hook_limit": 125, "max_hashtags": 5, "require_cta": True}))
    if skills and isinstance(skills[0].get("rules"), dict):
        rules.update(skills[0]["rules"])

    max_chars = int(rules.get("max_chars", 2200))
    hook_limit = int(rules.get("hook_limit", 125))
    max_tags = int(rules.get("max_hashtags", 5))
    require_cta = bool(rules.get("require_cta", True))

    warnings: list[str] = []
    if not text:
        warnings.append(f"Chưa có nội dung caption ({platform_name}).")
        return {"passed": False, "warnings": warnings, "char_count": 0, "rules": rules}

    char_count = len(text)
    if char_count > max_chars:
        warnings.append(f"{platform_name.upper()} vượt trần ký tự: {char_count}/{max_chars} (vượt {char_count - max_chars} kt).")

    first_line = text.splitlines()[0].strip() if text.splitlines() else ""
    if len(first_line) > hook_limit:
        warnings.append(f"Hook dòng đầu dài {len(first_line)}/{hook_limit} kt — dễ bị cắt trước nút Xem thêm.")

    tags = re.findall(r"#\w+", text, flags=re.UNICODE)
    if len(tags) > max_tags:
        warnings.append(f"Quá nhiều hashtag cho {platform_name.upper()}: {len(tags)}/{max_tags}.")

    if require_cta and not re.search(r"(\?|nhắn|inbox|\bib\b|comment|bình luận|lưu bài|lưu lại|đặt lịch|follow|link|👉|👇|📩|💬)", text, flags=re.IGNORECASE):
        warnings.append("Thiếu câu kêu gọi hành động (CTA) hoặc câu hỏi mở.")

    lower_t = text.lower()
    bad_hits = [w for w in FORBIDDEN_ADS_PHRASES if w in lower_t]
    if bad_hits:
        warnings.append(f"Chứa từ nhạy cảm E-E-A-T/Ads: {', '.join(bad_hits)}.")

    return {"passed": len(warnings) == 0, "warnings": warnings, "char_count": char_count, "hook_chars": len(first_line), "hashtag_count": len(tags), "rules": rules}


def get_post_context(post_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """One-call full context loader for Anti or GPT when revising or writing a specific post."""
    post = get_post(post_id, db_path=db_path)
    prof = get_profile(post["profile_id"], db_path=db_path)
    comments = list_comments(post_id, db_path=db_path)
    plat_skills = list_platform_skills(platform_name=post["platform"], db_path=db_path)
    knowledge = list_knowledge(db_path=db_path)
    audit = audit_post_content(post.get("caption", ""), post["platform"], db_path=db_path)
    ch_info = next((c for c in prof.get("channels", []) if c.get("id") == post.get("channel_id")), None)
    return {
        "post": post,
        "profile": {
            "id": prof["id"],
            "name": prof["name"],
            "brand_voice_baseline": prof.get("brand_voice", ""),
            "eagle_tag": prof.get("eagle_tag", ""),
            "channel": ch_info,
        },
        "comments_history": comments,
        "revisions_history": post.get("revisions", []),
        "platform_skills": plat_skills,
        "knowledge_categories": list_knowledge_categories(db_path=db_path),
        "knowledge_vault": knowledge,
        "current_audit": audit,
        "creative_priority_rule": (
            "THỨ TỰ ƯU TIÊN KHI SỬA BÀI (KHÔNG GÒ BÓ SÁNG TẠO): "
            "(1) Yêu cầu mới nhất trong chat của Sếp + `post.angle_note` + `comments_history` là CAO NHẤT — tự do đổi Tone/Công thức/Angle theo ý Sếp và tránh lặp lỗi ở `revisions_history`; "
            "(2) Giữ lan can kỹ thuật nền tảng (`platform_skills.rules` & từ cấm E-E-A-T trong `knowledge_vault`); "
            "(3) `brand_voice_baseline` & `platform_skills.template` chỉ là tham khảo mặc định khi Sếp không yêu cầu đổi."
        ),
    }


# ---------------------------------------------------------------------------
# Shared Knowledge, Prompt & Brand Voice Vault + 3-Party Workbench Handoff
# ---------------------------------------------------------------------------

DEFAULT_KNOWLEDGE_CATEGORIES: list[dict[str, Any]] = [
    {"id": "eeat", "name": "Kiến thức & E-E-A-T", "icon": "📚", "parent_id": "", "description": "Chuẩn chuyên môn y khoa, dẫn chứng & từ cấm", "sort_order": 1},
    {"id": "planning", "name": "Prompt Kế hoạch", "icon": "🗓️", "parent_id": "", "description": "Công thức chia tuyến bài & phân bổ đa Page", "sort_order": 2},
    {"id": "voice", "name": "Skill Giọng văn", "icon": "🎙️", "parent_id": "", "description": "Tone & phong cách viết chuẩn từng thương hiệu", "sort_order": 3},
    {"id": "sop", "name": "SOP Phối hợp 3 bên", "icon": "⚙️", "parent_id": "", "description": "Quy ước bàn giao giữa Người ↔ Anti ↔ GPT", "sort_order": 4},
]

DEFAULT_KNOWLEDGE_ITEMS: list[dict[str, Any]] = [
    {
        "id": "kb_eeat_derma",
        "category": "eeat",
        "title": "Chuẩn E-E-A-T Ngành Spa / Da Liễu & Danh Sách Từ Cấm",
        "tags": "eeat, ymyl, facebook, tiktok, y-khoa",
        "updated_by": "system",
        "content": (
            "1. EXPERIENCE (Trải nghiệm thật): Nêu rõ quy trình thực tế, cảm nhận da theo từng ngày (ngày 1-3-7), hình/case thực tế có ngữ cảnh.\n"
            "2. EXPERTISE (Chuyên môn): Giải thích cơ chế da liễu chuẩn xác (hàng rào bảo vệ da, pH, hoạt chất nồng độ an toàn) — dễ hiểu với khách phổ thông.\n"
            "3. AUTHORITATIVENESS (Thẩm quyền): Dẫn chứng nguyên lý chăm sóc da chuẩn y khoa, không phán đoán cảm tính.\n"
            "4. TRUSTWORTHINESS (Tin cậy & An toàn): Không cam kết 'khỏi 100% / vĩnh viễn / cấp tốc 1 đêm'. Luôn khuyến khích soi da / thăm khám đúng tình trạng.\n\n"
            "⚠️ TỪ CẤM DỄ BÓP REACH / TỪ CHỐI QUẢNG CÁO:\n"
            "- Tuyệt đối tránh: 'trị dứt điểm', 'cam kết 100%', 'hết sạch hoàn toàn', 'bào mòn', 'lột tẩy', body-shaming tiêu cực.\n"
            "- Thay bằng: 'hỗ trợ cải thiện rõ rệt', 'phục hồi hàng rào da', 'liệu trình cá nhân hóa'."
        ),
    },
    {
        "id": "kb_plan_monthly",
        "category": "planning",
        "title": "Prompt Chuẩn Lập Kế Hoạch Content Tuần / Tháng Đa Page",
        "tags": "planning, matrix, 40-30-20-10",
        "updated_by": "system",
        "content": (
            "Khi được yêu cầu lập kế hoạch bài viết cho 1 hoặc nhiều Page, Anti & GPT tuân thủ công thức:\n"
            "- 40% Kiến thức chuyên môn & E-E-A-T (giáo dục khách hàng, giải đáp sai lầm).\n"
            "- 25% Case Study / Feedback khách hàng thực tế (kể chuyện có bằng chứng).\n"
            "- 20% Chuyển đổi / Ưu đãi đặt lịch (PAS, giữ suất theo tuần).\n"
            "- 15% Thương hiệu / Đời thường / Bắt trend nhẹ nhàng.\n\n"
            "QUY TẮC PHÂN BỔ ĐA PAGE:\n"
            "- Mỗi Page phải đổi góc tiếp cận & biến thể Hook theo Brand Voice riêng (không copy y chang 100%).\n"
            "- Facebook: ưu tiên giá trị sâu & inbox; Threads: góc nhìn ngắn < 500kt kích thích reply; IG: Carousel trực quan + hashtag.\n"
            "- Khi đẩy kế hoạch lên bàn làm việc: dùng `hub_batch_create_posts`, đặt `next_actor='human'` nếu đã hoàn chỉnh để Sếp duyệt, hoặc `next_actor='anti'` nếu nhờ Anti tìm ảnh Eagle & tối ưu thêm."
        ),
    },
    {
        "id": "kb_voice_expert",
        "category": "voice",
        "title": "Skill Giọng Văn Chuyên Gia Gần Gũi (Master Tone)",
        "tags": "brand-voice, tone, skincare",
        "updated_by": "system",
        "content": (
            "- Xưng hô mặc định: 'Mình / Team chuyên môn' hoặc tên Tiệm với 'bạn / chị em' (trừ khi Brand Voice riêng của Page quy định khác).\n"
            "- Nhịp điệu câu: Câu ngắn 12-18 chữ, ngắt đoạn mỗi 2-3 dòng để đọc lướt tốt trên điện thoại.\n"
            "- Phong cách: Chuyên nghiệp nhưng ấm áp, đồng cảm với nỗi lo của khách, nói thẳng sự thật khoa học chứ không tâng bốc quá đà.\n"
            "- Icon: Dùng tiết chế (1-3 icon/đoạn trên FB/IG, gần như KHÔNG dùng icon sến trên Threads)."
        ),
    },
    {
        "id": "kb_sop_3party",
        "category": "sop",
        "title": "SOP Phối Hợp 3 Bên Trên Bàn Làm Việc (Người ↔ Anti ↔ GPT)",
        "tags": "sop, handoff, mcp, workflow",
        "updated_by": "system",
        "content": (
            "Nguyên tắc vận hành Bàn Làm Việc Chung:\n"
            "1. Trước khi lập kế hoạch hoặc viết bài, Anti & GPT PHẢI gọi `hub_get_workbench` + `hub_list_knowledge` để đọc trọn bộ E-E-A-T, Prompt kế hoạch, Brand Voice và Skill nền tảng mới nhất.\n"
            "2. Mọi sản phẩm tạo ra đều đẩy thẳng lên bàn (`posts`), ghi rõ `owner_agent` ('gpt' hoặc 'anti') và điền `handoff_note` tóm tắt ngắn điều vừa làm.\n"
            "3. Quy ước `next_actor` (đang tới lượt ai):\n"
            "   - `gpt`: chờ ChatGPT viết / lên kế hoạch / tạo biến thể.\n"
            "   - `anti`: chờ Antigravity kiểm tra E-E-A-T, tối ưu Hook, gắn ảnh Eagle hoặc sửa code/ops.\n"
            "   - `human`: đã sẵn sàng trên bàn để Sếp đọc kết quả, duyệt hoặc trả lại.\n"
            "   - `done`: đã đăng xong."
        ),
    },
]


def _seed_default_knowledge(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_categories (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            icon TEXT DEFAULT '📁',
            parent_id TEXT DEFAULT '',
            description TEXT DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_items (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL DEFAULT 'eeat',
            title TEXT NOT NULL,
            tags TEXT DEFAULT '',
            content TEXT DEFAULT '',
            updated_by TEXT DEFAULT 'human',
            updated_at TEXT NOT NULL
        )
        """
    )
    now = _now()
    cat_count = conn.execute("SELECT COUNT(*) FROM knowledge_categories").fetchone()[0]
    if cat_count == 0:
        for cat in DEFAULT_KNOWLEDGE_CATEGORIES:
            conn.execute(
                """
                INSERT OR IGNORE INTO knowledge_categories(id, name, icon, parent_id, description, sort_order, updated_at)
                VALUES(?,?,?,?,?,?,?)
                """,
                (cat["id"], cat["name"], cat["icon"], cat["parent_id"], cat["description"], cat["sort_order"], now),
            )
    count = conn.execute("SELECT COUNT(*) FROM knowledge_items").fetchone()[0]
    if count > 0:
        return
    for it in DEFAULT_KNOWLEDGE_ITEMS:
        conn.execute(
            """
            INSERT OR IGNORE INTO knowledge_items(id, category, title, tags, content, updated_by, updated_at)
            VALUES(?,?,?,?,?,?,?)
            """,
            (it["id"], it["category"], it["title"], it["tags"], it["content"], it["updated_by"], now),
        )


def list_knowledge_categories(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM knowledge_categories ORDER BY sort_order ASC, name ASC").fetchall()
    return [dict(r) for r in rows]


def _descendant_category_ids(root_id: str, categories: list[dict[str, Any]]) -> list[str]:
    by_parent: dict[str, list[str]] = {}
    for c in categories:
        pid = c.get("parent_id") or ""
        by_parent.setdefault(pid, []).append(c["id"])
    result, queue, seen = [], [root_id], {root_id}
    while queue:
        cur = queue.pop(0)
        result.append(cur)
        for ch in by_parent.get(cur, []):
            if ch not in seen:
                seen.add(ch)
                queue.append(ch)
    return result


def upsert_knowledge_category(
    name: str,
    icon: str = "📁",
    parent_id: str = "",
    description: str = "",
    sort_order: int = 0,
    category_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên danh mục không được để trống.")
    cid = category_id.strip() or f"cat_{int(time.time()*1000)}_{random.randint(10,99)}"
    pid = (parent_id or "").strip()
    if pid == cid:
        raise ValueError("Danh mục không thể nằm bên trong chính nó.")
    if pid:
        cats = list_knowledge_categories(db_path)
        descendants = _descendant_category_ids(cid, cats)
        if pid in descendants:
            raise ValueError("Không thể chuyển danh mục cha vào bên trong danh mục con của chính nó.")
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO knowledge_categories(id, name, icon, parent_id, description, sort_order, updated_at)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                icon=excluded.icon,
                parent_id=excluded.parent_id,
                description=excluded.description,
                sort_order=excluded.sort_order,
                updated_at=excluded.updated_at
            """,
            (cid, clean_name, (icon or "📁").strip(), pid, (description or "").strip(), int(sort_order or 0), _now()),
        )
        row = db.execute("SELECT * FROM knowledge_categories WHERE id=?", (cid,)).fetchone()
    return dict(row)


def delete_knowledge_category(category_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        target = db.execute("SELECT * FROM knowledge_categories WHERE id=?", (category_id,)).fetchone()
        if not target:
            raise KeyError(f"Không tìm thấy danh mục '{category_id}'")
        fallback_parent = target["parent_id"] or ""
        if not fallback_parent:
            other = db.execute("SELECT id FROM knowledge_categories WHERE id != ? ORDER BY sort_order ASC LIMIT 1", (category_id,)).fetchone()
            fallback_docs_cat = other["id"] if other else ""
        else:
            fallback_docs_cat = fallback_parent
        c1 = db.execute("UPDATE knowledge_categories SET parent_id=? WHERE parent_id=?", (fallback_parent, category_id)).rowcount
        c2 = db.execute("UPDATE knowledge_items SET category=? WHERE category=?", (fallback_docs_cat, category_id)).rowcount
        db.execute("DELETE FROM knowledge_categories WHERE id=?", (category_id,))
    return {"deleted": category_id, "moved_children": c1, "moved_items": c2, "moved_to": fallback_docs_cat}


def list_knowledge(category: str = "", search: str = "", include_children: bool = False, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    clauses, params = [], []
    if category:
        if include_children:
            cats = list_knowledge_categories(db_path)
            ids = _descendant_category_ids(category, cats)
            placeholders = ",".join("?" for _ in ids)
            clauses.append(f"category IN ({placeholders})")
            params.extend(ids)
        else:
            clauses.append("category = ?")
            params.append(category)
    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(title LIKE ? OR tags LIKE ? OR content LIKE ?)")
        params.extend([like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM knowledge_items {where} ORDER BY updated_at DESC", params).fetchall()
    return [dict(r) for r in rows]


def get_knowledge(knowledge_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM knowledge_items WHERE id=?", (knowledge_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy mục tri thức '{knowledge_id}'")
    return dict(row)


def upsert_knowledge(
    title: str,
    category: str = "eeat",
    content: str = "",
    tags: str = "",
    updated_by: str = "human",
    knowledge_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    cat = (category or "").strip() or "eeat"
    kid = knowledge_id.strip() or f"kb_{int(time.time()*1000)}_{random.randint(10,99)}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO knowledge_items(id, category, title, tags, content, updated_by, updated_at)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                category=excluded.category,
                title=excluded.title,
                tags=excluded.tags,
                content=excluded.content,
                updated_by=excluded.updated_by,
                updated_at=excluded.updated_at
            """,
            (kid, cat, title.strip() or "Tài liệu mới", tags.strip(), content, updated_by, _now()),
        )
        row = db.execute("SELECT * FROM knowledge_items WHERE id=?", (kid,)).fetchone()
    return dict(row)


def delete_knowledge(knowledge_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM knowledge_items WHERE id=?", (knowledge_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy mục tri thức '{knowledge_id}'")
    return {"deleted": knowledge_id}


def handoff_work(
    post_id: str,
    next_actor: str,
    handoff_note: str = "",
    owner_agent: str = "",
    status: str = "",
    title: str = "",
    caption: str = "",
    angle_note: str = "",
    notes: str = "",
    media: list[dict[str, Any]] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    if next_actor not in VALID_NEXT_ACTORS:
        raise ValueError(f"next_actor '{next_actor}' không hợp lệ. Chọn: {VALID_NEXT_ACTORS}")
    fields: dict[str, Any] = {"next_actor": next_actor, "handoff_note": handoff_note.strip()}
    if owner_agent:
        fields["owner_agent"] = owner_agent
    if status:
        fields["status"] = status
    if title:
        fields["title"] = title
    if caption:
        fields["caption"] = caption
    if angle_note:
        fields["angle_note"] = angle_note
    if notes:
        fields["notes"] = notes
    if media is not None:
        fields["media"] = media
    return update_post(post_id, fields, db_path=db_path)


def get_workbench_snapshot(actor: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """Single-call MCP snapshot for Anti or GPT: current turns, knowledge index, profiles & today brief."""
    posts = list_posts(db_path=db_path)
    profiles = list_profiles(db_path=db_path)
    knowledge = list_knowledge(db_path=db_path)
    skills = list_platform_skills(db_path=db_path)
    brief = morning_brief(db_path=db_path)

    turn_counts = {k: 0 for k in VALID_NEXT_ACTORS}
    for p in posts:
        na = p.get("next_actor") or "human"
        turn_counts[na] = turn_counts.get(na, 0) + 1

    my_turn = [p for p in posts if p.get("next_actor") == actor] if actor else []
    recent_results = sorted(posts, key=lambda x: x.get("updated_at", ""), reverse=True)[:15]
    unread_msgs = read_agent_messages(recipient=actor or "", unread_only=True, limit=20, db_path=db_path)

    return {
        "actor": actor or "all",
        "turn_counts": turn_counts,
        "my_turn_tasks": my_turn,
        "recent_results": recent_results,
        "brief_today": {
            "date": brief["date"],
            "scheduled_count": brief["scheduled_count"],
            "missing_profiles": brief["missing_profiles"],
        },
        "knowledge_categories": list_knowledge_categories(db_path=db_path),
        "knowledge_index": [
            {"id": k["id"], "category": k["category"], "title": k["title"], "tags": k["tags"], "updated_by": k["updated_by"], "updated_at": k["updated_at"]}
            for k in knowledge
        ],
        "platform_skills_index": [
            {"id": s["id"], "platform": s["platform"], "name": s["name"], "rules": s["rules"]}
            for s in skills
        ],
        "profiles": [
            {"id": pr["id"], "name": pr["name"], "brand_voice": pr["brand_voice"], "eagle_tag": pr["eagle_tag"], "channels": pr.get("channels", [])}
            for pr in profiles
        ],
        "unread_messages": unread_msgs,
    }


def get_ops_summary_stats(db_path: Path = DB_PATH) -> dict[str, int]:
    handoff_posts = list_ops_handoff_posts(db_path=db_path)
    products = list_ops_products(db_path=db_path)
    return {
        "handoff_pending": sum(1 for p in handoff_posts if (p.get("ops_status") or "pending") == "pending"),
        "handoff_running": sum(1 for p in handoff_posts if p.get("ops_status") == "running"),
        "products_waiting_it": sum(1 for pr in products if pr.get("status") == "waiting_it"),
        "products_issue": sum(1 for pr in products if pr.get("status") == "issue"),
        "products_published": sum(1 for pr in products if pr.get("status") == "published"),
    }


def morning_brief(date_str: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    target_date = date_str or dt.date.today().isoformat()
    profiles = list_profiles(db_path)
    posts = list_posts(date_str=target_date, db_path=db_path)
    covered = {p["profile_id"] for p in posts}
    missing = [{"id": pr["id"], "name": pr["name"], "eagle_tag": pr["eagle_tag"], "chrome_profile_dir": pr["chrome_profile_dir"]} for pr in profiles if pr["id"] not in covered]
    missing_channels = []
    for pr in profiles:
        p_today = [p for p in posts if p["profile_id"] == pr["id"]]
        for ch in pr.get("channels", []):
            if ch.get("active", True) is False:
                continue
            has_post = any(
                p.get("channel_id") == ch.get("id") or (not p.get("channel_id") and p["platform"] == ch["platform"])
                for p in p_today
            )
            if not has_post:
                missing_channels.append({
                    "profile_id": pr["id"],
                    "profile_name": pr["name"],
                    "channel_id": ch.get("id", ""),
                    "channel_name": ch.get("name", ""),
                    "platform": ch["platform"],
                })
    return {
        "date": target_date,
        "total_profiles": len(profiles),
        "scheduled_count": len(posts),
        "ready_to_fill": [p for p in posts if p["status"] == "approved"],
        "in_review": [p for p in posts if p["status"] in ("idea", "draft", "review")],
        "completed": [p for p in posts if p["status"] in ("filled", "posted")],
        "missing_profiles": missing,
        "missing_channels": missing_channels,
        "unread_agent_messages": len(read_agent_messages(unread_only=True, db_path=db_path)),
    }


# ---------------------------------------------------------------------------
# Multi-Agent Collaboration Bus (Antigravity <-> GPT on same Mac)
# ---------------------------------------------------------------------------

def post_agent_message(
    sender: str,
    recipient: str,
    content: str,
    topic: str = "",
    post_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute(
            "INSERT INTO agent_messages(sender, recipient, topic, post_id, content, is_read, created_at) VALUES(?,?,?,?,?,0,?)",
            (sender.strip() or "agent", recipient.strip() or "all", topic.strip(), post_id.strip(), content.strip(), _now()),
        )
        row = db.execute("SELECT * FROM agent_messages WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def read_agent_messages(
    recipient: str = "",
    unread_only: bool = False,
    mark_read: bool = False,
    limit: int = 30,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if recipient:
        clauses.append("(recipient = ? OR recipient = 'all')")
        params.append(recipient)
    if unread_only:
        clauses.append("is_read = 0")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM agent_messages {where} ORDER BY id DESC LIMIT ?", [*params, limit]).fetchall()
        msgs = [dict(r) for r in rows]
        if mark_read and msgs:
            ids = [m["id"] for m in msgs]
            db.execute(f"UPDATE agent_messages SET is_read=1 WHERE id IN ({','.join('?' * len(ids))})", ids)
    return msgs


# ---------------------------------------------------------------------------
# Real Chrome CDP Filler + macOS Clipboard/Finder Fallback
# ---------------------------------------------------------------------------

def mac_assist_fallback(caption: str, image_path: str) -> None:
    sys_name = platform.system()
    if sys_name == "Darwin":
        if caption:
            subprocess.run(["pbcopy"], input=caption.encode("utf-8"), check=False)
        if image_path and Path(image_path).exists():
            subprocess.run(["open", "-R", image_path], check=False)
    elif sys_name == "Windows":
        if caption:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard", "-Value", caption], check=False)
        if image_path and Path(image_path).exists():
            subprocess.run(["explorer", f"/select,{Path(image_path).resolve()}"], check=False)


def fill_post_in_real_chrome(
    post_id: str,
    auto_publish: bool = False,
    cdp_port: int = CDP_PORT,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Fill a queued post into the REAL macOS Google Chrome profile.
    1. Launches/focuses the exact real Chrome profile via --profile-directory.
    2. Connects over CDP (127.0.0.1:9222) if Chrome was started with remote debugging;
       otherwise falls back cleanly to opening the exact Chrome profile + copying caption to clipboard + revealing image in Finder.
    """
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy post_id='{post_id}'")
    post = dict(row)
    prof = get_profile(post["profile_id"], db_path)
    plat = post["platform"]
    spec = PLATFORMS[plat]
    target_url = prof["urls"].get(plat) or spec["composer_url"]
    image_path = post.get("image_path", "")
    caption = post.get("caption", "")
    notes: list[str] = []

    # Step 1: Ensure real Chrome profile window is open at target_url
    launch_real_chrome(prof["chrome_profile_dir"], target_url, cdp_port=cdp_port)
    time.sleep(2.5)

    # Step 2: Try attaching via CDP for hands-free human-like typing & file upload
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            ctx = browser.contexts[0]
            tab = ctx.new_page()
            tab.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(random.uniform(2.5, 4.0))
            sel = spec["selectors"]

            if "new_post_btn" in sel:
                try:
                    tab.locator(sel["new_post_btn"]).first.click(timeout=5000)
                    time.sleep(random.uniform(1.5, 2.5))
                except Exception:
                    notes.append("Form tạo bài có thể đã mở sẵn.")

            if image_path and Path(image_path).is_file():
                try:
                    tab.locator(sel["file_input"]).first.set_input_files(image_path, timeout=8000)
                    time.sleep(random.uniform(2.5, 4.5))
                except Exception as e:
                    notes.append(f"Không tự nạp ảnh ({e}); đã mở Finder để kéo thả.")
                    mac_assist_fallback("", image_path)

            if caption:
                try:
                    box = tab.locator(sel["textbox"]).first
                    box.click(timeout=8000)
                    time.sleep(random.uniform(0.4, 1.0))
                    for ch in caption:
                        tab.keyboard.type(ch, delay=random.randint(35, 90))
                except Exception as e:
                    notes.append(f"Không tự gõ caption ({e}); đã copy vào clipboard (Cmd+V).")
                    mac_assist_fallback(caption, "")

            if auto_publish:
                time.sleep(random.uniform(2.0, 3.5))
                try:
                    tab.locator(sel["publish_btn"]).first.click(timeout=8000)
                    update_post(post_id, {"status": "posted"}, db_path)
                    notes.append("Đã bấm Đăng tự động trên Chrome chính.")
                except Exception as e:
                    update_post(post_id, {"status": "filled"}, db_path)
                    notes.append(f"Không tìm thấy nút Đăng ({e}); hãy bấm tay trên Chrome.")
            else:
                update_post(post_id, {"status": "filled"}, db_path)
                notes.append("Đã điền xong vào Chrome chính (bán tự động): kiểm tra 3 giây rồi bấm Đăng.")
    except Exception as e:
        # Bulletproof fallback if Chrome wasn't started with --remote-debugging-port
        mac_assist_fallback(caption, image_path)
        update_post(post_id, {"status": "filled"}, db_path)
        notes.append(
            f"Đã mở đúng Chrome Profile '{prof['chrome_profile_dir']}'. "
            f"Chưa kết nối được CDP cổng {cdp_port} ({e}) → đã tự copy caption vào Clipboard (Cmd+V) và mở sẵn ảnh trong Finder."
        )

    return {"post_id": post_id, "profile": prof["name"], "chrome_profile_dir": prof["chrome_profile_dir"], "platform": plat, "notes": notes}


# ---------------------------------------------------------------------------
# Self-Check (Runnable on macOS & Windows)
# ---------------------------------------------------------------------------

def self_test() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_f = tmp_path / "test.sqlite"

        # 1. Chrome Local State discovery
        fake_chrome = tmp_path / "Chrome"
        fake_chrome.mkdir()
        (fake_chrome / "Local State").write_text(
            json.dumps({
                "profile": {
                    "info_cache": {
                        "Default": {"name": "Admin Main", "user_name": "admin@gmail.com"},
                        "Profile 1": {"name": "Tiệm A FB", "user_name": "tiema@gmail.com"},
                    }
                }
            }),
            encoding="utf-8",
        )
        discovered = discover_chrome_profiles(fake_chrome)
        assert len(discovered) == 2 and discovered[1]["chrome_profile_name"] == "Tiệm A FB"

        # 2. Profile + Post + Morning Brief
        upsert_profile("tiem_a", "Tiệm A", "Profile 1", "Tiệm A FB", "tiem_a", "Nhẹ nhàng", {"fb": "Spa Tiệm A"}, db_path=db_f)
        upsert_profile("tiem_b", "Tiệm B", "Profile 2", "Tiệm B FB", "tiem_b", "Hài hước", db_path=db_f)
        p = upsert_post("tiem_a", "threads", "Caption test", title="Bài sáng", scheduled_date="2026-11-21", status="approved", owner_agent="gpt", db_path=db_f)
        brief = morning_brief("2026-11-21", db_path=db_f)
        assert brief["scheduled_count"] == 1 and len(brief["ready_to_fill"]) == 1
        assert [m["id"] for m in brief["missing_profiles"]] == ["tiem_b"]

        # 3. Anti <-> GPT Agent Mailbox
        post_agent_message("gpt", "anti", "Đã viết xong caption Threads cho bài sáng, nhờ Anti kiểm tra ảnh Eagle.", topic="review", post_id=p["id"], db_path=db_f)
        inbox = read_agent_messages(recipient="anti", unread_only=True, mark_read=True, db_path=db_f)
        assert len(inbox) == 1 and inbox[0]["sender"] == "gpt"
        assert len(read_agent_messages(recipient="anti", unread_only=True, db_path=db_f)) == 0

    print("ALL SELF-TESTS PASSED.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Content Hub macOS CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("test", help="Chạy self-test")
    sub.add_parser("scan-chrome", help="Quét toàn bộ Profile thật trong Google Chrome của máy")
    sub.add_parser("brief", help="Xem báo cáo kế hoạch hôm nay")
    p_open = sub.add_parser("open-chrome", help="Mở đúng Profile Chrome thật")
    p_open.add_argument("chrome_profile_dir")
    p_open.add_argument("--url", default="https://www.facebook.com/")

    args = parser.parse_args()
    if args.cmd == "test":
        self_test()
    elif args.cmd == "scan-chrome":
        print(json.dumps(discover_chrome_profiles(), ensure_ascii=False, indent=2))
    elif args.cmd == "brief":
        print(json.dumps(morning_brief(), ensure_ascii=False, indent=2))
    elif args.cmd == "open-chrome":
        print(json.dumps(launch_real_chrome(args.chrome_profile_dir, args.url), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

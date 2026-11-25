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
        "ALTER TABLE profiles ADD COLUMN channels_json TEXT DEFAULT '[]'",
    ):
        try:
            conn.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    auth.init_auth_tables(conn)
    _seed_default_platform_skills(conn)
    _seed_default_knowledge(conn)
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
        final_accounts = {**prev_accounts, **(accounts or {})}
        final_urls = {**prev_urls, **(urls or {})} if existing else merged_urls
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
            INSERT INTO profiles(id, name, chrome_profile_dir, chrome_profile_name, eagle_tag, brand_voice, accounts_json, urls_json, channels_json, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                chrome_profile_dir=excluded.chrome_profile_dir,
                chrome_profile_name=excluded.chrome_profile_name,
                eagle_tag=excluded.eagle_tag,
                brand_voice=excluded.brand_voice,
                accounts_json=excluded.accounts_json,
                urls_json=excluded.urls_json,
                channels_json=excluded.channels_json,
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
                _now(),
            ),
        )
    return get_profile(pid, db_path)


def get_profile(profile_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy profile '{profile_id}'")
    return _hydrate_profile(row)


def delete_profile(profile_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy profile '{profile_id}'")
    return {"deleted": profile_id}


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
        file_path = resolve_eagle_file(lib_path, it)
        results.append({
            "eagle_id": it["id"],
            "name": it.get("name", ""),
            "ext": it.get("ext", ""),
            "tags": tags,
            "annotation": it.get("annotation", ""),
            "file_path": str(file_path) if file_path else "",
        })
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
    d["revisions"] = revs
    return d


def get_post(post_id: str, include_deleted: bool = False, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    if not row or (not include_deleted and (row["deleted_at"] or "")):
        raise KeyError(f"Không tìm thấy post_id='{post_id}'")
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
    get_profile(profile_id, db_path)
    if platform_name not in PLATFORMS:
        raise ValueError(f"Nền tảng '{platform_name}' chưa hỗ trợ. Chọn: {list(PLATFORMS)}")
    if status not in VALID_STATUSES:
        raise ValueError(f"Trạng thái '{status}' không hợp lệ. Chọn: {VALID_STATUSES}")
    pid = post_id or f"post_{int(time.time() * 1000)}_{random.randint(100, 999)}"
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
        prev_row = db.execute("SELECT caption, angle_note, owner_agent, revisions_json FROM posts WHERE id=?", (pid,)).fetchone() if post_id else None
        new_revs_json = _append_revision(prev_row, caption)
        revs_sql_val = new_revs_json if new_revs_json is not None else (prev_row["revisions_json"] if prev_row else "[]")
        db.execute(
            """
            INSERT INTO posts(id, profile_id, platform, channel_id, title, caption, pillar, post_format, eagle_id, image_path, media_json, scheduled_date, scheduled_time, status, owner_agent, assignee_id, notes, next_actor, handoff_note, angle_note, revisions_json, deleted_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?)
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
            (pid, profile_id, platform_name, channel_id, title, caption, pillar_val, fmt_val, eagle_id, image_path, media_json, sdate, scheduled_time, status, owner_agent, assignee_id, notes, actor_val, handoff_note, angle_note, revs_sql_val, _now()),
        )
        row = db.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    return _hydrate_post(row)


def update_post(post_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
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
        clauses.append("profile_id = ?")
        params.append(profile_id)
    where = "WHERE " + " AND ".join(clauses)
    with get_db(db_path) as db:
        cur = db.execute(f"UPDATE posts SET status='approved', updated_at=? {where}", [_now(), *params])
        count = cur.rowcount
    return {"approved_count": count, "date": date_str, "profile_id": profile_id}


def duplicate_post(post_id: str, target_platform: str = "", target_date: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """Duplicate an existing post, optionally targeting a different platform or date."""
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM posts WHERE id=? AND COALESCE(deleted_at, '') = ''", (post_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy post_id='{post_id}'")
    orig = dict(row)
    new_pid = f"post_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    plat = target_platform if target_platform in PLATFORMS else orig["platform"]
    sdate = target_date or orig["scheduled_date"]
    new_title = orig["title"]
    if not target_platform and not target_date:
        new_title = f"{orig['title']} (Bản sao)"
    elif target_platform and target_platform != orig["platform"]:
        new_title = f"[{plat.upper()}] {orig['title']}"

    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO posts(id, profile_id, platform, title, caption, pillar, post_format, eagle_id, image_path, media_json, scheduled_date, scheduled_time, status, owner_agent, assignee_id, notes, deleted_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?)
            """,
            (
                new_pid,
                orig["profile_id"],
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
                f"Sao chép từ {orig['id']}",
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
        rows = db.execute("SELECT * FROM post_comments WHERE post_id=? ORDER BY id ASC", (post_id,)).fetchall()
    return [dict(r) for r in rows]


def add_comment(post_id: str, content: str, user_id: str = "", author_name: str = "Hệ thống", db_path: Path = DB_PATH) -> dict[str, Any]:
    text = content.strip()
    if not text:
        raise ValueError("Nội dung bình luận không được rỗng.")
    with get_db(db_path) as db:
        cur = db.execute(
            "INSERT INTO post_comments(post_id, user_id, author_name, content, created_at) VALUES(?,?,?,?,?)",
            (post_id, user_id, author_name.strip() or "User", text, _now()),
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


def list_dev_tasks(status: str = "", module: str = "", task_type: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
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
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM dev_tasks {where} ORDER BY CASE priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, updated_at DESC", params).fetchall()
    return [dict(r) for r in rows]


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
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO dev_tasks(id, title, module, task_type, priority, status, assignee_id, due_date, git_link, description, test_notes, created_by, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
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
                updated_at=excluded.updated_at
            """,
            (tid, t_title, module.strip() or "Content Hub", task_type, priority, status, assignee_id, due_date, git_link, description, test_notes, created_by, _now()),
        )
        row = db.execute("SELECT * FROM dev_tasks WHERE id=?", (tid,)).fetchone()
    return dict(row)


def update_dev_task(task_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    allowed = {"title", "module", "task_type", "priority", "status", "assignee_id", "due_date", "git_link", "description", "test_notes"}
    updates = {k: v for k, v in fields.items() if k in allowed}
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
    return dict(row)


def delete_dev_task(task_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM dev_tasks WHERE id=?", (task_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dev task '{task_id}'")
    return {"deleted": task_id}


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
# Device / Chrome Profile Bindings & Live Heartbeat Tracking
# ---------------------------------------------------------------------------

def _hydrate_device(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["accounts"] = json.loads(d.pop("accounts_json", "{}") or "{}")
    except Exception:
        d["accounts"] = {}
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
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    did = device_id.strip()
    if not did:
        raise ValueError("device_id không được rỗng")
    now = _now()
    channels_changed = False
    with get_db(db_path) as db:
        existing = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
        prev_accs = json.loads(existing["accounts_json"]) if existing and existing["accounts_json"] else {}
        merged_accs = {**prev_accs, **{k: v for k, v in (accounts or {}).items() if v}}
        final_action = last_action.strip() or (existing["last_action"] if existing else "")
        final_profile = profile_id if profile_id else (existing["profile_id"] if existing else "")
        final_label = machine_label.strip() or (existing["machine_label"] if existing else did)
        db.execute(
            """
            INSERT INTO profile_bindings(device_id, profile_id, user_id, staff_name, machine_label, accounts_json, active_platform, active_url, auth_state, last_action, last_seen_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(device_id) DO UPDATE SET
                profile_id=excluded.profile_id,
                user_id=excluded.user_id,
                staff_name=excluded.staff_name,
                machine_label=excluded.machine_label,
                accounts_json=excluded.accounts_json,
                active_platform=excluded.active_platform,
                active_url=excluded.active_url,
                auth_state=excluded.auth_state,
                last_action=excluded.last_action,
                last_seen_at=excluded.last_seen_at,
                updated_at=excluded.updated_at
            """,
            (
                did,
                final_profile,
                user_id,
                staff_name,
                final_label,
                json.dumps(merged_accs, ensure_ascii=False),
                active_platform,
                active_url[:400],
                auth_state if auth_state in ("ok", "login_required", "checkpoint") else "ok",
                final_action,
                now,
                now,
            ),
        )
        # Auto-mirror detected social accounts directly into profile.accounts_json AND profile.channels_json
        if final_profile and merged_accs:
            prow = db.execute("SELECT accounts_json, channels_json FROM profiles WHERE id=?", (final_profile,)).fetchone()
            if prow:
                p_accs = json.loads(prow["accounts_json"] or "{}")
                p_accs.update(merged_accs)
                try:
                    p_channels = json.loads(prow["channels_json"] or "[]")
                    if not isinstance(p_channels, list):
                        p_channels = []
                except Exception:
                    p_channels = []
                url_map = account_urls or {}
                for plat, acc_name in (accounts or {}).items():
                    clean_name = str(acc_name or "").strip()
                    if plat not in PLATFORMS or not clean_name:
                        continue
                    det_url = str(url_map.get(plat) or "").strip()
                    # Check if exact channel (same platform + same name) already exists
                    exact = next((c for c in p_channels if c.get("platform") == plat and str(c.get("name", "")).strip().lower() == clean_name.lower()), None)
                    if exact:
                        if det_url and exact.get("url") != det_url:
                            exact["url"] = det_url
                            channels_changed = True
                    else:
                        # Replace auto-generated placeholder channel if present, otherwise append new channel
                        placeholder = next((c for c in p_channels if c.get("platform") == plat and str(c.get("name", "")).endswith(f"({plat.upper()})")), None)
                        if placeholder:
                            placeholder["name"] = clean_name
                            if det_url:
                                placeholder["url"] = det_url
                            channels_changed = True
                        else:
                            p_channels.append({
                                "id": f"ch_{plat}_ext_{int(time.time() * 1000)}_{random.randint(10, 99)}",
                                "platform": plat,
                                "name": clean_name,
                                "url": det_url or PLATFORMS[plat]["composer_url"],
                                "active": True,
                                "source": "extension",
                            })
                            channels_changed = True
                db.execute(
                    "UPDATE profiles SET accounts_json=?, channels_json=?, updated_at=? WHERE id=?",
                    (json.dumps(p_accs, ensure_ascii=False), json.dumps(p_channels, ensure_ascii=False), now, final_profile),
                )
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


def delete_device_binding(device_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM profile_bindings WHERE device_id=?", (device_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy thiết bị '{device_id}'")
    return {"deleted": device_id}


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

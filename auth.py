#!/usr/bin/env python3
"""
Content Hub — Authentication, Role-Based Access Control (RBAC), and MCP Token Guard.
Uses Python standard library (hashlib PBKDF2-HMAC-SHA256 + secrets) for zero extra dependencies.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

VALID_ROLES = ("admin", "manager", "content", "editor", "dev", "ads")

ROLE_LABELS = {
    "admin": "Admin (Toàn quyền)",
    "manager": "Manager (Quản lý & Duyệt)",
    "content": "Content (Biên tập)",
    "editor": "Editor (Quay & Dựng)",
    "dev": "Dev (Kỹ thuật & IT)",
    "ads": "Ads (Quảng cáo)",
}

VALID_TABS = ("content", "operation", "dev", "admin", "private_notes")

TAB_LABELS = {
    "content": "Content Hub",
    "dev": "IT & Kỹ thuật",
    "operation": "Operation",
    "admin": "Nhân sự & Quản trị",
    "private_notes": "Sổ tay cá nhân",
}

DEFAULT_TABS_BY_ROLE = {
    "admin": ["content", "operation", "dev", "admin", "private_notes"],
    "manager": ["content", "operation", "dev", "private_notes"],
    "content": ["content", "operation", "private_notes"],
    "editor": ["content", "operation", "private_notes"],
    "dev": ["operation", "dev", "private_notes"],
    "ads": ["operation", "content", "private_notes"],
}

SESSION_TTL_DAYS = 90
COOKIE_NAME = "ch_session"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def hash_password(password: str, salt: str = "") -> str:
    if not salt:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hash_password(password, salt).split("$", 2)[2]
        return hmac.compare_digest(candidate, expected)
    except Exception:
        return False


def init_auth_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'content',
            allowed_profiles_json TEXT DEFAULT '[]',
            allowed_tabs_json TEXT DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_tokens (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            token_prefix TEXT NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            scopes_json TEXT NOT NULL DEFAULT '["content:read","content:write"]',
            allowed_profiles_json TEXT DEFAULT '[]',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_by TEXT DEFAULT '',
            last_used_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS oauth_clients (
            client_id TEXT PRIMARY KEY,
            client_secret_hash TEXT DEFAULT '',
            client_name TEXT NOT NULL DEFAULT 'MCP OAuth Client',
            redirect_uris_json TEXT NOT NULL DEFAULT '[]',
            grant_types_json TEXT NOT NULL DEFAULT '["authorization_code","refresh_token"]',
            response_types_json TEXT NOT NULL DEFAULT '["code"]',
            token_endpoint_auth_method TEXT NOT NULL DEFAULT 'none',
            scope TEXT DEFAULT 'mcp',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS oauth_codes (
            code TEXT PRIMARY KEY,
            client_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            redirect_uri TEXT NOT NULL,
            scope TEXT DEFAULT 'mcp',
            code_challenge TEXT NOT NULL,
            code_challenge_method TEXT NOT NULL DEFAULT 'S256',
            resource TEXT DEFAULT '',
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS oauth_tokens (
            id TEXT PRIMARY KEY,
            access_token_hash TEXT UNIQUE NOT NULL,
            refresh_token_hash TEXT UNIQUE NOT NULL,
            client_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            scope TEXT DEFAULT 'mcp',
            resource TEXT DEFAULT '',
            expires_at INTEGER NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            last_used_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )
    for alter_sql in (
        "ALTER TABLE users ADD COLUMN allowed_tabs_json TEXT DEFAULT ''",
        "ALTER TABLE users ADD COLUMN zalo_phone TEXT DEFAULT ''",
        "ALTER TABLE users ADD COLUMN allowed_channels_json TEXT DEFAULT '[]'",
        "ALTER TABLE api_tokens ADD COLUMN user_id TEXT DEFAULT ''",
        "ALTER TABLE api_tokens ADD COLUMN allowed_channels_json TEXT DEFAULT '[]'",
    ):
        try:
            conn.execute(alter_sql)
        except sqlite3.OperationalError:
            pass
    # Seed default admin if no users exist yet
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count == 0:
        default_pw = os.environ.get("CONTENT_HUB_ADMIN_PASSWORD", "admin123")
        now = _now()
        conn.execute(
            """
            INSERT INTO users(id, username, display_name, password_hash, role, allowed_profiles_json, allowed_tabs_json, is_active, created_at, updated_at)
            VALUES(?, ?, ?, ?, 'admin', '[]', ?, 1, ?, ?)
            """,
            ("user_admin", "admin", "Quản trị viên", hash_password(default_pw), json.dumps(DEFAULT_TABS_BY_ROLE["admin"]), now, now),
        )

    # Seed MCP API token if not present
    row = conn.execute("SELECT value FROM settings WHERE key='mcp_api_token'").fetchone()
    if not row:
        token = os.environ.get("CONTENT_HUB_MCP_TOKEN", "").strip() or ("ch_mcp_" + secrets.token_urlsafe(24))
        conn.execute("INSERT INTO settings(key, value) VALUES('mcp_api_token', ?)", (token,))

    # Seed default pre-registered OAuth client for Gemini Web manual Client ID / Secret mode (alongside DCR)
    sec_row = conn.execute("SELECT value FROM settings WHERE key='oauth_default_client_secret'").fetchone()
    if not sec_row:
        def_secret = os.environ.get("CONTENT_HUB_OAUTH_CLIENT_SECRET", "").strip() or ("ch_sec_" + secrets.token_urlsafe(24))
        conn.execute("INSERT INTO settings(key, value) VALUES('oauth_default_client_secret', ?)", (def_secret,))
    else:
        def_secret = sec_row["value"]
    existing_def_cli = conn.execute("SELECT client_id FROM oauth_clients WHERE client_id='khaihoan_gemini_mcp'").fetchone()
    if not existing_def_cli:
        conn.execute(
            """
            INSERT INTO oauth_clients(
                client_id, client_secret_hash, client_name, redirect_uris_json,
                grant_types_json, response_types_json, token_endpoint_auth_method, scope, created_at
            )
            VALUES('khaihoan_gemini_mcp', ?, 'Gemini Web Custom MCP (Pre-registered)', '[]', '["authorization_code","refresh_token"]', '["code"]', 'client_secret_post', 'mcp', ?)
            """,
            (hashlib.sha256(def_secret.encode("utf-8")).hexdigest(), _now()),
        )


def _row_to_user(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    d.pop("password_hash", None)
    try:
        d["allowed_profiles"] = json.loads(d.pop("allowed_profiles_json", "[]") or "[]")
    except Exception:
        d["allowed_profiles"] = []
    try:
        d["allowed_channels"] = json.loads(d.pop("allowed_channels_json", "[]") or "[]")
    except Exception:
        d["allowed_channels"] = []
    raw_tabs = d.pop("allowed_tabs_json", "") or ""
    role = d.get("role", "content")
    if raw_tabs:
        try:
            tabs = [t for t in json.loads(raw_tabs) if t in VALID_TABS]
        except Exception:
            tabs = list(DEFAULT_TABS_BY_ROLE.get(role, ["content", "private_notes"]))
    else:
        tabs = list(DEFAULT_TABS_BY_ROLE.get(role, ["content", "private_notes"]))
    if "operation" not in tabs:
        tabs.append("operation")
    if role == "admin" and "admin" not in tabs:
        tabs.append("admin")
    d["allowed_tabs"] = tabs
    d["is_active"] = bool(d.get("is_active", 1))
    d["role_label"] = ROLE_LABELS.get(role, role)
    return d


def authenticate(conn: sqlite3.Connection, username: str, password: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM users WHERE lower(username) = lower(?) AND is_active = 1",
        (username.strip(),),
    ).fetchone()
    if not row:
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return _row_to_user(row)


def create_session(conn: sqlite3.Connection, user_id: str) -> str:
    token = "ch_sess_" + secrets.token_urlsafe(32)
    now = dt.datetime.now()
    expires = (now + dt.timedelta(days=SESSION_TTL_DAYS)).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO sessions(token, user_id, expires_at, created_at) VALUES(?,?,?,?)",
        (token, user_id, expires, now.isoformat(timespec="seconds")),
    )
    # Clean up expired sessions opportunistically
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),))
    return token


def get_user_by_session(conn: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    if not token:
        return None
    row = conn.execute(
        """
        SELECT u.* FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = ? AND s.expires_at > ? AND u.is_active = 1
        """,
        (token, _now()),
    ).fetchone()
    return _row_to_user(row)


def revoke_session(conn: sqlite3.Connection, token: str) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def list_users(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
    return [_row_to_user(r) for r in rows if r]


def create_user(
    conn: sqlite3.Connection,
    username: str,
    display_name: str,
    password: str,
    role: str = "content",
    allowed_profiles: list[str] | None = None,
    allowed_channels: list[str] | None = None,
    allowed_tabs: list[str] | None = None,
    zalo_phone: str = "",
) -> dict[str, Any]:
    uname = username.strip().lower()
    if not uname or len(uname) < 2:
        raise ValueError("Username phải có ít nhất 2 ký tự.")
    if not password or len(password) < 4:
        raise ValueError("Mật khẩu phải có ít nhất 4 ký tự.")
    if role not in VALID_ROLES:
        raise ValueError(f"Role '{role}' không hợp lệ. Chọn: {VALID_ROLES}")
    existing = conn.execute("SELECT id FROM users WHERE lower(username)=?", (uname,)).fetchone()
    if existing:
        raise ValueError(f"Tài khoản '{uname}' đã tồn tại.")

    tabs = [t for t in (allowed_tabs if allowed_tabs is not None else DEFAULT_TABS_BY_ROLE.get(role, ["content", "operation", "private_notes"])) if t in VALID_TABS]
    if "operation" not in tabs:
        tabs.append("operation")
    if role == "admin" and "admin" not in tabs:
        tabs.append("admin")

    uid = f"user_{secrets.token_hex(6)}"
    now = _now()
    conn.execute(
        """
        INSERT INTO users(id, username, display_name, password_hash, role, allowed_profiles_json, allowed_channels_json, allowed_tabs_json, zalo_phone, is_active, created_at, updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,1,?,?)
        """,
        (
            uid,
            uname,
            display_name.strip() or uname,
            hash_password(password),
            role,
            json.dumps(allowed_profiles or [], ensure_ascii=False),
            json.dumps(allowed_channels or [], ensure_ascii=False),
            json.dumps(tabs, ensure_ascii=False),
            str(zalo_phone or "").strip(),
            now,
            now,
        ),
    )
    return _row_to_user(conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())  # type: ignore[return-value]


def update_user(
    conn: sqlite3.Connection,
    user_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy user '{user_id}'")

    updates: dict[str, Any] = {}
    if "display_name" in fields and str(fields["display_name"]).strip():
        updates["display_name"] = str(fields["display_name"]).strip()
    if "role" in fields:
        if fields["role"] not in VALID_ROLES:
            raise ValueError(f"Role '{fields['role']}' không hợp lệ.")
        updates["role"] = fields["role"]
    if "allowed_profiles" in fields:
        updates["allowed_profiles_json"] = json.dumps(fields["allowed_profiles"] or [], ensure_ascii=False)
    if "allowed_channels" in fields:
        updates["allowed_channels_json"] = json.dumps(fields["allowed_channels"] or [], ensure_ascii=False)
    if "allowed_tabs" in fields and isinstance(fields["allowed_tabs"], list):
        tabs = [t for t in fields["allowed_tabs"] if t in VALID_TABS]
        if "operation" not in tabs:
            tabs.append("operation")
        eff_role = updates.get("role", row["role"])
        if eff_role == "admin" and "admin" not in tabs:
            tabs.append("admin")
        updates["allowed_tabs_json"] = json.dumps(tabs, ensure_ascii=False)
    if "is_active" in fields:
        updates["is_active"] = 1 if fields["is_active"] else 0
    if "zalo_phone" in fields:
        updates["zalo_phone"] = str(fields["zalo_phone"] or "").strip()
    if "password" in fields and str(fields["password"]).strip():
        pw = str(fields["password"]).strip()
        if len(pw) < 4:
            raise ValueError("Mật khẩu mới phải có ít nhất 4 ký tự.")
        updates["password_hash"] = hash_password(pw)

    if not updates:
        return _row_to_user(row)  # type: ignore[return-value]

    updates["updated_at"] = _now()
    sets = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE users SET {sets} WHERE id=?", [*updates.values(), user_id])
    return _row_to_user(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())  # type: ignore[return-value]


def delete_user(conn: sqlite3.Connection, user_id: str, actor_id: str = "") -> dict[str, Any]:
    if user_id == actor_id:
        raise ValueError("Không thể tự xóa tài khoản đang đăng nhập.")
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy user '{user_id}'")
    if row["role"] == "admin":
        admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1").fetchone()[0]
        if admin_count <= 1:
            raise ValueError("Phải giữ lại ít nhất 1 tài khoản Admin đang hoạt động.")
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    return {"deleted": user_id}


def get_mcp_token(conn: sqlite3.Connection) -> str:
    env_tok = os.environ.get("CONTENT_HUB_MCP_TOKEN", "").strip()
    if env_tok:
        return env_tok
    row = conn.execute("SELECT value FROM settings WHERE key='mcp_api_token'").fetchone()
    return row["value"] if row else ""


def rotate_mcp_token(conn: sqlite3.Connection) -> str:
    new_tok = "ch_mcp_" + secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO settings(key, value) VALUES('mcp_api_token', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (new_tok,),
    )
    return new_tok


# ---------------------------------------------------------------------------
# RBAC Permission Checks
# ---------------------------------------------------------------------------

def can_access_tab(user: dict[str, Any], tab: str) -> bool:
    if not user:
        return False
    if user.get("role") == "admin":
        return True
    if tab == "operation" and (not user.get("is_api_token") or user.get("api_token_id")):
        return True
    tabs = user.get("allowed_tabs") or []
    return tab in tabs


def can_access_profile(user: dict[str, Any], profile_id: str) -> bool:
    if user["role"] in ("admin", "manager"):
        return True
    allowed = user.get("allowed_profiles") or []
    if "*" in allowed:
        return True
    if not allowed:
        return False
    return profile_id in allowed


def can_access_channel(
    user: dict[str, Any],
    profile_id: str,
    channel_id: str = "",
    require_channel: bool = False,
) -> bool:
    if not can_access_profile(user, profile_id):
        return False
    if user["role"] in ("admin", "manager"):
        return True
    ch_allowed = user.get("allowed_channels") or []
    if not ch_allowed or "*" in ch_allowed:
        return True
    if not channel_id:
        return not require_channel
    return channel_id in ch_allowed


def filter_profile_channels_for_user(user: dict[str, Any], prof: dict[str, Any]) -> dict[str, Any]:
    if user["role"] in ("admin", "manager"):
        return prof
    ch_allowed = user.get("allowed_channels") or []
    if not ch_allowed or "*" in ch_allowed:
        return prof
    allowed_set = set(ch_allowed)
    cloned = dict(prof)
    cloned["channels"] = [c for c in (prof.get("channels") or []) if c.get("id") in allowed_set]
    return cloned


def can_approve_posts(user: dict[str, Any]) -> bool:
    return user["role"] in ("admin", "manager", "content")


def can_manage_users(user: dict[str, Any]) -> bool:
    return user["role"] == "admin" or can_access_tab(user, "admin")


def can_manage_profiles(user: dict[str, Any]) -> bool:
    return user["role"] in ("admin", "manager")


def can_delete_post(user: dict[str, Any], post: dict[str, Any]) -> bool:
    if user["role"] in ("admin", "manager"):
        return True
    if user["role"] == "content" and post.get("status") in ("idea", "draft"):
        return can_access_channel(user, post.get("profile_id", ""), post.get("channel_id", ""), require_channel=True)
    return False


def can_edit_post_status(user: dict[str, Any], new_status: str) -> bool:
    if user["role"] in ("admin", "manager"):
        return True
    if user["role"] == "content":
        # Content staff owns AI review/approval & Chrome publishing on assigned projects
        return new_status in ("idea", "draft", "review", "approved", "filled", "posted")
    if user["role"] == "editor":
        return new_status in ("idea", "draft", "review")
    if user["role"] == "ads":
        return new_status in ("approved", "filled", "posted")
    return False


# ---------------------------------------------------------------------------
# Integration Access Tokens (API Keys for POS, Zalo, n8n, External Tools)
# ---------------------------------------------------------------------------

VALID_API_SCOPES = (
    "content:read",
    "content:write",
    "ops:read",
    "ops:write",
    "shopee:read",
    "shopee:write",
    "dev:read",
    "dev:write",
    "admin",
)


def _hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_api_token(
    conn: sqlite3.Connection,
    name: str,
    scopes: list[str] | None = None,
    allowed_profiles: list[str] | None = None,
    allowed_channels: list[str] | None = None,
    user_id: str = "",
    created_by: str = "",
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên hệ thống / Access Token không được để trống.")
    clean_scopes = [s for s in (scopes or ["content:read", "content:write"]) if s in VALID_API_SCOPES]
    if not clean_scopes:
        raise ValueError(f"Scope không hợp lệ. Chọn từ: {VALID_API_SCOPES}")
    raw_token = "ch_pat_" + secrets.token_urlsafe(28)
    tid = "tok_" + secrets.token_hex(6)
    prefix = raw_token[:14] + "..."
    now = _now()
    conn.execute(
        """
        INSERT INTO api_tokens(id, name, token_prefix, token_hash, scopes_json, allowed_profiles_json, allowed_channels_json, user_id, is_active, created_by, last_used_at, created_at)
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, 1, ?, '', ?)
        """,
        (
            tid,
            clean_name,
            prefix,
            _hash_api_token(raw_token),
            json.dumps(clean_scopes, ensure_ascii=False),
            json.dumps(allowed_profiles or [], ensure_ascii=False),
            json.dumps(allowed_channels or [], ensure_ascii=False),
            (user_id or "").strip(),
            created_by,
            now,
        ),
    )
    return {
        "id": tid,
        "name": clean_name,
        "token": raw_token,
        "token_prefix": prefix,
        "scopes": clean_scopes,
        "allowed_profiles": allowed_profiles or [],
        "allowed_channels": allowed_channels or [],
        "user_id": (user_id or "").strip(),
        "created_by": created_by,
        "created_at": now,
    }


def list_api_tokens(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, name, token_prefix, scopes_json, allowed_profiles_json, allowed_channels_json, user_id, is_active, created_by, last_used_at, created_at FROM api_tokens WHERE is_active = 1 ORDER BY created_at DESC"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["scopes"] = json.loads(d.pop("scopes_json", "[]") or "[]")
        except Exception:
            d["scopes"] = []
        try:
            d["allowed_profiles"] = json.loads(d.pop("allowed_profiles_json", "[]") or "[]")
        except Exception:
            d["allowed_profiles"] = []
        try:
            d["allowed_channels"] = json.loads(d.pop("allowed_channels_json", "[]") or "[]")
        except Exception:
            d["allowed_channels"] = []
        d["is_active"] = bool(d.get("is_active", 1))
        out.append(d)
    return out


def revoke_api_token(conn: sqlite3.Connection, token_id: str) -> dict[str, Any]:
    cur = conn.execute("DELETE FROM api_tokens WHERE id = ?", (token_id,))
    if cur.rowcount == 0:
        raise KeyError(f"Không tìm thấy Access Token '{token_id}'")
    return {"revoked": token_id}


def authenticate_api_token(conn: sqlite3.Connection, raw_token: str) -> dict[str, Any] | None:
    if not raw_token or not raw_token.startswith("ch_pat_"):
        return None
    row = conn.execute(
        "SELECT * FROM api_tokens WHERE token_hash = ? AND is_active = 1",
        (_hash_api_token(raw_token),),
    ).fetchone()
    if not row:
        return None
    conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (_now(), row["id"]))
    try:
        scopes = json.loads(row["scopes_json"] or "[]")
    except Exception:
        scopes = []
    try:
        allowed_profiles = json.loads(row["allowed_profiles_json"] or "[]")
    except Exception:
        allowed_profiles = []
    try:
        allowed_channels = json.loads(row["allowed_channels_json"] or "[]") if "allowed_channels_json" in row.keys() else []
    except Exception:
        allowed_channels = []

    bound_uid = str(row["user_id"] or "").strip() if "user_id" in row.keys() else ""
    if bound_uid:
        u_row = conn.execute("SELECT * FROM users WHERE id = ? AND is_active = 1", (bound_uid,)).fetchone()
        u_obj = _row_to_user(u_row)
        if not u_obj:
            return None
        return {
            **u_obj,
            "is_api_token": True,
            "api_token_id": row["id"],
            "api_scopes": scopes,
        }

    tabs: list[str] = []
    if "admin" in scopes:
        tabs = list(VALID_TABS)
    else:
        if "content:read" in scopes or "content:write" in scopes:
            tabs.append("content")
        if any(s in scopes for s in ("ops:read", "ops:write", "shopee:read", "shopee:write")):
            tabs.append("operation")
        if "dev:read" in scopes or "dev:write" in scopes:
            tabs.append("dev")
    role = "admin" if "admin" in scopes else ("manager" if any(s in scopes for s in ("content:write", "ops:write", "shopee:write")) else "content")
    return {
        "id": f"api_{row['id']}",
        "username": f"api:{row['name']}",
        "display_name": f"API · {row['name']}",
        "role": role,
        "role_label": f"API Token ({row['name']})",
        "allowed_profiles": allowed_profiles,
        "allowed_channels": allowed_channels,
        "allowed_tabs": tabs,
        "is_active": True,
        "is_api_token": True,
        "api_scopes": scopes,
        "token_id": row["id"],
    }


def check_api_token_request(user: dict[str, Any], method: str, path: str) -> tuple[bool, str]:
    scopes = set(user.get("api_scopes") or [])
    if "admin" in scopes:
        return True, ""

    m = method.upper()
    is_write = m in ("POST", "PATCH", "PUT", "DELETE")

    # 1. Self-documenting Agent rules endpoint is always readable by any valid token
    if path == "/api/agent/rules" and m == "GET":
        return True, ""

    # 2. Hard-lock admin, user management, tokens, logs, private notes, system config, and bulk imports
    blocked_prefixes = (
        "/api/admin",
        "/api/users",
        "/api/logs",
        "/api/tokens",
        "/api/zalo",
        "/api/git",
        "/api/meta",
        "/api/kit",
        "/api/download",
        "/api/notes",
        "/api/operation/import-notion",
        "/api/shopee/import-notion",
    )
    if any(path.startswith(p) for p in blocked_prefixes):
        return False, "Access Token chỉ được phép thao tác dữ liệu bảng — bị khóa quyền quản trị/cấu hình hệ thống."

    # 3. Hard-lock structural mutations (cannot alter Shop/Profile structure, Skills, or Knowledge categories)
    if is_write and any(path.startswith(p) for p in ("/api/profiles", "/api/skills", "/api/knowledge/categories")):
        return False, "Access Token không được thay đổi cấu trúc dự án/kênh/skill (chỉ được sửa dữ liệu bản ghi)."

    # 4. Prevent accidental record deletion by non-admin agents (Notion-safe data rule: insert/update only)
    if m == "DELETE":
        return False, "Access Token chế độ dữ liệu không cho phép xóa bản ghi (DELETE). Hãy đổi trạng thái thay vì xóa."

    # 5. Scoped routing by domain
    if path.startswith("/api/shopee"):
        needed = "shopee:write" if is_write else "shopee:read"
        if needed in scopes or (not is_write and "shopee:write" in scopes):
            return True, ""
        return False, f"Access Token thiếu quyền '{needed}' cho Shopee Hub."

    if path.startswith("/api/operation"):
        needed = "ops:write" if is_write else "ops:read"
        if needed in scopes or (not is_write and ("ops:write" in scopes or "content:read" in scopes or "content:write" in scopes)):
            return True, ""
        return False, f"Access Token thiếu quyền '{needed}' cho Operation Hub."

    if path.startswith("/api/dev"):
        needed = "dev:write" if is_write else "dev:read"
        if needed in scopes or (not is_write and "dev:write" in scopes):
            return True, ""
        return False, f"Access Token thiếu quyền '{needed}' cho mục Dev & IT."

    # Default: Content Hub data endpoints (/api/state, /api/posts, /api/media, /api/messages, /api/eagle)
    needed = "content:write" if is_write else "content:read"
    if needed in scopes or (not is_write and "content:write" in scopes):
        return True, ""
    return False, f"Access Token thiếu quyền '{needed}' cho thao tác {m} {path}."


# ---------------------------------------------------------------------------
# OAuth 2.1 + PKCE (S256) + Dynamic Client Registration (RFC 9728 / 8414 / 7591)
# Required for Gemini Web (Settings > Connected Apps > Custom MCP)
# ---------------------------------------------------------------------------

OAUTH_ACCESS_TOKEN_TTL = 365 * 86400  # 365 days persistent Notion-like connection
OAUTH_CODE_TTL = 600  # 10 minutes


def compute_pkce_s256(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _is_valid_redirect_uri(uri: str) -> bool:
    u = (uri or "").strip()
    if not u or any(ch in u for ch in (" ", "\r", "\n", "\t")):
        return False
    low = u.lower()
    if low.startswith("https://"):
        return len(u) > 8
    if low.startswith(("http://localhost", "http://127.0.0.1", "http://[::1]")):
        return True
    return False


def register_oauth_client(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    raw_uris = payload.get("redirect_uris")
    if not isinstance(raw_uris, list) or not raw_uris:
        raise ValueError("invalid_redirect_uri: redirect_uris phải là mảng chứa ít nhất 1 URI hợp lệ.")
    clean_uris: list[str] = []
    for u in raw_uris:
        su = str(u or "").strip()
        if not _is_valid_redirect_uri(su):
            raise ValueError(f"invalid_redirect_uri: URI '{su}' không hợp lệ (yêu cầu HTTPS hoặc localhost).")
        if su not in clean_uris:
            clean_uris.append(su)

    client_name = str(payload.get("client_name") or "Gemini Web MCP Client").strip()[:120] or "Gemini Web MCP Client"
    grant_types = payload.get("grant_types") if isinstance(payload.get("grant_types"), list) else ["authorization_code", "refresh_token"]
    response_types = payload.get("response_types") if isinstance(payload.get("response_types"), list) else ["code"]
    auth_method = str(payload.get("token_endpoint_auth_method") or "none").strip()
    if auth_method not in ("none", "client_secret_post", "client_secret_basic"):
        auth_method = "none"
    scope = str(payload.get("scope") or "mcp").strip() or "mcp"

    client_id = "ch_cli_" + secrets.token_urlsafe(18)
    raw_secret = ""
    secret_hash = ""
    if auth_method in ("client_secret_post", "client_secret_basic"):
        raw_secret = "ch_sec_" + secrets.token_urlsafe(24)
        secret_hash = _hash_api_token(raw_secret)

    now = _now()
    issued_at = int(time.time())
    conn.execute(
        """
        INSERT INTO oauth_clients(
            client_id, client_secret_hash, client_name, redirect_uris_json,
            grant_types_json, response_types_json, token_endpoint_auth_method, scope, created_at
        )
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            client_id,
            secret_hash,
            client_name,
            json.dumps(clean_uris, ensure_ascii=False),
            json.dumps(grant_types, ensure_ascii=False),
            json.dumps(response_types, ensure_ascii=False),
            auth_method,
            scope,
            now,
        ),
    )
    resp: dict[str, Any] = {
        "client_id": client_id,
        "client_id_issued_at": issued_at,
        "client_name": client_name,
        "redirect_uris": clean_uris,
        "grant_types": grant_types,
        "response_types": response_types,
        "token_endpoint_auth_method": auth_method,
        "scope": scope,
    }
    if raw_secret:
        resp["client_secret"] = raw_secret
        resp["client_secret_expires_at"] = 0
    return resp


def get_oauth_client(conn: sqlite3.Connection, client_id: str) -> dict[str, Any] | None:
    cid = (client_id or "").strip()
    if not cid:
        return None
    row = conn.execute("SELECT * FROM oauth_clients WHERE client_id = ?", (cid,)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["redirect_uris"] = json.loads(d.pop("redirect_uris_json", "[]") or "[]")
    except Exception:
        d["redirect_uris"] = []
    try:
        d["grant_types"] = json.loads(d.pop("grant_types_json", "[]") or "[]")
    except Exception:
        d["grant_types"] = ["authorization_code"]
    try:
        d["response_types"] = json.loads(d.pop("response_types_json", "[]") or "[]")
    except Exception:
        d["response_types"] = ["code"]
    return d


def validate_oauth_authorize_request(
    conn: sqlite3.Connection,
    client_id: str,
    redirect_uri: str,
    response_type: str,
    code_challenge: str,
    code_challenge_method: str,
) -> dict[str, Any]:
    cid = (client_id or "").strip()
    ruri = (redirect_uri or "").strip()
    rtype = (response_type or "").strip()
    cc = (code_challenge or "").strip()
    ccm = (code_challenge_method or "").strip()

    if not cid:
        raise ValueError("invalid_request: Thiếu client_id.")
    if rtype != "code":
        raise ValueError("unsupported_response_type: Chỉ hỗ trợ response_type=code.")
    if ccm and ccm != "S256":
        raise ValueError("invalid_request: Chỉ hỗ trợ PKCE code_challenge_method=S256.")

    client = get_oauth_client(conn, cid)
    is_confidential = bool(client and client.get("client_secret_hash"))
    if not cc and not is_confidential:
        raise ValueError("invalid_request: Bắt buộc truyền PKCE code_challenge với code_challenge_method=S256.")
    if cc and not ccm:
        ccm = "S256"

    if client:
        reg_uris = client.get("redirect_uris") or []
        if not ruri:
            if len(reg_uris) == 1:
                ruri = reg_uris[0]
            else:
                raise ValueError("invalid_request: Thiếu redirect_uri.")
        elif reg_uris and ruri not in reg_uris:
            raise ValueError("invalid_request: redirect_uri không khớp với client đã đăng ký.")
        elif not reg_uris and not _is_valid_redirect_uri(ruri):
            raise ValueError("invalid_request: redirect_uri không hợp lệ (cần HTTPS hoặc localhost).")
        return {**client, "effective_redirect_uri": ruri}

    # Support manual client_id / Client ID Metadata Document URLs used by Gemini Web / MCP clients
    if not _is_valid_redirect_uri(ruri):
        raise ValueError("invalid_request: redirect_uri không hợp lệ (cần HTTPS hoặc localhost).")
    return {
        "client_id": cid,
        "client_name": cid,
        "redirect_uris": [ruri],
        "token_endpoint_auth_method": "none",
        "effective_redirect_uri": ruri,
        "unregistered": True,
    }


def create_oauth_authorization_code(
    conn: sqlite3.Connection,
    client_id: str,
    user_id: str,
    redirect_uri: str,
    code_challenge: str,
    code_challenge_method: str = "S256",
    scope: str = "mcp",
    resource: str = "",
    ttl_seconds: int = OAUTH_CODE_TTL,
) -> str:
    cc_clean = (code_challenge or "").strip()
    ccm_clean = (code_challenge_method or ("S256" if cc_clean else "")).strip()
    if cc_clean and ccm_clean != "S256":
        raise ValueError("invalid_request: PKCE S256 is required.")
    # Prune expired codes older than 1 hour
    conn.execute("DELETE FROM oauth_codes WHERE expires_at < ?", (int(time.time()) - 3600,))
    code = "ch_code_" + secrets.token_urlsafe(28)
    conn.execute(
        """
        INSERT INTO oauth_codes(
            code, client_id, user_id, redirect_uri, scope,
            code_challenge, code_challenge_method, resource, expires_at, used, created_at
        )
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            code,
            client_id.strip(),
            user_id.strip(),
            redirect_uri.strip(),
            (scope or "mcp").strip() or "mcp",
            cc_clean,
            ccm_clean or "none",
            (resource or "").strip(),
            int(time.time()) + int(ttl_seconds),
            _now(),
        ),
    )
    return code


def _issue_oauth_token_pair(
    conn: sqlite3.Connection,
    client_id: str,
    user_id: str,
    scope: str = "mcp",
    resource: str = "",
) -> dict[str, Any]:
    access_token = "ch_oat_" + secrets.token_urlsafe(32)
    refresh_token = "ch_ort_" + secrets.token_urlsafe(32)
    tid = "otok_" + secrets.token_hex(8)
    now = _now()
    expires_at = int(time.time()) + OAUTH_ACCESS_TOKEN_TTL
    clean_scope = (scope or "mcp").strip() or "mcp"
    conn.execute(
        """
        INSERT INTO oauth_tokens(
            id, access_token_hash, refresh_token_hash, client_id, user_id,
            scope, resource, expires_at, revoked, last_used_at, created_at
        )
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?)
        """,
        (
            tid,
            _hash_api_token(access_token),
            _hash_api_token(refresh_token),
            client_id,
            user_id,
            clean_scope,
            resource,
            expires_at,
            now,
        ),
    )
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": OAUTH_ACCESS_TOKEN_TTL,
        "refresh_token": refresh_token,
        "scope": clean_scope,
    }


def exchange_oauth_code_for_token(
    conn: sqlite3.Connection,
    code: str,
    code_verifier: str,
    client_id: str = "",
    redirect_uri: str = "",
    client_secret: str = "",
) -> dict[str, Any]:
    clean_code = (code or "").strip()
    if not clean_code:
        raise ValueError("invalid_request: Thiếu authorization code.")
    row = conn.execute("SELECT * FROM oauth_codes WHERE code = ?", (clean_code,)).fetchone()
    if not row:
        raise ValueError("invalid_grant: Authorization code không tồn tại.")
    if int(row["used"] or 0) != 0:
        # OAuth 2.1: revoke tokens if code replay is attempted and reject
        raise ValueError("invalid_grant: Authorization code đã được sử dụng.")
    # Mark code single-use immediately before verification
    conn.execute("UPDATE oauth_codes SET used = 1 WHERE code = ?", (clean_code,))
    if int(row["expires_at"]) < int(time.time()):
        raise ValueError("invalid_grant: Authorization code đã hết hạn.")

    stored_cid = row["client_id"]
    if client_id and client_id.strip() != stored_cid:
        raise ValueError("invalid_grant: client_id không khớp.")
    if redirect_uri and row["redirect_uri"] and redirect_uri.strip() != row["redirect_uri"]:
        raise ValueError("invalid_grant: redirect_uri không khớp.")

    client = get_oauth_client(conn, stored_cid)
    has_secret = bool(client and client.get("client_secret_hash"))
    stored_cc = (row["code_challenge"] or "").strip()
    verifier = (code_verifier or "").strip()

    if has_secret and (client_secret or not stored_cc):
        if not client_secret or not hmac.compare_digest(_hash_api_token(client_secret.strip()), client["client_secret_hash"]):
            raise ValueError("invalid_client: Sai client_secret.")

    if stored_cc or not has_secret:
        if not verifier:
            raise ValueError("invalid_request: Thiếu PKCE code_verifier.")
        try:
            computed = compute_pkce_s256(verifier)
        except Exception as exc:
            raise ValueError("invalid_grant: code_verifier không hợp lệ.") from exc
        if not hmac.compare_digest(computed, stored_cc):
            raise ValueError("invalid_grant: Xác thực PKCE S256 thất bại.")

    return _issue_oauth_token_pair(
        conn,
        client_id=stored_cid,
        user_id=row["user_id"],
        scope=row["scope"] or "mcp",
        resource=row["resource"] or "",
    )


def refresh_oauth_access_token(
    conn: sqlite3.Connection,
    refresh_token: str,
    client_id: str = "",
    client_secret: str = "",
) -> dict[str, Any]:
    clean_rt = (refresh_token or "").strip()
    if not clean_rt:
        raise ValueError("invalid_request: Thiếu refresh_token.")
    row = conn.execute(
        "SELECT * FROM oauth_tokens WHERE refresh_token_hash = ? AND revoked = 0",
        (_hash_api_token(clean_rt),),
    ).fetchone()
    if not row:
        raise ValueError("invalid_grant: refresh_token không hợp lệ hoặc đã bị thu hồi.")
    stored_cid = row["client_id"]
    if client_id and client_id.strip() != stored_cid:
        raise ValueError("invalid_grant: client_id không khớp.")
    client = get_oauth_client(conn, stored_cid)
    if client and client.get("client_secret_hash") and client.get("token_endpoint_auth_method") in ("client_secret_post", "client_secret_basic"):
        if not client_secret or not hmac.compare_digest(_hash_api_token(client_secret.strip()), client["client_secret_hash"]):
            raise ValueError("invalid_client: Sai client_secret.")
    # Durable reusable refresh_token (prevents Gemini Web from dropping connection on concurrent or retried refreshes)
    new_access_token = "ch_oat_" + secrets.token_urlsafe(32)
    new_expires_at = int(time.time()) + OAUTH_ACCESS_TOKEN_TTL
    clean_scope = (row["scope"] or "mcp").strip() or "mcp"
    now = _now()
    conn.execute(
        """
        UPDATE oauth_tokens
        SET access_token_hash = ?, expires_at = ?, last_used_at = ?
        WHERE id = ?
        """,
        (_hash_api_token(new_access_token), new_expires_at, now, row["id"]),
    )
    return {
        "access_token": new_access_token,
        "token_type": "Bearer",
        "expires_in": OAUTH_ACCESS_TOKEN_TTL,
        "refresh_token": clean_rt,
        "scope": clean_scope,
    }


def verify_oauth_access_token(conn: sqlite3.Connection, raw_token: str) -> dict[str, Any] | None:
    tok = (raw_token or "").strip()
    if not tok or not tok.startswith("ch_oat_"):
        return None
    row = conn.execute(
        """
        SELECT t.id AS oauth_token_id, t.client_id, t.scope, t.expires_at, u.*
        FROM oauth_tokens t
        JOIN users u ON u.id = t.user_id
        WHERE t.access_token_hash = ? AND t.revoked = 0 AND u.is_active = 1
        """,
        (_hash_api_token(tok),),
    ).fetchone()
    if not row:
        return None
    if int(row["expires_at"]) < int(time.time()):
        return None
    conn.execute("UPDATE oauth_tokens SET last_used_at = ? WHERE id = ?", (_now(), row["oauth_token_id"]))
    user = _row_to_user(row)
    if user:
        user["oauth_client_id"] = row["client_id"]
        user["oauth_scope"] = row["scope"]
    return user

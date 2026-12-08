#!/usr/bin/env python3
"""
Content Hub — Authentication, Role-Based Access Control (RBAC), and MCP Token Guard.
Uses Python standard library (hashlib PBKDF2-HMAC-SHA256 + secrets) for zero extra dependencies.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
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
    "operation": "Phối hợp & Lên sàn",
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

SESSION_TTL_DAYS = 14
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
        """
    )
    for alter_sql in (
        "ALTER TABLE users ADD COLUMN allowed_tabs_json TEXT DEFAULT ''",
        "ALTER TABLE users ADD COLUMN zalo_phone TEXT DEFAULT ''",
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


def _row_to_user(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    d.pop("password_hash", None)
    try:
        d["allowed_profiles"] = json.loads(d.pop("allowed_profiles_json", "[]") or "[]")
    except Exception:
        d["allowed_profiles"] = []
    raw_tabs = d.pop("allowed_tabs_json", "") or ""
    role = d.get("role", "content")
    if raw_tabs:
        try:
            tabs = [t for t in json.loads(raw_tabs) if t in VALID_TABS]
        except Exception:
            tabs = list(DEFAULT_TABS_BY_ROLE.get(role, ["content", "private_notes"]))
    else:
        tabs = list(DEFAULT_TABS_BY_ROLE.get(role, ["content", "private_notes"]))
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

    tabs = [t for t in (allowed_tabs if allowed_tabs is not None else DEFAULT_TABS_BY_ROLE.get(role, ["content", "private_notes"])) if t in VALID_TABS]
    if role == "admin" and "admin" not in tabs:
        tabs.append("admin")

    uid = f"user_{secrets.token_hex(6)}"
    now = _now()
    conn.execute(
        """
        INSERT INTO users(id, username, display_name, password_hash, role, allowed_profiles_json, allowed_tabs_json, zalo_phone, is_active, created_at, updated_at)
        VALUES(?,?,?,?,?,?,?,?,1,?,?)
        """,
        (
            uid,
            uname,
            display_name.strip() or uname,
            hash_password(password),
            role,
            json.dumps(allowed_profiles or [], ensure_ascii=False),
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
    if "allowed_tabs" in fields and isinstance(fields["allowed_tabs"], list):
        tabs = [t for t in fields["allowed_tabs"] if t in VALID_TABS]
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
    tabs = user.get("allowed_tabs") or []
    return tab in tabs


def can_access_profile(user: dict[str, Any], profile_id: str) -> bool:
    if user["role"] in ("admin", "manager"):
        return True
    allowed = user.get("allowed_profiles") or []
    if not allowed:
        return True  # Empty list = access all shops
    return profile_id in allowed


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
        return can_access_profile(user, post.get("profile_id", ""))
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

VALID_API_SCOPES = ("content:read", "content:write", "dev:read", "dev:write", "admin")


def _hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_api_token(
    conn: sqlite3.Connection,
    name: str,
    scopes: list[str] | None = None,
    allowed_profiles: list[str] | None = None,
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
        INSERT INTO api_tokens(id, name, token_prefix, token_hash, scopes_json, allowed_profiles_json, is_active, created_by, last_used_at, created_at)
        VALUES(?, ?, ?, ?, ?, ?, 1, ?, '', ?)
        """,
        (
            tid,
            clean_name,
            prefix,
            _hash_api_token(raw_token),
            json.dumps(clean_scopes, ensure_ascii=False),
            json.dumps(allowed_profiles or [], ensure_ascii=False),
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
        "created_by": created_by,
        "created_at": now,
    }


def list_api_tokens(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, name, token_prefix, scopes_json, allowed_profiles_json, is_active, created_by, last_used_at, created_at FROM api_tokens WHERE is_active = 1 ORDER BY created_at DESC"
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
    tabs: list[str] = []
    if "admin" in scopes:
        tabs = list(VALID_TABS)
    else:
        if "content:read" in scopes or "content:write" in scopes:
            tabs.append("content")
            tabs.append("operation")
        if "dev:read" in scopes or "dev:write" in scopes:
            tabs.append("dev")
            if "operation" not in tabs:
                tabs.append("operation")
    role = "admin" if "admin" in scopes else ("manager" if "content:write" in scopes else "content")
    return {
        "id": f"api_{row['id']}",
        "username": f"api:{row['name']}",
        "display_name": f"API · {row['name']}",
        "role": role,
        "role_label": f"API Token ({row['name']})",
        "allowed_profiles": allowed_profiles,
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
    is_write = method.upper() in ("POST", "PATCH", "PUT", "DELETE")
    if path.startswith("/api/admin") or path.startswith("/api/users") or path.startswith("/api/logs"):
        return False, "Access Token không có quyền 'admin' để truy cập quản trị."
    if path.startswith("/api/notes"):
        return False, "Access Token không được phép truy cập Ghi chú cá nhân."
    if path.startswith("/api/dev"):
        needed = "dev:write" if is_write else "dev:read"
        if needed in scopes or (not is_write and "dev:write" in scopes):
            return True, ""
        return False, f"Access Token thiếu quyền '{needed}' cho mục Dev & IT."
    # Default: Content Hub endpoints (/api/state, /api/posts, /api/profiles, /api/media, /api/messages, /api/eagle)
    needed = "content:write" if is_write else "content:read"
    if needed in scopes or (not is_write and "content:write" in scopes):
        return True, ""
    return False, f"Access Token thiếu quyền '{needed}' cho thao tác {method.upper()} {path}."

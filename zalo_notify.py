#!/usr/bin/env python3
"""
Content Hub — Zalo Staff Notification Module (zalo_notify.py).
Cấu hình 1 file duy nhất để bắn thông báo về SĐT Zalo của nhân viên khi:
  - Có nhắc tên (@username / @Tên) hoặc comment mới trên bài viết
  - Được giao bài viết / Task Dev / Sản phẩm Operation mới

Hỗ trợ trực tiếp Zalo Gateway của Khải Hoàn (POST JSON {phone, message, account_id})
hoặc bất kỳ Webhook Zalo / n8n / Telegram Bridge nào.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from typing import Any

SETTINGS_KEY = "zalo_notify_config"

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "gateway_url": os.environ.get("ZALO_GATEWAY_URL", "http://127.0.0.1:3000/api/send-message"),
    "api_key": os.environ.get("ZALO_GATEWAY_API_KEY", ""),
    "account_id": os.environ.get("ZALO_GATEWAY_ACCOUNT_ID", ""),
    "default_admin_phone": os.environ.get("ZALO_ADMIN_PHONE", ""),
    "hub_base_url": os.environ.get("CONTENT_HUB_PUBLIC_URL", "http://127.0.0.1:8896"),
}


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D+", "", str(phone or ""))
    if digits.startswith("84") and len(digits) >= 10:
        digits = "0" + digits[2:]
    return digits


def get_config(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
    cfg = dict(DEFAULT_CONFIG)
    if row and row["value"]:
        try:
            saved = json.loads(row["value"])
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    cfg["enabled"] = bool(cfg.get("enabled", False))
    return cfg


def save_config(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, Any]:
    cfg = get_config(conn)
    for k in ("enabled", "gateway_url", "api_key", "account_id", "default_admin_phone", "hub_base_url"):
        if k in updates:
            if k == "enabled":
                cfg[k] = bool(updates[k])
            elif k == "default_admin_phone":
                cfg[k] = normalize_phone(updates[k])
            else:
                cfg[k] = str(updates[k] or "").strip()
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (SETTINGS_KEY, json.dumps(cfg, ensure_ascii=False)),
    )
    return cfg


def send_zalo_message(phone: str, message: str, config: dict[str, Any]) -> dict[str, Any]:
    clean_phone = normalize_phone(phone)
    if not clean_phone:
        return {"ok": False, "error": "Số điện thoại Zalo trống hoặc không hợp lệ."}
    url = (config.get("gateway_url") or "").strip()
    if not url:
        return {"ok": False, "error": "Chưa cấu hình Zalo Gateway URL."}

    payload: dict[str, Any] = {
        "phone": clean_phone,
        "to": clean_phone,
        "message": message,
        "text": message,
    }
    if config.get("account_id"):
        payload["account_id"] = config["account_id"]

    headers = {"Content-Type": "application/json", "User-Agent": "KhaiHoan-ContentHub-Notify/1.0"}
    api_key = (config.get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
        headers["X-API-Key"] = api_key

    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return {"ok": True, "status": resp.status, "phone": clean_phone, "response": body[:200]}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "phone": clean_phone, "error": e.read().decode("utf-8", errors="replace")[:200]}
    except Exception as exc:
        return {"ok": False, "phone": clean_phone, "error": str(exc)}


def dispatch_zalo_async(phones: list[str], message: str, config: dict[str, Any]) -> None:
    if not config.get("enabled"):
        return
    unique_phones = sorted({normalize_phone(p) for p in phones if normalize_phone(p)})
    if not unique_phones:
        return

    def _worker():
        for ph in unique_phones:
            send_zalo_message(ph, message, config)

    threading.Thread(target=_worker, daemon=True).start()


def find_mentioned_users(conn: sqlite3.Connection, text: str) -> list[dict[str, Any]]:
    if not text or "@" not in text:
        return []
    mentions = {m.lower() for m in re.findall(r"@([a-zA-Z0-9_.-]+)", text)}
    if not mentions:
        return []
    rows = conn.execute("SELECT id, username, display_name, zalo_phone FROM users WHERE is_active = 1").fetchall()
    matched = []
    for r in rows:
        uname = (r["username"] or "").lower()
        dname = (r["display_name"] or "").lower().replace(" ", "")
        if uname in mentions or dname in mentions:
            matched.append(dict(r))
    return matched


def notify_on_comment(
    conn: sqlite3.Connection,
    actor_id: str,
    actor_name: str,
    post: dict[str, Any],
    comment_text: str,
) -> list[str]:
    cfg = get_config(conn)
    if not cfg.get("enabled"):
        return []

    target_phones: set[str] = set()
    mentioned = find_mentioned_users(conn, comment_text)
    for u in mentioned:
        if u["id"] != actor_id and u.get("zalo_phone"):
            target_phones.add(u["zalo_phone"])

    # Also notify post assignee if different from actor
    assignee_id = post.get("assignee_id") or ""
    if assignee_id and assignee_id != actor_id:
        row = conn.execute("SELECT zalo_phone FROM users WHERE id = ? AND is_active = 1", (assignee_id,)).fetchone()
        if row and row["zalo_phone"]:
            target_phones.add(row["zalo_phone"])

    if not target_phones and cfg.get("default_admin_phone"):
        target_phones.add(cfg["default_admin_phone"])

    if not target_phones:
        return []

    title = post.get("title") or post.get("id") or "Bài viết"
    hub_url = (cfg.get("hub_base_url") or "http://127.0.0.1:8896").rstrip("/")
    msg = (
        f"💬 [Content Hub] {actor_name} vừa bình luận / nhắc tên bạn\n"
        f"• Bài viết: {title}\n"
        f"• Nội dung: {comment_text[:180]}\n"
        f"👉 Vào xem ngay: {hub_url}"
    )
    phones_list = sorted(target_phones)
    dispatch_zalo_async(phones_list, msg, cfg)
    return phones_list


def notify_on_assignment(
    conn: sqlite3.Connection,
    actor_id: str,
    actor_name: str,
    assignee_id: str,
    item_title: str,
    kind_label: str = "Công việc mới",
) -> list[str]:
    cfg = get_config(conn)
    if not cfg.get("enabled") or not assignee_id or assignee_id == actor_id:
        return []
    row = conn.execute("SELECT zalo_phone, display_name FROM users WHERE id = ? AND is_active = 1", (assignee_id,)).fetchone()
    if not row or not row["zalo_phone"]:
        return []
    hub_url = (cfg.get("hub_base_url") or "http://127.0.0.1:8896").rstrip("/")
    msg = (
        f"🔔 [Content Hub] {actor_name} vừa giao {kind_label} cho bạn\n"
        f"• Mục: {item_title}\n"
        f"👉 Mở Hub xem chi tiết: {hub_url}"
    )
    dispatch_zalo_async([row["zalo_phone"]], msg, cfg)
    return [row["zalo_phone"]]

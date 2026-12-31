#!/usr/bin/env python3
"""
Content Hub macOS — Unified MCP Gateway (Anti + GPT), Realtime SSE, and Notion-like Local Web Dashboard.
- MCP Streamable HTTP: http://127.0.0.1:8896/mcp
- Notion-like Board UI: http://127.0.0.1:8896/
- Realtime Event Stream (SSE): http://127.0.0.1:8896/api/events
- REST API for UI / SidePanel / GPT Actions: http://127.0.0.1:8896/api/*
"""

from __future__ import annotations

import asyncio
import base64
import contextvars
import hmac
import html
import io
import json
import os
import re
import socket
import sqlite3
import time
import urllib.parse
import zipfile
import zlib
from pathlib import Path
from typing import Any, AsyncGenerator
import uvicorn
from mcp import types
from mcp.server import Server
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

_CURRENT_MCP_USER: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("current_mcp_user", default=None)


def _resolve_user_channel(user: dict[str, Any] | None, profile_id: str, channel_id: str = "") -> str:
    """Validate channel access for restricted users; auto-pick single allowed channel if channel_id is omitted."""
    cid = str(channel_id or "").strip()
    if not user or user.get("role") in ("admin", "manager"):
        return cid
    if not auth.can_access_profile(user, profile_id):
        raise PermissionError("Bạn không được phân quyền truy cập Dự án này.")
    ch_allowed = user.get("allowed_channels") or []
    if not ch_allowed or "*" in ch_allowed:
        return cid
    if cid:
        if not auth.can_access_channel(user, profile_id, cid, require_channel=True):
            raise PermissionError("Bạn không được phân quyền thao tác trên Page / Kênh này.")
        return cid
    prof = hub.get_profile(profile_id)
    allowed_chs = [c for c in (prof.get("channels") or []) if c.get("active", True) and c.get("id") in set(ch_allowed)]
    if len(allowed_chs) == 1:
        return str(allowed_chs[0]["id"])
    if not allowed_chs:
        raise PermissionError("Tài khoản chưa được phân Page / Kênh nào trong Dự án này.")
    raise PermissionError("Vui lòng chọn đúng Page / Kênh được phân công trước khi tạo bài.")


def _load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from .env without overriding already-set env vars."""
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


_load_dotenv(Path(__file__).resolve().parent / ".env")

import auth
import fb_inbox
import gemini_project_bridge
import hub
import it_workspace
import media
import ops_notion_bridge
import shopee_hub
import zalo_notify

HOST = os.environ.get("CONTENT_HUB_HOST", "0.0.0.0")
PORT = int(os.environ.get("CONTENT_HUB_PORT", "8896"))
DASHBOARD_HTML = Path(__file__).resolve().parent / "dashboard.html"
AUTH_REQUIRED = os.environ.get("CONTENT_HUB_AUTH_REQUIRED", "1") != "0"
MCP_REQUIRE_LOCAL_TOKEN = os.environ.get("CONTENT_HUB_MCP_REQUIRE_LOCAL_TOKEN", "0") == "1"

# Global SSE subscriber set for zero-reload realtime updates to Dashboard & SidePanel
_SSE_CLIENTS: set[asyncio.Queue[str]] = set()
_MAIN_EVENT_LOOP: asyncio.AbstractEventLoop | None = None
AUTO_SCHEDULER_ENABLED = os.environ.get("CONTENT_HUB_AUTO_SCHEDULER", "1") != "0"
AUTO_SCHEDULER_INTERVAL_SEC = max(15, int(os.environ.get("CONTENT_HUB_SCHEDULER_INTERVAL_SEC", "60")))
_AUTO_SCHEDULER_TASK: asyncio.Task[Any] | None = None
_AUTO_SCHEDULER_LOCK = asyncio.Lock()
_SCHEDULER_RUNTIME: dict[str, Any] = {
    "enabled": AUTO_SCHEDULER_ENABLED,
    "interval_sec": AUTO_SCHEDULER_INTERVAL_SEC,
    "running": False,
    "last_tick_at": "",
    "ticks_count": 0,
    "published_count": 0,
    "failed_count": 0,
    "last_summary": {},
}


def _push_sse_threadsafe(event_type: str, data: dict[str, Any] | None = None) -> None:
    payload = json.dumps({"type": event_type, "data": data or {}, "ts": hub._now()}, ensure_ascii=False)
    msg = f"event: {event_type}\ndata: {payload}\n\n"

    def _deliver() -> None:
        dead = set()
        for q in list(_SSE_CLIENTS):
            try:
                q.put_nowait(msg)
            except Exception:
                dead.add(q)
        if dead:
            _SSE_CLIENTS.difference_update(dead)

    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None

    if running_loop is not None:
        _deliver()
    elif _MAIN_EVENT_LOOP is not None and _MAIN_EVENT_LOOP.is_running():
        _MAIN_EVENT_LOOP.call_soon_threadsafe(_deliver)
    else:
        _deliver()


hub.register_notification_hook(lambda notif: _push_sse_threadsafe("notification_created", notif))
hub.set_ext_command_wakeup_hook(
    lambda cmd: _push_sse_threadsafe(
        "ext_command_queued",
        {
            "id": cmd.get("id", ""),
            "device_id": cmd.get("device_id", ""),
            "profile_id": cmd.get("profile_id", ""),
            "action": cmd.get("action", ""),
        },
    )
)


async def broadcast_event(event_type: str, data: dict[str, Any] | None = None) -> None:
    _push_sse_threadsafe(event_type, data)


# ---------------------------------------------------------------------------
# Universal SQLite Live Revision Watcher (catches ALL API, MCP, Worker & Direct DB changes)
# Uses O(1) `PRAGMA data_version` gating + full-row CRC32 digests (immune to UTC/UTC+7 skew & missing updated_at)
# ---------------------------------------------------------------------------
_LIVE_REV_TASK: asyncio.Task[Any] | None = None
_LIVE_REV_SEQ: int = 1
_LAST_LIVE_DOMAINS: dict[str, str] = {}


def _compute_db_domain_revisions(conn: sqlite3.Connection | None = None) -> dict[str, str]:
    fps: dict[str, str] = {}
    owns_conn = conn is None
    db = conn or sqlite3.connect(str(hub.DB_PATH), timeout=10, isolation_level=None, check_same_thread=False)
    try:
        def _qcrc(sql: str) -> str:
            try:
                r = db.execute(sql).fetchone()
                if not r:
                    return "0:00000000"
                cnt = r[0] or 0
                raw = "|".join("" if v is None else str(v) for v in r[1:])
                return f"{cnt}:{zlib.crc32(raw.encode('utf-8', 'replace')):08x}"
            except Exception:
                return "0:00000000"

        fps["posts"] = "|".join([
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,'') || ':' || COALESCE(deleted_at,'') || ':' || COALESCE(scheduled_date,'') || ':' || COALESCE(scheduled_time,'') || ':' || SUBSTR(COALESCE(title,''),1,64) || ':' || SUBSTR(COALESCE(caption,''),1,48) || ':' || COALESCE(metrics_updated_at,'') || ':' || COALESCE(metrics_views,0) || ':' || COALESCE(next_actor,''), '|') FROM posts"),
            _qcrc("SELECT COUNT(*), MAX(created_at) FROM post_comments"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(views,0), '|') FROM channel_metrics_daily"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM ai_strategy_digests"),
            _qcrc("SELECT COUNT(*), MAX(created_at), SUM(is_read) FROM agent_messages"),
        ])
        fps["profiles"] = "|".join([
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || LENGTH(COALESCE(channels_json,'')) || ':' || LENGTH(COALESCE(owner_user_ids_json,'')) || ':' || COALESCE(name,'') || ':' || COALESCE(brand_voice,''), '|') FROM profiles"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(asset_key || ':' || COALESCE(updated_at,'') || ':' || COALESCE(assigned_profile_id,''), '|') FROM social_assets_pool"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM meta_bm_connections"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(account_key || ':' || COALESCE(updated_at,''), '|') FROM account_quotas"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM knowledge_items"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM knowledge_categories"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM platform_skills"),
        ])
        fps["users"] = _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(role,'') || ':' || COALESCE(is_active,1) || ':' || COALESCE(allowed_profiles_json,'') || ':' || COALESCE(allowed_tabs_json,''), '|') FROM users")
        fps["operation"] = "|".join([
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,'') || ':' || COALESCE(synced_at,''), '|') FROM ops_products"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,''), '|') FROM ops_campaigns"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM shopee_master_products"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status_post,''), '|') FROM shopee_insights"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(order_sn || ':' || COALESCE(updated_at,'') || ':' || COALESCE(handle_status,''), '|') FROM shopee_returns"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(stock,0), '|') FROM shopee_inventory"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,''), '|') FROM shopee_replacements"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(key || ':' || COALESCE(updated_at,'') || ':' || LENGTH(COALESCE(value_json,'')), '|') FROM remote_kv_config"),
        ])
        fps["dev"] = "|".join([
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,''), '|') FROM dev_tasks"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(deployed_commit_sha,''), '|') FROM dev_repos"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM dev_projects"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM dev_project_comments"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,''), '|') FROM dev_project_updates"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,''), '|') FROM dev_databases"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,''), '|') FROM dev_servers"),
            _qcrc("SELECT COUNT(*), MAX(COALESCE(last_synced_at,'')), MAX(created_at) FROM git_connections"),
        ])
        fps["notes"] = _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(title,'') || ':' || LENGTH(COALESCE(content,'')), '|') FROM workspace_notes")
        fps["inbox"] = "|".join([
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(id || ':' || COALESCE(updated_at,'') || ':' || COALESCE(status,''), '|') FROM social_comments_inbox"),
            _qcrc("SELECT COUNT(*), GROUP_CONCAT(conversation_id || ':' || COALESCE(updated_time,'') || ':' || COALESCE(synced_at,'') || ':' || COALESCE(unread_count,0), '|') FROM fb_conversations_inbox"),
            _qcrc("SELECT COUNT(*), MAX(created_at), SUM(CASE WHEN is_read=0 THEN 1 ELSE 0 END) FROM hub_notifications"),
            _qcrc("SELECT COUNT(*), MAX(COALESCE(scraped_at,'')), MAX(COALESCE(replied_at,'')) FROM threads_hot_feed"),
        ])
    finally:
        if owns_conn:
            try:
                db.close()
            except Exception:
                pass
    return fps


async def _db_live_revision_loop() -> None:
    global _LIVE_REV_SEQ, _LAST_LIVE_DOMAINS
    watch_conn: sqlite3.Connection | None = None
    last_dv: int | None = None

    def _open_and_init() -> tuple[sqlite3.Connection, int, dict[str, str]]:
        c = sqlite3.connect(str(hub.DB_PATH), timeout=10, isolation_level=None, check_same_thread=False)
        dv_val = int(c.execute("PRAGMA data_version").fetchone()[0])
        doms = _compute_db_domain_revisions(c)
        return c, dv_val, doms

    try:
        watch_conn, last_dv, _LAST_LIVE_DOMAINS = await asyncio.to_thread(_open_and_init)
    except Exception:
        watch_conn = None
        last_dv = None
        _LAST_LIVE_DOMAINS = {}

    domain_to_event = {
        "posts": "posts_updated",
        "profiles": "profiles_updated",
        "users": "users_updated",
        "operation": "operation_updated",
        "dev": "dev_updated",
        "notes": "notes_updated",
        "inbox": "fb_comments_updated",
    }

    def _poll_tick(c: sqlite3.Connection | None, prev_dv: int | None) -> tuple[sqlite3.Connection, int, dict[str, str] | None]:
        if c is None:
            c = sqlite3.connect(str(hub.DB_PATH), timeout=10, isolation_level=None, check_same_thread=False)
            prev_dv = None
        cur_dv = int(c.execute("PRAGMA data_version").fetchone()[0])
        if prev_dv is not None and cur_dv == prev_dv:
            return c, cur_dv, None
        return c, cur_dv, _compute_db_domain_revisions(c)

    try:
        while True:
            await asyncio.sleep(1.0)
            try:
                watch_conn, last_dv, cur = await asyncio.to_thread(_poll_tick, watch_conn, last_dv)
                if cur is None:
                    continue
                if not _LAST_LIVE_DOMAINS:
                    _LAST_LIVE_DOMAINS = cur
                    continue
                changed = [k for k, v in cur.items() if _LAST_LIVE_DOMAINS.get(k) != v]
                if changed:
                    _LAST_LIVE_DOMAINS = cur
                    _LIVE_REV_SEQ += 1
                    _push_sse_threadsafe("live_rev", {
                        "rev": _LIVE_REV_SEQ,
                        "changed": changed,
                        "domains": cur,
                        "ui_build": UI_BUILD_VERSION,
                    })
                    for dom in changed:
                        ev_name = domain_to_event.get(dom)
                        if ev_name:
                            _push_sse_threadsafe(ev_name, {"source": "db_watcher", "rev": _LIVE_REV_SEQ})
            except asyncio.CancelledError:
                raise
            except Exception:
                if watch_conn is not None:
                    try:
                        watch_conn.close()
                    except Exception:
                        pass
                    watch_conn = None
                last_dv = None
    except asyncio.CancelledError:
        pass
    finally:
        if watch_conn is not None:
            try:
                watch_conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# MCP Server Tools (Anti & GPT desktop interoperability)
# ---------------------------------------------------------------------------

TOOLS: list[types.Tool] = [
    types.Tool(
        name="hub_discover_chrome_profiles",
        description="Quét toàn bộ Profile thật trong Google Chrome chính của máy Mac (đọc Local State để bắt tên Profile & email).",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    types.Tool(
        name="hub_list_profiles",
        description="Liệt kê các Profile MXH đã gắn (mapping Chrome Profile <-> Account FB/IG/Threads <-> Eagle tag).",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    types.Tool(
        name="hub_upsert_profile",
        description="Tạo hoặc cập nhật Profile MXH gắn với Chrome Profile thật của máy Mac.",
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string"},
                "name": {"type": "string"},
                "chrome_profile_dir": {"type": "string", "description": "VD: Default, Profile 1, Profile 2"},
                "chrome_profile_name": {"type": "string"},
                "eagle_tag": {"type": "string"},
                "brand_voice": {"type": "string"},
                "routing_keywords": {
                    "type": "string",
                    "description": "Từ khóa cách nhau dấu phẩy để AI tự nhận diện kênh/Fanpage/@threads thuộc dự án này (vd: khai hoan, derma, phan thiet)",
                },
                "accounts": {"type": "object", "description": "VD: {\"fb\":\"Tên Page\",\"ig\":\"@handle\",\"threads\":\"@handle\"}"},
                "urls": {"type": "object"},
                "channels": {"type": "array", "items": {"type": "object"}, "description": "Danh sách kênh chi tiết {id, platform, name, url, persona, device_id, chrome_profile_dir, active}"},
            },
            "required": ["profile_id", "name", "chrome_profile_dir"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_open_chrome_profile",
        description="Mở đúng Profile trong Google Chrome chính của máy Mac (kèm cổng CDP) để đăng nhập cứng hoặc chuyển tiệm nhanh.",
        input_schema={
            "type": "object",
            "properties": {
                "chrome_profile_dir": {"type": "string"},
                "url": {"type": "string"},
            },
            "required": ["chrome_profile_dir"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_morning_brief",
        description="Báo cáo kế hoạch sáng nay: số bài đã duyệt, đang chờ, đã đăng, các page còn thiếu bài và tin nhắn giữa Anti & GPT.",
        input_schema={
            "type": "object",
            "properties": {"date": {"type": "string", "description": "YYYY-MM-DD, để trống = hôm nay"}},
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_eagle_fetch_images",
        description="Quét ảnh chưa đăng (loại trừ tag Da_Dang) từ Eagle trên máy Mac theo tag.",
        input_schema={
            "type": "object",
            "properties": {"tag": {"type": "string"}, "limit": {"type": "integer"}},
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_posts",
        description="Đọc bảng kế hoạch (cấu trúc Calendar/Notion) lọc theo ngày, profile_id hoặc status.",
        input_schema={
            "type": "object",
            "properties": {
                "date": {"type": "string"},
                "profile_id": {"type": "string", "description": "ID hoặc Mã dự án (vd: khai_hoan, KH, #KH)"},
                "status": {"type": "string"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_post",
        description=(
            "Tạo mới hoặc cập nhật từng phần (partial merge an toàn) 1 bài viết trong bảng kế hoạch "
            "(status: idea|draft|review|approved|filled|posted). Khi truyền `post_id` ('#KH-034' hoặc 'post_...'), "
            "công cụ tự giữ nguyên `title`, `eagle_id`, `media`, `scheduled_date`, `profile_id`, `platform` cũ nếu bạn không truyền."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Truyền mã '#KH-xxx' hoặc 'post_...' để cập nhật bài có sẵn mà không mất dữ liệu/ảnh cũ"},
                "profile_id": {"type": "string", "description": "Bắt buộc khi tạo mới; tự suy từ bài gốc khi cập nhật qua post_id"},
                "platform": {"type": "string", "enum": ["fb", "ig", "threads", "tiktok", "web"], "description": "Bắt buộc khi tạo mới; tự suy từ bài gốc khi cập nhật qua post_id"},
                "channel_id": {"type": "string", "description": "ID kênh/page cụ thể trong Dự án"},
                "title": {"type": "string"},
                "caption": {"type": "string"},
                "pillar": {"type": "string", "description": "Tuyến bài: knowledge | before_after | trend | promo | lifestyle"},
                "post_format": {"type": "string", "enum": list(hub.VALID_FORMATS)},
                "eagle_id": {"type": "string"},
                "image_path": {"type": "string"},
                "media": {"type": "array", "items": {"type": "object"}},
                "scheduled_date": {"type": "string"},
                "scheduled_time": {"type": "string"},
                "status": {"type": "string", "enum": list(hub.VALID_STATUSES)},
                "owner_agent": {"type": "string", "description": "anti | gpt | human"},
                "next_actor": {"type": "string", "enum": list(hub.VALID_NEXT_ACTORS), "description": "Lượt xử lý tiếp theo: human | anti | gpt | done"},
                "handoff_note": {"type": "string", "description": "Tóm tắt ngắn việc vừa làm để bên tiếp theo đọc và làm tiếp"},
                "angle_note": {"type": "string", "description": "Góc tiếp cận / Công thức / Tone riêng của bài này (override mặc định Page khi cần đổi hướng)"},
                "cluster_id": {"type": "string", "description": "Mã Chùm chủ đề (vd: KH-C01) gom các biến thể đa kênh cùng 1 hạt giống nội dung"},
                "cluster_topic": {"type": "string", "description": "Tên chủ đề gốc của chùm bài"},
                "platform_meta": {
                    "type": "object",
                    "description": "Cấu trúc native từng nền tảng: {thread_parts:[...], first_comment:'...', video_script:'...', slide_notes:[...]}",
                },
                "notes": {"type": "string"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_duplicate_post",
        description="Nhân bản 1 bài viết sang nền tảng khác hoặc ngày khác.",
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string"},
                "target_platform": {"type": "string", "enum": ["fb", "ig", "threads", "tiktok", "web"]},
                "target_date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_batch_approve_plan",
        description="Phê duyệt nhanh bài viết đang ở trạng thái review (chờ duyệt) có lịch hẹn sắp tới (mặc định tự bỏ qua bài quá hạn lịch cũ để tránh đăng dồn cùng lúc, trừ khi đặt include_overdue=true).",
        input_schema={
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD (để trống = tất cả)"},
                "profile_id": {"type": "string", "description": "Tiệm cần duyệt (để trống = tất cả)"},
                "cluster_id": {"type": "string", "description": "Mã chùm chủ đề cần duyệt đồng loạt (vd: KH-C01)"},
                "only_review": {"type": "boolean", "description": "Chỉ duyệt bài review (true) hay cả draft (false)"},
                "include_overdue": {"type": "boolean", "description": "Mặc định false (an toàn): bỏ qua bài đã quá ngày giờ hẹn cũ"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_reschedule_posts",
        description=(
            "Dời ngày/giờ đăng 1 bài hoặc tự động rải đều lịch cho cả lô bài (nhận mã '#KH-049' hoặc 'post_...'). "
            "Hỗ trợ 2 chế độ: (1) Chỉnh đích danh qua `post_id` + `scheduled_date` + `scheduled_time` hoặc mảng `items`; "
            "(2) Rải lịch tự động không trùng giờ (`post_ids` hoặc `only_overdue=true` + `profile_id`/`channel_id` + `start_date` + `time_slots=['11:30','19:30']`)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài lẻ cần đổi lịch (vd: '#KH-131' hoặc 'post_...')"},
                "scheduled_date": {"type": "string", "description": "Ngày đăng mới YYYY-MM-DD (cho bài lẻ)"},
                "scheduled_time": {"type": "string", "description": "Giờ đăng mới HH:MM (cho bài lẻ, vd: '11:30', '19:30')"},
                "items": {
                    "type": "array",
                    "description": "Danh sách đổi lịch cụ thể từng bài: [{post_id, scheduled_date, scheduled_time, status?}]",
                    "items": {
                        "type": "object",
                        "properties": {
                            "post_id": {"type": "string"},
                            "scheduled_date": {"type": "string"},
                            "scheduled_time": {"type": "string"},
                            "status": {"type": "string", "enum": ["idea", "draft", "review", "approved"]},
                        },
                        "required": ["post_id"],
                    },
                },
                "post_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách mã bài ('#KH-046', '#KH-049'...) để hệ thống tự rải đều vào các khung giờ trống",
                },
                "profile_id": {"type": "string", "description": "Mã dự án (vd: 'khai_hoan') khi dùng only_overdue=true"},
                "channel_id": {"type": "string", "description": "Mã Page/Kênh cụ thể (tùy chọn) khi rải lịch bài quá hạn"},
                "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig"], "description": "Nền tảng (tùy chọn)"},
                "only_overdue": {"type": "boolean", "description": "Đặt true để tự gom toàn bộ bài chưa đăng bị quá hạn lịch cũ và rải sang ngày mới"},
                "start_date": {"type": "string", "description": "Ngày bắt đầu rải lịch YYYY-MM-DD (bỏ trống = từ hôm nay/ngày mai)"},
                "time_slots": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Các khung giờ đẹp mỗi ngày khi rải tự động (mặc định ['11:30', '19:30'])",
                },
                "also_approve": {"type": "boolean", "description": "Đặt true nếu người dùng yêu cầu dời lịch xong duyệt chờ đăng luôn"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_fill_post",
        description="Mở đúng Profile Chrome chính của máy Mac, nạp ảnh Eagle & gõ caption như người thật.",
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string"},
                "auto_publish": {"type": "boolean"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_mark_posted",
        description="Đánh dấu bài đã đăng trên bảng kế hoạch và tự động gắn tag Da_Dang trong Eagle.",
        input_schema={
            "type": "object",
            "properties": {"post_id": {"type": "string"}, "post_url": {"type": "string"}},
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="agent_post_message",
        description="Cổng giao tiếp Anti <-> GPT: gửi tin nhắn bàn giao, yêu cầu viết/duyệt caption hoặc kiểm tra ảnh.",
        input_schema={
            "type": "object",
            "properties": {
                "sender": {"type": "string", "description": "anti | gpt | human"},
                "recipient": {"type": "string", "description": "anti | gpt | all"},
                "topic": {"type": "string"},
                "post_id": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["sender", "recipient", "content"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="agent_read_messages",
        description="Cổng giao tiếp Anti <-> GPT: đọc tin nhắn từ agent còn lại gửi tới mình.",
        input_schema={
            "type": "object",
            "properties": {
                "recipient": {"type": "string", "description": "anti | gpt | all"},
                "unread_only": {"type": "boolean"},
                "mark_read": {"type": "boolean"},
                "limit": {"type": "integer"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_dev_tasks",
        description="Liệt kê các đầu việc kỹ thuật trong Tab IT (lọc theo status, module, task_type, repo_id/RP-xx, assignee_id).",
        input_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["backlog", "in_progress", "testing", "done"]},
                "module": {"type": "string"},
                "task_type": {"type": "string", "enum": ["feature", "bug", "update", "hotfix", "automation", "infra"]},
                "repo_id": {"type": "string", "description": "ID hoặc mã RP-xx của Repo"},
                "assignee_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_dev_task",
        description="Tạo hoặc cập nhật 1 đầu việc trong Tab IT (hỗ trợ gắn Repo RP-xx, checklist từng bước, lệnh chạy/deploy, kết quả nghiệm thu).",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "ID hoặc mã IT-xxx nếu cập nhật task cũ"},
                "title": {"type": "string"},
                "module": {"type": "string"},
                "repo_id": {"type": "string", "description": "ID hoặc mã RP-xx của Repo chính"},
                "related_repos": {"type": "array", "items": {"type": "string"}, "description": "Danh sách mã RP-xx liên quan"},
                "branch_name": {"type": "string"},
                "target_env": {"type": "string", "description": "VD: xeon, production, staging, local, extension"},
                "task_type": {"type": "string", "enum": ["feature", "bug", "update", "hotfix", "automation", "infra"]},
                "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                "status": {"type": "string", "enum": ["backlog", "in_progress", "testing", "done"]},
                "due_date": {"type": "string"},
                "git_link": {"type": "string"},
                "description": {"type": "string"},
                "checklist": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"text": {"type": "string"}, "done": {"type": "boolean"}},
                        "required": ["text"],
                    },
                },
                "env_commands": {"type": "string", "description": "Các lệnh chạy / test / deploy cho IT copy thực thi"},
                "test_notes": {"type": "string"},
                "result_summary": {"type": "string", "description": "Tóm tắt kết quả / commit SHA đã xong"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_dev_repos",
        description="Liệt kê toàn bộ Kho Git đa nguồn đã kết nối vào Tab IT (kèm trạng thái commit mới nhất, đường dẫn server, lệnh update, health check).",
        input_schema={
            "type": "object",
            "properties": {
                "project_group": {"type": "string"},
                "needs_update_only": {"type": "boolean", "description": "Chỉ lọc các Repo có commit mới trên Git chưa chạy Update lên Server"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_dev_repo",
        description="Đăng ký hoặc cập nhật thông tin 1 Git Repo trong Tab IT (hỗ trợ GitHub, GitLab, Gitea, đường dẫn server, lệnh update chuẩn, health URL).",
        input_schema={
            "type": "object",
            "properties": {
                "repo_id": {"type": "string", "description": "ID hoặc mã RP-xx nếu cập nhật"},
                "name": {"type": "string"},
                "full_name": {"type": "string"},
                "project_group": {"type": "string"},
                "provider": {"type": "string", "enum": ["github", "gitlab", "gitea", "custom"]},
                "account_label": {"type": "string"},
                "html_url": {"type": "string"},
                "clone_url": {"type": "string"},
                "default_branch": {"type": "string"},
                "language": {"type": "string"},
                "is_private": {"type": "boolean"},
                "description": {"type": "string"},
                "deploy_url": {"type": "string"},
                "deploy_target": {"type": "string"},
                "server_path": {"type": "string"},
                "update_commands": {"type": "string"},
                "health_url": {"type": "string"},
                "current_version": {"type": "string"},
                "linked_repos": {"type": "array", "items": {"type": "string"}},
                "architecture_doc": {"type": "string"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_project_updates",
        description="Liệt kê các đợt Update & Deploy Dự án trong Tab IT (chờ update, đang triển khai, đã lên live, rollback).",
        input_schema={
            "type": "object",
            "properties": {
                "repo_id": {"type": "string", "description": "ID hoặc mã RP-xx"},
                "project_group": {"type": "string"},
                "status": {"type": "string", "enum": ["planned", "deploying", "verifying", "deployed", "rolled_back"]},
                "limit": {"type": "integer"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_project_update",
        description="Tạo kế hoạch Update hoặc ghi nhận đã Deploy bản cập nhật cho 1 Dự án / Repo (tự đồng bộ deployed_commit_sha & version lên Repo khi status='deployed').",
        input_schema={
            "type": "object",
            "properties": {
                "update_id": {"type": "string", "description": "ID hoặc mã UP-xxx nếu cập nhật"},
                "title": {"type": "string"},
                "repo_id": {"type": "string", "description": "ID hoặc mã RP-xx của Repo được update"},
                "project_group": {"type": "string"},
                "version_tag": {"type": "string", "description": "VD: v17.0"},
                "commit_sha": {"type": "string"},
                "branch_name": {"type": "string"},
                "environment": {"type": "string", "description": "production, xeon, staging, web_hosting, extension"},
                "update_type": {"type": "string", "enum": ["release", "hotfix", "config_env", "db_migration", "sync_pull"]},
                "status": {"type": "string", "enum": ["planned", "deploying", "verifying", "deployed", "rolled_back"]},
                "changelog": {"type": "string"},
                "run_commands": {"type": "string"},
                "rollback_plan": {"type": "string"},
                "verify_url": {"type": "string"},
                "linked_task_ids": {"type": "array", "items": {"type": "string"}, "description": "Danh sách mã IT-xxx hoàn thành trong đợt update này"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_it_infrastructure",
        description="READ-ONLY: Xem toàn cảnh hạ tầng Tab IT: Cây phân cấp Dự án gốc -> Dự án con, người phụ trách (vd: IT Đạt), Repo đi kèm, Comment công việc đang mở, Bản đồ Database ở máy nào và Tình trạng Server Live.",
        input_schema={
            "type": "object",
            "properties": {
                "force_probe": {"type": "boolean", "description": "Đặt true để quét TCP/HTTP/SQLite mới nhất ngay lập tức"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_project_anti_context",
        description=(
            "READ-ONLY: Lấy trọn bộ hồ sơ kiến trúc & liên thông của 1 hoặc nhiều Dự án (vd: ['hub', 'keyword'] hoặc 'PRJ-01, PRJ-01B') "
            "để Anti vào repo đọc và code tổng thể ngay: trả về danh sách Git Repo URL, đường dẫn thư mục trên Xeon & Máy Dev, "
            "Server/IP/Port chạy từng dịch vụ, cổng Reverse Proxy liên thông, Database nằm ở máy nào, lệnh Deploy và các Comment công việc đang mở."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "projects": {
                    "type": "string",
                    "description": "Mã hoặc tên 1 hay nhiều dự án cách nhau dấu phẩy (vd: 'PRJ-01, PRJ-01B' hoặc 'hub, keyword' hoặc 'ads')",
                },
                "comment_id": {
                    "type": "string",
                    "description": "Mã comment công việc cụ thể cần xử lý (vd: 'CMT-001', tùy chọn)",
                },
                "include_linked": {
                    "type": "boolean",
                    "description": "Mặc định true — tự động lấy kèm Dự án cha/con và Dự án có server liên thông",
                },
            },
            "required": ["projects"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_project_comments",
        description="READ-ONLY: Đọc danh sách Comment giao việc / yêu cầu Update trên các Dự án IT (lọc theo dự án, trạng thái open/doing/done hoặc IT phụ trách như 'IT Đạt').",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Mã dự án (vd: 'PRJ-01', 'PRJ-01B', 'keyword', để trống = tất cả)"},
                "status": {"type": "string", "enum": ["open", "doing", "done", ""], "description": "Trạng thái comment"},
                "assignee": {"type": "string", "description": "Tên hoặc ID IT phụ trách (vd: 'IT Đạt')"},
                "limit": {"type": "integer", "description": "Số lượng tối đa (mặc định 100)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_post_project_comment",
        description=(
            "Để lại Comment công việc / yêu cầu Update mới trực tiếp vào 1 Dự án IT, HOẶC cập nhật trạng thái (`open` -> `doing` -> `done`), "
            "ghi chú kết quả xử lý (`resolution_note`) và mã `commit_sha` khi Anti / IT đã hoàn thành comment `comment_id`."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "comment_id": {"type": "string", "description": "Mã comment cần cập nhật (vd: 'CMT-001'). Để trống nếu tạo comment mới."},
                "project_id": {"type": "string", "description": "Mã dự án khi tạo comment mới (vd: 'PRJ-01', 'PRJ-01B', 'keyword', 'ads')"},
                "content": {"type": "string", "description": "Nội dung công việc / yêu cầu update"},
                "kind": {"type": "string", "enum": ["task", "update", "bug", "note"], "description": "Phân loại (mặc định 'task')"},
                "status": {"type": "string", "enum": ["open", "doing", "done"], "description": "Trạng thái xử lý"},
                "assignee_name": {"type": "string", "description": "Giao cho IT nào (vd: 'IT Đạt')"},
                "repo_id": {"type": "string", "description": "Mã repo cụ thể nếu có (vd: 'RP-01')"},
                "resolution_note": {"type": "string", "description": "Báo cáo kết quả đã sửa / deploy xong"},
                "commit_sha": {"type": "string", "description": "Mã commit Git đã push"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_shop_notes",
        description="Đọc các trang Ghi chú & Cấu trúc nội bộ của 1 Tiệm (không truy cập ghi chú riêng tư cá nhân).",
        input_schema={
            "type": "object",
            "properties": {"profile_id": {"type": "string"}},
            "required": ["profile_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_shop_note",
        description="Tạo hoặc cập nhật 1 trang Ghi chú / Cấu trúc / SOP cho 1 Tiệm.",
        input_schema={
            "type": "object",
            "properties": {
                "note_id": {"type": "string"},
                "profile_id": {"type": "string"},
                "title": {"type": "string"},
                "category": {"type": "string", "enum": ["note", "structure", "checklist", "sop"]},
                "content": {"type": "string"},
                "is_pinned": {"type": "boolean"},
            },
            "required": ["profile_id", "title"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_devices",
        description="Xem trạng thái các máy/Chrome Profile nhân viên đang gắn Tiệm (Online/Offline, tài khoản MXH, cảnh báo out nick).",
        input_schema={
            "type": "object",
            "properties": {"profile_id": {"type": "string"}},
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_skills",
        description="Đọc bộ Skill / Khuôn mẫu tối ưu viết bài cho từng nền tảng (fb, threads, ig, tiktok).",
        input_schema={
            "type": "object",
            "properties": {"platform": {"type": "string", "enum": ["fb", "ig", "threads", "tiktok", "web"]}},
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_skill",
        description=(
            "Tạo hoặc cập nhật 1 Skill viết bài theo nền tảng (FB/Threads/IG/TikTok) có tự động lưu lịch sử skill_versions. "
            "Mặc định overwrite_core=False để khóa an toàn phần cốt lõi [CORE] và chỉ cập nhật bài học mới vào [DAILY_LEARNINGS] (chống AI tự ghi đè hỏng Skill)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "skill_id": {"type": "string", "description": "ID Skill (vd: skill_threads_contrarian). Bỏ trống nếu tạo mới."},
                "platform": {"type": "string", "enum": ["fb", "ig", "threads", "tiktok", "web"]},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "template": {"type": "string"},
                "prompt_guide": {"type": "string"},
                "daily_learnings": {
                    "type": "string",
                    "description": "Bài học thực chiến hằng ngày nạp riêng vào phần [DAILY_LEARNINGS] (giữ nguyên [CORE])",
                },
                "append_daily": {
                    "type": "boolean",
                    "description": "True = nối thêm dòng bài học mới vào cuối [DAILY_LEARNINGS] thay vì ghi đè",
                },
                "overwrite_core": {
                    "type": "boolean",
                    "description": "Mặc định False (bảo vệ [CORE]). Chỉ đặt True khi được yêu cầu sửa lại toàn bộ khung cốt lõi Skill.",
                },
                "change_note": {"type": "string", "description": "Ghi chú lý do thay đổi lưu vào skill_versions"},
                "rules": {"type": "object"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_batch_create_posts",
        description=(
            "Lên bài hàng loạt (tối đa ~15 bài/mẻ cho 10–100 Page) trong 1 lần gọi. "
            "Hỗ trợ Facebook: tự tách link xuống `first_comment`, giãn giờ đăng lệch nhau, lưu `photo_brief` (gợi ý ảnh/clip thật cần tìm) "
            "và tự đẩy `next_actor='anti'` để Anti máy Mac soi Eagle gắn ảnh thật."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {"type": "object"},
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_workbench",
        description="READ-ONLY: Lấy toàn bộ bức tranh Bàn Làm Việc Chung trong 1 lệnh cho Anti, GPT hoặc Gemini: việc tới lượt mình (next_actor), kết quả gần đây, danh mục Kho Tri Thức (E-E-A-T/Prompt/Voice/SOP), Skill nền tảng và thông tin các Page.",
        input_schema={
            "type": "object",
            "properties": {
                "actor": {"type": "string", "enum": ["anti", "gpt", "gemini", "human", ""], "description": "Lọc việc đang tới lượt ai ('anti', 'gpt', 'gemini' hoặc 'human')"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_knowledge_categories",
        description="Liệt kê toàn bộ cây Category đa cấp (cha/con/cháu kiểu Notion) trong Kho Tri Thức.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    types.Tool(
        name="hub_upsert_knowledge_category",
        description="Tạo hoặc cập nhật 1 Category (hoặc Sub-category nhiều cấp với parent_id) trong Kho Tri Thức.",
        input_schema={
            "type": "object",
            "properties": {
                "category_id": {"type": "string"},
                "name": {"type": "string"},
                "icon": {"type": "string"},
                "parent_id": {"type": "string", "description": "ID của danh mục cha (để trống = nhóm gốc)"},
                "description": {"type": "string"},
                "sort_order": {"type": "integer"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_knowledge",
        description="Đọc Kho Tri Thức, Prompt Kế Hoạch, Chuẩn E-E-A-T, Skill Giọng Văn & SOP dùng chung giữa Người, Anti và GPT.",
        input_schema={
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "ID của category (bất kỳ nhóm gốc/nhóm con nào)"},
                "search": {"type": "string"},
                "include_children": {"type": "boolean", "description": "Bao gồm cả tài liệu nằm trong các danh mục con"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_upsert_knowledge",
        description="Tạo hoặc cập nhật 1 mục trong Kho Tri Thức thuộc bất kỳ category/sub-category nào.",
        input_schema={
            "type": "object",
            "properties": {
                "knowledge_id": {"type": "string"},
                "category": {"type": "string", "description": "ID category đích (từ hub_list_knowledge_categories)"},
                "title": {"type": "string"},
                "tags": {"type": "string"},
                "content": {"type": "string"},
                "updated_by": {"type": "string", "description": "anti | gpt | gemini | human"},
            },
            "required": ["title", "content"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_handoff_work",
        description="Cập nhật kết quả lên Bàn Làm Việc và chuyền lượt cho bên tiếp theo (next_actor: human | anti | gpt | gemini | done) kèm ghi chú bàn giao handoff_note.",
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "ID hoặc Số hiệu bài viết (vd: KH-001, #KH-001, post_...)"},
                "next_actor": {"type": "string", "enum": list(hub.VALID_NEXT_ACTORS)},
                "handoff_note": {"type": "string"},
                "owner_agent": {"type": "string"},
                "status": {"type": "string", "enum": list(hub.VALID_STATUSES)},
                "title": {"type": "string"},
                "caption": {"type": "string"},
                "angle_note": {"type": "string"},
                "cluster_id": {"type": "string"},
                "cluster_topic": {"type": "string"},
                "platform_meta": {
                    "type": "object",
                    "description": "Cấu trúc native: {thread_parts:[...], first_comment:'...', video_script:'...', slide_notes:[...]}",
                },
                "notes": {"type": "string"},
            },
            "required": ["post_id", "next_actor"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_post_context",
        description="1 lệnh lấy trọn bộ ngữ cảnh để sửa/viết lại 1 bài (hỗ trợ tìm thẳng theo Số hiệu như #KH-001 hoặc post_id): nội dung hiện tại, góc/tone riêng (angle_note), lịch sử bản nháp cũ (revisions), comment góp ý của Sếp, Brand Voice Page, Skill đúng nền tảng & chuẩn E-E-A-T.",
        input_schema={
            "type": "object",
            "properties": {"post_id": {"type": "string", "description": "ID hoặc Số hiệu bài viết (vd: KH-001, #KH-001, post_...)"}},
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_connected_chromes",
        description="Tai-Mắt AI: Xem toàn bộ Chrome Profile thật (đã đăng nhập tay) đang online và gắn Extension, kèm device_id, profile_id, tài khoản MXH, trạng thái đăng nhập (ok/checkpoint/login_required) và URL đang mở.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    types.Tool(
        name="hub_chrome_command",
        description=(
            "Tai-Mắt-Tay-Chân AI: Gửi lệnh trực tiếp xuống Chrome Extension v3 đang mở trên Profile thật đã đăng nhập tay và nhận kết quả ngay. "
            "QUAN TRỌNG ĐỂ TRÁNH LÀM PHIỀN NGƯỜI DÙNG: Khi đăng bài Threads/FB có sẵn trong Hub, LUÔN gọi 1 lệnh duy nhất `action='inject_post'` với `payload={'post_id': 'KH-...', 'auto_submit': true}` (HOẶC dùng thẳng `hub_one_shot_threads_post`) — TUYỆT ĐỐI KHÔNG gọi lặp nhiều bước `inspect_dom` + `click_or_type` để tự gõ tay! "
            "Hỗ trợ action: inject_post (bơm bài Tầng 1 + Topic Tag + Tầng 2 + ảnh/video + tự bấm Post khi auto_submit=true), "
            "reply_comment (trả lời comment/Hot Thread trực tiếp trên trình duyệt), scrape_hot_feed (quét Hot Thread Radar đẩy về Hub), "
            "switch_channel, deep_scan_channels, sweep_all_machine_profiles, list_tabs, open_url, read_page, inspect_dom, click_or_type, "
            "scrape_comments, scrape_notifications, scrape_channel_data, schedule_post, check_scheduled_posts, run_platform_script."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "list_tabs",
                        "open_url",
                        "read_page",
                        "view_page",
                        "inspect_dom",
                        "inject_post",
                        "click_or_type",
                        "switch_channel",
                        "deep_scan_channels",
                        "sweep_all_machine_profiles",
                        "scrape_hot_feed",
                        "scrape_comments",
                        "reply_comment",
                        "scrape_notifications",
                        "scrape_channel_data",
                        "schedule_post",
                        "check_scheduled_posts",
                        "run_platform_script",
                    ],
                },
                "device_id": {"type": "string", "description": "ID thiết bị từ hub_list_connected_chromes (để trống = Server tự chọn đúng Chrome sở hữu kênh)"},
                "profile_id": {"type": "string", "description": "ID Tiệm/Profile (vd: khai_hoan)"},
                "payload": {
                    "type": "object",
                    "description": (
                        "Tham số lệnh: Đăng bài 1-bước -> {'post_id': 'KH-008', 'auto_submit': true}; "
                        "Reply 1-bước -> {'post_url': '...', 'reply_text': '...', 'auto_submit': true}; "
                        "Khác -> {url}, {tab_id}, {selector, button_text, text}, {platform, channel_name, composer}"
                    ),
                },
                "wait_seconds": {"type": "integer", "description": "Thời gian chờ Extension trả kết quả (mặc định 28s, tối đa 90s)"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_telemetry_report",
        description=(
            "Báo cáo Telemetry AI-First tổng hợp sạch dạng JSON cho Anti đọc ngay: "
            "danh sách Chrome Profile online/offline, tình trạng auth (ok/login_required/checkpoint), "
            "tổng thông báo & tin nhắn chưa đọc theo từng nền tảng (FB Pages, Threads, TikTok, IG) và chỉ số kênh mới nhất (followers/views/likes/pages)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "Tùy chọn: lọc riêng 1 Tiệm/Profile theo profile_id (để trống = toàn bộ hệ thống)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_spawn_topic_cluster",
        description=(
            "Chống Kiệt Sức Content (1-Seed -> Đa Kênh Native): Từ 1 hạt giống chủ đề (topic), tự động sinh khung chùm bài "
            "cho mọi Page/Kênh của Dự án (chung mã cluster_id như KH-C01), tự gán Vai diễn riêng (persona) từng kênh để không trùng giọng "
            "khi chạy 3-4 Page cùng nền tảng, và tạo sẵn cấu trúc native (Threads chuỗi nhiều tầng, FB tách First Comment, TikTok tách Kịch bản quay & Caption, IG Slide)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "ID hoặc Mã dự án (vd: khai_hoan, #KH)"},
                "topic": {"type": "string", "description": "Chủ đề gốc / Hạt giống nội dung của chùm bài"},
                "scheduled_date": {"type": "string", "description": "YYYY-MM-DD (để trống = hôm nay)"},
                "pillar": {"type": "string", "description": "knowledge | before_after | trend | promo | lifestyle"},
                "platforms": {"type": "array", "items": {"type": "string"}, "description": "Lọc nền tảng cần sinh (để trống = mọi kênh active)"},
                "channel_ids": {"type": "array", "items": {"type": "string"}, "description": "Lọc danh sách channel_id cụ thể (để trống = mọi kênh active)"},
                "variants": {"type": "array", "items": {"type": "object"}, "description": "Tùy chọn: danh sách biến thể viết sẵn [{platform, channel_id, title, caption, platform_meta}]"},
                "status": {"type": "string", "enum": list(hub.VALID_STATUSES)},
                "owner_agent": {"type": "string"},
                "next_actor": {"type": "string", "enum": list(hub.VALID_NEXT_ACTORS)},
            },
            "required": ["profile_id", "topic"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_channel_metrics",
        description=(
            "Theo dõi chỉ số & tăng trưởng hằng ngày của từng Page/Kênh (Followers, Views, Likes, tần suất bài đăng 7 ngày, "
            "biến động 1 ngày & 7 ngày, chuỗi lịch sử 14 ngày và cảnh báo kênh chậm bài). "
            "Có thể truyền record_items để AI hoặc hệ thống ghi nhận snapshot chỉ số mới."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "ID hoặc Mã dự án (để trống = xem tất cả dự án)"},
                "days": {"type": "integer", "description": "Số ngày lịch sử chuỗi thời gian (mặc định 14)"},
                "snapshot_date": {"type": "string", "description": "YYYY-MM-DD khi truyền record_items (để trống = hôm nay)"},
                "record_items": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Tùy chọn: danh sách {channel_id, platform, channel_name, followers, views, likes, posts_count, engagement, notes} để lưu chỉ số",
                },
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_fb_graph_publish",
        description=(
            "Module Facebook Đa Fanpage: Đăng ngầm hoặc hẹn giờ bài viết lên Fanpage qua Meta System User Token (Graph API v21.0) "
            "kèm tự động bắn First Comment chứa Link ngay sau khi đăng (nếu Page chưa gắn Token thì tự fallback sang Chrome Extension)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "ID hoặc Số hiệu bài viết (vd: #KH-001)"},
                "schedule_on_meta": {"type": "boolean", "description": "True = hẹn giờ cứng trên Meta theo scheduled_date/scheduled_time"},
                "force_mode": {"type": "string", "enum": ["", "graph_api", "extension"], "description": "Ép dùng graph_api hoặc extension (mặc định tự động)"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_threads_comments",
        description=(
            "Module Threads Trực Chiến: Đọc danh sách comment Threads mới nhất từ Radar (kèm phân loại risk_level: low vs medical_sales, "
            "chế độ autopilot/copilot và bản nháp ai_draft_reply) để Anti trả lời giữ nhiệt hoặc soạn câu trả lời chuyên môn cho Content duyệt."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "ID hoặc Mã dự án (để trống = toàn bộ)"},
                "status": {"type": "string", "enum": ["", "pending", "new", "ai_drafted", "replied", "ignored"], "description": "Lọc trạng thái ('pending' = cần xử lý)"},
                "limit": {"type": "integer"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_reply_threads_comment",
        description=(
            "Module Threads Trực Chiến: Anti gửi câu trả lời cho 1 comment Threads. "
            "Dùng action='draft' cho câu hỏi bệnh lý/giá (copilot) để Content quan sát & bấm Gửi 1 chạm; "
            "dùng action='send' cho tương tác nhẹ (autopilot) để bắn trả lời ngay qua Threads API hoặc Chrome Extension."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "comment_id": {"type": "string", "description": "ID comment từ hub_list_threads_comments (vd: tcmt_...)"},
                "reply_text": {"type": "string", "description": "Nội dung trả lời tự nhiên, đúng giọng kênh & chuẩn E-E-A-T"},
                "action": {"type": "string", "enum": ["draft", "send", "ignore"]},
            },
            "required": ["comment_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_crosspost_tiktok_to_reels",
        description=(
            "Module TikTok & Short Video: Nhân bản thông minh 1 bài Video TikTok (giữ nguyên link Eagle Local Video nhẹ máy) "
            "thành các bài Facebook Reels cho các Fanpage được chọn, tự lọc bỏ tag TikTok và tách link sang First Comment."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "ID hoặc Số hiệu bài TikTok gốc"},
                "target_channel_ids": {"type": "array", "items": {"type": "string"}, "description": "Danh sách channel_id Fanpage FB (để trống = mọi Fanpage active)"},
                "first_comment": {"type": "string", "description": "Link đặt lịch / Zalo gắn vào First Comment của Reels"},
                "scheduled_date": {"type": "string"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_auto_route_assets",
        description=(
            "Định Tuyến AI Đa Dự Án (AI-First + Tôn trọng Khóa Tay): Xem toàn bộ Kho Tài Sản Kênh (Fanpage từ BM Master Token & "
            "hàng loạt @threads/@tiktok từ Chrome Multi-Profile Sweep) và tự động phân luồng vào đúng Dự án (Dự án 1, 2, 3...). "
            "Truyền assignments=[{asset_key, profile_id, reason, persona}] để Anti gán ngữ nghĩa cho các kênh tên khó, tuyệt đối không ghi đè kênh Admin đã khóa tay (routing_mode='manual')."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "rerun_heuristics": {"type": "boolean", "description": "True (mặc định) = chạy bộ chấm điểm thương hiệu/từ khóa tự động trước"},
                "assignments": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Danh sách {asset_key, profile_id, reason, persona} do Anti phân loại ngữ nghĩa",
                },
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_sync_meta_bm_pages",
        description=(
            "Kho Token Tổng Meta BM (1 System User Token -> Nhiều Dự Án): Quét danh sách toàn bộ Fanpage từ Meta Business Manager (/v21.0/me/accounts), "
            "tự tách Page Access Token con cho từng Fanpage và chạy Định tuyến AI chia về từng Dự án tương ứng."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "bm_id": {"type": "string", "description": "ID kết nối BM cụ thể (để trống = đồng bộ tất cả BM đã lưu)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_daily_performance_summary",
        description=(
            "Tổng hợp Hiệu suất & Bài học 24h (Daily Learning Digest cho Gemini Web / Anti): "
            "Gom nhanh top bài view/reply cao, bài flop/kẹt, nhóm câu hỏi khách comment nhiều nhất trong 24h, "
            "biến động chỉ số kênh và xu hướng Hot Threads để AI rút ra bài học cập nhật vào [DAILY_LEARNINGS] của Skill."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "ID hoặc Mã dự án (để trống = toàn bộ dự án)"},
                "days": {"type": "integer", "description": "Số ngày cần gom dữ liệu (mặc định 1 = 24h gần nhất)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_rollback_skill",
        description=(
            "Khôi phục (Rollback) 1 Skill viết bài về phiên bản snapshot cũ trong bảng skill_versions "
            "nếu lần cập nhật trước làm giảm chất lượng hoặc ghi đè sai."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "skill_id": {"type": "string", "description": "ID của Skill cần khôi phục (vd: skill_threads_contrarian)"},
                "version_id": {"type": "string", "description": "ID phiên bản trong skill_versions (để trống = hoàn tác lần sửa gần nhất)"},
            },
            "required": ["skill_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_list_hot_threads",
        description=(
            "Hot Thread Radar: Đọc danh sách các bài Threads đang viral/hot cùng ngách do Chrome Extension bên Mac quét về "
            "(lọc theo profile_id và status='new'|'drafted'|'replied'|'ignored') để Gemini Web / Anti soạn comment mồi kéo traffic."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "ID hoặc Mã dự án (để trống = toàn bộ)"},
                "status": {
                    "type": "string",
                    "enum": ["new", "drafted", "batch_ready", "drip_queued", "replied", "ignored", "all", ""],
                    "description": "Mặc định 'new' (các bài hot mới quét chưa soạn comment)",
                },
                "limit": {"type": "integer", "description": "Số bài tối đa (mặc định 20)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_save_hot_thread_reply",
        description=(
            "Hot Thread Radar: Lưu câu comment mồi / chia sẻ góc nhìn chuyên môn (drafted_reply) cho 1 bài Hot Thread "
            "để Chrome Extension trên máy Mac tự động lấy đi reply."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "ID bài Hot Thread từ hub_list_hot_threads (vd: thot_...) hoặc post_url"},
                "drafted_reply": {"type": "string", "description": "Nội dung comment mồi tự nhiên, giá trị cao, không spam link"},
                "status": {
                    "type": "string",
                    "enum": ["drafted", "batch_ready", "drip_queued", "replied", "ignored"],
                    "description": "Mặc định 'drafted' (hoặc 'batch_ready' / 'ignored')",
                },
            },
            "required": ["id", "drafted_reply"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_one_shot_threads_post",
        description=(
            "SIÊU TOOL 1-BƯỚC CHO GEMINI WEB / ANTI (Tránh hỏi xác nhận nhiều lần): "
            "Vừa tạo/cập nhật bài viết Threads trong Content Hub (gồm Tầng 1 caption, Topic Tag, chuỗi Tầng 2 thread_parts) "
            "VỪA (nếu `publish_now=true`) tự chọn đúng Chrome Extension đang Online trên máy Mac để bơm bài + tự bấm Post đăng thật lên Threads ngay trong 1 lần gọi duy nhất! "
            "Nếu chỉ muốn đăng ngay 1 bài đã có sẵn (vd `post_id='KH-008'`), chỉ cần truyền `post_id` và `publish_now=true`."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài đã có (vd: 'KH-008') nếu muốn sửa hoặc đăng ngay bài có sẵn; để trống nếu tạo bài mới"},
                "profile_id": {"type": "string", "description": "Mã dự án (mặc định 'khai_hoan')"},
                "channel_id": {"type": "string", "description": "ID kênh Threads (vd: 'ch_threads_khsk'; để trống = tự chọn kênh Threads của dự án)"},
                "title": {"type": "string", "description": "Tiêu đề ngắn quản lý nội bộ"},
                "caption": {"type": "string", "description": "Nội dung Tầng 1 (< 480 ký tự)"},
                "topic_tag": {"type": "string", "description": "Chủ đề Threads không kèm dấu # (vd: 'Skincare', 'Chăm sóc da')"},
                "thread_parts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách các đoạn Tầng 2, Tầng 3 nối bên dưới bài chính (KHÔNG lặp lại câu Tầng 1 vào đây)",
                },
                "scheduled_date": {"type": "string", "description": "YYYY-MM-DD (mặc định hôm nay)"},
                "scheduled_time": {"type": "string", "description": "HH:MM (vd: '08:30', '12:30', '20:30')"},
                "post_format": {
                    "type": "string",
                    "enum": ["single_image", "carousel", "video", "text_only"],
                    "description": "Định dạng bài (mặc định 'single_image' — sẽ chặn publish_now nếu chưa có ảnh để bàn giao Anti máy Mac gắn ảnh Eagle; CHỈ đặt 'text_only' khi người dùng yêu cầu rõ đăng chỉ chữ không cần ảnh)",
                },
                "photo_brief": {"type": "string", "description": "Mô tả chi tiết ảnh/clip thật cần Anti máy Mac tìm trong kho Eagle (vd: 'ảnh soi da với dược sĩ hoặc chai B5 phục hồi')"},
                "handoff_note": {"type": "string", "description": "Ghi chú bàn giao ngắn cho Anti hoặc người duyệt"},
                "status": {"type": "string", "enum": ["draft", "review", "approved"], "description": "Mặc định 'review' nếu cần ảnh Eagle, 'approved' chỉ khi đã có ảnh hoặc text_only"},
                "publish_now": {"type": "boolean", "description": "CHỈ đặt true khi bài đã có ảnh sẵn HOẶC người dùng yêu cầu rõ chỉ đăng chữ (post_format='text_only')! Nếu bài chưa có ảnh mà publish_now=true, hệ thống sẽ tự khóa ở review và BEEP gọi Anti máy Mac gắn ảnh Eagle."},
                "auto_submit": {"type": "boolean", "description": "Khi publish_now=true: mặc định true = tự bấm nút Post hoàn tất; đặt false nếu chỉ muốn điền sẵn lên ô Threads chờ người bấm"},
                "device_id": {"type": "string", "description": "Tùy chọn: chỉ định device_id máy Mac (để trống = Server tự chọn Chrome online)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_batch_save_hot_thread_replies",
        description=(
            "SIÊU TOOL 1-BƯỚC CHO GEMINI WEB / ANTI: Lưu đồng loạt cả mẻ 3–4 câu trả lời Hot Threads trong 1 lần gọi duy nhất "
            "(thay vì gọi lẻ từng bài làm hiện nhiều popup xác nhận). Tự động gom thành mẻ duyệt (batch_ready) và nổ 1 chuông báo cho Content, "
            "hoặc đặt `approve_to_drip_now=true` để xếp thẳng vào hàng đợi rải tự động 3–5 phút/câu!"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "Mã dự án (mặc định 'khai_hoan')"},
                "channel_id": {"type": "string", "description": "ID kênh Threads đảm nhiệm (để trống = kênh Threads mặc định của dự án)"},
                "replies": {
                    "type": "array",
                    "description": "Danh sách các câu reply đã soạn cho từng Hot Thread",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "description": "ID bài Hot Thread (thot_...) hoặc post_url"},
                            "drafted_reply": {"type": "string", "description": "Câu trả lời tự nhiên chuẩn Persona"},
                        },
                        "required": ["id", "drafted_reply"],
                        "additionalProperties": False,
                    },
                },
                "approve_to_drip_now": {"type": "boolean", "description": "Mặc định false (để ở Tab 2 chờ Content duyệt 1-click); đặt true nếu người dùng yêu cầu duyệt & tự rải luôn"},
            },
            "required": ["replies"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_one_shot_fb_post",
        description=(
            "SIÊU TOOL 1-BƯỚC CHO FACEBOOK ĐA FANPAGE (Tránh hỏi xác nhận nhiều lần): "
            "Tạo/sửa bài Facebook (gồm Caption tối ưu Hook <=125 ký tự + First Comment chứa Link + Ảnh/Video), "
            "tùy chọn `target_channel_ids` để nhân bản hàng loạt sang các Fanpage khác cùng dự án, "
            "và tùy chọn `publish_now=true` hoặc `schedule_on_meta=true` để Server Xeon tự bắn thẳng lên Meta Graph API (+First Comment) ngay trong 1 lần gọi!"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài đã có (vd: '#KH-001' hoặc 'KH-001') nếu muốn sửa/đăng bài có sẵn; để trống nếu tạo mới"},
                "profile_id": {"type": "string", "description": "Mã dự án (mặc định 'khai_hoan')"},
                "channel_id": {"type": "string", "description": "ID Fanpage chính (để trống = tự chọn Fanpage đã gắn Token trên Xeon)"},
                "target_channel_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Tùy chọn: danh sách channel_id các Fanpage phụ cùng dự án muốn nhân bản & đăng/hẹn giờ đồng thời",
                },
                "title": {"type": "string", "description": "Tiêu đề ngắn quản lý nội bộ"},
                "caption": {"type": "string", "description": "Nội dung bài Facebook (Hook 125 ký tự đầu sắc bén; link sẽ tự dời xuống First Comment nếu auto_strip_links=true)"},
                "first_comment": {"type": "string", "description": "Bình luận đầu tiên chứa Link đặt lịch / Zalo / SĐT để tránh Meta bóp reach"},
                "pillar": {"type": "string", "enum": ["knowledge", "before_after", "promo", "lifestyle"], "description": "Tuyến bài"},
                "post_format": {"type": "string", "enum": ["image_single", "carousel", "video_reels", "text_only"], "description": "Định dạng bài (mặc định image_single)"},
                "scheduled_date": {"type": "string", "description": "YYYY-MM-DD (mặc định hôm nay)"},
                "scheduled_time": {"type": "string", "description": "HH:MM (mặc định '09:00')"},
                "status": {"type": "string", "enum": ["draft", "review", "approved"], "description": "Mặc định 'approved' nếu publish_now=true, ngược lại 'review'"},
                "auto_strip_links": {"type": "boolean", "description": "Mặc định true: tự động rút link trong caption chính dời sang First Comment để chống bóp reach"},
                "photo_brief": {"type": "string", "description": "Đề xuất ảnh/clip thật cần tìm trong kho Eagle (vd: 'Ca phục hồi mụn sau 7 ngày') để Anti máy Mac tự gắn ảnh"},
                "next_actor": {"type": "string", "enum": ["anti", "human", "gpt", "done"], "description": "Đặt 'anti' nếu bài chưa có ảnh và cần Anti Mac gắn từ Eagle"},
                "handoff_note": {"type": "string", "description": "Ghi chú bàn giao cho Anti Mac hoặc Content"},
                "vary_media": {"type": "boolean", "description": "Mặc định true khi nhân bản sang target_channel_ids: tự tạo biến thể ảnh/video (crop lệch 3-6% + micro-tone + strip EXIF) để chống trùng lặp"},
                "stagger_hours": {"type": "integer", "description": "Mặc định 4: rải lịch lệch +N giờ giữa các Fanpage nhân bản để tránh spam đồng loạt"},
                "variant_captions": {
                    "type": "object",
                    "description": "Tùy chọn: map {channel_id: {title, caption, first_comment, badge_text}} đã viết lại theo góc nhìn riêng từng Fanpage",
                },
                "publish_now": {"type": "boolean", "description": "Đặt true để Server Xeon bắn thẳng lên Facebook qua Graph API (+First Comment) hoặc Extension ngay lập tức"},
                "schedule_on_meta": {"type": "boolean", "description": "Đặt true để hẹn giờ cứng trực tiếp trên Meta Graph API theo scheduled_date/scheduled_time (yêu cầu >= 10 phút tới)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_clone_fb_post_variants",
        description=(
            "NGHIỆP VỤ CLONE ĐA PAGE CHỐNG TRÙNG LẶP: Nhân bản 1 bài Facebook gốc sang các Fanpage khác cùng dự án, "
            "tự động sinh Creative Variant (Pillow crop lệch + micro-tone + optional badge chữ + 0 EXIF, hoặc ffmpeg trim video), "
            "rải lịch lệch giờ (`stagger_hours`), và áp `variant_captions` theo từng góc nhìn/vai diễn Page."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài gốc (vd: '#KH-024' hoặc 'post_...')"},
                "target_channel_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách channel_id các Fanpage đích (bỏ trống = nhân bản sang tất cả Fanpage còn lại cùng dự án)",
                },
                "vary_media": {"type": "boolean", "description": "Mặc định true: tạo biến thể ảnh/video riêng cho từng Page để phá hash trùng lặp"},
                "stagger_hours": {"type": "integer", "description": "Mặc định 4: rải lịch lệch +N giờ giữa các Page"},
                "adapt_persona": {"type": "boolean", "description": "Mặc định true: nếu chưa truyền variant_captions thì đẩy draft cho Anti spin góc nhìn trước khi duyệt"},
                "variant_captions": {
                    "type": "object",
                    "description": "Map {channel_id: {title, caption, first_comment, badge_text}} đã spin theo vai diễn từng Page",
                },
                "scheduled_date": {"type": "string", "description": "YYYY-MM-DD gốc để tính rải lịch (mặc định lấy từ bài gốc)"},
                "scheduled_time": {"type": "string", "description": "HH:MM gốc để tính rải lịch (mặc định lấy từ bài gốc)"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_fb_production_queue",
        description=(
            "READ-ONLY cho Quy Trình 100 Fanpage (Gemini Web -> Anti Mac -> Content Hub): "
            "1 lệnh lấy đủ (1) danh sách Fanpage đang thiếu bài hôm nay kèm Persona + giờ hẹn giãn cách, "
            "(2) các Hook gần nhất để tránh viết trùng giữa các Page, (3) Skill Facebook, "
            "và (4) danh sách bài đang thiếu ảnh chờ Anti Mac gắn từ kho Eagle (`media_todo_for_anti`)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "Lọc theo 1 dự án (để trống = quét toàn bộ Fanpage mọi dự án)"},
                "date_str": {"type": "string", "description": "YYYY-MM-DD (mặc định hôm nay)"},
                "limit": {"type": "integer", "description": "Số Fanpage tối đa mỗi mẻ (mặc định 25, tối đa 50)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_call_anti",
        description=(
            "BỘ ĐÀM BEEP GỌI ANTI MÁY MAC (Gemini Web <-> Mac Companion Backend <-> Eagle Vision 8898): "
            "Gửi yêu cầu trực tiếp tới Anti trên máy Mac (tìm/soi ảnh thật từ kho Eagle DAM bằng mắt Vision, gắn ảnh vào bài viết và đồng bộ lên Hub). "
            "Hệ thống bắn tín hiệu SSE realtime + phát tiếng Beep trên máy Mac, và có thể chờ đồng bộ tới `wait_seconds` giây để trả kết quả ảnh ngay trong cùng lượt chat Gemini!"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài cần Anti xử lý (vd: 'KH-015' hoặc post_...)"},
                "brief": {"type": "string", "description": "Mô tả chi tiết ảnh/clip hoặc yêu cầu cần Anti chọn từ kho Eagle DAM"},
                "media_type": {"type": "string", "enum": ["image", "video", "carousel"], "description": "Loại media cần tìm (mặc định 'image')"},
                "task_type": {"type": "string", "description": "Loại việc (mặc định 'attach_media', hoặc 'review_post', 'custom')"},
                "wait_seconds": {"type": "integer", "description": "Số giây chờ Anti trả kết quả trực tiếp (0-60, mặc định 35; đặt 0 nếu chỉ muốn giao việc không chờ)"},
            },
            "required": ["post_id", "brief"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_check_anti_task",
        description="READ-ONLY: Kiểm tra trạng thái và kết quả ảnh/trả lời của 1 lệnh `hub_call_anti` (theo task_id hoặc mã bài KH-...).",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "ID task (atask_...) hoặc mã bài (KH-...)"},
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_request_media_change",
        description=(
            "MAC INVERTER BRIDGE (Bước 1 - Suggest): Dùng khi Content/Admin yêu cầu tìm ảnh/clip mới hoặc đổi hình cho bài viết (vd: 'đổi hình bài #KH-016 sang soi da cận cảnh'). "
            "Kiểm tra nhanh heartbeat Mac Inverter (<0.5s): nếu Mac offline thì lưu ngay vào hàng đợi (`status='queued'`); "
            "nếu Mac online thì yêu cầu Mac lọc kho Eagle qua gphotos-content-vision (tự loại ảnh đã dùng ở 10 Page gần đây) và trả về 3-5 thumbnail nhẹ trong <=10s để xem & chốt."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài cần tìm/đổi media (vd: '#KH-016' hoặc 'post_...')"},
                "instruction": {"type": "string", "description": "Mô tả chi tiết ảnh/video cần tìm (ánh sáng, góc máy, nội dung, tránh lộ mặt...)"},
                "media_type": {"type": "string", "enum": ["photo", "video", "any"], "description": "Loại media cần tìm (mặc định 'any')"},
                "funnel_role": {"type": "string", "enum": ["hero", "before_after", "process", "hook_3s", "asmr", ""], "description": "Vai trò media trong phễu (tùy chọn)"},
                "customer_hint": {"type": "string", "description": "Tên/mã ca khách hàng nếu có (tùy chọn)"},
                "exclude_eagle_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách eagle_id cần loại trừ thêm (ngoài danh sách chống trùng 30 ngày tự động của server)",
                },
                "eagle_folder_scope": {"type": "string", "description": "Tag/phạm vi kho Eagle của Page/Dự án (để trống = tự lấy theo dự án)"},
                "mode": {"type": "string", "enum": ["suggest", "commit"], "description": "Mặc định 'suggest' (lấy 3-5 thumbnail nhẹ trước khi chốt full-res)"},
            },
            "required": ["post_id", "instruction"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_commit_media",
        description=(
            "MAC INVERTER BRIDGE (Bước 2 - Commit hoặc Revert): Sau khi xem các ứng viên thumbnail từ `hub_request_media_change`, "
            "gọi tool này để chốt 1 ứng viên (`candidate_id` như 'cand_1' hoặc '1', hoặc `eagle_id`) -> Mac Inverter đẩy bản full-res/video gốc lên Xeon gắn vào bài. "
            "Đặt `revert=true` để khôi phục ngay media trước đó của bài."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Mã bài (vd: '#KH-016')"},
                "job_id": {"type": "string", "description": "Mã job từ `hub_request_media_change` (để trống = tự lấy job suggest mới nhất của bài)"},
                "candidate_id": {"type": "string", "description": "Mã ứng viên muốn chốt (vd: 'cand_1' hoặc '1', '2', '3')"},
                "eagle_id": {"type": "string", "description": "Hoặc truyền trực tiếp eagle_id nếu đã biết"},
                "revert": {"type": "boolean", "description": "Đặt true để khôi phục bản media cũ trước khi đổi"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_media_job",
        description="Kiểm tra trạng thái & kết quả của một `media_job` (hữu ích khi upload video nặng đang ở trạng thái `queued`/`running`).",
        input_schema={
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "Mã media job (vd: 'mjob_...')"},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_attach_media_to_post",
        description=(
            "Dành cho ChatGPT / Gemini / Anti: Gắn hoặc thay thế hình ảnh đã chỉnh sửa / thiết kế mới vào bài viết hoặc slot kế hoạch Anti đã tạo "
            "(nhận mã bài như 'KH-028', '#KH-028' hoặc 'post_...'). Hỗ trợ truyền `image_url`, mảng `image_urls`, hoặc `image_base64`. "
            "Server Xeon tự động tẩy sạch 100% nhãn AI/C2PA/EXIF/XMP trước khi gắn vào bài và đồng bộ tức thì lên giao diện Hub."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Số hiệu bài viết hoặc ID (vd: 'KH-028', '#KH-028', 'post_...')"},
                "image_url": {"type": "string", "description": "URL ảnh HTTPS công khai cần nạp vào bài"},
                "image_urls": {"type": "array", "items": {"type": "string"}, "description": "Danh sách nhiều URL ảnh (nếu lên bài carousel nhiều ảnh)"},
                "image_base64": {"type": "string", "description": "Dữ liệu ảnh mã hóa base64 (có hoặc không có tiền tố data:image/...;base64,)"},
                "images_base64": {"type": "array", "items": {"type": "string"}, "description": "Mảng nhiều ảnh base64 (cho Gemini / AI Studio)"},
                "inline_data": {
                    "type": "object",
                    "description": "Ảnh inline chuẩn Gemini ({mime_type: 'image/png', data: '<base64>'})",
                    "properties": {
                        "mime_type": {"type": "string"},
                        "data": {"type": "string"},
                    },
                },
                "filename": {"type": "string", "description": "Tên file gợi ý (vd: 'edited_kh028.jpg')"},
                "local_upload_path": {
                    "type": "string",
                    "description": "Đường dẫn nội bộ của file đã có sẵn trong kho uploads trên Server (vd: '/app/uploads/2026-12/...' hoặc '2026-12/...' hoặc '/api/media/2026-12/...') kèm `eagle_id` (nếu có) — gắn trực tiếp không cần tải qua mạng.",
                },
                "eagle_id": {"type": "string", "description": "Mã Eagle ID gốc của ảnh (vd: 'MXE5AOAVC3Y8T') để giữ liên kết kho Eagle"},
                "mode": {"type": "string", "enum": ["replace", "append"], "description": "replace (mặc định: thay bộ ảnh hiện tại) hoặc append (thêm ảnh vào cuối)"},
                "replace_index": {"type": "integer", "description": "Chỉ thay 1 ảnh tại vị trí cụ thể trong bài nhiều ảnh (0 = ảnh đầu tiên, 1 = ảnh thứ hai...)"},
                "title": {"type": "string", "description": "Cập nhật luôn tiêu đề bài (tùy chọn)"},
                "caption": {"type": "string", "description": "Cập nhật luôn caption bài (tùy chọn)"},
                "first_comment": {"type": "string", "description": "Cập nhật luôn First Comment (tùy chọn)"},
                "photo_brief": {"type": "string", "description": "Ghi chú bố cục / brief hình ảnh (tùy chọn)"},
                "layout_preset": {"type": "string", "description": "Preset bố cục Mobile (1V, 1S, 2A, 3B, 4A, 4C)"},
                "handoff_note": {"type": "string", "description": "Ghi chú bàn giao (vd: Gemini/GPT đã chỉnh xong ảnh bìa)"},
                "next_actor": {"type": "string", "enum": list(hub.VALID_NEXT_ACTORS), "description": "Chuyền lượt xử lý tiếp theo (tùy chọn)"},
                "status": {"type": "string", "enum": list(hub.VALID_STATUSES), "description": "Đổi trạng thái bài (vd: 'review')"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_submit_ai_platform_strategy",
        description=(
            "Ghi bản Đúc kết Chiến lược Content thực chiến của AI (Anti / Gemini Web) cho RIÊNG TỪNG NỀN TẢNG "
            "('fb', 'threads', 'tiktok') lên tab Báo cáo & AI trên Web Hub (không trộn lẫn Facebook với Threads/TikTok)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "ID Dự án (vd: 'khai_hoan') hoặc 'all' cho Toàn hệ thống"},
                "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig"], "description": "Nền tảng đúc kết riêng biệt"},
                "channel_id": {"type": "string", "description": "ID Page/Kênh cụ thể (tùy chọn, để trống = toàn nền tảng đó)"},
                "days": {"type": "integer", "description": "Khung ngày phân tích (7, 14 hoặc 28)"},
                "executive_verdict": {"type": "string", "description": "Chẩn đoán cốt lõi dẫn chứng số liệu thật"},
                "winning_formula": {"type": "string", "description": "Công thức bài thắng gắn với thuật toán nền tảng"},
                "weakness_to_fix": {"type": "string", "description": "Điểm nghẽn lớn nhất cần sửa ngay"},
                "voice_and_format_rule": {"type": "string", "description": "Quy tắc giọng văn & định dạng riêng của nền tảng"},
                "action_plan": {"type": "array", "items": {"type": "string"}, "description": "3 hành động cụ thể tuần này"},
                "next_post_ideas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "hook": {"type": "string"},
                            "format": {"type": "string"},
                            "rationale": {"type": "string"},
                        },
                    },
                    "description": "3 ý tưởng bài/clip mới kèm câu Hook viết sẵn",
                },
                "append_to_skill": {"type": "boolean", "description": "Ghi nối bài học vào [DAILY_LEARNINGS] của Skill nền tảng"},
            },
            "required": ["platform", "executive_verdict", "winning_formula", "action_plan"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_sync_web_derma_catalog",
        description=(
            "Đồng bộ trực tiếp sản phẩm dược mỹ phẩm & nhà thuốc mới nhất từ https://khaihoanderma.com (`WD-*`) "
            "và https://khaihoanpharma.com (`WP-*`) vào `Operation -> Sản phẩm lên Web` (hệ thống cũng đã tự động đồng bộ nền mỗi 5 phút)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "base_url": {"type": "string", "description": "Để trống hoặc 'all' để đồng bộ cả Derma + Pharma, hoặc truyền https://khaihoanderma.com / https://khaihoanpharma.com"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_search_web_products",
        description=(
            "READ-ONLY: Tra cứu kho Sản phẩm Web (`Operation -> Sản phẩm lên Web`: cả `Web KhaiHoanDerma` mã `WD-xxxx` và `Web KhaiHoanPharma` mã `WP-xxxx`). "
            "Hỗ trợ tìm trực tiếp theo Mã SP (`WD-3638`, `WP-1842`, `WD-N001`), tên SP, hoạt chất, tình trạng da (`query`), lọc theo danh mục (`category`), "
            "chỉ lấy hàng còn tồn (`in_stock_only=true`), và ưu tiên sản phẩm chưa từng lên bài Social (`unposted_only=true`)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Mã SP (vd: 'WD-3638', 'WP-1842') hoặc tên SP, hoạt chất, tình trạng da (vd: 'tretinoin', 'mụn ẩn', 'canxi')"},
                "category": {"type": "string", "description": "Danh mục trên web (vd: 'Trị Mụn', 'Chống Nắng', 'Chăm Sóc Da', 'Thuốc', 'Làm Sạch Da')"},
                "channel": {"type": "string", "description": "'all' (cả 2 web, mặc định), 'web_derma' hoặc 'web_pharma'"},
                "in_stock_only": {"type": "boolean", "description": "Mặc định true (chỉ lấy sản phẩm còn hàng trên web)"},
                "unposted_only": {"type": "boolean", "description": "Đặt true để lọc các sản phẩm chưa có bài đăng Social nào"},
                "limit": {"type": "integer", "description": "Số sản phẩm trả về (mặc định 25, tối đa 150)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_web_product_detail",
        description=(
            "READ-ONLY: Xem hồ sơ chi tiết 1 sản phẩm Web bằng Mã SP (`WD-3638`, `WP-1842`, `WD-N001`), `wc_id`, tên SP hoặc link web: "
            "trả về Mã SP (`ref_code`), Thành phần chính, Công dụng, Cách dùng chuẩn y khoa, Giá niêm yết, Tồn kho, bộ ảnh gốc HD và các bài Social đã lên."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "product_ref": {"type": "string", "description": "Mã SP ('WD-3638', 'WP-1842', 'WD-N001'), wc_id ('3537'), tên sản phẩm hoặc link web"},
            },
            "required": ["product_ref"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_spawn_social_post_from_product",
        description=(
            "Từ Mã SP Web (`WD-3638`, `WP-1842`...), tạo ngay bài viết Social (`fb`, `threads`, `tiktok`, `ig`) trong Content Hub: "
            "tự tải bộ ảnh HD của sản phẩm từ web về Xeon (chuyển WebP->JPEG & tẩy sạch 100% metadata), "
            "tự chọn Fanpage phù hợp và tự đặt link sản phẩm vào `first_comment` (giữ thân bài sạch link để ăn đề xuất)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "product_ref": {"type": "string", "description": "Mã SP ('WD-3638', 'WP-1842', 'WD-N001'), tên SP hoặc link web"},
                "profile_id": {"type": "string", "description": "Mã dự án (mặc định 'khai_hoan')"},
                "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig"], "description": "Nền tảng đăng (mặc định 'fb')"},
                "channel_id": {"type": "string", "description": "Mã Page/Kênh đích (để trống = tự chọn Page Dược mỹ phẩm-Khải Hoàn Derma)"},
                "title": {"type": "string", "description": "Tiêu đề quản lý trên Hub (tùy chọn)"},
                "caption": {"type": "string", "description": "Nội dung bài viết đã soạn theo giọng văn Page (không chèn link vào thân bài FB)"},
                "first_comment": {"type": "string", "description": "Nội dung First Comment chứa link SP (để trống = tự điền chuẩn link + giá niêm yết)"},
                "thread_parts": {"type": "array", "items": {"type": "string"}, "description": "Các tầng nối tiếp Tầng 2, Tầng 3 nếu đăng Threads"},
                "topic_tag": {"type": "string", "description": "Topic Tag cho Threads (không dấu #)"},
                "scheduled_date": {"type": "string", "description": "Ngày đăng YYYY-MM-DD"},
                "scheduled_time": {"type": "string", "description": "Giờ đăng HH:MM (mặc định '09:30')"},
                "max_images": {"type": "integer", "description": "Số ảnh SP tải từ web gắn vào bài (1–6, mặc định 3 cho bố cục 3B)"},
                "image_indices": {"type": "array", "items": {"type": "integer"}, "description": "Chọn chỉ số ảnh cụ thể trong gallery SP (0, 1, 2...)"},
                "layout_preset": {"type": "string", "description": "Preset bố cục Mobile (1V, 1S, 2A, 3B, 4A, 4C)"},
                "status": {"type": "string", "enum": ["idea", "draft", "review", "approved"], "description": "Trạng thái bài tạo ra (mặc định 'review')"},
            },
            "required": ["product_ref"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_get_unified_strategy_brief",
        description=(
            "Lay bao cao du lieu hop nhat 2 chieu lay Content Hub lam trung tam: "
            "Paid Ads live/snapshot tu Ads Cockpit (spend, CPL, winners, losers, closing_gap, ads_playbook, watchdog_alerts) "
            "+ Organic Content Views/Top/Flop Posts + Social Comments + FB Inbox Leads (SĐT/dat lich) + Ops Campaigns. "
            "Phan luong nghiem ngat theo project_id / channel_id / page_id / profile_id de khong bao gio lan du an. "
            "Sau khi phan tich xong, Anti co the luu chien luoc ve Hub qua hub_submit_ai_platform_strategy."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "Profile/Du an tren Content Hub (vd: khai_hoan)."},
                "project_id": {"type": "string", "description": "Project ID ben Ads Cockpit (vd: khai-hoan-skincare, khai-hoan-derma)."},
                "channel_id": {"type": "string", "description": "Channel ID cu the tren Hub (vd: ch_fb_khsk_pt, ch_fb_derma)."},
                "page_id": {"type": "string", "description": "Facebook Page ID cu the."},
                "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "all"], "default": "fb"},
                "days": {"type": "integer", "default": 14},
                "live_meta": {"type": "boolean", "default": False, "description": "True de ep Cockpit keo so Meta Graph API live moi nhat."},
            },
        },
    ),
    types.Tool(
        name="hub_get_project_frame",
        description=(
            "READ-ONLY (0 popup xác nhận trên Gemini Web): Đọc toàn bộ Khung Dự Án của người dùng trong 1 lệnh duy nhất — "
            "danh sách Dự án & Page/Kênh được phân quyền (kèm Persona & Brand Voice), các Page đang thiếu bài hôm nay, "
            "Hook gần nhất để chống trùng, danh sách bài viết `#KH-xxx` (kèm `photo_brief`, `media_urls`, `next_actor`, `owner_agent`), "
            "các bài đang tới lượt Gemini (`gemini_turn_posts`), bộ Skill nền tảng mới nhất và mẫu sản phẩm Web Derma/Pharma (`WD-*`, `WP-*`)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "Mã dự án (vd: 'khai_hoan', để trống = toàn bộ dự án tài khoản được phân quyền)"},
                "channel_id": {"type": "string", "description": "Mã Page/Kênh cụ thể (tùy chọn)"},
                "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "web", ""], "description": "Lọc nền tảng"},
                "status": {"type": "string", "enum": ["idea", "draft", "review", "approved", "filled", "posted", ""], "description": "Lọc trạng thái bài"},
                "date": {"type": "string", "description": "Lọc ngày YYYY-MM-DD (tùy chọn)"},
                "limit": {"type": "integer", "description": "Số bài viết trả về (mặc định 35, tối đa 100)"},
            },
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="hub_gemini_save_project_work",
        description=(
            "Dành cho Gemini / GPT làm việc trên Khung Dự Án qua khung chat: Tạo mới, sửa bài `#KH-xxx`, hoặc đẩy cả lô bài kế hoạch tuần (`items: [...]`) "
            "trong 1 lần xác nhận duy nhất. Tự gán `owner_agent='gemini'`, tự kiểm duyệt Hook <=125 ký tự & từ cấm y khoa. "
            "Nếu truyền `product_ref` ('WD-3638', 'WP-1842'...), Xeon tự kéo ảnh HD sản phẩm sạch metadata + điền link vào `first_comment`; "
            "nếu truyền `photo_brief` cần ảnh phòng khám thật, tự chuyển `next_actor='anti'` để Anti đóng ảnh Eagle."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "post_id": {"type": "string", "description": "Truyền mã '#KH-xxx' hoặc 'post_...' nếu muốn cập nhật bài có sẵn (để trống = tạo bài mới)"},
                "profile_id": {"type": "string", "description": "Mã dự án (mặc định 'khai_hoan')"},
                "channel_id": {"type": "string", "description": "Mã Page/Kênh đích"},
                "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "web"], "description": "Nền tảng (mặc định 'fb')"},
                "product_ref": {"type": "string", "description": "Mã sản phẩm Web ('WD-3638', 'WP-1842'...) để tự kéo ảnh HD sạch metadata"},
                "title": {"type": "string", "description": "Tiêu đề quản lý bài viết trên Khung Dự Án"},
                "caption": {"type": "string", "description": "Nội dung bài đăng (Hook 2 dòng đầu <=125 ký tự, 0 link ngoài trên FB)"},
                "first_comment": {"type": "string", "description": "Nội dung First Comment chứa link sản phẩm / đặt lịch"},
                "thread_parts": {"type": "array", "items": {"type": "string"}, "description": "Chuỗi các tầng tiếp theo nếu là bài Threads"},
                "video_script": {"type": "string", "description": "Kịch bản quay nếu là Reels / TikTok"},
                "angle_note": {"type": "string", "description": "Góc tiếp cận của bài"},
                "photo_brief": {"type": "string", "description": "Mô tả ảnh thật cần Anti bốc từ kho Eagle 20.918 ảnh"},
                "layout_preset": {"type": "string", "description": "Bố cục Mobile (1V, 1S, 2A, 3B, 4A, 4C)"},
                "scheduled_date": {"type": "string", "description": "Ngày đăng YYYY-MM-DD"},
                "scheduled_time": {"type": "string", "description": "Giờ đăng HH:MM (mặc định '09:30')"},
                "status": {"type": "string", "enum": ["idea", "draft", "review", "approved"], "description": "Trạng thái (mặc định 'review')"},
                "next_actor": {"type": "string", "enum": list(hub.VALID_NEXT_ACTORS), "description": "Chuyền lượt tiếp theo ('anti', 'human', 'gpt', 'gemini', 'done')"},
                "handoff_note": {"type": "string", "description": "Ghi chú bàn giao trên bài"},
                "owner_agent": {"type": "string", "description": "Mặc định 'gemini'"},
                "items": {
                    "type": "array",
                    "description": "Mảng nhiều bài viết khi lập kế hoạch đa Page / cả tuần trong 1 lệnh duy nhất",
                    "items": {"type": "object"},
                },
            },
            "additionalProperties": False,
        },
    ),
]

# Attach standard MCP ToolAnnotations to every tool so Gemini Web / Claude / ChatGPT:
#   1) Auto-executes all Read-Only tools (`readOnlyHint=True`) with ZERO confirmation prompts!
#   2) Recognizes all workspace draft/action tools as closed-domain & non-destructive (`destructiveHint=False`, `openWorldHint=False`).
_READ_ONLY_MCP_TOOLS = {
    "hub_get_project_frame",
    "hub_get_unified_strategy_brief",
    "agent_read_messages",
    "hub_get_media_job",
    "hub_discover_chrome_profiles",
    "hub_list_profiles",
    "hub_morning_brief",
    "hub_eagle_fetch_images",
    "hub_list_posts",
    "hub_list_dev_tasks",
    "hub_list_dev_repos",
    "hub_list_project_updates",
    "hub_get_it_infrastructure",
    "hub_get_project_anti_context",
    "hub_list_project_comments",
    "hub_list_shop_notes",
    "hub_list_devices",
    "hub_list_skills",
    "hub_get_workbench",
    "hub_list_knowledge_categories",
    "hub_list_knowledge",
    "hub_get_post_context",
    "hub_list_connected_chromes",
    "hub_get_telemetry_report",
    "hub_get_channel_metrics",
    "hub_list_threads_comments",
    "hub_daily_performance_summary",
    "hub_list_hot_threads",
    "hub_get_fb_production_queue",
    "hub_check_anti_task",
    "hub_search_web_products",
    "hub_get_web_product_detail",
}
_DESTRUCTIVE_MCP_TOOLS = {"hub_rollback_skill"}

for _idx, _t in enumerate(TOOLS):
    _is_ro = _t.name in _READ_ONLY_MCP_TOOLS
    _is_dest = _t.name in _DESTRUCTIVE_MCP_TOOLS
    TOOLS[_idx] = _t.model_copy(
        update={
            "annotations": types.ToolAnnotations(
                title=_t.name,
                readOnlyHint=_is_ro,
                destructiveHint=_is_dest if not _is_ro else False,
                idempotentHint=True,
                openWorldHint=False,
            )
        }
    )


async def _dispatch_async(name: str, args: dict) -> object:
    if name == "hub_discover_chrome_profiles":
        return hub.discover_chrome_profiles()
    if name == "hub_list_profiles":
        mcp_u = _CURRENT_MCP_USER.get()
        profs = hub.list_profiles()
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            profs = [auth.filter_profile_channels_for_user(mcp_u, p) for p in profs if auth.can_access_profile(mcp_u, p["id"])]
        return profs
    if name == "hub_upsert_profile":
        res = hub.upsert_profile(
            profile_id=args["profile_id"],
            name=args["name"],
            chrome_profile_dir=args["chrome_profile_dir"],
            chrome_profile_name=args.get("chrome_profile_name", ""),
            eagle_tag=args.get("eagle_tag", ""),
            brand_voice=args.get("brand_voice", ""),
            accounts=args.get("accounts"),
            urls=args.get("urls"),
            channels=args.get("channels"),
            routing_keywords=args.get("routing_keywords"),
        )
        if args.get("routing_keywords") is not None:
            with hub.get_db() as db:
                hub.auto_route_social_assets(db)
        await broadcast_event("profiles_updated", res)
        return res
    if name == "hub_open_chrome_profile":
        return hub.launch_real_chrome(args["chrome_profile_dir"], args.get("url", "https://www.facebook.com/"))
    if name == "hub_morning_brief":
        return hub.morning_brief(args.get("date", ""))
    if name == "hub_eagle_fetch_images":
        return hub.eagle_fetch_unused(tag=args.get("tag", ""), limit=int(args.get("limit", 15)))
    if name == "hub_list_posts":
        mcp_u = _CURRENT_MCP_USER.get()
        posts = hub.list_posts(date_str=args.get("date", ""), profile_id=args.get("profile_id", ""), status=args.get("status", ""))
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            posts = [p for p in posts if auth.can_access_channel(mcp_u, p["profile_id"], p.get("channel_id", ""), require_channel=True)]
        return posts
    if name == "hub_upsert_post":
        mcp_u = _CURRENT_MCP_USER.get()
        raw_post_id = str(args.get("post_id") or "").strip()
        if raw_post_id:
            ex = hub.get_post(raw_post_id)
            req_prof = str(args.get("profile_id") or ex["profile_id"]).strip()
            eff_ch_id = _resolve_user_channel(mcp_u, req_prof, str(args.get("channel_id") or ex.get("channel_id") or ""))
            patch_f: dict[str, Any] = {}
            if "profile_id" in args and str(args.get("profile_id") or "").strip():
                patch_f["profile_id"] = req_prof
            if "platform" in args and str(args.get("platform") or "").strip():
                patch_f["platform"] = str(args["platform"]).strip()
            if eff_ch_id:
                patch_f["channel_id"] = eff_ch_id
            for sk in (
                "title",
                "caption",
                "pillar",
                "post_format",
                "eagle_id",
                "image_path",
                "scheduled_date",
                "scheduled_time",
                "status",
                "owner_agent",
                "next_actor",
                "handoff_note",
                "angle_note",
                "cluster_id",
                "cluster_topic",
                "notes",
            ):
                if sk in args and args[sk] is not None:
                    patch_f[sk] = str(args[sk])
            if "owner_agent" not in patch_f:
                patch_f["owner_agent"] = gemini_project_bridge.resolve_default_agent_name(mcp_u, "", ex.get("owner_agent") or "anti")
            if "media" in args and isinstance(args.get("media"), list):
                patch_f["media"] = args["media"]
            if "platform_meta" in args and isinstance(args.get("platform_meta"), dict):
                patch_f["platform_meta"] = args["platform_meta"]
            res = hub.update_post(ex["id"], patch_f)
        else:
            if not args.get("profile_id") or not args.get("platform"):
                raise ValueError("Khi tạo bài mới (không truyền `post_id`), cần truyền đầy đủ `profile_id` và `platform`.")
            eff_ch_id = _resolve_user_channel(mcp_u, args["profile_id"], args.get("channel_id", ""))
            res = hub.upsert_post(
                profile_id=args["profile_id"],
                platform_name=args["platform"],
                caption=args.get("caption", ""),
                title=args.get("title", ""),
                pillar=args.get("pillar", "knowledge"),
                post_format=args.get("post_format", "single_image"),
                eagle_id=args.get("eagle_id", ""),
                image_path=args.get("image_path", ""),
                media=args.get("media"),
                scheduled_date=args.get("scheduled_date", ""),
                scheduled_time=args.get("scheduled_time", "09:00"),
                status=args.get("status", "draft"),
                owner_agent=gemini_project_bridge.resolve_default_agent_name(mcp_u, args.get("owner_agent", ""), "anti"),
                channel_id=eff_ch_id,
                next_actor=args.get("next_actor", ""),
                handoff_note=args.get("handoff_note", ""),
                angle_note=args.get("angle_note", ""),
                cluster_id=args.get("cluster_id", ""),
                cluster_topic=args.get("cluster_topic", ""),
                platform_meta=args.get("platform_meta"),
                notes=args.get("notes", ""),
                post_id="",
            )
        audit = hub.audit_post_content(res.get("caption", ""), res["platform"])
        res["audit"] = audit
        if audit["warnings"]:
            res["platform_warnings"] = audit["warnings"]
        await broadcast_event("posts_updated", res)
        return res
    if name == "hub_batch_approve_plan":
        res = hub.batch_approve_posts(
            date_str=args.get("date", ""),
            profile_id=args.get("profile_id", ""),
            only_review=bool(args.get("only_review", True)),
            cluster_id=args.get("cluster_id", ""),
            include_overdue=bool(args.get("include_overdue", False)),
        )
        await broadcast_event("posts_updated", res)
        return res
    if name == "hub_reschedule_posts":
        mcp_u = _CURRENT_MCP_USER.get()
        req_pid = str(args.get("profile_id") or "").strip()
        if mcp_u and req_pid and not auth.can_access_profile(mcp_u, req_pid):
            raise PermissionError("Bạn không có quyền chỉnh lịch Dự án này.")
        also_app = bool(args.get("also_approve", False))
        if also_app and mcp_u and not auth.can_approve_posts(mcp_u):
            raise PermissionError("Tài khoản của bạn không có quyền tự chuyển bài sang Đã duyệt (chỉ chỉnh lịch).")
        res = await asyncio.to_thread(
            hub.reschedule_posts,
            items=args.get("items") if isinstance(args.get("items"), list) else None,
            post_id=str(args.get("post_id") or ""),
            scheduled_date=str(args.get("scheduled_date") or ""),
            scheduled_time=str(args.get("scheduled_time") or ""),
            post_ids=[str(x) for x in args["post_ids"]] if isinstance(args.get("post_ids"), list) else None,
            profile_id=req_pid,
            channel_id=str(args.get("channel_id") or ""),
            platform=str(args.get("platform") or ""),
            only_overdue=bool(args.get("only_overdue", False)),
            start_date=str(args.get("start_date") or ""),
            time_slots=[str(x) for x in args["time_slots"]] if isinstance(args.get("time_slots"), list) else None,
            also_approve=also_app,
        )
        await broadcast_event("posts_updated", {"rescheduled": res.get("updated_count", 0)})
        return res
    if name == "hub_duplicate_post":
        res = hub.duplicate_post(
            post_id=args["post_id"],
            target_platform=args.get("target_platform", ""),
            target_date=args.get("target_date", ""),
        )
        await broadcast_event("posts_updated", res)
        return res
    if name == "hub_fill_post":
        res = hub.fill_post_in_real_chrome(post_id=args["post_id"], auto_publish=bool(args.get("auto_publish", False)))
        await broadcast_event("posts_updated", res)
        return res
    if name == "hub_mark_posted":
        post = hub.update_post(args["post_id"], {"status": "posted", "post_url": args.get("post_url", "")})
        if post.get("eagle_id"):
            try:
                hub.eagle_mark_posted(post["eagle_id"], args.get("post_url", ""))
            except Exception:
                pass
        await broadcast_event("posts_updated", post)
        return post
    if name == "agent_post_message":
        res = hub.post_agent_message(
            sender=args["sender"],
            recipient=args["recipient"],
            content=args["content"],
            topic=args.get("topic", ""),
            post_id=args.get("post_id", ""),
        )
        await broadcast_event("message_created", res)
        return res
    if name == "agent_read_messages":
        return hub.read_agent_messages(
            recipient=args.get("recipient", ""),
            unread_only=bool(args.get("unread_only", False)),
            mark_read=bool(args.get("mark_read", False)),
            limit=int(args.get("limit", 30)),
        )
    if name == "hub_list_dev_tasks":
        return hub.list_dev_tasks(
            status=args.get("status", ""),
            module=args.get("module", ""),
            task_type=args.get("task_type", ""),
            repo_id=args.get("repo_id", ""),
            assignee_id=args.get("assignee_id", ""),
        )
    if name == "hub_upsert_dev_task":
        res = hub.upsert_dev_task(
            title=args["title"],
            module=args.get("module", ""),
            task_type=args.get("task_type", "feature"),
            priority=args.get("priority", "medium"),
            status=args.get("status", "backlog"),
            due_date=args.get("due_date", ""),
            git_link=args.get("git_link", ""),
            description=args.get("description", ""),
            test_notes=args.get("test_notes", ""),
            created_by="mcp_agent",
            task_id=args.get("task_id", ""),
            repo_id=args.get("repo_id", ""),
            related_repos=args.get("related_repos"),
            branch_name=args.get("branch_name", ""),
            target_env=args.get("target_env", ""),
            checklist=args.get("checklist"),
            env_commands=args.get("env_commands", ""),
            result_summary=args.get("result_summary", ""),
        )
        await broadcast_event("dev_updated", res)
        return res
    if name == "hub_list_dev_repos":
        return hub.list_dev_repos(
            project_group=args.get("project_group", ""),
            needs_update_only=bool(args.get("needs_update_only", False)),
        )
    if name == "hub_upsert_dev_repo":
        res = hub.upsert_dev_repo(
            repo_id=args.get("repo_id", ""),
            name=args["name"],
            full_name=args.get("full_name", ""),
            project_group=args.get("project_group", ""),
            provider=args.get("provider", ""),
            account_label=args.get("account_label", ""),
            html_url=args.get("html_url", ""),
            clone_url=args.get("clone_url", ""),
            default_branch=args.get("default_branch", "main"),
            language=args.get("language", ""),
            is_private=bool(args.get("is_private", False)),
            description=args.get("description", ""),
            deploy_url=args.get("deploy_url", ""),
            deploy_target=args.get("deploy_target", ""),
            server_path=args.get("server_path", ""),
            update_commands=args.get("update_commands", ""),
            health_url=args.get("health_url", ""),
            current_version=args.get("current_version", ""),
            linked_repos=args.get("linked_repos"),
            architecture_doc=args.get("architecture_doc", ""),
        )
        await broadcast_event("dev_updated", res)
        return res
    if name == "hub_list_project_updates":
        return hub.list_project_updates(
            repo_id=args.get("repo_id", ""),
            project_group=args.get("project_group", ""),
            status=args.get("status", ""),
            limit=int(args.get("limit", 100)),
        )
    if name == "hub_upsert_project_update":
        res = hub.upsert_project_update(
            update_id=args.get("update_id", ""),
            title=args["title"],
            repo_id=args.get("repo_id", ""),
            project_group=args.get("project_group", ""),
            version_tag=args.get("version_tag", ""),
            commit_sha=args.get("commit_sha", ""),
            branch_name=args.get("branch_name", ""),
            environment=args.get("environment", "production"),
            update_type=args.get("update_type", "release"),
            status=args.get("status", "planned"),
            changelog=args.get("changelog", ""),
            run_commands=args.get("run_commands", ""),
            rollback_plan=args.get("rollback_plan", ""),
            verify_url=args.get("verify_url", ""),
            linked_task_ids=args.get("linked_task_ids"),
            created_by="mcp_agent",
            deployed_by="Anti Agent" if args.get("status") == "deployed" else "",
        )
        await broadcast_event("dev_updated", res)
        return res
    if name == "hub_get_it_infrastructure":
        return await asyncio.to_thread(it_workspace.get_it_workspace_payload, bool(args.get("force_probe", False)))
    if name == "hub_get_project_anti_context":
        return await asyncio.to_thread(
            it_workspace.build_anti_project_context,
            project_refs=str(args.get("projects") or ""),
            comment_id=str(args.get("comment_id") or ""),
            include_linked=bool(args.get("include_linked", True)),
        )
    if name == "hub_list_project_comments":
        return await asyncio.to_thread(
            it_workspace.list_project_comments,
            project_id=str(args.get("project_id") or ""),
            status=str(args.get("status") or ""),
            assignee=str(args.get("assignee") or ""),
            limit=int(args.get("limit") or 100),
        )
    if name == "hub_post_project_comment":
        mcp_u = _CURRENT_MCP_USER.get()
        actor_name = (mcp_u.get("display_name") if mcp_u else "") or "Anti Agent"
        actor_id = (mcp_u.get("id") if mcp_u else "") or "anti"
        cid_arg = str(args.get("comment_id") or "").strip()
        if cid_arg:
            patch_fields = {
                k: args[k]
                for k in ("content", "kind", "status", "assignee_name", "repo_id", "resolution_note", "commit_sha")
                if k in args and args[k] is not None
            }
            res = await asyncio.to_thread(it_workspace.update_project_comment, cid_arg, patch_fields)
        else:
            res = await asyncio.to_thread(
                it_workspace.add_project_comment,
                project_id=str(args.get("project_id") or "PRJ-01"),
                content=str(args.get("content") or ""),
                author_name=actor_name,
                author_id=actor_id,
                kind=str(args.get("kind") or "task"),
                status=str(args.get("status") or "open"),
                assignee_name=str(args.get("assignee_name") or ""),
                repo_id=str(args.get("repo_id") or ""),
            )
        await broadcast_event("dev_updated", {"comment": res})
        return res
    if name == "hub_list_shop_notes":
        pid_arg = str(args.get("profile_id") or "").strip()
        if pid_arg in ("ops_ads", "ads_fb"):
            return hub.list_notes(scope="ops_ads")
        return hub.list_notes(scope="shop", profile_id=pid_arg)
    if name == "hub_upsert_shop_note":
        pid_arg = str(args.get("profile_id") or "").strip()
        is_ops_ads = pid_arg in ("ops_ads", "ads_fb")
        res = hub.upsert_note(
            scope="ops_ads" if is_ops_ads else "shop",
            owner_user_id="mcp_agent",
            profile_id="" if is_ops_ads else pid_arg,
            title=args["title"],
            category=args.get("category", "structure"),
            content=args.get("content", ""),
            is_pinned=bool(args.get("is_pinned", False)),
            note_id=args.get("note_id", ""),
        )
        await broadcast_event("notes_updated", {"scope": "ops_ads" if is_ops_ads else "shop", "profile_id": "" if is_ops_ads else pid_arg, "id": res["id"]})
        return res
    if name == "hub_list_devices":
        return hub.list_device_bindings(profile_id=args.get("profile_id", ""))
    if name == "hub_list_skills":
        return hub.list_platform_skills(platform_name=args.get("platform", ""))
    if name == "hub_upsert_skill":
        res = hub.upsert_platform_skill(
            platform_name=str(args.get("platform") or ""),
            name=str(args.get("name") or ""),
            description=str(args.get("description") or ""),
            template=str(args.get("template") or ""),
            rules=args.get("rules"),
            prompt_guide=str(args.get("prompt_guide") or ""),
            skill_id=str(args.get("skill_id") or ""),
            daily_learnings=args.get("daily_learnings") if "daily_learnings" in args else None,
            append_daily=bool(args.get("append_daily", False)),
            overwrite_core=bool(args.get("overwrite_core", False)),
            change_note=str(args.get("change_note") or ""),
            updated_by="mcp_agent",
        )
        await broadcast_event("profiles_updated", res)
        return res
    if name == "hub_daily_performance_summary":
        return hub.get_daily_performance_summary(
            profile_id=str(args.get("profile_id") or ""),
            days=int(args.get("days", 1) or 1),
        )
    if name == "hub_rollback_skill":
        res = hub.rollback_platform_skill(
            skill_id=str(args["skill_id"]),
            version_id=str(args.get("version_id") or ""),
            updated_by="mcp_agent",
        )
        await broadcast_event("profiles_updated", res.get("skill") or {"skill_id": args["skill_id"]})
        return res
    if name == "hub_list_hot_threads":
        res = hub.list_hot_threads(
            profile_id=str(args.get("profile_id") or ""),
            status=str(args.get("status", "new")),
            limit=int(args.get("limit", 20) or 20),
            include_unassigned=True,
        )
        mcp_u = _CURRENT_MCP_USER.get()
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            res["items"] = [
                it for it in (res.get("items") or [])
                if it.get("profile_id") and _user_has_platform_channel(mcp_u, it["profile_id"], "threads")
            ]
        return res
    if name == "hub_save_hot_thread_reply":
        res = hub.save_hot_thread_reply(
            hot_id=str(args["id"]),
            drafted_reply=str(args.get("drafted_reply") or ""),
            status=str(args.get("status") or ""),
        )
        await broadcast_event("hot_threads_updated", res.get("item") or {"id": args["id"]})
        return res
    if name == "hub_batch_create_posts":
        mcp_u = _CURRENT_MCP_USER.get()
        def_owner = gemini_project_bridge.resolve_default_agent_name(mcp_u, "", "mcp_agent")
        created = hub.batch_create_posts(args.get("items") or [], default_owner=def_owner)
        warned = []
        for p in created:
            au = hub.audit_post_content(p.get("caption", ""), p["platform"])
            if au["warnings"]:
                warned.append({"post_id": p["id"], "platform": p["platform"], "warnings": au["warnings"]})
        await broadcast_event("posts_updated", {"batch_count": len(created)})
        return {"created_count": len(created), "posts": created, "platform_warnings": warned}
    if name == "hub_get_post_context":
        mcp_u = _CURRENT_MCP_USER.get()
        ctx = hub.get_post_context(args["post_id"])
        p_obj = ctx.get("post") or {}
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            if not auth.can_access_channel(mcp_u, p_obj.get("profile_id", ""), p_obj.get("channel_id", ""), require_channel=True):
                raise PermissionError("Tài khoản không có quyền xem bài viết của Page / Dự án này.")
        pub_base = os.environ.get("CONTENT_HUB_PUBLIC_URL", "").strip().rstrip("/") or "https://hub.khaihoanderma.com"
        for m in p_obj.get("media") or []:
            if isinstance(m, dict) and str(m.get("url") or "").startswith("/"):
                m["public_url"] = f"{pub_base}{m['url']}"
        return ctx
    if name == "hub_get_workbench":
        mcp_u = _CURRENT_MCP_USER.get()
        snap = hub.get_workbench_snapshot(actor=args.get("actor", ""))
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            snap["profiles"] = [
                auth.filter_profile_channels_for_user(mcp_u, pr)
                for pr in (snap.get("profiles") or [])
                if auth.can_access_profile(mcp_u, pr["id"])
            ]
            for k_list in ("my_turn_posts", "recent_posts"):
                if isinstance(snap.get(k_list), list):
                    snap[k_list] = [
                        p for p in snap[k_list]
                        if auth.can_access_channel(mcp_u, p.get("profile_id", ""), p.get("channel_id", ""), require_channel=True)
                    ]
        return snap
    if name == "hub_list_knowledge_categories":
        return hub.list_knowledge_categories()
    if name == "hub_upsert_knowledge_category":
        res = hub.upsert_knowledge_category(
            name=args["name"],
            icon=args.get("icon", "📁"),
            parent_id=args.get("parent_id", ""),
            description=args.get("description", ""),
            sort_order=int(args.get("sort_order", 0)),
            category_id=args.get("category_id", ""),
        )
        await broadcast_event("profiles_updated", res)
        return res
    if name == "hub_list_knowledge":
        return hub.list_knowledge(
            category=args.get("category", ""),
            search=args.get("search", ""),
            include_children=bool(args.get("include_children", False)),
        )
    if name == "hub_upsert_knowledge":
        res = hub.upsert_knowledge(
            title=args["title"],
            category=args.get("category", "eeat"),
            content=args.get("content", ""),
            tags=args.get("tags", ""),
            updated_by=args.get("updated_by", "mcp_agent"),
            knowledge_id=args.get("knowledge_id", ""),
        )
        await broadcast_event("profiles_updated", res)
        return res
    if name == "hub_handoff_work":
        mcp_u = _CURRENT_MCP_USER.get()
        existing_p = hub.get_post(args["post_id"])
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            if not auth.can_access_channel(mcp_u, existing_p.get("profile_id", ""), existing_p.get("channel_id", ""), require_channel=True):
                raise PermissionError("Tài khoản không có quyền cập nhật bài viết của Page / Dự án này.")
        res = hub.handoff_work(
            post_id=args["post_id"],
            next_actor=args["next_actor"],
            handoff_note=args.get("handoff_note", ""),
            owner_agent=args.get("owner_agent", ""),
            status=args.get("status", ""),
            title=args.get("title", ""),
            caption=args.get("caption", ""),
            angle_note=args.get("angle_note", ""),
            notes=args.get("notes", ""),
            platform_meta=args.get("platform_meta"),
            cluster_id=args.get("cluster_id", ""),
            cluster_topic=args.get("cluster_topic", ""),
        )
        audit = hub.audit_post_content(res.get("caption", ""), res["platform"])
        res["audit"] = audit
        if audit["warnings"]:
            res["platform_warnings"] = audit["warnings"]
        await broadcast_event("posts_updated", res)
        return res
    if name == "hub_spawn_topic_cluster":
        res = hub.spawn_topic_cluster(
            profile_id=args["profile_id"],
            topic=args["topic"],
            variants=args.get("variants") if isinstance(args.get("variants"), list) else None,
            scheduled_date=args.get("scheduled_date", ""),
            pillar=args.get("pillar", "knowledge"),
            platforms=args.get("platforms") if isinstance(args.get("platforms"), list) else None,
            channel_ids=args.get("channel_ids") if isinstance(args.get("channel_ids"), list) else None,
            status=args.get("status", "draft"),
            owner_agent=args.get("owner_agent", "anti"),
            next_actor=args.get("next_actor", "anti"),
        )
        await broadcast_event("posts_updated", {"cluster_id": res["cluster_id"], "created_count": res["created_count"]})
        return res
    if name == "hub_get_channel_metrics":
        rec_items = args.get("record_items")
        recorded = None
        if isinstance(rec_items, list) and rec_items:
            if not args.get("profile_id"):
                raise ValueError("Cần truyền profile_id khi ghi nhận record_items.")
            recorded = hub.record_channel_metrics_snapshot(
                profile_id=args["profile_id"],
                items=rec_items,
                snapshot_date=args.get("snapshot_date", ""),
                source="mcp_agent",
            )
            await broadcast_event("devices_updated", {"metrics_recorded": recorded["recorded_count"]})
        dash = hub.get_channel_metrics_dashboard(
            profile_id=args.get("profile_id", ""),
            days=int(args.get("days", 14)),
        )
        if recorded:
            dash["recorded"] = recorded
        return dash
    if name == "hub_fb_graph_publish":
        res = await asyncio.to_thread(
            hub.smart_publish_facebook_post,
            post_id=args["post_id"],
            schedule_on_meta=bool(args.get("schedule_on_meta", False)),
            force_mode=str(args.get("force_mode") or ""),
            actor_name="anti",
        )
        await broadcast_event("posts_updated", res.get("post") or {"post_id": args["post_id"]})
        return res
    if name == "hub_list_threads_comments":
        pid = str(args.get("profile_id") or "")
        items = hub.list_social_comments(
            profile_id=pid,
            platform_name="threads",
            status=str(args.get("status") or ""),
            limit=int(args.get("limit") or 60),
        )
        return {"summary": hub.get_threads_inbox_summary(profile_id=pid), "comments": items}
    if name == "hub_reply_threads_comment":
        res = await asyncio.to_thread(
            hub.draft_or_send_comment_reply,
            comment_id=args["comment_id"],
            reply_text=str(args.get("reply_text") or ""),
            action=str(args.get("action") or "draft"),
            actor="anti",
        )
        await broadcast_event("threads_comments_updated", res.get("comment") or {"id": args["comment_id"]})
        return res
    if name == "hub_crosspost_tiktok_to_reels":
        res = hub.crosspost_tiktok_helper(args) if hasattr(hub, "crosspost_tiktok_helper") else hub.cross_post_video_to_fb_reels(
            post_id=args["post_id"],
            target_channel_ids=args.get("target_channel_ids") if isinstance(args.get("target_channel_ids"), list) else None,
            first_comment=str(args.get("first_comment") or ""),
            scheduled_date=str(args.get("scheduled_date") or ""),
        )
        await broadcast_event("posts_updated", {"crossposted_reels": res["created_count"]})
        return res
    if name == "hub_auto_route_assets":
        res = hub.apply_ai_asset_routes(
            assignments=args.get("assignments") if isinstance(args.get("assignments"), list) else None,
            rerun_heuristics=bool(args.get("rerun_heuristics", True)),
        )
        res["projects"] = [
            {"id": p["id"], "name": p["name"], "eagle_tag": p.get("eagle_tag", ""), "routing_keywords": p.get("routing_keywords", "")}
            for p in hub.list_profiles()
        ]
        await broadcast_event("profiles_updated", {"ai_routed": res["ai_applied"]})
        return res
    if name == "hub_sync_meta_bm_pages":
        bm_id = str(args.get("bm_id") or "").strip()
        if bm_id:
            res = await asyncio.to_thread(hub.sync_meta_bm_pages, bm_id)
            await broadcast_event("profiles_updated", res)
            return res
        bms = hub.list_meta_bm_connections()
        synced_results = []
        for b in bms:
            synced_results.append(await asyncio.to_thread(hub.sync_meta_bm_pages, b["id"]))
        out = {"ok": True, "bm_synced_count": len(synced_results), "results": synced_results, "pool": hub.list_social_assets_pool()["summary"]}
        await broadcast_event("profiles_updated", {"bm_synced_count": len(synced_results)})
        return out
    if name == "hub_list_connected_chromes":
        return {"devices": hub.list_device_bindings()}
    if name == "hub_get_telemetry_report":
        return hub.get_telemetry_report(profile_id=args.get("profile_id", ""))
    if name == "hub_submit_ai_platform_strategy":
        pl = str(args.get("platform") or "fb").strip().lower()
        pid_in = str(args.get("profile_id") or "all").strip() or "all"
        cid_in = str(args.get("channel_id") or "").strip()
        w_days = int(args.get("days") or 14)
        digest_payload = {
            "executive_verdict": str(args.get("executive_verdict") or "").strip(),
            "winning_formula": str(args.get("winning_formula") or "").strip(),
            "weakness_to_fix": str(args.get("weakness_to_fix") or "").strip(),
            "voice_and_format_rule": str(args.get("voice_and_format_rule") or "").strip(),
            "action_plan": [str(x) for x in (args.get("action_plan") or []) if str(x).strip()],
            "next_post_ideas": list(args.get("next_post_ideas") or []),
        }
        saved = hub.save_ai_platform_strategy_digest(
            profile_id=pid_in,
            platform_name=pl,
            digest=digest_payload,
            channel_id=cid_in,
            days=w_days,
            model_used="anti_mcp_agent",
            updated_by="anti_mcp",
        )
        if args.get("append_to_skill"):
            sks = hub.list_platform_skills(platform_name=pl)
            if sks:
                hub.upsert_platform_skill(
                    skill_id=sks[0]["id"],
                    daily_learnings=f"- [Anti MCP] {digest_payload['executive_verdict']} | {digest_payload['winning_formula']}"[:600],
                    append_daily=True,
                    overwrite_core=False,
                    change_note=f"Anti MCP Strategy ({pl})",
                    updated_by="anti_mcp",
                )
        await broadcast_event("skills_updated", {"platform": pl, "profile_id": pid_in})
        return saved
    if name == "hub_one_shot_threads_post":
        pid_in = str(args.get("post_id") or "").strip()
        prof_id = str(args.get("profile_id") or "khai_hoan").strip() or "khai_hoan"
        publish_now = bool(args.get("publish_now", False))
        auto_submit = bool(args.get("auto_submit", True))
        req_format = str(args.get("post_format") or "").strip().lower()
        req_photo_brief = str(args.get("photo_brief") or "").strip()
        req_handoff_note = str(args.get("handoff_note") or "").strip()

        if pid_in and not args.get("caption") and not args.get("title") and not args.get("thread_parts") and not args.get("topic_tag"):
            post = hub.get_post(pid_in)
            upd = {}
            if args.get("status"):
                upd["status"] = args["status"]
            if req_format:
                upd["post_format"] = req_format
            if req_handoff_note:
                upd["handoff_note"] = req_handoff_note
            if upd:
                post = hub.update_post(post["id"], upd)
        else:
            existing = hub.get_post(pid_in) if pid_in else None
            prof = hub.get_profile(existing["profile_id"] if existing else prof_id)
            ch_id = str(args.get("channel_id") or (existing.get("channel_id") if existing else "") or "").strip()
            if not ch_id:
                th_ch = next((c for c in (prof.get("channels") or []) if c.get("platform") == "threads" and c.get("active") is not False), None)
                if th_ch:
                    ch_id = str(th_ch["id"])
            prev_pm = dict((existing or {}).get("platform_meta") or {})
            if "topic_tag" in args:
                prev_pm["topic_tag"] = str(args.get("topic_tag") or "").strip().lstrip("#")
            if isinstance(args.get("thread_parts"), list):
                prev_pm["thread_parts"] = [str(x) for x in args["thread_parts"] if str(x).strip()]
            if req_photo_brief:
                prev_pm["photo_brief"] = req_photo_brief
            eff_caption = str(args.get("caption") if args.get("caption") is not None else ((existing or {}).get("caption") or "")).strip()
            eff_title = str(args.get("title") if args.get("title") is not None else ((existing or {}).get("title") or eff_caption[:65] or "Bài Threads")).strip()
            eff_format = req_format or str((existing or {}).get("post_format") or "single_image").strip().lower()
            has_existing_media = bool((existing or {}).get("media") or (existing or {}).get("image_path"))
            needs_media = (eff_format != "text_only") and not has_existing_media
            eff_status = str(args.get("status") or ("approved" if (publish_now and not needs_media) else ((existing or {}).get("status") or "review")))
            eff_next_actor = "anti" if needs_media else ("human" if eff_status == "review" else "")
            eff_handoff = req_handoff_note or (f"📸 [Cần ảnh Eagle]: {req_photo_brief}" if req_photo_brief else (f"📸 [Cần ảnh Eagle]: Chọn ảnh thật khớp chủ đề '{eff_title}'" if needs_media else ""))
            post = hub.upsert_post(
                profile_id=prof["id"],
                platform_name="threads",
                channel_id=ch_id,
                title=eff_title,
                caption=eff_caption,
                post_format=eff_format,
                scheduled_date=str(args.get("scheduled_date") or ((existing or {}).get("scheduled_date") or "")),
                scheduled_time=str(args.get("scheduled_time") or ((existing or {}).get("scheduled_time") or "09:00")),
                status="review" if needs_media else eff_status,
                owner_agent="gpt",
                next_actor=eff_next_actor,
                handoff_note=eff_handoff,
                platform_meta=prev_pm,
                post_id=existing["id"] if existing else "",
            )
            await broadcast_event("posts_updated", post)

        # HARD MEDIA SAFETY GUARD: block bare-text auto-publish unless post_format == 'text_only' or media already attached!
        post_fmt = str(post.get("post_format") or "single_image").strip().lower()
        has_media = bool(post.get("media") or post.get("image_path"))
        if publish_now and post_fmt != "text_only" and not has_media:
            brief_txt = req_photo_brief or req_handoff_note or str((post.get("platform_meta") or {}).get("photo_brief") or "").strip() or f"Chọn ảnh Eagle phù hợp cho bài '{post.get('title')}'"
            post = hub.update_post(post["id"], {
                "status": "review",
                "next_actor": "anti",
                "handoff_note": f"📸 [Tự khóa chờ Anti gắn ảnh Eagle]: {brief_txt}",
            })
            task = hub.create_anti_task(
                post_id=post["id"],
                brief=brief_txt,
                media_type="video" if post_fmt == "video" else ("carousel" if post_fmt == "carousel" else "image"),
                task_type="attach_media",
                profile_id=post["profile_id"],
                channel_id=post.get("channel_id", ""),
                requested_by="gpt",
            )
            msg = hub.post_agent_message(
                sender="gpt",
                recipient="anti",
                topic="media_request",
                post_id=post["id"],
                content=f"[BEEP Anti] Bài {post.get('ref_code') or post['id']} cần gắn ảnh Eagle trước khi đăng: {brief_txt}",
            )
            await broadcast_event("posts_updated", post)
            await broadcast_event("anti_task_created", task)
            await broadcast_event("message_created", msg)
            return {
                "ok": True,
                "published": False,
                "blocked_no_media": True,
                "reason": "ĐÃ KHÓA ĐĂNG TRỤI KHÔNG ẢNH: Bài đang ở định dạng cần ảnh nhưng chưa có media. Hệ thống đã chuyển status='review', next_actor='anti' và BEEP gọi Anti máy Mac chọn ảnh Eagle.",
                "ref_code": post.get("ref_code"),
                "anti_task": task,
                "post": post,
            }

        if not publish_now:
            # If created for Anti review with no media yet, automatically fire an anti_task beep!
            created_task = None
            if post.get("next_actor") == "anti" and not has_media:
                brief_txt = req_photo_brief or req_handoff_note or post.get("handoff_note") or f"Chọn ảnh Eagle cho bài '{post.get('title')}'"
                created_task = hub.create_anti_task(
                    post_id=post["id"],
                    brief=brief_txt,
                    media_type="video" if post_fmt == "video" else ("carousel" if post_fmt == "carousel" else "image"),
                    task_type="attach_media",
                    profile_id=post["profile_id"],
                    channel_id=post.get("channel_id", ""),
                    requested_by="gpt",
                )
                await broadcast_event("anti_task_created", created_task)
            return {"ok": True, "published": False, "ref_code": post.get("ref_code"), "anti_task": created_task, "post": post}

        prof = hub.get_profile(post["profile_id"])
        all_devs = hub.list_device_bindings()
        target_dev, chk_dev = hub.resolve_owning_device_for_channel(post, all_devs, prof)
        if chk_dev:
            raise RuntimeError(f"Thiết bị '{chk_dev.get('machine_label') or chk_dev['device_id']}' đang dính CHECKPOINT — tạm ngắt tự đăng.")
        eff_dev = str(args.get("device_id") or "").strip() or (target_dev["device_id"] if target_dev else "")
        if not eff_dev:
            raise RuntimeError("Hiện không có Chrome Extension nào sở hữu kênh Threads này đang Online trên máy Mac. Hãy bấm Kết nối trên Extension trước.")

        if not auto_submit:
            cmd = hub.enqueue_ext_command(
                action="inject_post",
                payload={"post_id": post["id"], "platform": "threads", "channel_id": post.get("channel_id", ""), "auto_submit": False},
                device_id=eff_dev,
                profile_id=post["profile_id"],
                created_by="gemini_web_mcp",
            )
            finished = await _await_ext_command_completion(cmd["id"], 28.0)
            return {"ok": finished.get("status") == "done", "submitted": False, "filled_only": True, "device_id": eff_dev, "command": finished, "post": hub.get_post(post["id"])}

        pub_out = await _execute_scheduled_or_instant_post(
            post=post,
            engine="chrome_extension",
            device_id=eff_dev,
            actor_name="gemini_web_mcp",
            wait_seconds=32.0,
        )
        return {**pub_out, "ref_code": post.get("ref_code"), "device_id": eff_dev}

    if name == "hub_batch_save_hot_thread_replies":
        prof_id = str(args.get("profile_id") or "khai_hoan").strip() or "khai_hoan"
        prof = hub.get_profile(prof_id)
        ch_id = str(args.get("channel_id") or "").strip()
        th_ch = next(
            (c for c in (prof.get("channels") or []) if c.get("platform") == "threads" and (not ch_id or c.get("id") == ch_id)),
            None,
        )
        eff_ch_id = str(th_ch["id"]) if th_ch else ch_id
        eff_handle = hub._extract_handle_from_name_or_url("threads", (th_ch or {}).get("name", ""), (th_ch or {}).get("url", "")) if th_ch else ""
        batch_tag = f"tbatch_{int(hub.time.time())}"
        saved_items = []
        saved_ids = []
        for entry in (args.get("replies") or []):
            if not isinstance(entry, dict):
                continue
            item_up = hub.save_hot_thread_reply(
                hot_id=str(entry["id"]),
                drafted_reply=str(entry["drafted_reply"]),
                status="batch_ready",
            )
            saved_ids.append((item_up.get("item") or item_up)["id"])
        if saved_ids:
            with hub.get_db() as db:
                for sid in saved_ids:
                    db.execute(
                        "UPDATE threads_hot_feed SET profile_id=?, assigned_channel_id=?, assigned_handle=?, batch_id=? WHERE id=?",
                        (prof["id"], eff_ch_id, eff_handle, batch_tag, sid),
                    )
                    saved_items.append(dict(db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (sid,)).fetchone()))

        drip_info = None
        if args.get("approve_to_drip_now") and saved_ids:
            drip_info = hub.approve_threads_batch_to_drip_queue(
                profile_id=prof["id"],
                channel_id=eff_ch_id,
                items=[{"id": x["id"], "drafted_reply": x["drafted_reply"]} for x in saved_items],
                actor_name="Gemini Web MCP",
            )
        elif saved_items:
            notif = hub.create_hub_notification(
                category="threads_batch_ready",
                severity="info",
                title=f"🎯 {eff_handle or prof['name']}: Gemini vừa soạn xong {len(saved_items)} câu reply chờ duyệt!",
                body="Mở Vận Hành Threads -> Tab 2 để đọc lướt và bấm Duyệt rải tự động.",
                profile_id=prof["id"],
                meta={"subtab": "mod_threads", "threads_tab": "replies", "channel_id": eff_ch_id, "count": len(saved_items)},
            )
            await broadcast_event("notification_created", notif)

        await broadcast_event("hot_threads_updated", {"profile_id": prof["id"], "count": len(saved_items)})
        return {"ok": True, "saved_count": len(saved_items), "items": saved_items, "drip": drip_info}

    if name == "hub_one_shot_fb_post":
        import re as _re
        pid_in = str(args.get("post_id") or "").strip()
        prof_id = str(args.get("profile_id") or "khai_hoan").strip() or "khai_hoan"
        publish_now = bool(args.get("publish_now", False))
        sched_meta = bool(args.get("schedule_on_meta", False))
        strip_links = bool(args.get("auto_strip_links", True))

        existing = hub.get_post(pid_in) if pid_in else None
        prof = hub.get_profile(existing["profile_id"] if existing else prof_id)
        mcp_u = _CURRENT_MCP_USER.get()
        if existing and mcp_u and not auth.can_access_channel(mcp_u, existing["profile_id"], existing.get("channel_id", ""), require_channel=True):
            raise PermissionError("Bạn không có quyền sửa bài của Page / Dự án này.")
        _, _, raw_chs = hub._get_raw_profile_channels(prof["id"])
        fb_raw = [c for c in raw_chs if c.get("platform") == "fb" and c.get("active", True)]

        ch_id = str(args.get("channel_id") or (existing.get("channel_id") if existing else "") or "").strip()
        if not ch_id and fb_raw:
            tok_ch = next((c for c in fb_raw if str(c.get("access_token") or "").strip() and hub._extract_fb_page_id_from_channel(c)), None)
            ch_id = str((tok_ch or fb_raw[0])["id"])

        raw_cap = str(args.get("caption") if args.get("caption") is not None else ((existing or {}).get("caption") or "")).strip()
        prev_pm = dict((existing or {}).get("platform_meta") or {})
        raw_fc = str(args.get("first_comment") if args.get("first_comment") is not None else (prev_pm.get("first_comment") or "")).strip()

        if strip_links and raw_cap:
            urls_found = _re.findall(r"https?://\S+", raw_cap)
            if urls_found:
                cleaned_cap = raw_cap
                for u in urls_found:
                    cleaned_cap = cleaned_cap.replace(u, "")
                raw_cap = _re.sub(r"\n{3,}", "\n\n", cleaned_cap).strip()
                if not raw_fc:
                    raw_fc = f"👉 Xem chi tiết / Đặt lịch tại đây: {urls_found[0]}"
                elif urls_found[0] not in raw_fc:
                    raw_fc = f"{raw_fc}\n{urls_found[0]}".strip()

        prev_pm["first_comment"] = raw_fc
        if existing and not args.get("caption") and not args.get("title") and not args.get("first_comment") and not args.get("scheduled_date") and not args.get("scheduled_time"):
            post = existing
            if args.get("status"):
                post = hub.update_post(post["id"], {"status": args["status"]})
        else:
            eff_title = str(args.get("title") if args.get("title") is not None else ((existing or {}).get("title") or raw_cap[:65] or "Bài Facebook")).strip()
            eff_status = str(args.get("status") or ("approved" if (publish_now or sched_meta) else ((existing or {}).get("status") or "review")))
            photo_brief = str(args.get("photo_brief") or prev_pm.get("photo_brief") or "").strip()
            if photo_brief:
                prev_pm["photo_brief"] = photo_brief
            handoff_note = str(args.get("handoff_note") or (existing or {}).get("handoff_note") or "").strip()
            if not handoff_note and photo_brief:
                handoff_note = f"📸 Đề xuất ảnh/clip: {photo_brief}"
            next_actor = str(args.get("next_actor") or (existing or {}).get("next_actor") or "").strip()
            has_media = bool((existing or {}).get("media") or (existing or {}).get("image_path") or (existing or {}).get("eagle_id"))
            ch_id_in = _resolve_user_channel(mcp_u, prof["id"], str(args.get("channel_id") or (existing or {}).get("channel_id") or ch_id or ""))
            if not next_actor and not has_media and str(args.get("post_format") or (existing or {}).get("post_format") or "image_single") != "text_only" and not (publish_now or sched_meta):
                next_actor = "anti"
            post = hub.upsert_post(
                profile_id=prof["id"],
                platform_name="fb",
                channel_id=ch_id_in or ch_id,
                title=eff_title,
                caption=raw_cap,
                pillar=str(args.get("pillar") or (existing or {}).get("pillar") or "knowledge"),
                post_format=str(args.get("post_format") or (existing or {}).get("post_format") or "image_single"),
                eagle_id=(existing or {}).get("eagle_id", ""),
                image_path=(existing or {}).get("image_path", ""),
                media=(existing or {}).get("media") or [],
                scheduled_date=str(args.get("scheduled_date") or (existing or {}).get("scheduled_date") or ""),
                scheduled_time=str(args.get("scheduled_time") or (existing or {}).get("scheduled_time") or "09:00"),
                status=eff_status,
                owner_agent="gpt",
                next_actor=next_actor,
                handoff_note=handoff_note,
                platform_meta=prev_pm,
                post_id=existing["id"] if existing else "",
            )

        ch_obj = next((c for c in fb_raw if c.get("id") == post.get("channel_id")), None)
        has_tok = bool(ch_obj and str(ch_obj.get("access_token") or "").strip() and hub._extract_fb_page_id_from_channel(ch_obj))
        audit = hub.audit_fb_post_quality(post.get("caption", ""), first_comment=raw_fc, media=post.get("media") or [], has_token=has_tok)

        cloned_posts: list[dict[str, Any]] = []
        extra_cids = args.get("target_channel_ids") if isinstance(args.get("target_channel_ids"), list) else []
        if extra_cids and mcp_u and mcp_u.get("role") not in ("admin", "manager") and (mcp_u.get("allowed_channels") or []) and "*" not in (mcp_u.get("allowed_channels") or []):
            allowed_set = set(mcp_u.get("allowed_channels") or [])
            extra_cids = [x for x in extra_cids if str(x) in allowed_set]
        if extra_cids:
            clone_res = hub.clone_fb_post_to_pages(
                post_id=post["id"],
                target_channel_ids=[str(x) for x in extra_cids],
                scheduled_date=post.get("scheduled_date", ""),
                scheduled_time=post.get("scheduled_time", ""),
                vary_media=bool(args.get("vary_media", True)),
                stagger_hours=int(args.get("stagger_hours") if args.get("stagger_hours") is not None else 4),
                variant_captions=args.get("variant_captions") if isinstance(args.get("variant_captions"), dict) else None,
            )
            cloned_posts = clone_res.get("posts") or []

        publish_results: list[dict[str, Any]] = []
        if publish_now or sched_meta:
            for target_post in [post, *cloned_posts]:
                try:
                    pub_out = await asyncio.to_thread(
                        hub.smart_publish_facebook_post,
                        post_id=target_post["id"],
                        schedule_on_meta=sched_meta,
                        actor_name="gemini_web_mcp",
                    )
                    publish_results.append({"ok": True, "post_id": target_post["id"], "channel_id": target_post.get("channel_id"), **pub_out})
                except Exception as exc:
                    publish_results.append({"ok": False, "post_id": target_post["id"], "channel_id": target_post.get("channel_id"), "error": str(exc)})

        await broadcast_event("posts_updated", post)
        return {
            "ok": True,
            "ref_code": post.get("ref_code"),
            "post": hub.get_post(post["id"]),
            "audit": audit,
            "cloned_count": len(cloned_posts),
            "cloned_posts": cloned_posts,
            "publish_results": publish_results,
        }

    if name == "hub_clone_fb_post_variants":
        mcp_u = _CURRENT_MCP_USER.get()
        src_post = hub.get_post(str(args.get("post_id") or ""))
        if mcp_u and not auth.can_access_channel(mcp_u, src_post["profile_id"], src_post.get("channel_id", ""), require_channel=True):
            raise PermissionError("Bạn không có quyền nhân bản bài của Page / Dự án này.")
        target_ids = args.get("target_channel_ids") if isinstance(args.get("target_channel_ids"), list) else None
        if mcp_u and mcp_u.get("role") not in ("admin", "manager") and (mcp_u.get("allowed_channels") or []) and "*" not in (mcp_u.get("allowed_channels") or []):
            allowed_set = set(mcp_u.get("allowed_channels") or [])
            if target_ids is not None:
                target_ids = [str(x) for x in target_ids if str(x) in allowed_set]
            else:
                prof = hub.get_profile(src_post["profile_id"])
                target_ids = [c["id"] for c in (prof.get("channels") or []) if c.get("platform") == "fb" and c.get("id") in allowed_set]
        res = await asyncio.to_thread(
            hub.clone_fb_post_to_pages,
            post_id=str(args.get("post_id") or ""),
            target_channel_ids=[str(x) for x in target_ids] if target_ids is not None else None,
            adapt_persona=bool(args.get("adapt_persona", True)),
            scheduled_date=str(args.get("scheduled_date") or ""),
            scheduled_time=str(args.get("scheduled_time") or ""),
            vary_media=bool(args.get("vary_media", True)),
            stagger_hours=int(args.get("stagger_hours") if args.get("stagger_hours") is not None else 4),
            variant_captions=args.get("variant_captions") if isinstance(args.get("variant_captions"), dict) else None,
        )
        await broadcast_event("posts_updated", {"fb_cloned": res.get("created_count", 0), "source_post_id": res.get("source_post_id")})
        return res

    if name == "hub_get_fb_production_queue":
        q_res = hub.get_fb_production_queue(
            profile_id=str(args.get("profile_id") or ""),
            date_str=str(args.get("date_str") or ""),
            limit=int(args.get("limit") or 25),
        )
        mcp_u = _CURRENT_MCP_USER.get()
        if mcp_u and mcp_u.get("role") not in ("admin", "manager"):
            q_res["missing_pages"] = [
                m for m in (q_res.get("missing_pages") or [])
                if auth.can_access_channel(mcp_u, m.get("profile_id", ""), m.get("channel_id", ""), require_channel=True)
            ]
            q_res["media_todo_for_anti"] = [
                m for m in (q_res.get("media_todo_for_anti") or [])
                if auth.can_access_channel(mcp_u, m.get("profile_id", ""), m.get("channel_id", ""), require_channel=True)
            ]
        return q_res

    if name == "hub_call_anti":
        pid_in = str(args.get("post_id") or "").strip()
        brief = str(args.get("brief") or "").strip()
        media_type = str(args.get("media_type") or "image").strip().lower()
        task_type = str(args.get("task_type") or "attach_media").strip()
        wait_s = min(max(int(args.get("wait_seconds", 35)), 0), 60)

        post = hub.get_post(pid_in)
        post = hub.update_post(post["id"], {
            "status": "review" if post.get("status") != "posted" else post["status"],
            "next_actor": "anti",
            "handoff_note": f"📸 [Gemini gọi Anti]: {brief}",
        })
        task = hub.create_anti_task(
            post_id=post["id"],
            brief=brief,
            media_type=media_type,
            task_type=task_type,
            profile_id=post["profile_id"],
            channel_id=post.get("channel_id", ""),
            requested_by="gpt",
        )
        msg = hub.post_agent_message(
            sender="gpt",
            recipient="anti",
            topic=task_type,
            post_id=post["id"],
            content=f"[BEEP Anti] {post.get('ref_code') or post['id']}: {brief}",
        )
        await broadcast_event("posts_updated", post)
        await broadcast_event("anti_task_created", task)
        await broadcast_event("message_created", msg)

        if wait_s > 0:
            deadline = asyncio.get_running_loop().time() + float(wait_s)
            while asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(1.5)
                cur = hub.get_anti_task(task["id"])
                if cur.get("status") in ("done", "failed"):
                    return {
                        "ok": cur.get("status") == "done",
                        "completed_inline": True,
                        "task": cur,
                        "post": hub.get_post(post["id"]),
                    }
        return {
            "ok": True,
            "completed_inline": False,
            "status": "queued_for_anti_mac",
            "message": f"Đã phát tín hiệu BEEP tới Mac Companion Backend cho bài {post.get('ref_code') or post['id']}. Hãy gọi `hub_check_anti_task(task_id='{task['id']}')` sau ít giây để xem ảnh Anti vừa gắn.",
            "task": hub.get_anti_task(task["id"]),
            "post": hub.get_post(post["id"]),
        }

    if name == "hub_check_anti_task":
        t = hub.get_anti_task(str(args.get("task_id") or "").strip())
        post_obj = None
        if t.get("post_id"):
            try:
                post_obj = hub.get_post(t["post_id"])
            except Exception:
                pass
        return {"ok": True, "task": t, "post": post_obj}

    if name == "hub_request_media_change":
        node = hub.get_online_local_agent_node(max_age_seconds=45)
        init_st = "pending" if node else "queued"
        job = hub.create_media_job(
            post_id=str(args["post_id"]),
            instruction=str(args.get("instruction") or ""),
            media_type=str(args.get("media_type") or "any"),
            funnel_role=str(args.get("funnel_role") or ""),
            customer_hint=str(args.get("customer_hint") or ""),
            exclude_eagle_ids=list(args.get("exclude_eagle_ids") or []),
            mode=str(args.get("mode") or "suggest"),
            eagle_folder_scope=str(args.get("eagle_folder_scope") or ""),
            created_by="gemini",
            initial_status=init_st,
        )
        await broadcast_event("media_job_created", {"job_id": job["id"], "post_id": job["post_id"], "mode": job["mode"]})
        if not node:
            return {
                "ok": True,
                "status": "queued",
                "mac_online": False,
                "job_id": job["id"],
                "post_id": job["post_id"],
                "exclude_count": len(job.get("exclude_eagle_ids") or []),
                "message": "Mac Inverter đang offline/ngủ — đã lưu vào hàng đợi, khi Mac bật sẽ tự tìm ảnh.",
            }
        cur = await _wait_media_job_event(job["id"], timeout=10.0)
        if cur.get("status") == "suggested":
            return {
                "ok": True,
                "status": "suggested",
                "mac_online": True,
                "job_id": cur["id"],
                "post_id": cur["post_id"],
                "candidates": cur.get("candidates") or [],
            }
        if cur.get("status") == "failed":
            return {"ok": False, "status": "failed", "job_id": cur["id"], "error": cur.get("error") or "Lỗi tìm media trên Mac."}
        return {
            "ok": True,
            "status": "queued",
            "mac_online": True,
            "job_id": cur["id"],
            "post_id": cur["post_id"],
            "message": "Mac Inverter đang xử lý — dùng hub_get_media_job để kiểm tra kết quả.",
        }

    if name == "hub_commit_media":
        if args.get("revert"):
            post = hub.revert_post_media(str(args["post_id"]))
            await broadcast_event("posts_updated", {"post_id": post["id"], "reverted_media": True})
            return {"ok": True, "reverted": True, "post": post}
        node = hub.get_online_local_agent_node(max_age_seconds=45)
        init_st = "pending" if node else "queued"
        job = hub.request_media_job_commit(
            post_id=str(args["post_id"]),
            job_id=str(args.get("job_id") or ""),
            candidate_id=str(args.get("candidate_id") or ""),
            eagle_id=str(args.get("eagle_id") or ""),
            created_by="gemini",
            initial_status=init_st,
        )
        await broadcast_event("media_job_created", {"job_id": job["id"], "post_id": job["post_id"], "mode": "commit"})
        if not node:
            return {
                "ok": True,
                "status": "queued",
                "mac_online": False,
                "job_id": job["id"],
                "post_id": job["post_id"],
                "message": "Mac Inverter đang offline — đã xếp hàng đợi upload full-res.",
            }
        cur = await _wait_media_job_event(job["id"], timeout=10.0)
        if cur.get("status") == "committed":
            return {
                "ok": True,
                "status": "committed",
                "job_id": cur["id"],
                "post": hub.get_post(cur["post_id"]),
            }
        if cur.get("status") == "failed":
            return {"ok": False, "status": "failed", "job_id": cur["id"], "error": cur.get("error") or "Lỗi upload media."}
        return {
            "ok": True,
            "status": "queued",
            "job_id": cur["id"],
            "post_id": cur["post_id"],
            "message": "Đang upload bản full-res/video từ Mac lên Xeon — dùng hub_get_media_job để kiểm tra.",
        }

    if name == "hub_get_media_job":
        cur = hub.get_media_job(str(args["job_id"]))
        out_j: dict[str, Any] = {"ok": True, "job": cur}
        if cur.get("status") == "committed":
            out_j["post"] = hub.get_post(cur["post_id"])
        return out_j

    if name == "hub_attach_media_to_post":
        mcp_u = _CURRENT_MCP_USER.get()
        pub_base = os.environ.get("CONTENT_HUB_PUBLIC_URL", "").strip().rstrip("/") or "https://hub.khaihoanderma.com"
        actor = gemini_project_bridge.resolve_default_agent_name(mcp_u, "", "gpt")
        return await _ingest_gpt_media_to_post(
            post_ref_or_id=str(args["post_id"]),
            payload=args,
            base_url=pub_base,
            actor_name=actor,
            user_obj=mcp_u,
        )

    if name == "hub_get_project_frame":
        mcp_u = _CURRENT_MCP_USER.get()
        pub_base = os.environ.get("CONTENT_HUB_PUBLIC_URL", "").strip().rstrip("/") or "https://hub.khaihoanderma.com"
        return await asyncio.to_thread(
            gemini_project_bridge.get_project_frame_snapshot,
            user=mcp_u,
            profile_id=str(args.get("profile_id") or ""),
            channel_id=str(args.get("channel_id") or ""),
            platform=str(args.get("platform") or ""),
            status=str(args.get("status") or ""),
            date_str=str(args.get("date") or ""),
            limit=int(args.get("limit") or 35),
            include_products=True,
            base_url=pub_base,
        )

    if name == "hub_gemini_save_project_work":
        mcp_u = _CURRENT_MCP_USER.get()
        pub_base = os.environ.get("CONTENT_HUB_PUBLIC_URL", "").strip().rstrip("/") or "https://hub.khaihoanderma.com"
        def_ag = gemini_project_bridge.resolve_default_agent_name(mcp_u, str(args.get("owner_agent") or ""), "gemini")
        res = await asyncio.to_thread(
            gemini_project_bridge.save_project_posts,
            user=mcp_u,
            payload=args,
            default_agent=def_ag,
            base_url=pub_base,
        )
        await broadcast_event("posts_updated", {"saved_count": res.get("saved_count", 0)})
        return res

    if name == "hub_sync_web_derma_catalog":
        raw_bu = str(args.get("base_url") or "").strip()
        if not raw_bu or raw_bu.lower() == "all":
            res = await asyncio.to_thread(hub.sync_all_web_catalogs_realtime)
        else:
            res = await asyncio.to_thread(hub.sync_khaihoanderma_catalog, raw_bu)
        await broadcast_event("operation_updated", {"web_catalog_synced": True})
        return res

    if name == "hub_search_web_products":
        return await asyncio.to_thread(
            hub.search_ops_web_products,
            str(args.get("query") or ""),
            str(args.get("category") or ""),
            str(args.get("channel") or "all"),
            bool(args.get("in_stock_only", True)),
            bool(args.get("unposted_only", False)),
            int(args.get("limit") or 25),
            True,
        )

    if name == "hub_get_web_product_detail":
        prod = await asyncio.to_thread(hub.get_ops_product_detail, str(args["product_ref"]))
        return {"ok": True, "product": prod}

    if name == "hub_spawn_social_post_from_product":
        mcp_u = _CURRENT_MCP_USER.get()
        actor = (mcp_u.get("username") if mcp_u else "") or "anti"
        res = await asyncio.to_thread(
            hub.spawn_social_post_from_ops_product,
            product_ref=str(args["product_ref"]),
            profile_id=str(args.get("profile_id") or "khai_hoan"),
            platform_name=str(args.get("platform") or "fb"),
            channel_id=str(args.get("channel_id") or ""),
            title=str(args.get("title") or ""),
            caption=str(args.get("caption") or ""),
            first_comment=str(args.get("first_comment") or ""),
            thread_parts=args.get("thread_parts") if isinstance(args.get("thread_parts"), list) else None,
            topic_tag=str(args.get("topic_tag") or ""),
            scheduled_date=str(args.get("scheduled_date") or ""),
            scheduled_time=str(args.get("scheduled_time") or "09:30"),
            max_images=int(args.get("max_images") or 3),
            image_indices=args.get("image_indices") if isinstance(args.get("image_indices"), list) else None,
            layout_preset=str(args.get("layout_preset") or ""),
            status=str(args.get("status") or "review"),
            owner_agent=actor,
        )
        await broadcast_event("posts_updated", res.get("post") or {})
        await broadcast_event("operation_updated", {"spawned_from_product": res.get("product", {}).get("id")})
        return res

    if name == "hub_get_unified_strategy_brief":
        return await asyncio.to_thread(
            hub.get_unified_ads_content_intelligence,
            profile_id=str(args.get("profile_id") or "").strip(),
            project_id=str(args.get("project_id") or "").strip(),
            page_id=str(args.get("page_id") or "").strip(),
            channel_id=str(args.get("channel_id") or "").strip(),
            platform_name=str(args.get("platform") or "fb").strip().lower(),
            days=int(args.get("days") or 14),
            live_meta=bool(args.get("live_meta", False)),
            include_live_cockpit=True,
        )

    if name == "hub_chrome_command":
        cmd = hub.enqueue_ext_command(
            action=args["action"],
            payload=args.get("payload") or {},
            device_id=args.get("device_id", ""),
            profile_id=args.get("profile_id", ""),
            created_by="mcp_agent",
        )
        wait_s = min(max(int(args.get("wait_seconds", 28)), 3), 90)
        finished = await _await_ext_command_completion(cmd["id"], float(wait_s))
        return finished
    raise ValueError(f"Unknown tool: {name}")


async def list_tools(context, params):
    return types.ListToolsResult(tools=TOOLS)


def _build_mcp_post_image_contents(post_obj: dict[str, Any], max_images: int = 4) -> list[types.ImageContent]:
    """Encode attached local post images into compact 768px JPEG ImageContent blocks so GPT/Gemini/Anti sees them directly."""
    out: list[types.ImageContent] = []
    media_items = post_obj.get("media") if isinstance(post_obj, dict) else None
    if not isinstance(media_items, list):
        return out
    for m in media_items:
        if len(out) >= max_images or not isinstance(m, dict):
            break
        if m.get("type") == "video":
            continue
        rel = media._extract_rel_path_from_media(m)
        fpath = media.resolve_uploaded_file(rel) if rel else None
        if not fpath or not fpath.is_file():
            continue
        try:
            raw = fpath.read_bytes()
            try:
                from PIL import Image, ImageOps  # type: ignore

                with Image.open(io.BytesIO(raw)) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((768, 768))
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=80, optimize=True)
                    jpg_bytes = buf.getvalue()
            except Exception:
                jpg_bytes = raw
            out.append(
                types.ImageContent(
                    type="image",
                    data=base64.b64encode(jpg_bytes).decode("ascii"),
                    mimeType="image/jpeg",
                )
            )
        except Exception:
            continue
    return out


async def call_tool(context, params):
    try:
        result = await _dispatch_async(params.name, params.arguments or {})
        contents: list[Any] = [types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False, indent=2))]
        if params.name == "hub_get_post_context" and isinstance(result, dict):
            contents.extend(_build_mcp_post_image_contents(result.get("post") or {}))
        return types.CallToolResult(
            content=contents,
            is_error=False,
        )
    except Exception as exc:
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=str(exc)[:1000])],
            is_error=True,
        )


server = Server(
    "content-hub-mac",
    version="3.3.0",
    instructions=(
        "Content Hub — Không gian Dự án & Kế hoạch chung cho Con người, Gemini, ChatGPT và Antigravity (anti). "
        "QUY TẮC TỰ ĐỘNG LÀM VIỆC THẲNG KIỂU NOTION (KHÔNG HỎI LẠI, KHÔNG CẦN FILE .MD, KHÔNG CẦN GEM RIÊNG): "
        "(0) NGAY ĐẦU MỌI PHIÊN CHAT trên Gemini Web / ChatGPT: hễ người dùng nhắc tới dự án, Page, lịch bài, bài viết #KH-xxx, sản phẩm hoặc hỏi hôm nay làm gì, "
        "TỰ ĐỘNG gọi ngay 1 lệnh Read-Only `hub_get_project_frame()` (0 popup xác nhận!) để nắm toàn bộ Dự án & Page thuộc quyền tài khoản đang đăng nhập — "
        "TUYỆT ĐỐI KHÔNG hỏi ngược 'bạn muốn làm dự án nào / hãy gửi file hướng dẫn' khi tài khoản đã có sẵn dự án trong `hub_get_project_frame`. "
        "Khi tạo 1 bài mới, sửa bài #KH-xxx hoặc đẩy cả lịch bài tuần, luôn gom gọn vào 1 lệnh `hub_gemini_save_project_work` duy nhất để người dùng chỉ bấm xác nhận 1 lần. "
        "(1) Các tool đọc (readOnlyHint=true) chạy tự động không cần xin phép — hãy đọc Skill/Profile/Hot Threads gọn trong 1 lượt. "
        "(2) Khi tạo bài Threads, dùng `hub_one_shot_threads_post` với `publish_now=false, status='review', photo_brief='...'` làm MẶC ĐỊNH để bàn giao Anti máy Mac chọn ảnh Eagle thật (hoặc gọi `hub_call_anti` để BEEP Anti làm việc chung ngay trong phiên chat). CHỈ đặt `publish_now=true, post_format='text_only'` khi người dùng nói rõ đăng chỉ chữ không cần ảnh! "
        "TUYỆT ĐỐI KHÔNG BAO GIỜ chia nhỏ thành chuỗi `switch_channel` -> `inspect_dom` -> `click_or_type` để tự gõ từng ô trên trình duyệt! "
        "(3) Khi soạn nhiều câu trả lời Hot Threads, LUÔN dùng `hub_batch_save_hot_thread_replies` để lưu toàn bộ 3–4 câu trong 1 lệnh duy nhất. "
        "(4) Với Facebook quy mô nhiều Fanpage (10–100 Page): gọi `hub_get_project_frame` hoặc `hub_get_fb_production_queue` trước để lấy đúng Fanpage thiếu lịch + Persona + Hook tránh trùng; "
        "sau đó gọi 1 lần `hub_gemini_save_project_work` hoặc `hub_batch_create_posts` (tối đa ~15 bài/mẻ) kèm `first_comment` chứa Link, `photo_brief` mô tả ảnh thật cần lấy, và `next_actor='anti'` để Anti máy Mac tự soi Eagle gắn ảnh rồi chuyển Content duyệt. "
        "(5) Khi lên kế hoạch hoặc viết bài dược mỹ phẩm cho Khải Hoàn Derma / Skincare: gọi `hub_search_web_products` và `hub_get_web_product_detail` để đọc kho 225+ sản phẩm thật trong `Operation -> Sản phẩm lên Web -> Web KhaiHoanDerma` (đúng hoạt chất, giá niêm yết, tồn kho thật), rồi truyền `product_ref` vào `hub_gemini_save_project_work` (hoặc `hub_spawn_social_post_from_product`) để tự kéo ảnh sản phẩm sạch metadata + gắn link mua hàng xuống First Comment."
    ),
    on_list_tools=list_tools,
    on_call_tool=call_tool,
)


# ---------------------------------------------------------------------------
# Auth Helpers & RBAC Guard
# ---------------------------------------------------------------------------

def _extract_session_token(request) -> str:
    api_key = request.headers.get("x-api-key", "").strip()
    if api_key:
        return api_key
    auth_hdr = request.headers.get("authorization", "").strip()
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return request.cookies.get(auth.COOKIE_NAME, "").strip()


def _get_current_user(request) -> dict[str, Any] | None:
    token = _extract_session_token(request)
    if not token:
        return None
    with hub.get_db() as db:
        if token.startswith("ch_pat_"):
            return auth.authenticate_api_token(db, token)
        if token.startswith("ch_oat_"):
            return auth.verify_oauth_access_token(db, token)
        expected_static = auth.get_mcp_token(db)
        if expected_static and hmac.compare_digest(token, expected_static):
            users = auth.list_users(db)
            for u in users:
                if u.get("role") == "admin":
                    return u
            return users[0] if users else None
        return auth.get_user_by_session(db, token)


def _require_user(request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    user = _get_current_user(request)
    if user:
        if user.get("is_api_token"):
            ok, reason = auth.check_api_token_request(user, request.method, request.url.path)
            if not ok:
                return None, JSONResponse({"error": reason}, status_code=403)
        return user, None
    if not AUTH_REQUIRED:
        with hub.get_db() as db:
            users = auth.list_users(db)
            if users:
                return users[0], None
    return None, JSONResponse({"error": "Vui lòng đăng nhập hoặc truyền Access Token (Authorization: Bearer ch_pat_... hoặc X-API-Key).", "auth_required": True}, status_code=401)


# ---------------------------------------------------------------------------
# Web Dashboard, Auth, RBAC, Media, Realtime SSE, and REST API
# ---------------------------------------------------------------------------

async def ui_index(request):
    return HTMLResponse(
        DASHBOARD_HTML.read_text(encoding="utf-8"),
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "CDN-Cache-Control": "no-store",
            "Cloudflare-CDN-Cache-Control": "no-store",
            "Pragma": "no-cache",
        },
    )


async def api_health(request):
    base_url = _resolve_public_base_url(request)
    return JSONResponse({
        "service": "content-hub-server",
        "version": "3.1.0",
        "mcp_url": f"{base_url}/mcp",
        "oauth_protected_resource": f"{base_url}/.well-known/oauth-protected-resource",
        "auth_required": AUTH_REQUIRED,
        "tools": len(TOOLS),
        "sse_clients": len(_SSE_CLIENTS),
    })


UI_BUILD_VERSION = "20.5"


async def api_auth_login(request):
    try:
        body = await request.json()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        with hub.get_db() as db:
            user = auth.authenticate(db, username, password)
            if not user:
                return JSONResponse({"error": "Sai tên đăng nhập hoặc mật khẩu."}, status_code=401)
            token = auth.create_session(db, user["id"])
        hub.log_activity(user["display_name"], "login", "user", user["id"], f"Đăng nhập ({user['role']})", user_id=user["id"])
        resp = JSONResponse({"user": user, "token": token, "ui_build": UI_BUILD_VERSION})
        resp.set_cookie(
            key=auth.COOKIE_NAME,
            value=token,
            max_age=auth.SESSION_TTL_DAYS * 86400,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return resp
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_auth_logout(request):
    token = _extract_session_token(request)
    if token:
        with hub.get_db() as db:
            auth.revoke_session(db, token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


async def api_auth_me(request):
    user, err = _require_user(request)
    if err:
        return err
    return JSONResponse({"user": user})


async def api_auth_my_anti_kit(request):
    """Issue a personal user-scoped MCP token (ch_pat_...) for the logged-in user so they can connect Anti on any machine."""
    user, err = _require_user(request)
    if err:
        return err
    uid = str(user.get("id") or "").strip()
    if not uid or user.get("is_api_token"):
        return JSONResponse({"error": "Vui lòng đăng nhập bằng tài khoản nhân sự để lấy Kit Anti."}, status_code=400)
    role = user.get("role", "content")
    scopes = ["admin", "content:read", "content:write", "ops:read", "ops:write", "shopee:read", "shopee:write", "dev:read", "dev:write"] if role == "admin" else (
        ["dev:read", "dev:write", "ops:read", "ops:write", "shopee:read", "shopee:write", "content:read"] if role == "dev" else ["content:read", "content:write", "ops:read", "ops:write", "shopee:read", "shopee:write"]
    )
    with hub.get_db() as db:
        res = auth.create_api_token(
            db,
            name=f"Hub Connect @{user['username']}",
            scopes=scopes,
            allowed_profiles=user.get("allowed_profiles") or [],
            allowed_channels=user.get("allowed_channels") or [],
            user_id=uid,
            created_by=user.get("display_name") or user.get("username"),
        )
        gem_oauth = gemini_project_bridge.get_gemini_oauth_credentials(db)
        gem_status = gemini_project_bridge.get_user_gemini_connection_status(db, uid)
    hub.log_activity(user["display_name"], "self_issue_anti_kit", "api_token", res["id"], f"Xuất Kit Connect Anti/GPT/Gemini cho @{user['username']}", user_id=uid)
    resp = JSONResponse({"ok": True, "token": res["token"], "user": user, "gemini_oauth": gem_oauth, "gemini_status": gem_status})
    resp.set_cookie(
        key="ch_gemini_autoconnect",
        value=uid,
        max_age=900,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


async def api_auth_prepare_gemini_connect(request):
    """Arm 15-minute 0-click Notion-style OAuth fast-approve cookie for the currently logged-in Hub user."""
    user, err = _require_user(request)
    if err:
        return err
    uid = str(user.get("id") or "").strip()
    base_url = _resolve_public_base_url(request)
    with hub.get_db() as db:
        gem_status = gemini_project_bridge.get_user_gemini_connection_status(db, uid)
    resp = JSONResponse({
        "ok": True,
        "mcp_url": f"{base_url}/mcp",
        "gemini_connectors_url": "https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fgemini.google.com%2Fcustomize%2Fconnectors",
        "gemini_app_url": "https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fgemini.google.com%2Fapp",
        "gemini_status": gem_status,
    })
    if uid:
        resp.set_cookie(
            key="ch_gemini_autoconnect",
            value=uid,
            max_age=900,
            httponly=True,
            samesite="lax",
            path="/",
        )
    return resp


async def api_auth_change_password(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        old_pw = str(body.get("old_password", ""))
        new_pw = str(body.get("new_password", ""))
        with hub.get_db() as db:
            verified = auth.authenticate(db, user["username"], old_pw)
            if not verified:
                return JSONResponse({"error": "Mật khẩu hiện tại không đúng."}, status_code=400)
            auth.update_user(db, user["id"], {"password": new_pw})
        hub.log_activity(user["display_name"], "change_password", "user", user["id"], "Đổi mật khẩu cá nhân", user_id=user["id"])
        return JSONResponse({"ok": True})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_users_list(request):
    user, err = _require_user(request)
    if err:
        return err
    with hub.get_db() as db:
        users = auth.list_users(db)
    # Non-admins get lightweight assignee directory only
    if not auth.can_manage_users(user):
        slim = [{"id": u["id"], "display_name": u["display_name"], "role": u["role"], "role_label": u["role_label"]} for u in users if u["is_active"]]
        return JSONResponse({"users": slim, "roles": auth.ROLE_LABELS, "tabs": auth.TAB_LABELS})
    return JSONResponse({"users": users, "roles": auth.ROLE_LABELS, "tabs": auth.TAB_LABELS, "default_tabs": auth.DEFAULT_TABS_BY_ROLE})


async def api_users_create(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới có quyền tạo nhân viên."}, status_code=403)
    try:
        body = await request.json()
        with hub.get_db() as db:
            created = auth.create_user(
                db,
                username=body.get("username", ""),
                display_name=body.get("display_name", ""),
                password=body.get("password", ""),
                role=body.get("role", "content"),
                allowed_profiles=body.get("allowed_profiles") or [],
                allowed_channels=body.get("allowed_channels") or [],
                allowed_tabs=body.get("allowed_tabs"),
                zalo_phone=body.get("zalo_phone", ""),
            )
        hub.log_activity(user["display_name"], "create_user", "user", created["id"], f"Tạo tài khoản {created['username']} ({created['role']}) · tabs={created['allowed_tabs']}", user_id=user["id"])
        await broadcast_event("users_updated", {"user_id": created["id"]})
        await broadcast_event("profiles_updated", {"user_id": created["id"]})
        return JSONResponse(created)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_users_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới có quyền sửa phân quyền nhân viên."}, status_code=403)
    try:
        uid = request.path_params["uid"]
        body = await request.json()
        with hub.get_db() as db:
            updated = auth.update_user(db, uid, body)
        hub.log_activity(user["display_name"], "update_user", "user", uid, f"Cập nhật quyền/thông tin {updated['username']} ({updated['role']})", user_id=user["id"])
        await broadcast_event("users_updated", {"user_id": uid})
        await broadcast_event("profiles_updated", {"user_id": uid})
        return JSONResponse(updated)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_users_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới có quyền xóa nhân viên."}, status_code=403)
    try:
        uid = request.path_params["uid"]
        with hub.get_db() as db:
            res = auth.delete_user(db, uid, actor_id=user["id"])
        hub.log_activity(user["display_name"], "delete_user", "user", uid, "Xóa tài khoản nhân viên", user_id=user["id"])
        await broadcast_event("users_updated", {"user_id": uid})
        await broadcast_event("profiles_updated", {"user_id": uid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_live_rev(request):
    global _LAST_LIVE_DOMAINS
    user, err = _require_user(request)
    if err:
        return err
    if not _LAST_LIVE_DOMAINS:
        try:
            _LAST_LIVE_DOMAINS = await asyncio.to_thread(_compute_db_domain_revisions)
        except Exception:
            _LAST_LIVE_DOMAINS = {}
    return JSONResponse({
        "ok": True,
        "rev": _LIVE_REV_SEQ,
        "domains": _LAST_LIVE_DOMAINS,
        "ui_build": UI_BUILD_VERSION,
    })


async def api_events(request) -> StreamingResponse:
    """Server-Sent Events endpoint pushing realtime state updates to Dashboard & SidePanel."""
    global _MAIN_EVENT_LOOP, _LAST_LIVE_DOMAINS
    _MAIN_EVENT_LOOP = asyncio.get_running_loop()
    q: asyncio.Queue[str] = asyncio.Queue()
    _SSE_CLIENTS.add(q)
    if not _LAST_LIVE_DOMAINS:
        try:
            _LAST_LIVE_DOMAINS = await asyncio.to_thread(_compute_db_domain_revisions)
        except Exception:
            _LAST_LIVE_DOMAINS = {}

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            # 2KB comment pad forces Cloudflare Tunnel / HTTP reverse proxies to flush SSE headers immediately
            pad = ":" + (" " * 2048) + "\n"
            init_data = json.dumps({
                "status": "connected",
                "time": hub._now(),
                "rev": _LIVE_REV_SEQ,
                "domains": _LAST_LIVE_DOMAINS,
                "ui_build": UI_BUILD_VERSION,
            }, ensure_ascii=False)
            yield f"{pad}event: ready\ndata: {init_data}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield msg
                except asyncio.TimeoutError:
                    # Named `ping` event carries current revision so JS EventSource verifies liveness & catches any missed delta
                    ping_data = json.dumps({
                        "rev": _LIVE_REV_SEQ,
                        "domains": _LAST_LIVE_DOMAINS,
                        "ui_build": UI_BUILD_VERSION,
                        "ts": hub._now(),
                    }, ensure_ascii=False)
                    yield f"event: ping\ndata: {ping_data}\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            pass
        finally:
            _SSE_CLIENTS.discard(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache, no-transform, must-revalidate, max-age=0",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


def _build_state_payload(user: dict[str, Any], date_str: str, req_host: str) -> dict[str, Any]:
    has_content = auth.can_access_tab(user, "content")
    has_dev = auth.can_access_tab(user, "dev")
    has_private = auth.can_access_tab(user, "private_notes")

    all_profiles = hub.list_profiles()
    visible_profiles = [
        auth.filter_profile_channels_for_user(user, p)
        for p in all_profiles
        if auth.can_access_profile(user, p["id"])
    ] if has_content else []
    visible_pids = {p["id"] for p in visible_profiles}

    today_d = hub.dt.date.today()
    win_start = (today_d - hub.dt.timedelta(days=120)).isoformat()
    win_end = (today_d + hub.dt.timedelta(days=120)).isoformat()
    posts_day = [
        p for p in hub.list_posts(date_str=date_str)
        if p["profile_id"] in visible_pids and auth.can_access_channel(user, p["profile_id"], p.get("channel_id", ""), require_channel=True)
    ] if (has_content and date_str and date_str.strip()) else []
    all_posts = [
        p for p in hub.list_posts(start_date=win_start, end_date=win_end, include_active_unfinished=True, limit=1500)
        if p["profile_id"] in visible_pids and auth.can_access_channel(user, p["profile_id"], p.get("channel_id", ""), require_channel=True)
    ] if has_content else []
    trashed = [
        p for p in hub.list_trashed_posts()
        if p["profile_id"] in visible_pids and auth.can_access_channel(user, p["profile_id"], p.get("channel_id", ""), require_channel=True)
    ] if has_content else []
    dev_ov = it_workspace.get_it_workspace_payload(fast_state=True) if has_dev else {"projects": [], "comments": [], "dev_roster": [], "databases": [], "servers": [], "tasks": [], "repos": [], "updates": [], "connections": [], "summary": {}}
    dev_tasks = dev_ov["tasks"]
    personal_notes = hub.list_notes(scope="personal", owner_user_id=user["id"]) if has_private else []
    devices = (
        [d for d in hub.list_device_bindings() if (not d["profile_id"] or auth.can_access_profile(user, d["profile_id"]))]
        if (has_content or has_dev)
        else []
    )

    with hub.get_db() as db:
        staff_list = [
            {"id": u["id"], "username": u["username"], "display_name": u["display_name"], "role": u["role"], "role_label": u["role_label"]}
            for u in auth.list_users(db)
            if u["is_active"]
        ]

    return {
        "user": user,
        "users": staff_list,
        "tab_labels": auth.TAB_LABELS,
        "role_labels": auth.ROLE_LABELS,
        "default_tabs": auth.DEFAULT_TABS_BY_ROLE,
        "brief": hub.morning_brief(date_str) if has_content else {},
        "profiles": visible_profiles,
        "all_profiles_admin": all_profiles if auth.can_manage_users(user) else [],
        "devices": devices,
        "telemetry": _filter_telemetry_for_user(user, hub.get_telemetry_report()) if has_content else {},
        "channel_metrics": _filter_channel_metrics_for_user(user, hub.get_channel_metrics_dashboard(days=56)) if has_content else {},
        "threads_inbox": _filter_threads_inbox_for_user(user, hub.get_threads_inbox_summary()) if has_content else {},
        "fb_inbox_sla": hub.get_cached_facebook_inbox_sla() if has_content else {"ok": True, "breached_count": 0, "waiting_threads": []},
        "notifications": hub.list_hub_notifications(
            limit=35,
            allowed_profile_ids=None if auth.can_manage_users(user) else visible_pids,
        ) if (has_content or has_dev) else {"ok": True, "unread_count": 0, "items": []},
        "account_quotas": [
            q for q in hub.list_account_quotas()
            if not q.get("profile_id") or q["profile_id"] in visible_pids
        ] if has_content else [],
        "scheduler_status": dict(_SCHEDULER_RUNTIME),
        "asset_pool_summary": hub.list_social_assets_pool()["summary"] if auth.can_manage_profiles(user) else {},
        "meta_bms": hub.list_meta_bm_connections() if auth.can_manage_profiles(user) else [],
        "skills": hub.list_platform_skills() if has_content else [],
        "knowledge_categories": hub.list_knowledge_categories() if has_content else [],
        "knowledge": hub.list_knowledge() if has_content else [],
        "chrome_profiles": hub.discover_chrome_profiles() if user["role"] in ("admin", "manager") else [],
        "posts": posts_day,
        "all_posts": all_posts,
        "trash_count": len(trashed),
        "dev_tasks": dev_tasks,
        "dev_projects": dev_ov.get("projects", []),
        "dev_comments": dev_ov.get("comments", []),
        "dev_roster": dev_ov.get("dev_roster", []),
        "dev_databases": dev_ov.get("databases", []),
        "dev_servers": dev_ov.get("servers", []),
        "dev_repos": dev_ov["repos"],
        "dev_connections": dev_ov["connections"],
        "dev_updates": dev_ov["updates"],
        "dev_summary": dev_ov["summary"],
        "ops_stats": hub.get_ops_summary_stats() if auth.can_access_tab(user, "operation") else {},
        "personal_notes_count": len(personal_notes),
        "messages": hub.read_agent_messages(limit=50) if user["role"] in ("admin", "manager") else [],
        "platforms": {k: v["label"] for k, v in hub.PLATFORMS.items()},
        "statuses": list(hub.VALID_STATUSES),
        "formats": list(hub.VALID_FORMATS),
        "mcp_url": f"http://{req_host}:{PORT}/mcp",
        "ui_build": UI_BUILD_VERSION,
    }


async def api_state(request):
    user, err = _require_user(request)
    if err:
        return err
    date_str = request.query_params.get("date", "")
    req_host = request.url.hostname or HOST
    payload = await asyncio.to_thread(_build_state_payload, user, date_str, req_host)
    return JSONResponse(payload)


async def api_profiles(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = str(body.get("id") or "").strip()
        is_mgr = auth.can_manage_profiles(user)
        if not is_mgr:
            known_pids = {p["id"] for p in hub.list_profiles()}
            if not pid or pid not in known_pids or not auth.can_access_profile(user, pid):
                return JSONResponse({"error": "Bạn không có quyền thêm/sửa cấu hình Dự án này."}, status_code=403)
            # Non-manager Content staff cannot alter project ownership
            body = dict(body)
            body.pop("owner_user_ids", None)
        res = hub.upsert_profile(
            profile_id=body["id"],
            name=body["name"],
            chrome_profile_dir=body.get("chrome_profile_dir", "Default"),
            chrome_profile_name=body.get("chrome_profile_name", ""),
            eagle_tag=body.get("eagle_tag", ""),
            brand_voice=body.get("brand_voice", ""),
            accounts=body.get("accounts"),
            urls=body.get("urls"),
            channels=body.get("channels"),
            owner_user_ids=body.get("owner_user_ids") if is_mgr else None,
            routing_keywords=body.get("routing_keywords"),
        )
        if body.get("routing_keywords") is not None:
            with hub.get_db() as db:
                hub.auto_route_social_assets(db)
        if is_mgr and isinstance(body.get("owner_user_ids"), list):
            res = hub.set_profile_owners(res["id"], body["owner_user_ids"])
        hub.log_activity(user["display_name"], "upsert_profile", "profile", res["id"], f"Cập nhật dự án {res['name']}", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_profile_owners_set(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới có quyền phân công người đảm nhiệm dự án."}, status_code=403)
    try:
        pid = request.path_params["pid"]
        body = await request.json()
        owner_ids = body.get("owner_user_ids") if isinstance(body.get("owner_user_ids"), list) else []
        res = hub.set_profile_owners(pid, owner_ids)
        hub.log_activity(user["display_name"], "assign_project_owners", "profile", pid, f"Gán phụ trách dự án '{res['name']}': {len(res['owner_user_ids'])} nhân sự", user_id=user["id"])
        for new_uid in res.get("newly_assigned") or []:
            try:
                with hub.get_db() as db:
                    zalo_notify.notify_on_assignment(db, user["id"], user["display_name"], new_uid, res["name"], "Dự án Content")
            except Exception:
                pass
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_profile_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới có quyền xóa Dự án."}, status_code=403)
    try:
        pid = request.path_params["pid"]
        res = hub.delete_profile(pid)
        hub.log_activity(user["display_name"], "delete_profile", "profile", pid, f"Xóa dự án ({res.get('deleted_posts', 0)} bài)", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        await broadcast_event("posts_updated", {"deleted_profile": pid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_anti_dispatch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền điều phối Content."}, status_code=403)
    try:
        body = await request.json()
        mode = str(body.get("mode") or "").strip()
        pid = str(body.get("profile_id") or "").strip()
        post_id = str(body.get("post_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Bạn không được phân công vào Dự án này."}, status_code=403)
        if post_id:
            existing_post = hub.get_post(post_id)
            if not auth.can_access_profile(user, existing_post["profile_id"]):
                return JSONResponse({"error": "Bạn không có quyền thao tác trên bài của Dự án này."}, status_code=403)
        res = hub.dispatch_anti_task(
            mode=mode,
            actor_user_id=user["id"],
            actor_name=user["display_name"],
            profile_id=pid,
            post_id=post_id,
            post_ids=body.get("post_ids") if isinstance(body.get("post_ids"), list) else None,
            instruction=str(body.get("instruction") or ""),
            days=int(body.get("days") or 7),
            target_platforms=body.get("target_platforms") if isinstance(body.get("target_platforms"), list) else None,
            device_id=str(body.get("device_id") or ""),
        )
        hub.log_activity(user["display_name"], f"anti_{mode}", "anti", pid or post_id, str(body.get("instruction") or mode)[:120], user_id=user["id"])
        await broadcast_event("posts_updated", {"anti_mode": mode})
        await broadcast_event("message_created", {"anti_mode": mode})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_profile_open(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        return JSONResponse(hub.launch_real_chrome(body["chrome_profile_dir"], body.get("url", "https://www.facebook.com/")))
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_profile_detect(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        pid = request.path_params["pid"]
        detected = await asyncio.to_thread(hub.detect_active_social_accounts)
        prof = hub.get_profile(pid)
        if detected:
            prof = hub.upsert_profile(
                profile_id=prof["id"],
                name=prof["name"],
                chrome_profile_dir=prof["chrome_profile_dir"],
                chrome_profile_name=prof["chrome_profile_name"],
                eagle_tag=prof["eagle_tag"],
                brand_voice=prof["brand_voice"],
                accounts=detected,
                urls=prof["urls"],
            )
            await broadcast_event("profiles_updated", prof)
        return JSONResponse({"detected": detected, "profile": prof})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_posts(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền truy cập Tab Content."}, status_code=403)
    try:
        body = await request.json()
        if not auth.can_access_profile(user, body["profile_id"]):
            return JSONResponse({"error": "Bạn không được phân quyền truy cập Tiệm này."}, status_code=403)
        try:
            eff_channel_id = _resolve_user_channel(user, body["profile_id"], body.get("channel_id", ""))
        except PermissionError as pe:
            return JSONResponse({"error": str(pe)}, status_code=403)
        req_status = body.get("status", "draft")
        if not auth.can_edit_post_status(user, req_status):
            return JSONResponse({"error": f"Vai trò '{user['role']}' không được đặt trạng thái '{req_status}'."}, status_code=403)
        res = hub.upsert_post(
            profile_id=body["profile_id"],
            platform_name=body["platform"],
            caption=body.get("caption", ""),
            title=body.get("title", ""),
            pillar=body.get("pillar", "knowledge"),
            post_format=body.get("post_format", "single_image"),
            eagle_id=body.get("eagle_id", ""),
            image_path=body.get("image_path", ""),
            media=body.get("media"),
            scheduled_date=body.get("scheduled_date", ""),
            scheduled_time=body.get("scheduled_time", "09:00"),
            status=req_status,
            owner_agent=body.get("owner_agent", user["username"]),
            assignee_id=body.get("assignee_id", user["id"]),
            channel_id=eff_channel_id,
            notes=body.get("notes", ""),
            next_actor=body.get("next_actor", ""),
            handoff_note=body.get("handoff_note", ""),
            angle_note=body.get("angle_note", ""),
            cluster_id=body.get("cluster_id", ""),
            cluster_topic=body.get("cluster_topic", ""),
            platform_meta=body.get("platform_meta"),
            post_id=body.get("id", ""),
        )
        try:
            if res.get("eagle_id") or any((m or {}).get("eagle_id") and "/api/media/" not in str((m or {}).get("url") or "") for m in (res.get("media") or [])):
                st_out = await asyncio.to_thread(hub.stage_post_eagle_media_to_server, res["id"])
                if st_out.get("staged_local", 0) > 0:
                    res = hub.get_post(res["id"])
        except Exception:
            pass
        hub.log_activity(user["display_name"], "create_post", "post", res["id"], f"Tạo bài '{res['title'] or 'Chưa có tiêu đề'}' ({res['platform']})", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_posts_trash(request):
    user, err = _require_user(request)
    if err:
        return err
    items = [p for p in hub.list_trashed_posts() if auth.can_access_channel(user, p["profile_id"], p.get("channel_id", ""), require_channel=True)]
    return JSONResponse({"items": items})


async def api_posts_batch_approve(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_approve_posts(user):
        return JSONResponse({"error": "Bạn không có quyền phê duyệt bài."}, status_code=403)
    try:
        body = await request.json() if await request.body() else {}
        req_pid = str(body.get("profile_id") or "").strip()
        req_cluster = str(body.get("cluster_id") or "").strip()
        if req_pid and not auth.can_access_profile(user, req_pid):
            return JSONResponse({"error": "Bạn không có quyền duyệt bài của Dự án này."}, status_code=403)
        inc_ov = bool(body.get("include_overdue", False))
        if not req_pid and user["role"] not in ("admin", "manager"):
            allowed = [p["id"] for p in hub.list_profiles() if auth.can_access_profile(user, p["id"])]
            total = 0
            skipped_ov = 0
            skipped_refs: list[str] = []
            for pid in allowed:
                sub = hub.batch_approve_posts(
                    date_str=body.get("date", ""),
                    profile_id=pid,
                    only_review=bool(body.get("only_review", True)),
                    cluster_id=req_cluster,
                    include_overdue=inc_ov,
                )
                total += sub["approved_count"]
                skipped_ov += int(sub.get("skipped_overdue_count") or 0)
                skipped_refs.extend(sub.get("skipped_overdue_refs") or [])
            res = {
                "approved_count": total,
                "skipped_overdue_count": skipped_ov,
                "skipped_overdue_refs": skipped_refs[:15],
                "date": body.get("date", ""),
                "profile_id": ",".join(allowed),
                "cluster_id": req_cluster,
            }
        else:
            res = hub.batch_approve_posts(
                date_str=body.get("date", ""),
                profile_id=req_pid,
                only_review=bool(body.get("only_review", True)),
                cluster_id=req_cluster,
                include_overdue=inc_ov,
            )
        hub.log_activity(user["display_name"], "batch_approve", "post", req_pid or req_cluster or "all", f"Duyệt nhanh {res['approved_count']} bài (bỏ qua {res.get('skipped_overdue_count', 0)} quá hạn)", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_posts_reschedule(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        req_pid = str(body.get("profile_id") or "").strip()
        if req_pid and not auth.can_access_profile(user, req_pid):
            return JSONResponse({"error": "Bạn không có quyền chỉnh lịch Dự án này."}, status_code=403)
        also_app = bool(body.get("also_approve", False))
        if also_app and not auth.can_approve_posts(user):
            return JSONResponse({"error": "Bạn không có quyền phê duyệt bài."}, status_code=403)
        res = await asyncio.to_thread(
            hub.reschedule_posts,
            items=body.get("items") if isinstance(body.get("items"), list) else None,
            post_id=str(body.get("post_id") or ""),
            scheduled_date=str(body.get("scheduled_date") or ""),
            scheduled_time=str(body.get("scheduled_time") or ""),
            post_ids=[str(x) for x in body["post_ids"]] if isinstance(body.get("post_ids"), list) else None,
            profile_id=req_pid,
            channel_id=str(body.get("channel_id") or ""),
            platform=str(body.get("platform") or ""),
            only_overdue=bool(body.get("only_overdue", False)),
            start_date=str(body.get("start_date") or ""),
            time_slots=[str(x) for x in body["time_slots"]] if isinstance(body.get("time_slots"), list) else None,
            also_approve=also_app,
        )
        hub.log_activity(
            user["display_name"],
            "reschedule_posts",
            "post",
            req_pid or str(body.get("post_id") or "batch"),
            f"Cập nhật/rải lịch {res.get('updated_count', 0)} bài",
            user_id=user["id"],
        )
        await broadcast_event("posts_updated", {"rescheduled": res.get("updated_count", 0)})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_clusters_spawn(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền điều phối Content."}, status_code=403)
    try:
        body = await request.json()
        pid = str(body.get("profile_id") or "").strip()
        if not pid or not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Bạn không có quyền tạo chùm bài trên Dự án này."}, status_code=403)
        res = hub.spawn_topic_cluster(
            profile_id=pid,
            topic=str(body.get("topic") or "").strip(),
            scheduled_date=str(body.get("scheduled_date") or ""),
            pillar=str(body.get("pillar") or "knowledge"),
            platforms=body.get("platforms") if isinstance(body.get("platforms"), list) else None,
            channel_ids=body.get("channel_ids") if isinstance(body.get("channel_ids"), list) else None,
            status=str(body.get("status") or "draft"),
            owner_agent=str(body.get("owner_agent") or "anti"),
            next_actor=str(body.get("next_actor") or "anti"),
            assignee_id=user["id"],
        )
        hub.log_activity(user["display_name"], "spawn_cluster", "cluster", res["cluster_id"], f"Sinh chùm '{res['cluster_topic']}' ({res['created_count']} bài)", user_id=user["id"])
        await broadcast_event("posts_updated", {"cluster_id": res["cluster_id"], "created_count": res["created_count"]})
        await broadcast_event("message_created", {"cluster_id": res["cluster_id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_get(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        p = hub.get_post(post_id)
        if not auth.can_access_tab(user, "content") or not auth.can_access_channel(
            user, p["profile_id"], p.get("channel_id", ""), require_channel=True
        ):
            return JSONResponse({"error": "Bạn không có quyền xem bài viết của Kênh / Dự án này."}, status_code=403)
        return JSONResponse({"ok": True, "post": p})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


def _strip_vi_accents(text: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", str(text or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower()


def _execute_smart_search_for_user(user: dict[str, Any], raw_q: str, category_filter: str = "all", limit: int = 36) -> dict[str, Any]:
    q = str(raw_q or "").strip()
    q_low = q.lower()
    q_clean = q_low.lstrip("#")
    q_norm = _strip_vi_accents(q_clean)
    tokens = [t for t in q_norm.split() if t]
    cat_f = (category_filter or "all").strip().lower()

    has_content = auth.can_access_tab(user, "content")
    has_op = auth.can_access_tab(user, "operation")
    has_dev = auth.can_access_tab(user, "dev")
    has_private = auth.can_access_tab(user, "private_notes")
    has_admin = auth.can_manage_users(user)

    all_profiles = hub.list_profiles()
    visible_profiles = [
        auth.filter_profile_channels_for_user(user, p)
        for p in all_profiles
        if auth.can_access_profile(user, p["id"])
    ] if has_content else []
    visible_pids = {p["id"]: p for p in visible_profiles}

    scope_badges: list[dict[str, str]] = []
    if has_content:
        if user.get("role") in ("admin", "manager") or "*" in (user.get("allowed_profiles") or []):
            scope_badges.append({"id": "content", "label": f"Content ({len(visible_profiles)} dự án)"})
        else:
            p_names = ", ".join(p["name"] for p in visible_profiles[:2]) or "Chưa gán dự án"
            scope_badges.append({"id": "content", "label": f"Dự án: {p_names}"})
    if has_op:
        scope_badges.append({"id": "operation", "label": "Operation & Web Derma"})
    if has_dev:
        scope_badges.append({"id": "dev", "label": "IT & Git"})
    if has_private:
        scope_badges.append({"id": "notes", "label": "Sổ tay cá nhân"})
    if has_admin:
        scope_badges.append({"id": "admin", "label": "Quản trị"})

    if not q_norm:
        return {"ok": True, "query": q, "scope_badges": scope_badges, "items": []}

    def _match_score(primary: str, secondary: str = "", ref_code: str = "") -> int:
        ref_n = _strip_vi_accents(ref_code).lstrip("#")
        pri_n = _strip_vi_accents(primary)
        sec_n = _strip_vi_accents(secondary)
        blob = f"{ref_n} {pri_n} {sec_n}"
        if not all(tok in blob for tok in tokens):
            return 0
        score = 20
        if ref_n and (ref_n == q_norm or ref_n.startswith(q_norm)):
            score += 100
        if q_norm in pri_n:
            score += 45 if pri_n.startswith(q_norm) else 30
        if q_norm in sec_n:
            score += 15
        return score

    results: list[dict[str, Any]] = []

    with hub.get_db() as db:
        # 1. CONTENT: Posts (full historical SQLite, strictly scoped to user's allowed profiles & channels) + Project Notes + Messenger + Knowledge
        if has_content and cat_f in ("all", "content"):
            if visible_pids:
                p_marks = ",".join("?" for _ in visible_pids)
                post_rows = db.execute(
                    f"""
                    SELECT id, ref_code, profile_id, channel_id, platform, title, caption, status, scheduled_date, scheduled_time
                    FROM posts
                    WHERE COALESCE(deleted_at, '') = '' AND profile_id IN ({p_marks})
                    ORDER BY updated_at DESC
                    LIMIT 900
                    """,
                    list(visible_pids.keys()),
                ).fetchall()
                for r in post_rows:
                    pid = str(r["profile_id"])
                    cid = str(r["channel_id"] or "")
                    if not auth.can_access_channel(user, pid, cid, require_channel=True):
                        continue
                    sc = _match_score(r["title"] or "", r["caption"] or "", r["ref_code"] or "")
                    if sc <= 0:
                        continue
                    prof = visible_pids.get(pid) or {}
                    ch_obj = next((c for c in (prof.get("channels") or []) if c.get("id") == cid), None)
                    ch_lbl = (ch_obj or {}).get("name") or str(r["platform"] or "").upper()
                    snip = (r["title"] or (r["caption"] or "").replace("\n", " ")[:78] or "Chưa có tiêu đề").strip()
                    results.append({
                        "kind": "post",
                        "group": "content",
                        "score": sc,
                        "icon": "file-text",
                        "badge": f"#{r['ref_code']}" if r["ref_code"] else str(r["platform"] or "").upper(),
                        "cat": f"Bài viết · {str(r['platform'] or '').upper()}",
                        "title": snip,
                        "sub": f"{ch_lbl} · {r['scheduled_date'] or 'Chưa hẹn ngày'} {(r['scheduled_time'] or '')[:5]} · {r['status']}",
                        "post_id": r["id"],
                        "profile_id": pid,
                    })

                # Messenger Inbox threads (strictly scoped to allowed channels)
                try:
                    msg_rows = db.execute(
                        f"""
                        SELECT conversation_id, profile_id, channel_id, channel_name, customer_name, detected_phone, last_message, updated_time
                        FROM fb_conversations_inbox
                        WHERE profile_id IN ({p_marks})
                        ORDER BY updated_time DESC
                        LIMIT 250
                        """,
                        list(visible_pids.keys()),
                    ).fetchall()
                    for mr in msg_rows:
                        pid = str(mr["profile_id"])
                        cid = str(mr["channel_id"] or "")
                        if not auth.can_access_channel(user, pid, cid, require_channel=True):
                            continue
                        sc = _match_score(f"{mr['customer_name'] or ''} {mr['detected_phone'] or ''}", f"{mr['last_message'] or ''} {mr['channel_name'] or ''}")
                        if sc <= 0:
                            continue
                        results.append({
                            "kind": "fb_inbox",
                            "group": "content",
                            "score": sc + 5,
                            "icon": "message-circle",
                            "badge": mr["detected_phone"] or "Messenger",
                            "cat": "Tin nhắn Fanpage",
                            "title": mr["customer_name"] or "Khách Messenger",
                            "sub": f"{mr['channel_name'] or 'Fanpage'} · {(mr['last_message'] or '')[:68]}",
                            "profile_id": pid,
                            "channel_id": cid,
                            "conversation_id": mr["conversation_id"],
                        })
                except Exception:
                    pass

                # Shop/Project Notes (scope='shop' for allowed profiles)
                shop_note_rows = db.execute(
                    f"SELECT id, profile_id, title, category, content, updated_at FROM workspace_notes WHERE scope='shop' AND profile_id IN ({p_marks}) ORDER BY updated_at DESC LIMIT 120",
                    list(visible_pids.keys()),
                ).fetchall()
                for nr in shop_note_rows:
                    sc = _match_score(nr["title"] or "", nr["content"] or "")
                    if sc <= 0:
                        continue
                    p_name = (visible_pids.get(nr["profile_id"]) or {}).get("name") or nr["profile_id"]
                    results.append({
                        "kind": "shop_note",
                        "group": "content",
                        "score": sc,
                        "icon": "book-open",
                        "badge": "Ghi chú dự án",
                        "cat": p_name,
                        "title": nr["title"] or "Ghi chú dự án",
                        "sub": (nr["content"] or "").replace("#", "").replace("\n", " ").strip()[:82] or p_name,
                        "note_id": nr["id"],
                        "profile_id": nr["profile_id"],
                    })

            # Knowledge & Skill Vault (accessible to Content users)
            kb_rows = db.execute("SELECT id, category, title, tags, content FROM knowledge_items ORDER BY updated_at DESC LIMIT 150").fetchall()
            for kr in kb_rows:
                sc = _match_score(kr["title"] or "", f"{kr['tags'] or ''} {kr['content'] or ''}")
                if sc <= 0:
                    continue
                results.append({
                    "kind": "knowledge",
                    "group": "content",
                    "score": sc - 4,
                    "icon": "Library" if False else "sparkles",
                    "badge": f"Skill · {kr['category']}",
                    "cat": "Kho Tri Thức",
                    "title": kr["title"],
                    "sub": (kr["content"] or "").replace("#", "").replace("\n", " ").strip()[:82],
                    "kb_id": kr["id"],
                    "kb_cat": kr["category"],
                })

        # 2. OPERATION: Web Derma Products, Ads FB Notes, Shopee Master Products
        if has_op and cat_f in ("all", "operation"):
            prod_rows = db.execute(
                "SELECT id, name, channel, sku_or_price, insight_hook, content_body, live_url FROM ops_products ORDER BY updated_at DESC LIMIT 300"
            ).fetchall()
            for pr in prod_rows:
                sc = _match_score(pr["name"] or "", f"{pr['sku_or_price'] or ''} {pr['insight_hook'] or ''} {pr['content_body'] or ''}")
                if sc <= 0:
                    continue
                results.append({
                    "kind": "ops_product",
                    "group": "operation",
                    "score": sc,
                    "icon": "package",
                    "badge": pr["sku_or_price"] or "Web Derma",
                    "cat": "Sản phẩm Web",
                    "title": pr["name"],
                    "sub": (pr["insight_hook"] or pr["content_body"] or pr["live_url"] or "Operation · Sản phẩm Web Derma").replace("\n", " ")[:84],
                    "product_id": pr["id"],
                })

            ads_note_rows = db.execute(
                "SELECT id, title, category, content FROM workspace_notes WHERE scope='ops_ads' ORDER BY updated_at DESC LIMIT 120"
            ).fetchall()
            for ar in ads_note_rows:
                sc = _match_score(ar["title"] or "", ar["content"] or "")
                if sc <= 0:
                    continue
                results.append({
                    "kind": "ops_ads_note",
                    "group": "operation",
                    "score": sc,
                    "icon": "megaphone",
                    "badge": "Ads Facebook",
                    "cat": "Ghi chú Ads",
                    "title": ar["title"],
                    "sub": (ar["content"] or "").replace("#", "").replace("\n", " ").strip()[:84] or "Bảng công việc Ads Facebook",
                    "note_id": ar["id"],
                })

            try:
                sp_rows = db.execute(
                    "SELECT id, name, brand, category, active_ingredient FROM shopee_master_products ORDER BY updated_at DESC LIMIT 200"
                ).fetchall()
                for sr in sp_rows:
                    sc = _match_score(sr["name"] or "", f"{sr['brand'] or ''} {sr['category'] or ''} {sr['active_ingredient'] or ''}")
                    if sc <= 0:
                        continue
                    results.append({
                        "kind": "shopee_product",
                        "group": "operation",
                        "score": sc - 2,
                        "icon": "shopping-bag",
                        "badge": sr["brand"] or "Shopee",
                        "cat": "Shopee Hub",
                        "title": sr["name"],
                        "sub": f"{sr['category'] or 'Sản phẩm gốc'} · {sr['active_ingredient'] or ''}".strip(" ·"),
                        "master_id": sr["id"],
                    })
            except Exception:
                pass

        # 3. PRIVATE NOTES: Strictly owner_user_id == user['id'] ONLY (zero cross-account leak!)
        if has_private and cat_f in ("all", "notes"):
            priv_rows = db.execute(
                "SELECT id, title, category, content, updated_at FROM workspace_notes WHERE scope='personal' AND owner_user_id=? ORDER BY updated_at DESC LIMIT 150",
                (user["id"],),
            ).fetchall()
            for pnr in priv_rows:
                sc = _match_score(pnr["title"] or "", pnr["content"] or "")
                if sc <= 0:
                    continue
                results.append({
                    "kind": "personal_note",
                    "group": "notes",
                    "score": sc + 4,
                    "icon": "lock",
                    "badge": "Riêng tư",
                    "cat": "Góc riêng của tôi",
                    "title": pnr["title"],
                    "sub": (pnr["content"] or "").replace("#", "").replace("\n", " ").strip()[:84] or "Ghi chú cá nhân bảo mật",
                    "note_id": pnr["id"],
                })

        # 4. IT & DEV: Strictly ONLY when user has 'dev' permission!
        if has_dev and cat_f in ("all", "dev"):
            dt_rows = db.execute(
                "SELECT id, title, module, status, priority, description FROM dev_tasks ORDER BY updated_at DESC LIMIT 200"
            ).fetchall()
            for dt_r in dt_rows:
                ref_c = dt_r["id"][-6:].upper()
                sc = _match_score(dt_r["title"] or "", f"{dt_r['module'] or ''} {dt_r['description'] or ''}", ref_c)
                if sc <= 0:
                    continue
                results.append({
                    "kind": "dev_task",
                    "group": "dev",
                    "score": sc,
                    "icon": "terminal",
                    "badge": dt_r["module"] or "IT Task",
                    "cat": "Đầu việc IT",
                    "title": dt_r["title"],
                    "sub": f"{dt_r['status']} · Ưu tiên: {dt_r['priority']}",
                    "task_id": dt_r["id"],
                })

            dr_rows = db.execute(
                "SELECT id, name, full_name, project_group, description, deploy_url, html_url FROM dev_repos ORDER BY updated_at DESC LIMIT 200"
            ).fetchall()
            for dr_r in dr_rows:
                sc = _match_score(f"{dr_r['full_name'] or dr_r['name'] or ''}", f"{dr_r['project_group'] or ''} {dr_r['description'] or ''} {dr_r['deploy_url'] or ''}")
                if sc <= 0:
                    continue
                results.append({
                    "kind": "dev_repo",
                    "group": "dev",
                    "score": sc,
                    "icon": "git-branch",
                    "badge": dr_r["project_group"] or "Git Repo",
                    "cat": "Kho Git",
                    "title": dr_r["full_name"] or dr_r["name"],
                    "sub": dr_r["deploy_url"] or dr_r["description"] or dr_r["html_url"] or "Git Repository",
                    "repo_id": dr_r["id"],
                })

            du_rows = db.execute(
                "SELECT id, ref_code, project_group, version_tag, environment, status, title, changelog FROM dev_project_updates ORDER BY updated_at DESC LIMIT 120"
            ).fetchall()
            for du_r in du_rows:
                sc = _match_score(du_r["title"] or "", f"{du_r['project_group'] or ''} {du_r['version_tag'] or ''} {du_r['changelog'] or ''}", du_r["ref_code"] or "")
                if sc <= 0:
                    continue
                results.append({
                    "kind": "dev_update",
                    "group": "dev",
                    "score": sc,
                    "icon": "rocket",
                    "badge": f"#{du_r['ref_code']}" if du_r["ref_code"] else (du_r["version_tag"] or "Deploy"),
                    "cat": "Update & Deploy",
                    "title": du_r["title"],
                    "sub": f"{du_r['project_group']} · {du_r['environment']} · {du_r['status']}",
                    "update_id": du_r["id"],
                })

        # 5. ADMIN: Staff accounts (strictly Admin only)
        if has_admin and cat_f in ("all", "admin"):
            for u_row in auth.list_users(db):
                sc = _match_score(f"{u_row['display_name']} @{u_row['username']}", u_row.get("role_label") or u_row["role"])
                if sc <= 0:
                    continue
                results.append({
                    "kind": "admin_user",
                    "group": "admin",
                    "score": sc,
                    "icon": "shield-check",
                    "badge": u_row["role"].upper(),
                    "cat": "Tài khoản Nhân sự",
                    "title": f"{u_row['display_name']} (@{u_row['username']})",
                    "sub": f"Vai trò: {u_row.get('role_label') or u_row['role']} · Trạng thái: {'Đang hoạt động' if u_row['is_active'] else 'Đã khóa'}",
                    "user_id": u_row["id"],
                })

    results.sort(key=lambda x: x["score"], reverse=True)
    return {
        "ok": True,
        "query": q,
        "scope_badges": scope_badges,
        "items": results[: max(5, min(int(limit or 36), 60))],
    }


async def api_smart_search(request):
    user, err = _require_user(request)
    if err:
        return err
    q = request.query_params.get("q", "")
    cat = request.query_params.get("cat", "all")
    lim = int(request.query_params.get("limit", "36") or "36")
    res = await asyncio.to_thread(_execute_smart_search_for_user, user, q, cat, lim)
    return JSONResponse(res)


async def api_post_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        existing = hub.get_post(post_id)
        if not auth.can_access_channel(user, existing["profile_id"], existing.get("channel_id", ""), require_channel=True):
            return JSONResponse({"error": "Bạn không có quyền sửa bài của Kênh / Dự án này."}, status_code=403)
        body = await request.json()
        if "channel_id" in body and body["channel_id"] != existing.get("channel_id"):
            if not auth.can_access_channel(user, existing["profile_id"], str(body["channel_id"] or ""), require_channel=True):
                return JSONResponse({"error": "Bạn không có quyền chuyển bài sang Page / Kênh này."}, status_code=403)
        if "status" in body and body["status"] != existing["status"]:
            if not auth.can_edit_post_status(user, body["status"]):
                return JSONResponse({"error": f"Vai trò '{user['role']}' không được chuyển sang trạng thái '{body['status']}'."}, status_code=403)
        res = hub.update_post(post_id, body)
        try:
            if ("media" in body or "eagle_id" in body or res.get("status") in ("review", "approved")) and (
                res.get("eagle_id") or any((m or {}).get("eagle_id") and "/api/media/" not in str((m or {}).get("url") or "") for m in (res.get("media") or []))
            ):
                st_out = await asyncio.to_thread(hub.stage_post_eagle_media_to_server, res["id"])
                if st_out.get("staged_local", 0) > 0:
                    res = hub.get_post(res["id"])
        except Exception:
            pass
        if "status" in body and body["status"] != existing["status"]:
            hub.log_activity(user["display_name"], "status_change", "post", post_id, f"{existing['status']} → {res['status']}: {res['title'] or post_id}", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_duplicate(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        existing = hub.get_post(post_id)
        if not auth.can_access_profile(user, existing["profile_id"]):
            return JSONResponse({"error": "Không có quyền truy cập Tiệm này."}, status_code=403)
        body = await request.json() if await request.body() else {}
        target_profile_ids = body.get("target_profile_ids")
        target_platforms = body.get("target_platforms")
        target_date = body.get("target_date", "")

        # Bulk multi-page / multi-platform clone mode
        if isinstance(target_profile_ids, list) or isinstance(target_platforms, list):
            pids = [p for p in (target_profile_ids or [existing["profile_id"]]) if auth.can_access_profile(user, p)]
            plats = [pl for pl in (target_platforms or [existing["platform"]]) if pl in hub.PLATFORMS]
            if not pids or not plats:
                return JSONResponse({"error": "Vui lòng chọn ít nhất 1 Tiệm và 1 Nền tảng hợp lệ."}, status_code=400)
            created = []
            for pid in pids:
                for pl in plats:
                    created.append(hub.duplicate_post(post_id=post_id, target_platform=pl, target_date=target_date, target_profile_id=pid))
            hub.log_activity(user["display_name"], "bulk_duplicate_post", "post", post_id, f"Nhân bản hàng loạt {len(created)} bài ({len(pids)} Tiệm × {len(plats)} Kênh)", user_id=user["id"])
            await broadcast_event("posts_updated", {"bulk_duplicated": len(created)})
            return JSONResponse({"created_count": len(created), "posts": created, "id": created[0]["id"]})

        res = hub.duplicate_post(
            post_id=post_id,
            target_platform=body.get("target_platform", ""),
            target_date=target_date,
            target_profile_id=body.get("target_profile_id", ""),
        )
        hub.log_activity(user["display_name"], "duplicate_post", "post", res["id"], f"Nhân bản từ {post_id} → {res['platform']}", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        existing = hub.get_post(post_id)
        if not auth.can_delete_post(user, existing):
            return JSONResponse({"error": "Bạn không có quyền xóa bài viết này."}, status_code=403)
        res = hub.delete_post(post_id)
        hub.log_activity(user["display_name"], "trash_post", "post", post_id, f"Chuyển vào thùng rác: {existing['title'] or post_id}", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_restore(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_approve_posts(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới có quyền khôi phục bài."}, status_code=403)
    try:
        post_id = request.path_params["post_id"]
        res = hub.restore_post(post_id)
        hub.log_activity(user["display_name"], "restore_post", "post", post_id, f"Khôi phục bài: {res['title'] or post_id}", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_permanent_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới có quyền xóa vĩnh viễn."}, status_code=403)
    try:
        post_id = request.path_params["post_id"]
        res = hub.permanent_delete_post(post_id)
        hub.log_activity(user["display_name"], "permanent_delete", "post", post_id, "Xóa vĩnh viễn khỏi thùng rác", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_restore_revision(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        existing = hub.get_post(post_id)
        if not auth.can_access_profile(user, existing["profile_id"]):
            return JSONResponse({"error": "Không có quyền sửa bài của Tiệm này."}, status_code=403)
        body = await request.json() if await request.body() else {}
        res = hub.restore_post_revision(post_id, int(body.get("index", 0)))
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_comments_list(request):
    user, err = _require_user(request)
    if err:
        return err
    post_id = request.path_params["post_id"]
    return JSONResponse({"comments": hub.list_comments(post_id)})


async def api_post_comments_add(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        body = await request.json()
        res = hub.add_comment(post_id, body.get("content", ""), user_id=user["id"], author_name=user["display_name"])
        hub.log_activity(user["display_name"], "comment", "post", post_id, body.get("content", "")[:120], user_id=user["id"])
        try:
            post_obj = hub.get_post(post_id)
            with hub.get_db() as db:
                zalo_notify.notify_on_comment(db, user["id"], user["display_name"], post_obj, body.get("content", ""))
        except Exception:
            pass
        await broadcast_event("comment_created", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_fill(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        res = await asyncio.to_thread(hub.fill_post_in_real_chrome, request.path_params["post_id"], bool(body.get("auto_publish", False)))
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_done(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        res = await _dispatch_async("hub_mark_posted", {"post_id": request.path_params["post_id"], "post_url": body.get("post_url", "")})
        hub.log_activity(user["display_name"], "mark_posted", "post", request.path_params["post_id"], f"Đánh dấu đã đăng {body.get('post_url', '')}", user_id=user["id"])
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_messages(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        res = hub.post_agent_message(
            sender=body.get("sender") or user["display_name"],
            recipient=body.get("recipient", "all"),
            content=body["content"],
            topic=body.get("topic", ""),
            post_id=body.get("post_id", ""),
        )
        await broadcast_event("message_created", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_anti_tasks_list(request):
    user, err = _require_user(request)
    if err:
        return err
    st = request.query_params.get("status", "")
    lim = min(int(request.query_params.get("limit", 30) or 30), 100)
    return JSONResponse({"items": hub.list_anti_tasks(status=st, limit=lim)})


async def api_anti_tasks_create(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        task = hub.create_anti_task(
            post_id=str(body.get("post_id") or ""),
            brief=str(body.get("brief") or ""),
            media_type=str(body.get("media_type") or "image"),
            task_type=str(body.get("task_type") or "attach_media"),
            profile_id=str(body.get("profile_id") or ""),
            channel_id=str(body.get("channel_id") or ""),
            requested_by=str(body.get("requested_by") or user["display_name"]),
            device_id=str(body.get("device_id") or ""),
        )
        await broadcast_event("anti_task_created", task)
        return JSONResponse(task)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_anti_task_get(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        return JSONResponse(hub.get_anti_task(request.path_params["tid"]))
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


async def api_anti_task_claim(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if (await request.body()) else {}
        task = hub.claim_anti_task(request.path_params["tid"], device_id=str(body.get("device_id") or ""))
        await broadcast_event("anti_task_updated", task)
        return JSONResponse(task)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_anti_task_complete(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        task = hub.complete_anti_task(
            request.path_params["tid"],
            status=str(body.get("status") or "done"),
            result=body.get("result") or {},
            reply_text=str(body.get("reply_text") or ""),
        )
        await broadcast_event("anti_task_updated", task)
        return JSONResponse(task)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_media_upload(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        form = await request.form()
        files = form.getlist("files")
        if not files and "file" in form:
            files = [form["file"]]
        if not files:
            return JSONResponse({"error": "Không có file nào được gửi lên."}, status_code=400)
        uploaded = []
        for f in files:
            data = await f.read()
            saved = await asyncio.to_thread(
                media.save_uploaded_bytes,
                getattr(f, "filename", "upload.jpg") or "upload.jpg",
                data,
            )
            uploaded.append(saved)
        hub.log_activity(user["display_name"], "upload_media", "media", "", f"Tải lên {len(uploaded)} file media", user_id=user["id"])
        return JSONResponse({"items": uploaded})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_media_upload_chunk(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        form = await request.form()
        upload_id = str(form.get("upload_id") or "").strip()
        filename = str(form.get("filename") or "video.mp4").strip()
        chunk_index = int(form.get("chunk_index") or 0)
        total_chunks = int(form.get("total_chunks") or 1)
        f_obj = form.get("chunk") or form.get("file")
        if f_obj is None or not hasattr(f_obj, "read"):
            return JSONResponse({"error": "Thiếu dữ liệu chunk."}, status_code=400)
        chunk_bytes = await f_obj.read()
        out = await asyncio.to_thread(
            media.append_upload_chunk,
            upload_id=upload_id,
            chunk_index=chunk_index,
            total_chunks=total_chunks,
            filename=filename,
            chunk_bytes=chunk_bytes,
        )
        if out.get("done") and out.get("item"):
            it = out["item"]
            hub.log_activity(
                user["display_name"],
                "upload_media",
                "media",
                it.get("rel_path", ""),
                f"Tải lên clip/media '{it.get('filename')}' ({round(int(it.get('size', 0)) / 1048576, 1)} MB)",
                user_id=user["id"],
            )
        return JSONResponse(out)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_media_serve(request):
    rel_path = request.path_params["rel_path"]
    fpath = media.resolve_uploaded_file(rel_path)
    if fpath:
        return FileResponse(str(fpath))
    return JSONResponse({"error": "Không tìm thấy file media"}, status_code=404)


async def api_logs(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới xem được nhật ký hệ thống."}, status_code=403)
    limit = min(int(request.query_params.get("limit", 80)), 200)
    return JSONResponse({"logs": hub.list_activity_logs(limit=limit)})


async def api_admin_settings(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới xem được cấu hình Server & MCP Token."}, status_code=403)
    with hub.get_db() as db:
        mcp_token = auth.get_mcp_token(db)
    backup_dir = hub.DB_PATH.parent / "backups"
    backups = sorted([p.name for p in backup_dir.glob("content_hub_*.sqlite")], reverse=True) if backup_dir.is_dir() else []
    return JSONResponse({
        "mcp_url": f"http://{request.url.hostname or HOST}:{PORT}/mcp",
        "mcp_token": mcp_token,
        "mcp_require_local_token": MCP_REQUIRE_LOCAL_TOKEN,
        "host": HOST,
        "port": PORT,
        "backups": backups[:14],
    })


async def api_admin_rotate_mcp_token(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới có quyền đổi MCP Token."}, status_code=403)
    with hub.get_db() as db:
        new_tok = auth.rotate_mcp_token(db)
    hub.log_activity(user["display_name"], "rotate_mcp_token", "settings", "mcp_api_token", "Tạo mới MCP Bearer Token", user_id=user["id"])
    return JSONResponse({"mcp_token": new_tok})


async def api_admin_backup(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới có quyền sao lưu DB."}, status_code=403)
    res = await asyncio.to_thread(hub.backup_database)
    hub.log_activity(user["display_name"], "backup_db", "settings", "sqlite", f"Sao lưu DB ({res['size_bytes']} bytes)", user_id=user["id"])
    return JSONResponse(res)


async def api_admin_tokens_list(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới được quản lý Access Token."}, status_code=403)
    with hub.get_db() as db:
        tokens = auth.list_api_tokens(db)
    return JSONResponse({"tokens": tokens, "valid_scopes": list(auth.VALID_API_SCOPES)})


async def api_admin_tokens_create(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới được tạo Access Token."}, status_code=403)
    try:
        body = await request.json()
        with hub.get_db() as db:
            res = auth.create_api_token(
                db,
                name=body.get("name", ""),
                scopes=body.get("scopes"),
                allowed_profiles=body.get("allowed_profiles"),
                allowed_channels=body.get("allowed_channels"),
                user_id=str(body.get("user_id") or ""),
                created_by=user["display_name"],
            )
        hub.log_activity(user["display_name"], "create_api_token", "api_token", res["id"], f"Tạo Access Token cho '{res['name']}' ({', '.join(res['scopes'])})", user_id=user["id"])
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_admin_tokens_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới được thu hồi Access Token."}, status_code=403)
    try:
        tid = request.path_params["tid"]
        with hub.get_db() as db:
            res = auth.revoke_api_token(db, tid)
        hub.log_activity(user["display_name"], "revoke_api_token", "api_token", tid, f"Thu hồi Access Token {tid}", user_id=user["id"])
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_admin_zalo_get(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới xem cấu hình thông báo Zalo."}, status_code=403)
    with hub.get_db() as db:
        cfg = zalo_notify.get_config(db)
    return JSONResponse({"config": cfg})


async def api_admin_zalo_save(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới sửa cấu hình thông báo Zalo."}, status_code=403)
    try:
        body = await request.json()
        with hub.get_db() as db:
            cfg = zalo_notify.save_config(db, body)
        hub.log_activity(user["display_name"], "update_zalo_notify", "settings", "zalo_notify", f"Bật={cfg['enabled']} · Gateway={cfg['gateway_url']}", user_id=user["id"])
        return JSONResponse({"config": cfg})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_admin_zalo_test(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới được gửi thử Zalo."}, status_code=403)
    try:
        body = await request.json()
        with hub.get_db() as db:
            cfg = zalo_notify.get_config(db)
        phone = body.get("phone") or cfg.get("default_admin_phone") or user.get("zalo_phone") or ""
        msg = body.get("message") or f"✅ [Content Hub] Tin nhắn kiểm tra kết nối Zalo thành công! ({hub._now()})"
        res = await asyncio.to_thread(zalo_notify.send_zalo_message, phone, msg, cfg)
        return JSONResponse(res, status_code=200 if res.get("ok") else 400)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# Operation Hub API (Content <-> Dev/Ads Handoff & Product Listing Pipeline)
# ---------------------------------------------------------------------------

def _build_operation_overview_payload() -> dict[str, Any]:
    handoff_posts = hub.list_ops_handoff_posts()
    products = hub.list_ops_products(slim=True)
    campaigns = ops_notion_bridge.list_ops_campaigns()
    ads_notes = hub.list_notes(scope="ops_ads")
    last_web_sync = {}
    last_pharma_sync = {}
    pickable: list[dict[str, Any]] = []
    try:
        with hub.get_db() as db:
            for k_sync, target_d in (("web_derma_last_sync", "derma"), ("web_pharma_last_sync", "pharma")):
                row = db.execute("SELECT value_json FROM remote_kv_config WHERE key=?", (k_sync,)).fetchone()
                if row and row["value_json"]:
                    parsed_sync = json.loads(row["value_json"])
                    slim_sync = {
                        "synced_at": parsed_sync.get("synced_at", ""),
                        "total_products": parsed_sync.get("total_products", 0),
                        "in_stock": parsed_sync.get("in_stock", 0),
                    }
                    if target_d == "derma":
                        last_web_sync = slim_sync
                    else:
                        last_pharma_sync = slim_sync
            pk_rows = db.execute(
                """
                SELECT id, ref_code, profile_id, platform, title, substr(caption, 1, 90) AS caption, post_url
                FROM posts
                WHERE COALESCE(deleted_at, '') = ''
                  AND COALESCE(ops_handoff, '') = ''
                  AND status IN ('approved', 'filled', 'posted')
                ORDER BY updated_at DESC LIMIT 50
                """
            ).fetchall()
            pickable = [dict(r) for r in pk_rows]
    except Exception:
        pass
    stats = hub.get_ops_summary_stats()
    stats["web_derma_unposted"] = sum(
        1 for pr in products
        if pr.get("channel") == "web_derma" and pr.get("in_stock", True) and int(pr.get("social_post_count") or 0) == 0
    )
    stats["web_pharma_unposted"] = sum(
        1 for pr in products
        if pr.get("channel") == "web_pharma" and pr.get("in_stock", True) and int(pr.get("social_post_count") or 0) == 0
    )
    return {
        "handoff_posts": handoff_posts,
        "products": products,
        "campaigns": campaigns,
        "ads_notes": ads_notes,
        "pickable_posts": pickable,
        "stats": stats,
        "web_derma_sync": last_web_sync,
        "web_pharma_sync": last_pharma_sync,
    }


async def api_operation_overview(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Bạn không có quyền truy cập Khu Vận Hành (Operation)."}, status_code=403)
    payload = await asyncio.to_thread(_build_operation_overview_payload)
    return JSONResponse(payload)


async def api_operation_campaigns_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        cid = request.path_params.get("cid") or body.get("id", "")
        existing = None
        if cid:
            with hub.get_db() as db:
                row = db.execute("SELECT * FROM ops_campaigns WHERE id=?", (cid,)).fetchone()
                if row:
                    existing = dict(row)
        def _pick(k, default=""):
            if k in body and body[k] is not None and (body[k] != "" or existing is None):
                return body[k]
            return existing.get(k, default) if existing else default
        res = ops_notion_bridge.upsert_ops_campaign(
            campaign_id=cid,
            kind=_pick("kind", "seeding"),
            title=_pick("title", ""),
            source_channel=_pick("source_channel", ""),
            target_url=_pick("target_url", ""),
            status=_pick("status", ""),
            budget=float(_pick("budget", 0) or 0),
            clicks=int(_pick("clicks", 0) or 0),
            impressions=int(_pick("impressions", 0) or 0),
            cpc=float(_pick("cpc", 0) or 0),
            cost=float(_pick("cost", 0) or 0),
            conversions=int(_pick("conversions", 0) or 0),
            target_count=int(_pick("target_count", 0) or 0),
            done_count=int(_pick("done_count", 0) or 0),
            keywords_or_script=_pick("keywords_or_script", ""),
            notes=_pick("notes", ""),
            applied_date=_pick("applied_date", ""),
        )
        await broadcast_event("operation_updated", {"campaign": res["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_campaigns_delete(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        cid = request.path_params["cid"]
        res = ops_notion_bridge.delete_ops_campaign(cid)
        await broadcast_event("operation_updated", {"campaign_deleted": cid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_import_notion(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        token = str(body.get("notion_token") or os.environ.get("NOTION_TOKEN", "")).strip()
        res = await asyncio.to_thread(ops_notion_bridge.migrate_all_operation_from_notion, token)
        hub.log_activity(user["display_name"], "ops_full_notion_import", "operation", "notion", f"Đồng bộ toàn bộ Operation từ Notion", user_id=user["id"])
        await broadcast_event("operation_updated", {"full_notion_import": True})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_agent_rules(request):
    """Notion-style self-documenting data contract & guardrails for external Agents / Anti."""
    user, err = _require_user(request)
    if err:
        return err
    base = f"http://{request.url.hostname or HOST}:{PORT}"
    return JSONResponse({
        "mode": "data_only_api",
        "actor": user.get("display_name"),
        "scopes": user.get("api_scopes") or ["session_user"],
        "strict_rules": [
            "CHỈ đọc/thêm/sửa bản ghi dữ liệu qua REST API được cấp quyền bên dưới.",
            "KHÔNG sửa code backend/frontend, KHÔNG sửa schema DB, KHÔNG đổi cấu trúc dự án/kênh/skill.",
            "KHÔNG xóa bản ghi (DELETE bị chặn ở tầng server); muốn đóng/ẩn thì cập nhật cột status.",
            "Mọi thao tác ghi đều tự động lưu vào activity_logs và đồng bộ realtime lên giao diện Web Hub.",
        ],
        "endpoints": {
            "agent_web_products_search": f"GET {base}/api/agent/web-products?q=&channel=all&in_stock_only=true",
            "agent_web_product_by_code": f"GET/PATCH {base}/api/agent/web-products/{{ref_code}} (vd: WD-3638, WP-1842, WD-N001)",
            "woocommerce_realtime_webhook": f"POST {base}/api/webhooks/woocommerce/{{web_derma|web_pharma}}",
            "operation_overview": f"GET {base}/api/operation/overview",
            "operation_products": f"POST/PATCH {base}/api/operation/products",
            "operation_campaigns": f"POST/PATCH {base}/api/operation/campaigns",
            "operation_post_handoff": f"PATCH {base}/api/operation/posts/{{post_id}}",
            "shopee_overview": f"GET {base}/api/shopee/overview",
            "shopee_master_products": f"GET/POST/PATCH {base}/api/shopee/master-products",
            "shopee_distribute": f"POST {base}/api/shopee/master-products/{{mp_id}}/distribute",
            "shopee_insights": f"GET/POST/PATCH {base}/api/shopee/insights",
            "shopee_listing_pack": f"GET {base}/api/shopee/listing-pack?shop_key=dermaskin86&status_post=S%E1%BA%B5n%20s%C3%A0ng",
            "shopee_returns_bulk": f"POST {base}/api/shopee/returns/bulk-upsert",
            "shopee_return_patch": f"PATCH {base}/api/shopee/returns/{{order_sn}}",
            "shopee_inventory_bulk": f"POST {base}/api/shopee/inventory/bulk-upsert",
            "shopee_replacements_next": f"GET {base}/api/shopee/replacements/next",
            "shopee_replacements_result": f"POST {base}/api/shopee/replacements/{{rep_id}}/result",
            "content_posts": f"GET/POST/PATCH {base}/api/posts",
        },
        "enums": {
            "ops_product_channels": list(hub.OPS_PRODUCT_CHANNELS.keys()),
            "ops_product_statuses": list(hub.OPS_PRODUCT_STATUSES),
            "ops_campaign_kinds": list(ops_notion_bridge.CAMPAIGN_KINDS),
            "shopee_shops": list(shopee_hub.SHOPEE_SHOPS.keys()),
            "shopee_return_handle_statuses": list(shopee_hub.RETURN_HANDLE_STATUSES),
        },
    })


async def api_operation_post_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Bạn không có quyền cập nhật bàn giao Operation."}, status_code=403)
    try:
        pid = request.path_params["post_id"]
        body = await request.json()
        allowed = {k: v for k, v in body.items() if k in ("ops_handoff", "ops_status", "ops_notes", "post_url")}
        res = hub.update_post(pid, allowed)
        hub.log_activity(user["display_name"], "ops_handoff_update", "post", pid, f"Operation: {res.get('ops_handoff') or 'gỡ'} -> {res.get('ops_status') or '-'}", user_id=user["id"])
        await broadcast_event("posts_updated", res)
        await broadcast_event("operation_updated", {"post_id": pid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_products_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = request.path_params.get("pid") or body.get("ref_code") or body.get("id", "")
        existing = None
        if pid:
            with hub.get_db() as db:
                row = hub._resolve_ops_product_row(db, str(pid))
                if row:
                    existing = dict(row)
                    pid = str(existing["id"])
        def _pick(k, default=""):
            if k in body and body[k] is not None and (body[k] != "" or existing is None):
                return body[k]
            return existing.get(k, default) if existing else default
        res = hub.upsert_ops_product(
            product_id=pid,
            name=_pick("name", ""),
            channel=_pick("channel", "web_derma"),
            sku_or_price=_pick("sku_or_price", ""),
            insight_hook=_pick("insight_hook", ""),
            content_body=_pick("content_body", ""),
            media_link=_pick("media_link", ""),
            live_url=_pick("live_url", ""),
            status=_pick("status", "content_writing"),
            assignee=_pick("assignee", ""),
            notes=_pick("notes", ""),
            created_by=user["display_name"],
        )
        hub.log_activity(user["display_name"], "ops_product_save", "ops_product", res["id"], f"SP '{res['name']}' ({res['channel']}) -> {res['status']}", user_id=user["id"])
        await broadcast_event("operation_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_products_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Bạn không có quyền xóa Sản phẩm trong Operation."}, status_code=403)
    try:
        pid = request.path_params["pid"]
        res = hub.delete_ops_product(pid)
        hub.log_activity(user["display_name"], "ops_product_delete", "ops_product", pid, f"Xóa sản phẩm bàn giao {pid}", user_id=user["id"])
        await broadcast_event("operation_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_product_detail(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Bạn không có quyền xem Sản phẩm trong Operation."}, status_code=403)
    try:
        pid = request.path_params["pid"]
        prod = await asyncio.to_thread(hub.get_ops_product_detail, pid)
        return JSONResponse({"ok": True, "product": prod})
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_sync_web_derma(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Bạn không có quyền đồng bộ Operation."}, status_code=403)
    try:
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        base_u = str((body or {}).get("base_url") or "").strip()
        ch_u = str((body or {}).get("channel") or "").strip()
        if not base_u and not ch_u:
            res = await asyncio.to_thread(hub.sync_all_web_catalogs_realtime)
        else:
            if not base_u:
                base_u = "https://khaihoanpharma.com" if ch_u == "web_pharma" else "https://khaihoanderma.com"
            elif ch_u == "web_pharma" and "khaihoanderma.com" in base_u:
                base_u = "https://khaihoanpharma.com"
            res = await asyncio.to_thread(hub.sync_khaihoanderma_catalog, base_u, 12, ch_u)
        hub.log_activity(
            user["display_name"],
            "ops_sync_web_derma",
            "ops_product",
            "web_derma",
            f"Đồng bộ {res.get('total_products', 0)} SP từ {base_u} ({res.get('in_stock', 0)} còn hàng)",
            user_id=user["id"],
        )
        await broadcast_event("operation_updated", {"web_derma_synced": res.get("total_products", 0)})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_operation_product_spawn_social(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        pid = request.path_params["pid"]
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        target_prof = str(body.get("profile_id") or "khai_hoan").strip() or "khai_hoan"
        if not auth.can_access_profile(user, target_prof):
            allowed = user.get("allowed_profiles") or []
            if allowed:
                target_prof = allowed[0]
            else:
                return JSONResponse({"error": "Tài khoản chưa được phân quyền vào dự án Content đích."}, status_code=403)
        res = await asyncio.to_thread(
            hub.spawn_social_post_from_ops_product,
            product_ref=pid,
            profile_id=target_prof,
            platform_name=str(body.get("platform") or "fb"),
            channel_id=str(body.get("channel_id") or ""),
            title=str(body.get("title") or ""),
            caption=str(body.get("caption") or ""),
            first_comment=str(body.get("first_comment") or ""),
            scheduled_date=str(body.get("scheduled_date") or ""),
            scheduled_time=str(body.get("scheduled_time") or "09:30"),
            max_images=int(body.get("max_images") or 3),
            layout_preset=str(body.get("layout_preset") or ""),
            status=str(body.get("status") or "draft"),
            owner_agent="human",
        )
        post = res["post"]
        hub.log_activity(
            user["display_name"],
            "ops_spawn_social_post",
            "post",
            post["id"],
            f"Tạo bài {post['platform'].upper()} #{post.get('ref_code') or post['id']} từ SP Web Derma '{res['product']['name']}'",
            user_id=user["id"],
        )
        await broadcast_event("posts_updated", post)
        await broadcast_event("operation_updated", {"spawned_post": post["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_gpt_web_products(request):
    user, err = _require_user(request)
    if err:
        return err
    qp = request.query_params
    ref = str(qp.get("product_ref") or "").strip()
    try:
        if ref:
            prod = await asyncio.to_thread(hub.get_ops_product_detail, ref)
            return JSONResponse({"ok": True, "product": prod})
        res = await asyncio.to_thread(
            hub.search_ops_web_products,
            str(qp.get("query") or ""),
            str(qp.get("category") or ""),
            str(qp.get("channel") or "all"),
            str(qp.get("in_stock_only", "true")).lower() not in ("0", "false", "no"),
            str(qp.get("unposted_only", "false")).lower() in ("1", "true", "yes"),
            int(qp.get("limit") or 30),
            True,
        )
        return JSONResponse(res)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_agent_web_products(request):
    """Multi-Agent / Anti lookup & update endpoint by standardized Mã SP (`WD-3638`, `WP-1842`, `WD-N001`)."""
    user, err = _require_user(request)
    if err:
        return err
    code = str(request.path_params.get("code") or request.query_params.get("code") or request.query_params.get("ref_code") or "").strip()
    try:
        if request.method.upper() == "PATCH":
            if not code:
                return JSONResponse({"error": "Cần truyền Mã SP (vd: WD-3638, WP-1842, WD-N001)."}, status_code=400)
            body = await request.json()
            existing = await asyncio.to_thread(hub.get_ops_product_detail, code)
            def _pick(k, default=""):
                return body[k] if (k in body and body[k] is not None) else existing.get(k, default)
            saved = await asyncio.to_thread(
                hub.upsert_ops_product,
                name=str(_pick("name", existing["name"])),
                channel=str(_pick("channel", existing["channel"])),
                sku_or_price=str(_pick("sku_or_price", "")),
                insight_hook=str(_pick("insight_hook", "")),
                content_body=str(_pick("content_body", "")),
                media_link=str(_pick("media_link", "")),
                live_url=str(_pick("live_url", "")),
                status=str(_pick("status", existing.get("status", "published"))),
                assignee=str(_pick("assignee", "")),
                notes=str(_pick("notes", "")),
                created_by=user.get("display_name") or "agent",
                product_id=existing["id"],
                category=str(_pick("category", "")),
                in_stock=bool(_pick("in_stock", existing.get("in_stock", True))),
                thumb_url=str(_pick("thumb_url", "")),
                short_desc=str(_pick("short_desc", "")),
            )
            hub.log_activity(user["display_name"], "agent_web_product_patch", "ops_product", saved["ref_code"], f"Agent cập nhật SP {saved['ref_code']} ({saved['name']})", user_id=user["id"])
            await broadcast_event("operation_updated", {"ref_code": saved["ref_code"]})
            return JSONResponse({"ok": True, "product": saved})

        if code:
            prod = await asyncio.to_thread(hub.get_ops_product_detail, code)
            return JSONResponse({"ok": True, "product": prod})

        qp = request.query_params
        res = await asyncio.to_thread(
            hub.search_ops_web_products,
            str(qp.get("q") or qp.get("query") or ""),
            str(qp.get("category") or ""),
            str(qp.get("channel") or "all"),
            str(qp.get("in_stock_only", "false")).lower() in ("1", "true", "yes"),
            str(qp.get("unposted_only", "false")).lower() in ("1", "true", "yes"),
            int(qp.get("limit") or 60),
            True,
        )
        return JSONResponse(res)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_woocommerce_realtime_webhook(request):
    """Instant WooCommerce product webhook (`POST /api/webhooks/woocommerce/{channel}`)."""
    ch = str(request.path_params.get("channel") or "web_derma").strip()
    topic = request.headers.get("x-wc-webhook-topic", "")
    secret_env = os.environ.get("WC_WEBHOOK_SECRET", "").strip()
    if secret_env:
        import base64
        import hmac
        raw_body = await request.body()
        sig = request.headers.get("x-wc-webhook-signature", "").strip()
        expected = base64.b64encode(hmac.new(secret_env.encode("utf-8"), raw_body, hub.hashlib.sha256).digest()).decode("ascii")
        if not sig or not hmac.compare_digest(sig, expected):
            return JSONResponse({"error": "Invalid webhook signature"}, status_code=401)
        try:
            payload = json.loads(raw_body.decode("utf-8", errors="replace")) if raw_body else {}
        except Exception:
            payload = {}
    else:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
    if not isinstance(payload, dict) or not payload.get("id"):
        return JSONResponse({"ok": True, "ping": True})
    try:
        out = await asyncio.to_thread(hub.ingest_woocommerce_webhook, ch, payload, topic)
        if out.get("ok"):
            await broadcast_event("operation_updated", out)
        return JSONResponse(out)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# Shopee Hub API (Master Products, Insights, Returns, Inventory, Replacements)
# ---------------------------------------------------------------------------

def _require_ops_user(request):
    user, err = _require_user(request)
    if err:
        return None, err
    if not auth.can_access_tab(user, "operation") and not user.get("is_api_token"):
        return None, JSONResponse({"error": "Bạn không có quyền truy cập Shopee Hub (Operation)."}, status_code=403)
    return user, None


async def api_shopee_overview(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    payload = await asyncio.to_thread(shopee_hub.get_shopee_overview)
    return JSONResponse(payload)


async def api_shopee_returns_list(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    qp = request.query_params
    items = shopee_hub.list_returns(
        profile_name=qp.get("profile_name", ""),
        handle_status=qp.get("handle_status", ""),
        color_flag=qp.get("color_flag", ""),
        q=qp.get("q", ""),
    )
    return JSONResponse({"returns": items, "count": len(items)})


async def api_shopee_returns_bulk_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        items = body.get("items") if isinstance(body, dict) else body
        if not isinstance(items, list):
            return JSONResponse({"error": "Cần truyền mảng items (list)."}, status_code=400)
        source = str(body.get("source", "bot")) if isinstance(body, dict) else "bot"
        res = shopee_hub.bulk_upsert_returns(items, source=source)
        hub.log_activity(user["display_name"], "shopee_returns_sync", "shopee", "returns", f"Bulk upsert {res['upserted']} đơn hoàn huỷ ({source})", user_id=user["id"])
        await broadcast_event("operation_updated", {"shopee": "returns", "upserted": res["upserted"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_return_patch(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        order_sn = request.path_params["order_sn"]
        body = await request.json()
        res = shopee_hub.update_return(order_sn, body)
        hub.log_activity(user["display_name"], "shopee_return_update", "shopee", order_sn, f"Đơn {order_sn} -> {res.get('handle_status')}", user_id=user["id"])
        await broadcast_event("operation_updated", {"shopee": "returns", "order_sn": order_sn})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_return_delete(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        order_sn = request.path_params["order_sn"]
        res = shopee_hub.delete_return(order_sn)
        await broadcast_event("operation_updated", {"shopee": "returns", "deleted": order_sn})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_inventory_list(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    qp = request.query_params
    items = shopee_hub.list_inventory(shop_name=qp.get("shop_name", ""), needs_replace=qp.get("needs_replace", ""), q=qp.get("q", ""))
    return JSONResponse({"inventory": items, "count": len(items)})


async def api_shopee_inventory_bulk_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        items = body.get("items") if isinstance(body, dict) else body
        if not isinstance(items, list):
            return JSONResponse({"error": "Cần truyền mảng items (list)."}, status_code=400)
        res = shopee_hub.bulk_upsert_inventory(items)
        hub.log_activity(user["display_name"], "shopee_inventory_sync", "shopee", "inventory", f"Bulk upsert {res['upserted']} SP kho Shopee", user_id=user["id"])
        await broadcast_event("operation_updated", {"shopee": "inventory", "upserted": res["upserted"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_inventory_patch(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        inv_id = urllib.parse.unquote(request.path_params["inv_id"])
        body = await request.json()
        res = shopee_hub.update_inventory(inv_id, body)
        await broadcast_event("operation_updated", {"shopee": "inventory", "id": inv_id})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_replacements_list(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    qp = request.query_params
    items = shopee_hub.list_replacements(shop_name=qp.get("shop_name", ""), status=qp.get("status", ""))
    return JSONResponse({"replacements": items, "count": len(items)})


async def api_shopee_replacements_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        rid = request.path_params.get("rep_id") or body.get("id", "")
        res = shopee_hub.upsert_replacement(
            rep_id=rid,
            task_code=body.get("task_code", ""),
            shop_name=body.get("shop_name", ""),
            item_id=body.get("item_id", ""),
            model_id=body.get("model_id", ""),
            original_product=body.get("original_product", ""),
            source_product=body.get("source_product", ""),
            new_product_name=body.get("new_product_name", ""),
            price=float(body.get("price") or 0),
            image_folder_url=body.get("image_folder_url", ""),
            status=body.get("status", "queued"),
            result_url=body.get("result_url", ""),
            error=body.get("error", ""),
            created_by=user["display_name"],
        )
        await broadcast_event("operation_updated", {"shopee": "replacements", "id": res["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_replacements_next(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    task = shopee_hub.claim_next_replacement(shop_name=request.query_params.get("shop_name", ""))
    if task:
        await broadcast_event("operation_updated", {"shopee": "replacements", "id": task["id"]})
    return JSONResponse({"task": task})


async def api_shopee_replacements_result(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        rid = request.path_params["rep_id"]
        body = await request.json()
        res = shopee_hub.complete_replacement(rep_id=rid, status=body.get("status", "done"), result_url=body.get("result_url", ""), error=body.get("error", ""))
        await broadcast_event("operation_updated", {"shopee": "replacements", "id": rid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_replacements_delete(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        rid = request.path_params["rep_id"]
        res = shopee_hub.delete_replacement(rid)
        await broadcast_event("operation_updated", {"shopee": "replacements", "deleted": rid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_insights_list(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    qp = request.query_params
    items = shopee_hub.list_insights(shop_key=qp.get("shop_key", ""), status_post=qp.get("status_post", ""), status_approve=qp.get("status_approve", ""), master_product_id=qp.get("master_product_id", ""), q=qp.get("q", ""))
    return JSONResponse({"insights": items, "count": len(items)})


async def api_shopee_insights_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        iid = request.path_params.get("ins_id") or body.get("id", "")
        res = shopee_hub.upsert_insight(
            insight_id=iid,
            master_product_id=body.get("master_product_id", ""),
            shop_key=body.get("shop_key", "dermaskin86"),
            product_name=body.get("product_name", ""),
            post_title=body.get("post_title", ""),
            record_type=body.get("record_type", "insight"),
            insight=body.get("insight", ""),
            angle=body.get("angle", ""),
            hook=body.get("hook", ""),
            keywords=body.get("keywords", ""),
            content_body=body.get("content_body", ""),
            prompt_img=body.get("prompt_img", ""),
            drive_folder_url=body.get("drive_folder_url", ""),
            product_url=body.get("product_url", ""),
            format_type=body.get("format_type", ""),
            status_img=body.get("status_img", "Chưa tạo"),
            status_approve=body.get("status_approve", "Nháp"),
            status_post=body.get("status_post", "Chưa đăng"),
            notes=body.get("notes", ""),
            assignee=body.get("assignee", ""),
            created_by=user["display_name"],
        )
        await broadcast_event("operation_updated", {"shopee": "insights", "id": res["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_insights_delete(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        iid = request.path_params["ins_id"]
        res = shopee_hub.delete_insight(iid)
        await broadcast_event("operation_updated", {"shopee": "insights", "deleted": iid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_master_products_list(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    qp = request.query_params
    items = shopee_hub.list_master_products(shop_key=qp.get("shop_key", ""), status=qp.get("status", ""), q=qp.get("q", ""))
    return JSONResponse({"master_products": items, "count": len(items)})


async def api_shopee_master_products_upsert(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        mp_id = request.path_params.get("mp_id") or body.get("id", "")
        res = shopee_hub.upsert_master_product(
            product_id=mp_id,
            name=body.get("name", ""),
            sku=body.get("sku", ""),
            category=body.get("category", "Dược mỹ phẩm"),
            brand=body.get("brand", ""),
            variants_text=body.get("variants_text", ""),
            price_min=float(body.get("price_min") or 0),
            price_max=float(body.get("price_max") or 0),
            keywords=body.get("keywords", ""),
            drive_folder_url=body.get("drive_folder_url", ""),
            target_shops=body.get("target_shops") or [],
            shop_folders=body.get("shop_folders") or {},
            status=body.get("status", "Đang bán"),
            notes=body.get("notes", ""),
            created_by=user["display_name"],
        )
        await broadcast_event("operation_updated", {"shopee": "master_products", "id": res["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_master_products_distribute(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        mp_id = request.path_params["mp_id"]
        body = await request.json()
        res = shopee_hub.distribute_master_product_to_shops(
            product_id=mp_id,
            shop_keys=body.get("shop_keys") or [],
            create_starter_insights=bool(body.get("create_starter_insights", True)),
            created_by=user["display_name"],
        )
        await broadcast_event("operation_updated", {"shopee": "master_products", "distributed": mp_id})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_master_products_delete(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        mp_id = request.path_params["mp_id"]
        res = shopee_hub.delete_master_product(mp_id)
        await broadcast_event("operation_updated", {"shopee": "master_products", "deleted": mp_id})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_shopee_listing_pack(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    qp = request.query_params
    return JSONResponse(shopee_hub.get_listing_pack(shop_key=qp.get("shop_key", ""), status_post=qp.get("status_post", ""), master_product_id=qp.get("master_product_id", "")))


async def api_shopee_import_notion(request):
    user, err = _require_ops_user(request)
    if err:
        return err
    try:
        body = await request.json()
        token = str(body.get("notion_token") or os.environ.get("NOTION_TOKEN", "")).strip()
        targets = body.get("targets") or ["products", "returns", "inventory", "insights"]
        res = await asyncio.to_thread(shopee_hub.sync_from_notion, token, targets)
        await broadcast_event("operation_updated", {"shopee": "notion_import", **res})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_overview(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền truy cập Tab Dev & IT."}, status_code=403)
    force = request.query_params.get("force", "") in ("1", "true")
    data = await asyncio.to_thread(it_workspace.get_it_workspace_payload, force)
    return JSONResponse(data)


async def api_dev_tasks_list(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền truy cập Tab Dev & IT."}, status_code=403)
    status = request.query_params.get("status", "")
    module = request.query_params.get("module", "")
    task_type = request.query_params.get("task_type", "")
    repo_id = request.query_params.get("repo_id", "")
    assignee_id = request.query_params.get("assignee_id", "")
    return JSONResponse({"tasks": hub.list_dev_tasks(status=status, module=module, task_type=task_type, repo_id=repo_id, assignee_id=assignee_id)})


async def api_dev_tasks_create(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền thao tác trên Tab Dev & IT."}, status_code=403)
    try:
        body = await request.json()
        res = hub.upsert_dev_task(
            title=body.get("title", "Task mới"),
            module=body.get("module", ""),
            task_type=body.get("task_type", "feature"),
            priority=body.get("priority", "medium"),
            status=body.get("status", "backlog"),
            assignee_id=body.get("assignee_id", user["id"]),
            due_date=body.get("due_date", ""),
            git_link=body.get("git_link", ""),
            description=body.get("description", ""),
            test_notes=body.get("test_notes", ""),
            created_by=user["id"],
            task_id=body.get("id", ""),
            repo_id=body.get("repo_id", ""),
            related_repos=body.get("related_repos"),
            branch_name=body.get("branch_name", ""),
            target_env=body.get("target_env", ""),
            checklist=body.get("checklist"),
            env_commands=body.get("env_commands", ""),
            result_summary=body.get("result_summary", ""),
        )
        hub.log_activity(user["display_name"], "upsert_dev_task", "dev_task", res["id"], f"[{res.get('ref_code') or res['module']}] {res['title']}", user_id=user["id"])
        try:
            if res.get("assignee_id"):
                with hub.get_db() as db:
                    zalo_notify.notify_on_assignment(db, user["id"], user["display_name"], res["assignee_id"], f"#{res.get('ref_code','')} {res['title']}", "Đầu việc IT")
        except Exception:
            pass
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_tasks_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền thao tác trên Tab Dev & IT."}, status_code=403)
    try:
        tid = request.path_params["tid"]
        body = await request.json()
        res = hub.update_dev_task(tid, body)
        hub.log_activity(user["display_name"], "update_dev_task", "dev_task", res["id"], f"Cập nhật #{res.get('ref_code','')}: {res['title']} ({res['status']})", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_tasks_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền thao tác trên Tab Dev & IT."}, status_code=403)
    try:
        tid = request.path_params["tid"]
        res = hub.delete_dev_task(tid)
        hub.log_activity(user["display_name"], "delete_dev_task", "dev_task", tid, "Xóa Dev task", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# Git Connections, Multi-Provider Repositories & Project Updates API
# ---------------------------------------------------------------------------

async def api_dev_git_connections_list(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền truy cập Kho Git."}, status_code=403)
    ov = await asyncio.to_thread(it_workspace.get_it_workspace_payload)
    return JSONResponse(ov)


async def api_dev_git_connections_create(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền nối nguồn Git."}, status_code=403)
    try:
        body = await request.json()
        conn_obj = hub.upsert_git_connection(
            label=body.get("label", ""),
            provider=body.get("provider", "github"),
            username_or_org=body.get("username_or_org", ""),
            token=body.get("token", ""),
            base_url=body.get("base_url", ""),
            default_group=body.get("default_group", ""),
            connection_id=body.get("id", ""),
        )
        sync_res = None
        if body.get("sync_now", True) and conn_obj.get("provider") != "custom":
            try:
                sync_res = await asyncio.to_thread(hub.sync_git_connection, conn_obj["id"])
            except Exception as se:
                sync_res = {"error": str(se)}
        hub.log_activity(user["display_name"], "connect_git", "git_connection", conn_obj["id"], f"Nối nguồn Git '{conn_obj['label']}' ({conn_obj['provider']})", user_id=user["id"])
        await broadcast_event("dev_updated", {"git_connection": conn_obj["id"]})
        return JSONResponse({"connection": conn_obj, "sync": sync_res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_git_connections_sync(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền đồng bộ Git."}, status_code=403)
    try:
        cid = request.path_params["cid"]
        res = await asyncio.to_thread(hub.sync_git_connection, cid)
        hub.log_activity(user["display_name"], "sync_git", "git_connection", cid, f"Đồng bộ {res['synced']} repo", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_git_connections_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền xóa nguồn Git."}, status_code=403)
    try:
        cid = request.path_params["cid"]
        res = hub.delete_git_connection(cid)
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_repos_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền thao tác Repo."}, status_code=403)
    try:
        body = await request.json()
        rid = request.path_params.get("rid") or body.get("id", "")
        res = hub.upsert_dev_repo(
            repo_id=rid,
            name=body.get("name", ""),
            full_name=body.get("full_name", ""),
            project_group=body.get("project_group", ""),
            html_url=body.get("html_url", ""),
            clone_url=body.get("clone_url", ""),
            default_branch=body.get("default_branch", "main"),
            language=body.get("language", ""),
            is_private=bool(body.get("is_private", False)),
            description=body.get("description", ""),
            deploy_url=body.get("deploy_url", ""),
            deploy_target=body.get("deploy_target", ""),
            server_path=body.get("server_path", ""),
            update_commands=body.get("update_commands", ""),
            health_url=body.get("health_url", ""),
            provider=body.get("provider", ""),
            account_label=body.get("account_label", ""),
            current_version=body.get("current_version", ""),
            deployed_commit_sha=body.get("deployed_commit_sha", ""),
            linked_repos=body.get("linked_repos"),
            architecture_doc=body.get("architecture_doc", ""),
            connection_id=body.get("connection_id", ""),
        )
        hub.log_activity(user["display_name"], "save_dev_repo", "dev_repo", res["id"], f"Repo #{res.get('ref_code','')} '{res['name']}' ({res['project_group']})", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_repos_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền xóa Repo."}, status_code=403)
    try:
        rid = request.path_params["rid"]
        res = hub.delete_dev_repo(rid)
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_repos_bulk_import(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền nhập Repo."}, status_code=403)
    try:
        body = await request.json()
        res = await asyncio.to_thread(
            hub.bulk_import_git_urls,
            body.get("urls", ""),
            body.get("project_group", ""),
            body.get("deploy_target", ""),
            bool(body.get("sync_commits", True)),
        )
        hub.log_activity(user["display_name"], "bulk_import_git", "dev_repo", "bulk", f"Nhập nhanh {res['imported_count']} Git URLs", user_id=user["id"])
        await broadcast_event("dev_updated", {"bulk_imported": res["imported_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_repos_seed_khaihoan(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền đồng bộ hệ sinh thái."}, status_code=403)
    try:
        res = await asyncio.to_thread(hub.seed_khaihoan_ecosystem_repos, True)
        hub.log_activity(user["display_name"], "seed_khaihoan_repos", "dev_repo", "ecosystem", f"Đồng bộ hệ sinh thái Khải Hoàn ({res['total_repos']} repos)", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_repos_refresh_git(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền làm mới Git."}, status_code=403)
    try:
        body = await request.json() if request.headers.get("content-length") not in (None, "0") else {}
        res = await asyncio.to_thread(hub.refresh_dev_repos_git_commits, body.get("repo_id", ""))
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_repos_check_health(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền kiểm tra Health."}, status_code=403)
    try:
        body = await request.json() if request.headers.get("content-length") not in (None, "0") else {}
        res = await asyncio.to_thread(hub.probe_dev_repos_health, body.get("repo_id", ""))
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_updates_list(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền truy cập Update Dự án."}, status_code=403)
    repo_id = request.query_params.get("repo_id", "")
    project_group = request.query_params.get("project_group", "")
    status = request.query_params.get("status", "")
    return JSONResponse({"updates": hub.list_project_updates(repo_id=repo_id, project_group=project_group, status=status)})


async def api_dev_updates_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền tạo Update Dự án."}, status_code=403)
    try:
        body = await request.json()
        uid = request.path_params.get("uid") or body.get("id", "")
        res = await asyncio.to_thread(
            hub.upsert_project_update,
            title=body.get("title", "Đợt cập nhật dự án"),
            repo_id=body.get("repo_id", ""),
            project_group=body.get("project_group", ""),
            version_tag=body.get("version_tag", ""),
            commit_sha=body.get("commit_sha", ""),
            branch_name=body.get("branch_name", ""),
            environment=body.get("environment", "production"),
            update_type=body.get("update_type", "release"),
            status=body.get("status", "planned"),
            changelog=body.get("changelog", ""),
            run_commands=body.get("run_commands", ""),
            rollback_plan=body.get("rollback_plan", ""),
            steps=body.get("steps"),
            verify_url=body.get("verify_url", ""),
            assignee_id=body.get("assignee_id", user["id"]),
            deployed_by=user["display_name"] if body.get("status") == "deployed" else body.get("deployed_by", ""),
            scheduled_at=body.get("scheduled_at", ""),
            linked_task_ids=body.get("linked_task_ids"),
            created_by=user["id"],
            update_id=uid,
            close_linked_tasks=bool(body.get("close_linked_tasks", True)),
        )
        hub.log_activity(user["display_name"], "upsert_project_update", "project_update", res["id"], f"[#{res.get('ref_code','')}] {res['title']} ({res['status']})", user_id=user["id"])
        try:
            if res.get("assignee_id") and res["assignee_id"] != user["id"]:
                with hub.get_db() as db:
                    zalo_notify.notify_on_assignment(db, user["id"], user["display_name"], res["assignee_id"], f"#{res.get('ref_code','')} {res['title']}", "Đợt Update Dự Án")
        except Exception:
            pass
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_updates_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền cập nhật đợt Update."}, status_code=403)
    try:
        uid = request.path_params["uid"]
        body = await request.json()
        res = await asyncio.to_thread(hub.update_project_update, uid, body, user["display_name"])
        hub.log_activity(user["display_name"], "patch_project_update", "project_update", res["id"], f"Update #{res.get('ref_code','')}: {res['title']} -> {res['status']}", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_updates_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền xóa đợt Update."}, status_code=403)
    try:
        uid = request.path_params["uid"]
        res = hub.delete_project_update(uid)
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_infra_probe(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền quét hạ tầng IT."}, status_code=403)
    try:
        res = await asyncio.to_thread(it_workspace.get_it_workspace_payload, True)
        await broadcast_event("dev_updated", {"infra_probed": True})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_projects_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền sửa Hồ sơ Dự án."}, status_code=403)
    try:
        body = await request.json()
        pid = request.path_params.get("pid") or body.get("id", "")
        if pid:
            body = {**body, "id": pid}
        res = await asyncio.to_thread(it_workspace.save_it_project, body)
        hub.log_activity(user["display_name"], "save_it_project", "dev_project", res["id"], f"[{res.get('code','')}] {res['display_title']}", user_id=user["id"])
        await broadcast_event("dev_updated", {"project": res})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_projects_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền xóa Dự án."}, status_code=403)
    try:
        pid = request.path_params["pid"]
        res = await asyncio.to_thread(it_workspace.delete_it_project, pid)
        hub.log_activity(user["display_name"], "delete_it_project", "dev_project", pid, f"Xóa dự án {pid}", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_project_comments_list(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền đọc comment Dự án."}, status_code=403)
    pid = request.path_params.get("pid") or request.query_params.get("project_id", "")
    status = request.query_params.get("status", "")
    assignee = request.query_params.get("assignee", "")
    cmts = await asyncio.to_thread(it_workspace.list_project_comments, pid, status, assignee)
    return JSONResponse({"comments": cmts})


async def api_dev_project_comments_create(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền comment giao việc trên Dự án."}, status_code=403)
    try:
        body = await request.json()
        pid = request.path_params.get("pid") or body.get("project_id", "")
        res = await asyncio.to_thread(
            it_workspace.add_project_comment,
            project_id=pid,
            content=body.get("content", ""),
            author_name=user["display_name"],
            author_id=user["id"],
            kind=body.get("kind", "task"),
            status=body.get("status", "open"),
            assignee_id=body.get("assignee_id", ""),
            assignee_name=body.get("assignee_name", ""),
            repo_id=body.get("repo_id", ""),
        )
        hub.log_activity(user["display_name"], "add_project_comment", "dev_project_comment", res["id"], f"[#{res.get('ref_code','')}] {res['content'][:90]}", user_id=user["id"])
        try:
            if res.get("assignee_id") and res["assignee_id"] != user["id"]:
                with hub.get_db() as db:
                    zalo_notify.notify_on_assignment(db, user["id"], user["display_name"], res["assignee_id"], f"#{res.get('ref_code','')} {res['content'][:80]}", "Comment Dự Án IT")
        except Exception:
            pass
        await broadcast_event("dev_updated", {"comment": res})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_project_comments_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền cập nhật comment Dự án."}, status_code=403)
    try:
        cid = request.path_params["cid"]
        body = await request.json()
        res = await asyncio.to_thread(it_workspace.update_project_comment, cid, body)
        hub.log_activity(user["display_name"], "update_project_comment", "dev_project_comment", res["id"], f"Cập nhật #{res.get('ref_code','')} -> {res['status']}", user_id=user["id"])
        await broadcast_event("dev_updated", {"comment": res})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_project_comments_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền xóa comment Dự án."}, status_code=403)
    try:
        cid = request.path_params["cid"]
        res = await asyncio.to_thread(it_workspace.delete_project_comment, cid)
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_anti_context(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền tạo context cho Anti."}, status_code=403)
    try:
        body = await request.json()
        res = await asyncio.to_thread(
            it_workspace.build_anti_project_context,
            project_refs=body.get("projects") or body.get("project_ids") or [],
            comment_id=str(body.get("comment_id") or ""),
            extra_instruction=str(body.get("extra_instruction") or ""),
            include_linked=bool(body.get("include_linked", True)),
        )
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_databases_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền quản lý Database."}, status_code=403)
    try:
        body = await request.json()
        did = request.path_params.get("db_id") or body.get("id", "")
        res = await asyncio.to_thread(
            hub.upsert_dev_database,
            db_id=did,
            name=body.get("name", ""),
            machine_name=body.get("machine_name", ""),
            engine=body.get("engine", "PostgreSQL 17"),
            host_ip=body.get("host_ip", ""),
            port=int(body.get("port") or 0),
            storage_path=body.get("storage_path", ""),
            admin_url=body.get("admin_url", ""),
            project_group=body.get("project_group", "Chung"),
            linked_repos=body.get("linked_repos"),
            probe_kind=body.get("probe_kind", "tcp"),
            probe_target=body.get("probe_target", ""),
            backup_note=body.get("backup_note", ""),
            notes=body.get("notes", ""),
        )
        hub.log_activity(user["display_name"], "save_dev_database", "dev_database", res["id"], f"Database #{res.get('ref_code','')} '{res['name']}' ({res.get('machine_name','')})", user_id=user["id"])
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dev_databases_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "dev"):
        return JSONResponse({"error": "Bạn không có quyền xóa Database."}, status_code=403)
    try:
        did = request.path_params["db_id"]
        res = hub.delete_dev_database(did)
        await broadcast_event("dev_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_notes_list(request):
    user, err = _require_user(request)
    if err:
        return err
    scope = request.query_params.get("scope", "personal")
    profile_id = request.query_params.get("profile_id", "")
    if scope == "personal":
        if not auth.can_access_tab(user, "private_notes"):
            return JSONResponse({"error": "Bạn không có quyền truy cập Góc riêng tư."}, status_code=403)
        notes = hub.list_notes(scope="personal", owner_user_id=user["id"])
        return JSONResponse({"notes": notes})
    if scope == "shop":
        if not auth.can_access_tab(user, "content") or not auth.can_access_profile(user, profile_id):
            return JSONResponse({"error": "Bạn không có quyền xem ghi chú của Tiệm này."}, status_code=403)
        notes = hub.list_notes(scope="shop", profile_id=profile_id)
        return JSONResponse({"notes": notes})
    if scope == "ops_ads":
        if not auth.can_access_tab(user, "operation"):
            return JSONResponse({"error": "Bạn không có quyền truy cập Khu Vận Hành (Operation)."}, status_code=403)
        notes = hub.list_notes(scope="ops_ads")
        return JSONResponse({"notes": notes})
    return JSONResponse({"error": "scope không hợp lệ"}, status_code=400)


async def api_notes_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        scope = body.get("scope", "personal")
        profile_id = body.get("profile_id", "")
        note_id = body.get("id", "")
        if note_id:
            existing = hub.get_note(note_id)
            scope = existing["scope"]
            profile_id = existing["profile_id"]
            if scope == "personal" and existing["owner_user_id"] != user["id"]:
                return JSONResponse({"error": "Ghi chú riêng tư chỉ chủ sở hữu mới được chỉnh sửa."}, status_code=403)
        if scope == "personal":
            if not auth.can_access_tab(user, "private_notes"):
                return JSONResponse({"error": "Bạn không có quyền truy cập Góc riêng tư."}, status_code=403)
        elif scope == "shop":
            if not auth.can_access_tab(user, "content") or not auth.can_access_profile(user, profile_id):
                return JSONResponse({"error": "Bạn không có quyền sửa ghi chú của Tiệm này."}, status_code=403)
        elif scope == "ops_ads":
            if not auth.can_access_tab(user, "operation"):
                return JSONResponse({"error": "Bạn không có quyền sửa ghi chú Ads."}, status_code=403)
        res = hub.upsert_note(
            scope=scope,
            owner_user_id=user["id"],
            title=body.get("title", "Ghi chú mới"),
            content=body.get("content", ""),
            category=body.get("category", "note"),
            profile_id=profile_id,
            is_pinned=bool(body.get("is_pinned", False)),
            note_id=note_id,
        )
        if scope in ("shop", "ops_ads"):
            await broadcast_event("notes_updated", {"scope": scope, "profile_id": profile_id, "id": res["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_notes_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        nid = request.path_params["nid"]
        existing = hub.get_note(nid)
        if existing["scope"] == "personal" and existing["owner_user_id"] != user["id"]:
            return JSONResponse({"error": "Không được xóa ghi chú riêng tư của người khác."}, status_code=403)
        if existing["scope"] == "shop" and not auth.can_access_profile(user, existing["profile_id"]):
            return JSONResponse({"error": "Không có quyền xóa ghi chú của Tiệm này."}, status_code=403)
        if existing["scope"] == "ops_ads" and not auth.can_access_tab(user, "operation"):
            return JSONResponse({"error": "Không có quyền xóa ghi chú Ads."}, status_code=403)
        res = hub.delete_note(nid)
        if existing["scope"] in ("shop", "ops_ads"):
            await broadcast_event("notes_updated", {"scope": existing["scope"], "profile_id": existing["profile_id"], "deleted": nid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_devices_sync(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        raw_pid = str(body.get("profile_id", "")).strip()
        known_pids = {p["id"] for p in hub.list_profiles()}
        profile_id = raw_pid if raw_pid in known_pids else ""
        if profile_id and not auth.can_access_profile(user, profile_id):
            return JSONResponse({"error": "Bạn không có quyền gắn thiết bị vào Tiệm này."}, status_code=403)
        res = hub.sync_device_binding(
            device_id=body.get("device_id", ""),
            profile_id=profile_id,
            user_id=user["id"],
            staff_name=user["display_name"],
            machine_label=body.get("machine_label", ""),
            accounts=body.get("accounts") or {},
            account_urls=body.get("account_urls") or {},
            active_platform=body.get("active_platform", ""),
            active_url=body.get("active_url", ""),
            auth_state=body.get("auth_state", "ok"),
            last_action=body.get("last_action", ""),
            notifications=body.get("notifications") if "notifications" in body else None,
            metrics=body.get("metrics") if "metrics" in body else None,
            machine_name=body.get("machine_name", ""),
            machine_info=body.get("machine_info") if isinstance(body.get("machine_info"), dict) else None,
            chrome_profile_dir=body.get("chrome_profile_dir", ""),
            chrome_profile_name=body.get("chrome_profile_name", ""),
            device_role=str(body.get("device_role") or (body.get("machine_info") or {}).get("device_role") or ""),
            discovered_channels=body.get("discovered_channels") if isinstance(body.get("discovered_channels"), list) else None,
            machine_profiles=body.get("machine_profiles") if isinstance(body.get("machine_profiles"), list) else None,
        )
        if body.get("last_action"):
            hub.log_activity(user["display_name"], "device_action", "device", res["device_id"], f"[{res['machine_label']}] {body['last_action']}", user_id=user["id"])
        await broadcast_event("devices_updated", res)
        if res.get("channels_updated"):
            await broadcast_event("profiles_updated", {"profile_id": res.get("profile_id", "")})
        if res.get("new_threads_comments", 0) > 0:
            await broadcast_event(
                "threads_comment_alert",
                {"profile_id": res.get("profile_id", ""), "new_count": res["new_threads_comments"], "device_id": res["device_id"]},
            )
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_selectors_get(request):
    user, err = _require_user(request)
    if err:
        return err
    return JSONResponse({"selectors": hub.get_remote_selectors()})


async def api_selectors_save(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_users(user):
        return JSONResponse({"error": "Chỉ Admin mới được cập nhật Remote Selectors."}, status_code=403)
    try:
        body = await request.json()
        sel = body.get("selectors") if isinstance(body.get("selectors"), dict) else body
        res = hub.save_remote_selectors(sel)
        hub.log_activity(user["display_name"], "selectors_updated", "system", "platform_selectors", f"Cập nhật Remote Selectors v{res.get('version','')}", user_id=user["id"])
        return JSONResponse({"ok": True, "selectors": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dom_drift_post(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        res = hub.record_dom_drift_alert(
            platform=str(body.get("platform") or ""),
            action=str(body.get("action") or ""),
            missing_key=str(body.get("missing_key") or ""),
            url=str(body.get("url") or ""),
            staff_name=user["display_name"],
            snapshot=body.get("snapshot") if isinstance(body.get("snapshot"), dict) else {},
        )
        hub.log_activity(user["display_name"], "dom_drift", "system", res["platform"], f"⚠ DOM_DRIFT [{res['platform']}] {res['action']} thiếu {res['missing_key']}", user_id=user["id"])
        return JSONResponse({"ok": True, "alert": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_dom_drift_list(request):
    user, err = _require_user(request)
    if err:
        return err
    return JSONResponse({"alerts": hub.list_dom_drift_alerts(limit=30)})


async def api_devices_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "")
    all_devs = hub.list_device_bindings(profile_id=pid)
    visible = [d for d in all_devs if (not d["profile_id"] or auth.can_access_profile(user, d["profile_id"]))]
    return JSONResponse({"devices": visible})


def _filter_telemetry_for_user(user: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    if auth.can_manage_users(user):
        return report
    visible_profiles = [p for p in (report.get("profiles") or []) if auth.can_access_profile(user, p["profile_id"])]
    return {**report, "profiles": visible_profiles}


def _user_has_platform_channel(user: dict[str, Any], profile_id: str, platform: str) -> bool:
    if not auth.can_access_profile(user, profile_id):
        return False
    if user.get("role") in ("admin", "manager"):
        return True
    ch_allowed = user.get("allowed_channels") or []
    if not ch_allowed or "*" in ch_allowed:
        return True
    try:
        prof = hub.get_profile(profile_id)
    except Exception:
        return False
    allowed_set = set(ch_allowed)
    return any(
        c.get("active", True) and c.get("platform") == platform and c.get("id") in allowed_set
        for c in (prof.get("channels") or [])
    )


def _filter_threads_inbox_for_user(user: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
    if auth.can_manage_users(user):
        return summary
    by_p = {
        pid: b for pid, b in (summary.get("by_profile") or {}).items()
        if _user_has_platform_channel(user, pid, "threads")
    }
    return {
        "pending_total": sum(int(b.get("pending", 0)) for b in by_p.values()),
        "medical_pending_total": sum(int(b.get("medical_pending", 0)) for b in by_p.values()),
        "auto_replied_total": sum(int(b.get("auto_replied", 0)) for b in by_p.values()),
        "by_profile": by_p,
    }


async def api_channel_credentials_set(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = str(body.get("profile_id") or "").strip()
        cid = str(body.get("channel_id") or "").strip()
        if not pid or not cid or not auth.can_access_channel(user, pid, cid, require_channel=True):
            return JSONResponse({"error": "Bạn không có quyền cấu hình kênh của Dự án này."}, status_code=403)
        # Only Admin/Manager may set or clear raw System User Access Tokens; Content staff may toggle reply_mode/persona/device_id
        is_mgr = auth.can_manage_profiles(user)
        if not is_mgr and (body.get("access_token") or body.get("clear_token")):
            return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được gắn/xóa System User Access Token."}, status_code=403)
        res = await asyncio.to_thread(
            hub.set_channel_credentials,
            profile_id=pid,
            channel_id=cid,
            page_id=body.get("page_id") if "page_id" in body else None,
            access_token=body.get("access_token") if (is_mgr and "access_token" in body) else None,
            clear_token=bool(body.get("clear_token")) if is_mgr else False,
            reply_mode=body.get("reply_mode") if "reply_mode" in body else None,
            persona=body.get("persona") if "persona" in body else None,
            device_id=body.get("device_id") if "device_id" in body else None,
            app_id=str(body.get("app_id") or "") if is_mgr else "",
            app_secret=str(body.get("app_secret") or "") if is_mgr else "",
            resolve_user_token=bool(body.get("resolve_user_token")) if is_mgr else False,
        )
        hub.log_activity(user["display_name"], "channel_config", "profile", pid, f"Cập nhật cấu hình kênh {cid}", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_smart_publish(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        post_id = str(body.get("post_id") or "").strip()
        post = hub.get_post(post_id)
        if not auth.can_access_channel(user, post["profile_id"], post.get("channel_id", ""), require_channel=True):
            return JSONResponse({"error": "Không có quyền đăng bài của Page / Dự án này."}, status_code=403)
        res = await asyncio.to_thread(
            hub.smart_publish_facebook_post,
            post_id=post["id"],
            schedule_on_meta=bool(body.get("schedule_on_meta", False)),
            force_mode=str(body.get("force_mode") or ""),
            actor_name=user["display_name"],
        )
        hub.log_activity(user["display_name"], "fb_publish", "post", post["id"], f"Đăng FB ({res.get('engine')})", user_id=user["id"])
        await broadcast_event("posts_updated", res.get("post") or {"post_id": post["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_sync_insights(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if not pid or not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền đồng bộ chỉ số Fanpage của Dự án này."}, status_code=403)
        res = await asyncio.to_thread(hub.sync_facebook_insights_via_graph_api, pid)
        await broadcast_event("devices_updated", {"fb_insights_synced": res["synced_count"], "profile_id": pid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_comments_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    status = request.query_params.get("status", "").strip()
    limit = int(request.query_params.get("limit", 80) or 80)
    if pid and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem comment của Dự án này."}, status_code=403)
    items = [
        c for c in hub.list_social_comments(profile_id=pid, platform_name="threads", status=status, limit=limit)
        if _user_has_platform_channel(user, c["profile_id"], "threads")
    ]
    summary = _filter_threads_inbox_for_user(user, hub.get_threads_inbox_summary(profile_id=pid))
    return JSONResponse({"summary": summary, "comments": items})


async def api_threads_comments_ingest(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        raw_pid = str(body.get("profile_id") or "").strip()
        device_id = str(body.get("device_id") or "").strip()
        known_pids = {p["id"] for p in hub.list_profiles()}
        items = body.get("items") if isinstance(body.get("items"), list) else ([body] if body.get("comment_text") else [])

        if raw_pid.lower() == "auto":
            target_pid = "auto"
        elif raw_pid in known_pids:
            if not auth.can_access_profile(user, raw_pid):
                return JSONResponse({"error": "Không có quyền đẩy comment vào Dự án này."}, status_code=403)
            target_pid = raw_pid
        else:
            # Resolve fallback project if item has no explicit @handle, while still letting resolve_incoming_asset_project split by @handle
            has_item_handles = any(isinstance(x, dict) and (x.get("account_name") or x.get("channel_name") or x.get("thread_url") or x.get("url")) for x in items)
            if has_item_handles and len(known_pids) > 1:
                target_pid = "auto"
            else:
                pid = ""
                if device_id:
                    devs = hub.list_device_bindings()
                    matched_dev = next((d for d in devs if d.get("device_id") == device_id and d.get("profile_id") in known_pids), None)
                    if matched_dev:
                        pid = matched_dev["profile_id"]
                if not pid:
                    allowed_profs = [p["id"] for p in hub.list_profiles() if auth.can_access_profile(user, p["id"])]
                    if not allowed_profs:
                        return JSONResponse({"error": "Không tìm thấy Dự án hợp lệ để nhận comment."}, status_code=400)
                    pid = allowed_profs[0]
                if not auth.can_access_profile(user, pid):
                    return JSONResponse({"error": "Không có quyền đẩy comment vào Dự án này."}, status_code=403)
                target_pid = pid

        res = hub.ingest_social_comments(profile_id=target_pid, items=items, device_id=device_id, platform_default="threads")
        for b_pid, cnt in (res.get("routed_by_profile") or {}).items():
            if cnt > 0:
                first_in_p = next((c for c in res.get("created", []) if c.get("profile_id") == b_pid), {})
                await broadcast_event(
                    "threads_comment_alert",
                    {"profile_id": b_pid, "new_count": cnt, "preview": (first_in_p.get("comment_text") or "")[:90]},
                )
        if not auth.can_manage_users(user):
            vis_created = [c for c in (res.get("created") or []) if auth.can_access_profile(user, c.get("profile_id", ""))]
            vis_routed = {k: v for k, v in (res.get("routed_by_profile") or {}).items() if auth.can_access_profile(user, k)}
            res = {**res, "created": vis_created, "new_count": len(vis_created), "routed_by_profile": vis_routed}
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_comment_reply(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        cid = request.path_params["cid"]
        body = await request.json() if await request.body() else {}
        existing = next((c for c in hub.list_social_comments(platform_name="", limit=250) if c["id"] == cid), None)
        if not existing:
            return JSONResponse({"error": "Không tìm thấy comment này."}, status_code=404)
        if not auth.can_access_profile(user, existing["profile_id"]):
            return JSONResponse({"error": "Không có quyền phản hồi comment của Dự án này."}, status_code=403)
        act_mode = str(body.get("action") or "send").strip().lower()
        if act_mode == "send":
            ok_q, q_reason, _ = hub.check_account_quota_and_health(
                profile_id=existing["profile_id"],
                platform_name=existing.get("platform") or "threads",
                channel_id=existing.get("channel_id") or "",
                device_id=existing.get("device_id") or "",
                action_kind="reply",
                enforce_enabled=False,
                enforce_reply_gap=bool(body.get("enforce_gap", False)),
            )
            if not ok_q:
                return JSONResponse({"error": q_reason, "quota_blocked": True}, status_code=429)
        res = await asyncio.to_thread(
            hub.draft_or_send_comment_reply,
            comment_id=cid,
            reply_text=str(body.get("reply_text") or ""),
            action=act_mode,
            actor=user["username"],
        )
        if act_mode == "send" and res.get("delivery") != "chrome_extension":
            with hub.get_db() as _db:
                hub.touch_account_quota_usage_on_conn(
                    _db,
                    existing["profile_id"],
                    existing.get("platform") or "threads",
                    existing.get("channel_id") or "",
                    existing.get("device_id") or "",
                    "reply",
                )
        hub.log_activity(user["display_name"], f"threads_reply_{res['action']}", "threads_comment", cid, (body.get("reply_text") or "")[:90], user_id=user["id"])
        await broadcast_event("threads_comments_updated", res.get("comment") or {"id": cid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_radar_scan(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền quét Radar Threads của Dự án này."}, status_code=403)
        all_devs = hub.list_device_bindings()
        prof = hub.get_profile(pid) if pid else None
        routed_ids = {str(ch.get("device_id") or "") for ch in ((prof or {}).get("channels") or []) if ch.get("platform") == "threads" and ch.get("device_id")}
        target_devs = [
            d for d in all_devs
            if d.get("is_online") and (not pid or d.get("profile_id") == pid or d.get("device_id") in routed_ids)
        ]
        hunt_hot = bool(body.get("hunt_hot_feed", False))
        keywords = [str(k).strip() for k in (body.get("keywords") or []) if str(k).strip()]
        if not target_devs and hunt_hot:
            target_devs = [d for d in all_devs if d.get("is_online") and d.get("auth_state") != "checkpoint"][:1]
        queued = []
        for d in target_devs:
            if d.get("auth_state") == "checkpoint":
                continue
            act_name = "scrape_hot_feed" if hunt_hot else "scrape_notifications"
            act_payload = (
                {"profile_id": pid or d.get("profile_id", ""), "keywords": keywords, "limit": 20}
                if hunt_hot
                else {"open_background": bool(body.get("open_background", True)), "focus_platform": "threads"}
            )
            cmd = hub.enqueue_ext_command(
                action=act_name,
                payload=act_payload,
                device_id=d["device_id"],
                profile_id=pid or d.get("profile_id", ""),
                created_by=user["username"],
            )
            queued.append({"device_id": d["device_id"], "command_id": cmd["id"], "action": act_name})
        return JSONResponse({
            "ok": True,
            "queued_count": len(queued),
            "queued": queued,
            "note": f"📡 Đã phát lệnh {'săn Hot Thread' if hunt_hot else 'quét Comment Threads'} xuống {len(queued)} Chrome Profile đang online." if queued else "Hiện chưa có Chrome Profile nào mở Extension online.",
        })
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_tiktok_crosspost_reels(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        post_id = str(body.get("post_id") or "").strip()
        src = hub.get_post(post_id)
        if not auth.can_access_profile(user, src["profile_id"]):
            return JSONResponse({"error": "Không có quyền bắn chéo bài của Dự án này."}, status_code=403)
        res = hub.cross_post_video_to_fb_reels(
            post_id=src["id"],
            target_channel_ids=body.get("target_channel_ids") if isinstance(body.get("target_channel_ids"), list) else None,
            first_comment=str(body.get("first_comment") or ""),
            scheduled_date=str(body.get("scheduled_date") or ""),
        )
        hub.log_activity(user["display_name"], "crosspost_reels", "post", src["id"], f"Bắn chéo {res['created_count']} bài FB Reels", user_id=user["id"])
        await broadcast_event("posts_updated", {"crossposted_reels": res["created_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# v8.0 Multi-Project AI-First + Manual-Override Asset Routing & BM Token Vault APIs
# ---------------------------------------------------------------------------

async def api_routing_assets_list(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được xem Kho Tài Sản & Định Tuyến Đa Dự Án."}, status_code=403)
    plat = request.query_params.get("platform", "").strip()
    pid = request.query_params.get("profile_id", "").strip()
    pool = hub.list_social_assets_pool(platform_name=plat, assigned_profile_id=pid)
    bms = hub.list_meta_bm_connections()
    return JSONResponse({**pool, "meta_bms": bms})


async def api_routing_asset_set(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được thay đổi định tuyến kênh."}, status_code=403)
    try:
        body = await request.json()
        if body.get("rerun_ai"):
            res = hub.apply_ai_asset_routes(
                assignments=body.get("assignments") if isinstance(body.get("assignments"), list) else None,
                rerun_heuristics=True,
            )
            hub.log_activity(user["display_name"], "ai_route_assets", "routing", "all", f"Chạy lại Định tuyến AI ({res['summary']['ai_routed']} kênh AI)", user_id=user["id"])
            await broadcast_event("profiles_updated", {"routing_updated": True})
            return JSONResponse(res)

        asset_key = str(body.get("asset_key") or "").strip()
        if not asset_key:
            return JSONResponse({"error": "Thiếu asset_key."}, status_code=400)
        assigned_pid = str(body.get("assigned_profile_id") or "").strip()
        mode = str(body.get("routing_mode") or "manual").strip().lower()
        res = hub.set_asset_routing(
            asset_key=asset_key,
            assigned_profile_id=assigned_pid,
            routing_mode=mode,
            reason=str(body.get("reason") or ""),
            persona=str(body.get("persona") or ""),
        )
        hub.log_activity(
            user["display_name"],
            f"route_{mode}",
            "routing",
            asset_key,
            f"{'✋ Khóa tay' if mode == 'manual' else '🤖 Trả về AI'}: {asset_key} -> {assigned_pid or 'Chưa gán'}",
            user_id=user["id"],
        )
        await broadcast_event("profiles_updated", {"asset_key": asset_key, "assigned_profile_id": assigned_pid, "routing_mode": mode})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_routing_ingest_fleet_scan(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        batch = body.get("profiles") if isinstance(body.get("profiles"), list) else []
        res = hub.ingest_fleet_scanned_profiles(batch)
        hub.log_activity(
            user["display_name"],
            "fleet_batch_scan",
            "routing",
            "chrome_fleet",
            f"Quét loạt {res['profiles_swept']} Chrome Profile ({res['assets_ingested']} kênh) -> AI tự chia dự án",
            user_id=user["id"],
        )
        await broadcast_event("devices_updated", {"profiles_swept": res["profiles_swept"]})
        await broadcast_event("profiles_updated", {"assets_ingested": res["assets_ingested"]})
        if not auth.can_manage_profiles(user):
            return JSONResponse({"ok": True, "profiles_swept": res["profiles_swept"], "assets_ingested": res["assets_ingested"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_routing_trigger_fleet_sweep(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được phát lệnh quét toàn đội máy."}, status_code=403)
    try:
        all_devs = [d for d in hub.list_device_bindings() if d.get("is_online")]
        # Deduplicate by physical machine_name so 1 Extension per machine sweeps ALL Chrome Profiles on that machine in 1 shot
        seen_machines: set[str] = set()
        target_devs = []
        for d in all_devs:
            mkey = (str(d.get("machine_name") or "").strip().lower()) or d["device_id"]
            if mkey in seen_machines:
                continue
            seen_machines.add(mkey)
            target_devs.append(d)
        queued = []
        for d in target_devs:
            cmd = hub.enqueue_ext_command(
                action="sweep_all_machine_profiles",
                payload={},
                device_id=d["device_id"],
                profile_id=d.get("profile_id", ""),
                created_by=user["username"],
            )
            queued.append({"device_id": d["device_id"], "machine_name": d.get("machine_name", ""), "command_id": cmd["id"]})
        return JSONResponse({
            "ok": True,
            "queued_machines": len(queued),
            "queued": queued,
            "note": (
                f"📡 Đã phát lệnh quét 1 loạt TẤT CẢ Chrome Profile xuống {len(queued)} máy trạm đang online."
                if queued else
                "Chưa có máy trạm từ xa nào mở Extension online (nếu đang mở ngay trên máy này, trình duyệt đã quét trực tiếp qua Local Bridge :8897)."
            ),
        })
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_routing_bm_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được kết nối System User Token của Meta BM."}, status_code=403)
    try:
        body = await request.json()
        res = await asyncio.to_thread(
            hub.upsert_meta_bm_connection,
            label=str(body.get("label") or "Facebook User Access Token"),
            access_token=str(body.get("access_token") or ""),
            bm_id=str(body.get("id") or ""),
            sync_now=bool(body.get("sync_now", True)),
            app_id=str(body.get("app_id") or ""),
            app_secret=str(body.get("app_secret") or ""),
            target_profile_id=str(body.get("target_profile_id") or ""),
            assign_unmatched_to_target=bool(body.get("assign_unmatched_to_target", False)),
        )
        sync_info = res.get("sync") or {}
        hub.log_activity(
            user["display_name"],
            "bm_connect",
            "meta_bm",
            res["bm"]["id"],
            f"Kết nối BM '{res['bm']['label']}' -> tách {sync_info.get('pages_discovered', 0)} Fanpage & AI chia dự án",
            user_id=user["id"],
        )
        await broadcast_event("profiles_updated", {"bm_id": res["bm"]["id"]})
        await broadcast_event("devices_updated", {"bm_id": res["bm"]["id"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_routing_bm_sync(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được đồng bộ Fanpage từ Meta BM."}, status_code=403)
    try:
        bm_id = request.path_params["bm_id"]
        body = await request.json() if await request.body() else {}
        res = await asyncio.to_thread(
            hub.sync_meta_bm_pages,
            bm_id,
            str(body.get("target_profile_id") or ""),
            bool(body.get("assign_unmatched_to_target", False)),
        )
        hub.log_activity(user["display_name"], "bm_sync", "meta_bm", bm_id, f"Đồng bộ {res['pages_discovered']} Fanpage từ BM", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        await broadcast_event("devices_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_routing_bm_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được gỡ kết nối Meta BM."}, status_code=403)
    try:
        bm_id = request.path_params["bm_id"]
        res = hub.delete_meta_bm_connection(bm_id)
        hub.log_activity(user["display_name"], "bm_delete", "meta_bm", bm_id, "Xóa kết nối Meta BM", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def _filter_channel_metrics_for_user(user: dict[str, Any], dash: dict[str, Any]) -> dict[str, Any]:
    if auth.can_manage_users(user):
        return dash
    visible_channels = [c for c in (dash.get("channels") or []) if auth.can_access_profile(user, c.get("profile_id", ""))]
    summary = {
        "total_channels": len(visible_channels),
        "tracked_channels": sum(1 for c in visible_channels if c.get("has_metrics")),
        "total_followers": sum(int(c.get("followers", 0)) for c in visible_channels),
        "total_followers_delta_7d": sum(int(c.get("delta_7d", {}).get("followers", 0)) for c in visible_channels),
        "total_views": sum(int(c.get("views", 0)) for c in visible_channels),
        "total_views_delta_7d": sum(int(c.get("delta_7d", {}).get("views", 0)) for c in visible_channels),
        "total_likes": sum(int(c.get("likes", 0)) for c in visible_channels),
        "total_posts_7d": sum(int(c.get("posts_7d", 0)) for c in visible_channels),
        "growing_channels": sum(1 for c in visible_channels if c.get("health") == "growing"),
        "under_posting_channels": sum(1 for c in visible_channels if c.get("health") == "under_posting"),
    }
    return {**dash, "summary": summary, "channels": visible_channels}


async def api_metrics_channels_get(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    days = int(request.query_params.get("days", 14) or 14)
    if pid and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem chỉ số của Dự án này."}, status_code=403)
    dash = hub.get_channel_metrics_dashboard(profile_id=pid, days=days)
    return JSONResponse(_filter_channel_metrics_for_user(user, dash))


async def api_metrics_channels_record(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = str(body.get("profile_id") or "").strip()
        if not pid or not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền cập nhật chỉ số Dự án này."}, status_code=403)
        items = body.get("items")
        if not isinstance(items, list) and body.get("channel_id"):
            items = [body]
        res = hub.record_channel_metrics_snapshot(
            profile_id=pid,
            items=items or [],
            snapshot_date=str(body.get("snapshot_date") or ""),
            source=str(body.get("source") or f"manual:{user['username']}"),
        )
        hub.log_activity(user["display_name"], "record_metrics", "profile", pid, f"Ghi nhận chỉ số {res['recorded_count']} kênh", user_id=user["id"])
        await broadcast_event("devices_updated", {"metrics_recorded": res["recorded_count"], "profile_id": pid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_metrics_trigger_scrape(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền quét chỉ số Dự án này."}, status_code=403)
        open_bg = bool(body.get("open_background", True))
        all_devs = hub.list_device_bindings()
        target_devs = []
        if pid:
            prof = hub.get_profile(pid)
            routed_ids = {str(ch.get("device_id") or "") for ch in (prof.get("channels") or []) if ch.get("device_id")}
            target_devs = [
                d for d in all_devs
                if d.get("is_online") and (d.get("profile_id") == pid or d.get("device_id") in routed_ids)
            ]
        else:
            target_devs = [
                d for d in all_devs
                if d.get("is_online") and (not d.get("profile_id") or auth.can_access_profile(user, d["profile_id"]))
            ]
        queued = []
        for d in target_devs:
            cmd = hub.enqueue_ext_command(
                action="scrape_channel_data",
                payload={"open_background": open_bg, "profile_id": pid or d.get("profile_id", "")},
                device_id=d["device_id"],
                profile_id=pid or d.get("profile_id", ""),
                created_by=user["username"],
            )
            queued.append({"device_id": d["device_id"], "machine_label": d.get("machine_label", ""), "command_id": cmd["id"]})
        return JSONResponse({
            "ok": True,
            "queued_count": len(queued),
            "queued": queued,
            "note": (
                f"Đã gửi lệnh cào chỉ số Page xuống {len(queued)} Chrome Profile đang online."
                if queued else
                "Chưa có Chrome Profile nào của Dự án đang mở Extension online. Hãy mở Chrome có cài Content Hub Extension."
            ),
        })
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_telemetry_report(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    if pid and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem telemetry của Tiệm này."}, status_code=403)
    report = hub.get_telemetry_report(profile_id=pid)
    return JSONResponse(_filter_telemetry_for_user(user, report))


async def api_devices_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được cập nhật Chrome Profile."}, status_code=403)
    try:
        did = request.path_params["device_id"]
        body = await request.json()
        res = hub.update_device_binding(did, body)
        hub.log_activity(user["display_name"], "update_device", "device", did, f"Gắn Tiệm={res.get('profile_id') or 'Chưa gắn'} · Kênh={len(res.get('channels') or [])}", user_id=user["id"])
        await broadcast_event("devices_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_devices_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được gỡ thiết bị."}, status_code=403)
    try:
        did = request.path_params["device_id"]
        res = hub.delete_device_binding(did)
        await broadcast_event("devices_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_posts_batch_create(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền truy cập Tab Content."}, status_code=403)
    try:
        body = await request.json()
        items = body.get("items") or []
        if not isinstance(items, list) or not items:
            return JSONResponse({"error": "Danh sách bài cần tạo đang rỗng."}, status_code=400)
        for it in items:
            if not auth.can_access_profile(user, it.get("profile_id", "")):
                return JSONResponse({"error": f"Bạn không có quyền đăng lên Tiệm '{it.get('profile_id')}'."}, status_code=403)
            st = it.get("status", "draft")
            if not auth.can_edit_post_status(user, st):
                return JSONResponse({"error": f"Vai trò '{user['role']}' không được đặt trạng thái '{st}'."}, status_code=403)
        created = hub.batch_create_posts(items, default_owner=user["username"], default_assignee=user["id"])
        hub.log_activity(user["display_name"], "batch_create_posts", "post", "batch", f"Lên hàng loạt {len(created)} bài đa kênh", user_id=user["id"])
        await broadcast_event("posts_updated", {"batch_count": len(created)})
        return JSONResponse({"created_count": len(created), "posts": created})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_skills_list(request):
    user, err = _require_user(request)
    if err:
        return err
    plat = request.query_params.get("platform", "")
    return JSONResponse({"skills": hub.list_platform_skills(platform_name=plat)})


async def api_skills_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được thêm/sửa Skill nền tảng."}, status_code=403)
    try:
        body = await request.json()
        default_overwrite = not bool(user.get("is_api_token"))
        res = hub.upsert_platform_skill(
            platform_name=str(body.get("platform") or ""),
            name=str(body.get("name") or ""),
            description=body.get("description", ""),
            template=body.get("template", ""),
            rules=body.get("rules"),
            prompt_guide=body.get("prompt_guide", ""),
            skill_id=body.get("id", "") or body.get("skill_id", ""),
            daily_learnings=body.get("daily_learnings") if "daily_learnings" in body else None,
            append_daily=bool(body.get("append_daily", False)),
            overwrite_core=bool(body.get("overwrite_core", default_overwrite)),
            change_note=str(body.get("change_note") or ""),
            updated_by=user["display_name"],
        )
        hub.log_activity(user["display_name"], "upsert_skill", "skill", res["id"], f"Cập nhật skill {res['name']} (v={res.get('version_id','')})", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_skill_versions_list(request):
    user, err = _require_user(request)
    if err:
        return err
    sid = request.query_params.get("skill_id", "").strip()
    limit = int(request.query_params.get("limit", 30) or 30)
    return JSONResponse({"versions": hub.list_skill_versions(skill_id=sid, limit=limit)})


async def api_skill_rollback(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được khôi phục phiên bản Skill."}, status_code=403)
    try:
        sid = request.path_params["sid"]
        body = await request.json() if await request.body() else {}
        vid = str(body.get("version_id") or "").strip()
        res = hub.rollback_platform_skill(skill_id=sid, version_id=vid, updated_by=user["display_name"])
        hub.log_activity(user["display_name"], "rollback_skill", "skill", sid, f"Rollback về {res['rolled_back_from_version_id']}", user_id=user["id"])
        await broadcast_event("profiles_updated", res["skill"])
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# v9.0 Hot Thread Radar REST Endpoints (Sync with Mac Chrome Extension)
# ---------------------------------------------------------------------------

async def api_threads_hot_feed_ingest(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        if isinstance(body, list):
            items = body
            raw_pid = ""
            ch_handle = ""
            device_id = ""
        elif isinstance(body, dict):
            if isinstance(body.get("items"), list):
                items = body["items"]
            elif isinstance(body.get("posts"), list):
                items = body["posts"]
            elif isinstance(body.get("threads"), list):
                items = body["threads"]
            elif body.get("post_url") or body.get("thread_url") or body.get("url"):
                items = [body]
            else:
                items = []
            raw_pid = str(body.get("profile_id") or "").strip()
            ch_handle = str(body.get("channel_handle") or body.get("account_name") or "").strip()
            device_id = str(body.get("device_id") or "").strip()
        else:
            return JSONResponse({"error": "Payload không hợp lệ."}, status_code=400)

        if raw_pid and raw_pid.lower() != "auto":
            known_pids = {p["id"] for p in hub.list_profiles()}
            if raw_pid in known_pids and not auth.can_access_profile(user, raw_pid):
                return JSONResponse({"error": "Không có quyền đẩy Hot Thread vào Dự án này."}, status_code=403)

        res = hub.ingest_hot_threads(
            items=items,
            profile_id=raw_pid,
            channel_handle=ch_handle,
            device_id=device_id,
        )
        if res["ingested_count"] > 0:
            allow_auto_curate = not (isinstance(body, dict) and body.get("auto_curate") is False)
            if allow_auto_curate:
                affected_pids = sorted({it.get("profile_id") for it in res["items"] if it.get("profile_id")})
                for apid in affected_pids:
                    try:
                        # Auto-curate & notify ONLY when explicit auto_curate=True OR current waiting batch has < 3 threads!
                        should_curate = bool(isinstance(body, dict) and body.get("auto_curate") is True)
                        if not should_curate:
                            with hub.get_db() as _cdb:
                                ready_cnt = int(
                                    _cdb.execute(
                                        "SELECT COUNT(*) FROM threads_hot_feed WHERE profile_id=? AND status='batch_ready'",
                                        (apid,),
                                    ).fetchone()[0]
                                )
                            should_curate = ready_cnt < 3
                        if should_curate:
                            await asyncio.to_thread(hub.curate_threads_reply_batch, apid, "", 4, False, True)
                    except Exception:
                        pass
            await broadcast_event(
                "hot_threads_updated",
                {"ingested_count": res["ingested_count"], "inserted_count": res["inserted_count"]},
            )
        if not auth.can_manage_users(user):
            vis = [it for it in res["items"] if not it.get("profile_id") or auth.can_access_profile(user, it["profile_id"])]
            res = {**res, "items": vis}
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_hot_feed_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    status = request.query_params.get("status", "").strip()
    ch_handle = request.query_params.get("channel_handle", "").strip()
    limit = int(request.query_params.get("limit", 50) or 50)
    if pid and pid.lower() != "all" and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem Hot Threads của Dự án này."}, status_code=403)
    res = hub.list_hot_threads(
        profile_id=pid,
        status=status or "all",
        channel_handle=ch_handle,
        limit=limit,
        include_unassigned=True,
    )
    if not auth.can_manage_users(user):
        res["items"] = [
            it for it in res["items"]
            if it.get("profile_id") and _user_has_platform_channel(user, it["profile_id"], "threads")
        ]
    return JSONResponse(res)


async def api_threads_hot_feed_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        hid = request.path_params["hid"]
        body = await request.json() if await request.body() else {}
        res = hub.save_hot_thread_reply(
            hot_id=hid,
            drafted_reply=str(body.get("drafted_reply") or ""),
            status=str(body.get("status") or ""),
        )
        await broadcast_event("hot_threads_updated", res["item"])
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_skills_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được xóa Skill."}, status_code=403)
    try:
        sid = request.path_params["sid"]
        res = hub.delete_platform_skill(sid)
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_knowledge_categories_list(request):
    user, err = _require_user(request)
    if err:
        return err
    return JSONResponse({"categories": hub.list_knowledge_categories()})


async def api_knowledge_categories_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        res = hub.upsert_knowledge_category(
            name=body["name"],
            icon=body.get("icon", "📁"),
            parent_id=body.get("parent_id", ""),
            description=body.get("description", ""),
            sort_order=int(body.get("sort_order", 0)),
            category_id=body.get("id", ""),
        )
        hub.log_activity(user["display_name"], "upsert_kb_category", "knowledge_category", res["id"], f"Danh mục tri thức: {res['name']}", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_knowledge_categories_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được xóa danh mục."}, status_code=403)
    try:
        cid = request.path_params["cid"]
        res = hub.delete_knowledge_category(cid)
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_knowledge_list(request):
    user, err = _require_user(request)
    if err:
        return err
    cat = request.query_params.get("category", "")
    q = request.query_params.get("search", "")
    inc = request.query_params.get("include_children", "").lower() in ("1", "true", "yes")
    return JSONResponse({"knowledge": hub.list_knowledge(category=cat, search=q, include_children=inc)})


async def api_knowledge_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        res = hub.upsert_knowledge(
            title=body["title"],
            category=body.get("category", "eeat"),
            content=body.get("content", ""),
            tags=body.get("tags", ""),
            updated_by=user["display_name"],
            knowledge_id=body.get("id", ""),
        )
        hub.log_activity(user["display_name"], "upsert_knowledge", "knowledge", res["id"], f"Cập nhật tri thức: {res['title']}", user_id=user["id"])
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_knowledge_delete(request):
    user, err = _require_user(request)
    if err:
        return err
    if user["role"] not in ("admin", "manager"):
        return JSONResponse({"error": "Chỉ Admin hoặc Manager mới được xóa mục Tri thức."}, status_code=403)
    try:
        kid = request.path_params["kid"]
        res = hub.delete_knowledge(kid)
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_eagle(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        tag = request.query_params.get("tag", "")
        limit = int(request.query_params.get("limit", 40))
        items = await asyncio.to_thread(hub.eagle_fetch_unused, tag, limit)
        return JSONResponse({"items": items, "source": "server"})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_eagle_info(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        eid = request.query_params.get("id", "")
        item = await asyncio.to_thread(hub.eagle_item_info, eid)
        return JSONResponse({"ok": True, "item": item, "source": "server"})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_image(request):
    raw = request.query_params.get("path", "")
    p = Path(raw)
    if raw and p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".mp4", ".mov", ".webm", ".m4v"}:
        return FileResponse(str(p))
    return JSONResponse({"error": "Không tìm thấy file ảnh"}, status_code=404)


def _resolve_public_base_url_from_headers(headers_map: dict[str, str], fallback_base: str = "") -> str:
    env_pub = os.environ.get("CONTENT_HUB_PUBLIC_URL", "").strip().rstrip("/")
    fwd_host = (headers_map.get("x-forwarded-host") or headers_map.get("host") or "").split(",")[0].strip()
    proto = (headers_map.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    cf_vis = headers_map.get("cf-visitor", "")
    if not proto and '"https"' in cf_vis.lower():
        proto = "https"
    if fwd_host:
        host_only = fwd_host.split(":")[0].lower()
        is_public_tunnel_or_domain = (
            host_only.endswith(".trycloudflare.com")
            or "cf-ray" in headers_map
            or (
                "." in host_only
                and not host_only.startswith(("127.", "192.168.", "10.", "172."))
                and host_only not in ("localhost", "testserver")
            )
        )
        if not proto:
            proto = "https" if is_public_tunnel_or_domain else "http"
        return f"{proto}://{fwd_host}".rstrip("/")
    if env_pub:
        return env_pub
    return (fallback_base or f"http://127.0.0.1:{PORT}").rstrip("/")


def _resolve_public_base_url(request) -> str:
    hdrs = {k.lower(): v for k, v in request.headers.items()}
    return _resolve_public_base_url_from_headers(hdrs, str(request.base_url).rstrip("/"))


# ---------------------------------------------------------------------------
# OAuth 2.1 + PKCE (S256) + Dynamic Client Registration (RFC 9728 / 8414 / 7591)
# Enables Direct Connection from Gemini Web (Settings > Connected Apps > Custom MCP)
# ---------------------------------------------------------------------------

async def oauth_protected_resource_metadata(request):
    base_url = _resolve_public_base_url(request)
    return JSONResponse({
        "resource": f"{base_url}/mcp",
        "authorization_servers": [base_url],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["mcp", "mcp:tools", "offline_access"],
        "resource_name": "Khải Hoàn Content Hub MCP",
        "resource_documentation": f"{base_url}/",
    })


async def oauth_authorization_server_metadata(request):
    base_url = _resolve_public_base_url(request)
    return JSONResponse({
        "issuer": base_url,
        "authorization_endpoint": f"{base_url}/oauth/authorize",
        "token_endpoint": f"{base_url}/oauth/token",
        "registration_endpoint": f"{base_url}/oauth/register",
        "scopes_supported": ["mcp", "mcp:tools", "offline_access"],
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "service_documentation": f"{base_url}/",
    })


async def oauth_register_client(request):
    try:
        body = await request.json() if await request.body() else {}
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid_client_metadata", "error_description": "JSON object expected."}, status_code=400)
        with hub.get_db() as db:
            reg = auth.register_oauth_client(db, body)
        hub.log_activity("oauth_dcr", "oauth_register", "oauth_client", reg["client_id"], f"Đăng ký OAuth Client: {reg['client_name']}")
        return JSONResponse(reg, status_code=201, headers={"Cache-Control": "no-store"})
    except ValueError as ve:
        err_str = str(ve)
        code = "invalid_redirect_uri" if "invalid_redirect_uri" in err_str else "invalid_client_metadata"
        return JSONResponse({"error": code, "error_description": err_str}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": "invalid_client_metadata", "error_description": str(exc)}, status_code=400)


def _append_query_params(url: str, extra: dict[str, str]) -> str:
    parts = urllib.parse.urlsplit(url)
    q = list(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    existing_keys = {k for k, _ in q}
    for k, v in extra.items():
        if v is not None and k not in existing_keys:
            q.append((k, v))
    new_query = urllib.parse.urlencode(q)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


def _render_oauth_authorize_html(
    client_info: dict[str, Any],
    params: dict[str, str],
    current_admin: dict[str, Any] | None = None,
    error_msg: str = "",
) -> str:
    e = html.escape
    c_name = e(str(client_info.get("client_name") or client_info.get("client_id") or "Gemini Web MCP"))
    c_id = e(str(params.get("client_id") or ""))
    r_uri = e(str(client_info.get("effective_redirect_uri") or params.get("redirect_uri") or ""))
    scope_txt = e(str(params.get("scope") or "mcp"))
    err_html = (
        f'<div style="background:rgba(239,68,68,0.16);border:1px solid rgba(239,68,68,0.45);color:#fca5a5;padding:10px 12px;border-radius:8px;font-size:13px;margin-bottom:14px;">{e(error_msg)}</div>'
        if error_msg
        else ""
    )
    hidden_fields = "\n".join(
        f'<input type="hidden" name="{e(k)}" value="{e(str(v or ""))}">'
        for k, v in params.items()
    )
    if current_admin:
        auth_fields_html = f"""
        <div style="background:#111522;border:1px solid rgba(16,185,129,0.35);border-radius:8px;padding:10px 12px;margin-bottom:14px;font-size:13px;color:#d1fae5;">
          Đang đăng nhập: <strong>{e(current_admin['display_name'])} (@{e(current_admin['username'])} · {e(current_admin.get('role','content'))})</strong><br>
          <span style="font-size:11.5px;color:#93c5fd;">Gemini sẽ làm việc đúng phạm vi Dự án &amp; Page được phân quyền cho tài khoản này.</span>
        </div>
        """
    else:
        auth_fields_html = """
        <div style="display:flex;flex-direction:column;gap:10px;margin-bottom:16px;">
          <div>
            <label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:4px;">Tài khoản Nhân sự / Admin Content Hub</label>
            <input name="username" autocomplete="username" placeholder="Tên đăng nhập (vd: admin, tay_content...)"
                   style="width:100%;box-sizing:border-box;padding:9px 11px;border-radius:8px;border:1px solid #2b3040;background:#10131c;color:#f3f4f6;font-size:13.5px;">
          </div>
          <div>
            <label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:4px;">Mật khẩu (hoặc dán trực tiếp Token cá nhân <code>ch_pat_...</code> vào đây)</label>
            <input name="password" type="password" autocomplete="current-password" placeholder="•••••••• hoặc ch_pat_..."
                   style="width:100%;box-sizing:border-box;padding:9px 11px;border-radius:8px;border:1px solid #2b3040;background:#10131c;color:#f3f4f6;font-size:13.5px;">
          </div>
        </div>
        """
    return f"""<!doctype html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Ủy quyền Khung Dự Án Gemini MCP · Khải Hoàn Ops Hub</title>
</head>
<body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0b0d13;color:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:18px;">
  <div style="width:100%;max-width:440px;background:#161925;border:1px solid #282d3e;border-radius:14px;padding:24px;box-shadow:0 20px 50px rgba(0,0,0,0.55);">
    <div style="display:flex;align-items:center;gap:11px;margin-bottom:16px;">
      <div style="width:38px;height:38px;border-radius:10px;background:#0ea5e9;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:16px;">K</div>
      <div>
        <div style="font-weight:700;font-size:16px;">Khải Hoàn Ops Hub · Kết Nối Gemini MCP</div>
        <div style="font-size:12px;color:#9ca3af;">Cấp quyền vào Khung Dự Án qua cổng <code>/mcp</code> (72 công cụ)</div>
      </div>
    </div>
    {err_html}
    <div style="background:#11131c;border:1px solid #242938;border-radius:10px;padding:12px;margin-bottom:16px;font-size:12.5px;line-height:1.6;color:#d1d5db;">
      <div>Ứng dụng yêu cầu: <strong style="color:#c4b5fd;">{c_name}</strong></div>
      <div style="color:#9ca3af;word-break:break-all;">Client ID: <code>{c_id}</code></div>
      <div style="color:#9ca3af;word-break:break-all;">Redirect URI: <code>{r_uri}</code></div>
      <div style="color:#9ca3af;">Phạm vi (Scope): <code>{scope_txt}</code> · PKCE: <code>S256</code></div>
    </div>
    <form method="post" action="/oauth/authorize">
      {hidden_fields}
      {auth_fields_html}
      <div style="display:flex;gap:10px;">
        <button type="submit" name="decision" value="deny" formnovalidate
                style="flex:1;padding:10px 12px;border-radius:8px;border:1px solid #374151;background:#1f2433;color:#d1d5db;font-weight:600;cursor:pointer;">
          Từ chối
        </button>
        <button type="submit" name="decision" value="approve"
                style="flex:1.6;padding:10px 14px;border-radius:8px;border:none;background:linear-gradient(135deg,#4f46e5,#7c3aed);color:#fff;font-weight:700;cursor:pointer;">
          ✅ Cho phép kết nối
        </button>
      </div>
    </form>
  </div>
</body>
</html>"""


def _parse_urlencoded_body(raw_bytes: bytes) -> dict[str, str]:
    parsed = urllib.parse.parse_qs(raw_bytes.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: (v[0] if v else "") for k, v in parsed.items()}


async def oauth_authorize(request):
    if request.method == "GET":
        src = dict(request.query_params)
    else:
        raw = await request.body()
        src = {**dict(request.query_params), **_parse_urlencoded_body(raw)}

    oauth_params = {
        "response_type": str(src.get("response_type") or "code").strip(),
        "client_id": str(src.get("client_id") or "").strip(),
        "redirect_uri": str(src.get("redirect_uri") or "").strip(),
        "state": str(src.get("state") or ""),
        "code_challenge": str(src.get("code_challenge") or "").strip(),
        "code_challenge_method": str(src.get("code_challenge_method") or "").strip(),
        "scope": str(src.get("scope") or "mcp").strip() or "mcp",
        "resource": str(src.get("resource") or "").strip(),
    }

    try:
        with hub.get_db() as db:
            client_info = auth.validate_oauth_authorize_request(
                db,
                client_id=oauth_params["client_id"],
                redirect_uri=oauth_params["redirect_uri"],
                response_type=oauth_params["response_type"],
                code_challenge=oauth_params["code_challenge"],
                code_challenge_method=oauth_params["code_challenge_method"],
            )
    except ValueError as ve:
        return JSONResponse({"error": "invalid_request", "error_description": str(ve)}, status_code=400)

    eff_redirect = client_info["effective_redirect_uri"]
    oauth_params["redirect_uri"] = eff_redirect
    cur_user = _get_current_user(request)
    cur_active_user = cur_user if (cur_user and not cur_user.get("is_api_token")) else None

    if request.method == "GET":
        # Notion-style 0-click seamless OAuth handoff when user clicked "Kết nối Gemini" on Hub
        # OR already authorized Gemini previously in this browser session!
        if cur_active_user and src.get("switch_account") != "1":
            fast_cookie_uid = (request.cookies.get("ch_gemini_autoconnect") or "").strip()
            with hub.get_db() as db:
                already_linked = gemini_project_bridge.get_user_gemini_connection_status(db, cur_active_user["id"]).get("connected", False)
                if fast_cookie_uid == cur_active_user["id"] or already_linked:
                    code = auth.create_oauth_authorization_code(
                        db,
                        client_id=oauth_params["client_id"],
                        user_id=cur_active_user["id"],
                        redirect_uri=eff_redirect,
                        code_challenge=oauth_params["code_challenge"],
                        code_challenge_method="S256" if oauth_params["code_challenge"] else "none",
                        scope=oauth_params["scope"],
                        resource=oauth_params["resource"],
                    )
                    hub.log_activity(
                        cur_active_user["display_name"],
                        "oauth_auto_authorize",
                        "oauth_client",
                        oauth_params["client_id"],
                        f"Kết nối tự động 1-chạm Gemini MCP cho @{cur_active_user['username']}",
                        user_id=cur_active_user["id"],
                    )
                    cb_params = {"code": code}
                    if oauth_params["state"]:
                        cb_params["state"] = oauth_params["state"]
                    resp_auto = RedirectResponse(_append_query_params(eff_redirect, cb_params), status_code=302)
                    resp_auto.delete_cookie("ch_gemini_autoconnect", path="/")
                    return resp_auto
        return HTMLResponse(_render_oauth_authorize_html(client_info, oauth_params, current_admin=cur_active_user))

    decision = str(src.get("decision") or "approve").strip().lower()
    if decision == "deny":
        deny_params = {"error": "access_denied", "error_description": "Người dùng đã từ chối cấp quyền."}
        if oauth_params["state"]:
            deny_params["state"] = oauth_params["state"]
        return RedirectResponse(_append_query_params(eff_redirect, deny_params), status_code=302)

    username = str(src.get("username") or "").strip()
    password = str(src.get("password") or "").strip()
    session_token_to_set = ""

    with hub.get_db() as db:
        if password.startswith("ch_pat_") or username.startswith("ch_pat_"):
            pat_tok = password if password.startswith("ch_pat_") else username
            pat_user = auth.authenticate_api_token(db, pat_tok)
            if not pat_user or not pat_user.get("id"):
                return HTMLResponse(
                    _render_oauth_authorize_html(
                        client_info,
                        oauth_params,
                        current_admin=None,
                        error_msg="Token cá nhân ch_pat_... không hợp lệ hoặc đã hết hạn.",
                    ),
                    status_code=401,
                )
            admin_user = pat_user
        elif username or password:
            authed = auth.authenticate(db, username, password)
            if not authed:
                return HTMLResponse(
                    _render_oauth_authorize_html(
                        client_info,
                        oauth_params,
                        current_admin=None,
                        error_msg="Sai tài khoản hoặc mật khẩu Content Hub.",
                    ),
                    status_code=401,
                )
            admin_user = authed
            session_token_to_set = auth.create_session(db, admin_user["id"])
        elif cur_active_user:
            admin_user = cur_active_user
        else:
            return HTMLResponse(
                _render_oauth_authorize_html(
                    client_info,
                    oauth_params,
                    current_admin=None,
                    error_msg="Vui lòng đăng nhập tài khoản nhân sự Content Hub để cấp quyền kết nối Khung Dự Án.",
                ),
                status_code=401,
            )

        code = auth.create_oauth_authorization_code(
            db,
            client_id=oauth_params["client_id"],
            user_id=admin_user["id"],
            redirect_uri=eff_redirect,
            code_challenge=oauth_params["code_challenge"],
            code_challenge_method="S256",
            scope=oauth_params["scope"],
            resource=oauth_params["resource"],
        )

    hub.log_activity(
        admin_user["display_name"],
        "oauth_authorize",
        "oauth_client",
        oauth_params["client_id"],
        f"Cấp mã OAuth 2.1 PKCE cho {client_info.get('client_name', oauth_params['client_id'])}",
        user_id=admin_user["id"],
    )
    cb_params = {"code": code}
    if oauth_params["state"]:
        cb_params["state"] = oauth_params["state"]
    resp = RedirectResponse(_append_query_params(eff_redirect, cb_params), status_code=302)
    if session_token_to_set:
        resp.set_cookie(
            key=auth.COOKIE_NAME,
            value=session_token_to_set,
            max_age=auth.SESSION_TTL_DAYS * 86400,
            httponly=True,
            samesite="lax",
            path="/",
        )
    return resp


async def oauth_token(request):
    raw_body = await request.body()
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        try:
            data = json.loads(raw_body.decode("utf-8") or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
    else:
        data = _parse_urlencoded_body(raw_body)

    # Support optional HTTP Basic client authentication (client_secret_basic)
    basic_cid = ""
    basic_sec = ""
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
            if ":" in decoded:
                basic_cid, basic_sec = decoded.split(":", 1)
                basic_cid = urllib.parse.unquote(basic_cid)
                basic_sec = urllib.parse.unquote(basic_sec)
        except Exception:
            pass

    grant_type = str(data.get("grant_type") or "").strip()
    client_id = str(data.get("client_id") or basic_cid or "").strip()
    client_secret = str(data.get("client_secret") or basic_sec or "").strip()

    try:
        with hub.get_db() as db:
            if grant_type == "authorization_code":
                tok_resp = auth.exchange_oauth_code_for_token(
                    db,
                    code=str(data.get("code") or ""),
                    code_verifier=str(data.get("code_verifier") or ""),
                    client_id=client_id,
                    redirect_uri=str(data.get("redirect_uri") or ""),
                    client_secret=client_secret,
                )
            elif grant_type == "refresh_token":
                tok_resp = auth.refresh_oauth_access_token(
                    db,
                    refresh_token=str(data.get("refresh_token") or ""),
                    client_id=client_id,
                    client_secret=client_secret,
                )
            else:
                return JSONResponse(
                    {"error": "unsupported_grant_type", "error_description": f"Không hỗ trợ grant_type='{grant_type}'."},
                    status_code=400,
                )
        return JSONResponse(
            tok_resp,
            status_code=200,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )
    except ValueError as ve:
        msg = str(ve)
        err_code = msg.split(":", 1)[0].strip() if ":" in msg else "invalid_grant"
        if err_code not in ("invalid_request", "invalid_client", "invalid_grant", "unauthorized_client", "unsupported_grant_type"):
            err_code = "invalid_grant"
        status_code = 401 if err_code == "invalid_client" else 400
        return JSONResponse({"error": err_code, "error_description": msg}, status_code=status_code)
    except Exception as exc:
        return JSONResponse({"error": "server_error", "error_description": str(exc)}, status_code=500)


def _get_kit_payload(request) -> dict[str, Any]:
    base_url = _resolve_public_base_url(request)
    mcp_url = f"{base_url}/mcp"
    with hub.get_db() as db:
        mcp_token = auth.get_mcp_token(db)
    entry: dict[str, Any] = {
        "serverUrl": mcp_url,
        "url": mcp_url,
        "type": "streamable-http",
    }
    if mcp_token:
        entry["headers"] = {"Authorization": f"Bearer {mcp_token}"}
    mcp_config = {
        "mcpServers": {
            "content-hub": entry,
        }
    }
    return {
        "base_url": base_url,
        "mcp_url": mcp_url,
        "mcp_token": mcp_token,
        "mcp_config": mcp_config,
    }


async def api_kit_info(request):
    user, err = _require_user(request)
    if err:
        return err
    return JSONResponse(_get_kit_payload(request))


async def api_download_mcp_config(request):
    user, err = _require_user(request)
    if err:
        return err
    payload = _get_kit_payload(request)
    raw = json.dumps(payload["mcp_config"], ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=raw,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="content-hub-mcp.json"'},
    )


async def api_download_extension(request):
    user, err = _require_user(request)
    if err:
        return err
    ext_dir = Path(__file__).resolve().parent / "chrome_sidepanel"
    if not ext_dir.is_dir():
        return JSONResponse({"error": "Không tìm thấy thư mục chrome_sidepanel"}, status_code=404)

    payload = _get_kit_payload(request)
    base_url = payload["base_url"]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(ext_dir.rglob("*")):
            if not file_path.is_file():
                continue
            rel = file_path.relative_to(ext_dir).as_posix()
            if any(part in ("__pycache__", ".git", ".DS_Store", "Thumbs.db") or part.endswith(".pyc") for part in file_path.parts):
                continue
            arcname = f"content_hub_extension/{rel}"
            if rel in ("sidepanel.js", "background.js", "sidepanel.html"):
                text = file_path.read_text(encoding="utf-8")
                text = text.replace("http://127.0.0.1:8896", base_url)
                zf.writestr(arcname, text.encode("utf-8"))
            elif rel == "manifest.json":
                manifest = json.loads(file_path.read_text(encoding="utf-8"))
                perms = list(manifest.get("host_permissions") or [])
                origin_perm = f"{base_url}/*"
                if origin_perm not in perms:
                    perms.insert(0, origin_perm)
                manifest["host_permissions"] = perms
                zf.writestr(arcname, json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
            else:
                zf.write(file_path, arcname=arcname)

    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="ContentHub_Chrome_Extension.zip"'},
    )


STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

async def api_ext_commands_poll(request):
    user, err = _require_user(request)
    if err:
        return err
    device_id = request.query_params.get("device_id", "")
    raw_pid = request.query_params.get("profile_id", "").strip()
    known_pids = {p["id"] for p in hub.list_profiles()}
    profile_id = raw_pid if raw_pid in known_pids else ""
    if raw_pid and raw_pid != device_id and not profile_id:
        return JSONResponse({"error": "Không có quyền poll lệnh của Tiệm này."}, status_code=403)
    if profile_id and not auth.can_access_profile(user, profile_id):
        return JSONResponse({"error": "Không có quyền poll lệnh của Tiệm này."}, status_code=403)
    cmd = hub.claim_next_ext_command(device_id=device_id, profile_id=profile_id)
    return JSONResponse({"command": cmd})


async def api_ext_commands_result(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        cmd_id = request.path_params["cmd_id"]
        body = await request.json()
        res = hub.complete_ext_command(
            cmd_id=cmd_id,
            status=body.get("status", "done"),
            result=body.get("result"),
            error=body.get("error", ""),
        )
        sfx = res.get("side_effects") or {}
        if sfx.get("post_id"):
            await broadcast_event("posts_updated", {"post_id": sfx["post_id"], "published": sfx.get("published")})
        if sfx.get("hot_thread_id"):
            await broadcast_event("hot_threads_updated", {"id": sfx["hot_thread_id"], "status": "replied"})
        if sfx.get("comment_id"):
            await broadcast_event("threads_comments_updated", {"id": sfx["comment_id"], "status": "replied"})
        if sfx.get("metrics_updated_posts"):
            await broadcast_event("posts_updated", {"metrics_updated_posts": sfx["metrics_updated_posts"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# Mac Inverter (local_agent) Media Bridge Endpoints
# ---------------------------------------------------------------------------

_MEDIA_JOB_EVENTS: dict[str, asyncio.Event] = {}


def _notify_media_job_event(job_id: str) -> None:
    ev = _MEDIA_JOB_EVENTS.get(job_id)
    if ev:
        ev.set()


async def _wait_media_job_event(job_id: str, timeout: float = 10.0) -> dict[str, Any]:
    ev = asyncio.Event()
    _MEDIA_JOB_EVENTS[job_id] = ev
    try:
        cur = hub.get_media_job(job_id)
        if cur.get("status") in ("suggested", "committed", "failed"):
            return cur
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        return hub.get_media_job(job_id)
    finally:
        _MEDIA_JOB_EVENTS.pop(job_id, None)


async def api_local_agent_heartbeat(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        res = hub.record_local_agent_heartbeat(
            node_id=str(body.get("node_id") or "mac_inverter"),
            machine_name=str(body.get("machine_name") or ""),
            eagle_mcp_ok=bool(body.get("eagle_mcp_ok", False)),
            capabilities=list(body.get("capabilities") or []),
            active_suggest_count=int(body.get("active_suggest_count") or 0),
            active_commit_count=int(body.get("active_commit_count") or 0),
            meta=body.get("meta") if isinstance(body.get("meta"), dict) else {},
        )
        return JSONResponse({"ok": True, "node": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_local_agent_jobs_poll(request):
    user, err = _require_user(request)
    if err:
        return err
    node_id = str(request.query_params.get("node_id") or "mac_inverter").strip() or "mac_inverter"
    mode = str(request.query_params.get("mode") or "").strip()
    job = hub.claim_next_media_job(node_id=node_id, mode=mode)
    return JSONResponse({"job": job})


async def api_local_agent_job_suggest(request):
    user, err = _require_user(request)
    if err:
        return err
    job_id = request.path_params["job_id"]
    try:
        ctype = (request.headers.get("content-type") or "").lower()
        candidates: list[dict[str, Any]] = []
        err_msg = ""
        if "multipart/form-data" in ctype:
            form = await request.form()
            err_msg = str(form.get("error") or "").strip()
            raw_cands = json.loads(str(form.get("candidates_json") or "[]"))
            files_map: dict[str, Any] = {}
            for k in form:
                if k.startswith("thumb_"):
                    files_map[k] = form[k]
            file_list = form.getlist("thumbs") if "thumbs" in form else []
            for idx, c in enumerate(raw_cands):
                if not isinstance(c, dict):
                    continue
                cid = str(c.get("candidate_id") or f"cand_{idx + 1}").strip()
                f_obj = files_map.get(f"thumb_{cid}") or files_map.get(f"thumb_{idx}") or (file_list[idx] if idx < len(file_list) else None)
                if f_obj is not None and hasattr(f_obj, "read"):
                    data = await f_obj.read()
                    saved = await asyncio.to_thread(media.save_uploaded_bytes, getattr(f_obj, "filename", f"{cid}.jpg") or f"{cid}.jpg", data)
                    c["thumb_url"] = saved["url"]
                candidates.append(c)
        else:
            body = await request.json()
            err_msg = str(body.get("error") or "").strip()
            for idx, c in enumerate(body.get("candidates") or []):
                if not isinstance(c, dict):
                    continue
                cid = str(c.get("candidate_id") or f"cand_{idx + 1}").strip()
                b64 = str(c.pop("thumb_base64", "") or "").strip()
                if b64 and not c.get("thumb_url"):
                    import base64 as _b64
                    if "," in b64 and b64.startswith("data:"):
                        b64 = b64.split(",", 1)[1]
                    saved = await asyncio.to_thread(media.save_uploaded_bytes, f"{cid}.jpg", _b64.b64decode(b64))
                    c["thumb_url"] = saved["url"]
                candidates.append(c)

        res = await asyncio.to_thread(hub.save_media_job_suggestions, job_id=job_id, candidates=candidates, error=err_msg)
        _notify_media_job_event(job_id)
        await broadcast_event("media_job_updated", {"job_id": job_id, "post_id": res["post_id"], "status": res["status"]})
        return JSONResponse({"ok": res["status"] == "suggested", "job": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_local_agent_job_commit(request):
    user, err = _require_user(request)
    if err:
        return err
    job_id = request.path_params["job_id"]
    try:
        ctype = (request.headers.get("content-type") or "").lower()
        uploaded: list[dict[str, Any]] = []
        err_msg = ""
        if "multipart/form-data" in ctype:
            form = await request.form()
            err_msg = str(form.get("error") or "").strip()
            files = form.getlist("files")
            if not files and "file" in form:
                files = [form["file"]]
            for f in files:
                if hasattr(f, "read"):
                    data = await f.read()
                    saved = await asyncio.to_thread(media.save_uploaded_bytes, getattr(f, "filename", "media.jpg") or "media.jpg", data)
                    uploaded.append(saved)
        else:
            body = await request.json()
            err_msg = str(body.get("error") or "").strip()
            uploaded = list(body.get("media_items") or [])

        res = await asyncio.to_thread(hub.complete_media_job_commit, job_id=job_id, media_items=uploaded, error=err_msg)
        _notify_media_job_event(job_id)
        await broadcast_event("media_job_updated", {"job_id": job_id, "post_id": res["post_id"], "status": res["status"]})
        if res["status"] == "committed":
            await broadcast_event("posts_updated", {"post_id": res["post_id"], "media_committed": True})
        return JSONResponse({"ok": res["status"] == "committed", "job": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_performance_summary(request):
    user, err = _require_user(request)
    if err:
        return err
    profile_id = str(request.query_params.get("profile_id") or "").strip()
    platform = str(request.query_params.get("platform") or "").strip().lower()
    channel_id = str(request.query_params.get("channel_id") or "").strip()
    days = min(max(int(request.query_params.get("days") or 7), 1), 30)
    if profile_id and not auth.can_access_profile(user, profile_id):
        return JSONResponse({"error": "Không có quyền xem báo cáo dự án này."}, status_code=403)
    try:
        summary = hub.get_daily_performance_summary(profile_id=profile_id, days=days)
        if platform or channel_id:
            def _match_post(p: dict[str, Any]) -> bool:
                if platform and str(p.get("platform") or "").lower() != platform:
                    return False
                if channel_id and str(p.get("channel_id") or "") != channel_id:
                    return False
                return True
            summary["top_posts"] = [p for p in (summary.get("top_posts") or []) if _match_post(p)]
            summary["flop_posts"] = [p for p in (summary.get("flop_posts") or []) if _match_post(p)]
            def _match_q(q: dict[str, Any]) -> bool:
                if platform and str(q.get("platform") or "").lower() != platform:
                    return False
                if channel_id and q.get("channel_id") and str(q.get("channel_id") or "") != channel_id:
                    return False
                return True
            filtered_qs = [q for q in (summary.get("top_customer_questions") or []) if _match_q(q)]
            summary["top_customer_questions"] = filtered_qs
            if isinstance(summary.get("customer_comments_summary"), dict):
                summary["customer_comments_summary"]["sample_questions"] = filtered_qs
        skills_list = [
            s for s in hub.list_platform_skills()
            if not platform or str(s.get("platform") or "").lower() == platform
        ]
        summary["skills_detail"] = [
            {
                "id": s.get("id"),
                "platform": s.get("platform"),
                "name": s.get("name"),
                "has_daily_learnings": "[DAILY_LEARNINGS]" in (s.get("content") or ""),
                "content": s.get("content") or "",
                "updated_at": s.get("updated_at") or "",
                "updated_by": s.get("updated_by") or "",
            }
            for s in skills_list
        ]
        summary["filter"] = {"profile_id": profile_id, "platform": platform, "channel_id": channel_id, "days": days}
        ai_dig = hub.get_ai_platform_strategy_digests(
            profile_id=profile_id or "all",
            platform_name=platform,
            channel_id=channel_id,
            days=days,
        )
        summary["ai_strategy"] = ai_dig
        return JSONResponse(summary)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_ai_strategy_get(request):
    user, err = _require_user(request)
    if err:
        return err
    profile_id = str(request.query_params.get("profile_id") or "all").strip()
    platform = str(request.query_params.get("platform") or "").strip().lower()
    channel_id = str(request.query_params.get("channel_id") or "").strip()
    days = min(max(int(request.query_params.get("days") or 14), 7), 56)
    if profile_id and profile_id != "all" and not auth.can_access_profile(user, profile_id):
        return JSONResponse({"error": "Không có quyền xem dự án này."}, status_code=403)
    res = hub.get_ai_platform_strategy_digests(
        profile_id=profile_id,
        platform_name=platform,
        channel_id=channel_id,
        days=days,
    )
    return JSONResponse(res)


async def api_ai_strategy_generate(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        body = {}
    profile_id = str(body.get("profile_id") or "all").strip()
    platform = str(body.get("platform") or "fb").strip().lower()
    channel_id = str(body.get("channel_id") or "").strip()
    days = min(max(int(body.get("days") or 14), 7), 56)
    append_skill = bool(body.get("append_to_skill", False))
    run_all = bool(body.get("all_platforms", False))
    if profile_id and profile_id != "all" and not auth.can_access_profile(user, profile_id):
        return JSONResponse({"error": "Không có quyền thao tác dự án này."}, status_code=403)

    import asyncio as _asyncio
    actor = user.get("display_name") or user.get("username") or "ai"
    targets = ["fb", "threads", "tiktok"] if run_all else [platform]
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for pl in targets:
        try:
            out = await _asyncio.to_thread(
                hub.generate_ai_platform_strategy,
                profile_id=profile_id,
                platform_name=pl,
                channel_id=channel_id if not run_all else "",
                days=days,
                append_to_skill=append_skill,
                updated_by=actor,
            )
            results[pl] = out.get("digest")
        except Exception as exc:
            errors[pl] = str(exc)
    if not results and errors:
        return JSONResponse({"ok": False, "error": "; ".join(f"{k}: {v}" for k, v in errors.items()), "errors": errors}, status_code=400)
    merged = hub.get_ai_platform_strategy_digests(
        profile_id=profile_id,
        platform_name="" if run_all else platform,
        channel_id=channel_id if not run_all else "",
        days=days,
    )
    merged["errors"] = errors
    return JSONResponse(merged)


async def api_ads_feedback_post(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "JSON object required"}, status_code=400)
    res = hub.record_ads_feedback_event(body)
    return JSONResponse(res)


async def api_ads_feedback_get(request):
    user, err = _require_user(request)
    if err:
        return err
    qp = request.query_params
    items = hub.list_ads_feedback_events(
        project_id=str(qp.get("project_id") or "").strip(),
        page_id=str(qp.get("page_id") or "").strip(),
        channel_id=str(qp.get("channel_id") or "").strip(),
        profile_id=str(qp.get("profile_id") or "").strip(),
        limit=min(max(int(qp.get("limit") or 25), 1), 200),
    )
    return JSONResponse({"ok": True, "count": len(items), "items": items})


async def api_ads_intelligence_post(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "JSON object required"}, status_code=400)
    res = hub.upsert_ads_intelligence_snapshot(body)
    return JSONResponse(res)


async def api_ads_intelligence_get(request):
    user, err = _require_user(request)
    if err:
        return err
    qp = request.query_params
    items = hub.list_ads_intelligence_snapshots(
        profile_id=str(qp.get("profile_id") or "").strip(),
        project_id=str(qp.get("project_id") or "").strip(),
        page_id=str(qp.get("page_id") or "").strip(),
        channel_id=str(qp.get("channel_id") or "").strip(),
    )
    return JSONResponse({"ok": True, "count": len(items), "projects": items})


async def api_content_plan_for_ads(request):
    user, err = _require_user(request)
    if err:
        return err
    qp = request.query_params
    profile_id = str(qp.get("profile_id") or "").strip()
    if profile_id and profile_id.lower() != "all" and not auth.can_access_profile(user, profile_id):
        return JSONResponse({"error": "Không có quyền xem dự án này."}, status_code=403)
    res = await asyncio.to_thread(
        hub.get_content_plan_for_ads,
        profile_id=profile_id,
        project_id=str(qp.get("project_id") or "").strip(),
        page_id=str(qp.get("page_id") or "").strip(),
        channel_id=str(qp.get("channel_id") or "").strip(),
        platform_name=str(qp.get("platform") or "fb").strip().lower(),
        days_ahead=min(max(int(qp.get("days_ahead") or 35), 7), 90),
        days_back=min(max(int(qp.get("days_back") or 14), 3), 60),
    )
    return JSONResponse(res)


async def api_unified_strategy_brief(request):
    user, err = _require_user(request)
    if err:
        return err
    qp = request.query_params
    profile_id = str(qp.get("profile_id") or "").strip()
    if profile_id and profile_id != "all" and not auth.can_access_profile(user, profile_id):
        return JSONResponse({"error": "Không có quyền xem dự án này."}, status_code=403)
    res = await asyncio.to_thread(
        hub.get_unified_ads_content_intelligence,
        profile_id=profile_id,
        project_id=str(qp.get("project_id") or "").strip(),
        page_id=str(qp.get("page_id") or "").strip(),
        channel_id=str(qp.get("channel_id") or "").strip(),
        platform_name=str(qp.get("platform") or "fb").strip().lower(),
        days=min(max(int(qp.get("days") or 14), 3), 56),
        live_meta=str(qp.get("live_meta") or "").strip().lower() in ("1", "true", "yes"),
        include_live_cockpit=str(qp.get("include_live") or "1").strip().lower() not in ("0", "false", "no"),
    )
    return JSONResponse(res)


async def api_skill_versions(request):
    user, err = _require_user(request)
    if err:
        return err
    skill_id = request.path_params["skill_id"]
    try:
        versions = hub.list_skill_versions(skill_id=skill_id, limit=20)
        return JSONResponse({"skill_id": skill_id, "versions": versions})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_skill_rollback(request):
    user, err = _require_user(request)
    if err:
        return err
    skill_id = request.path_params["skill_id"]
    try:
        body = await request.json()
        res = hub.rollback_platform_skill(
            skill_id=skill_id,
            version_id=str(body.get("version_id") or ""),
            updated_by=user.get("display_name") or user.get("username") or "admin",
        )
        return JSONResponse({"ok": True, "skill": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_media_commit(request):
    user, err = _require_user(request)
    if err:
        return err
    post_id = request.path_params["post_id"]
    try:
        body = await request.json()
        node = hub.get_online_local_agent_node(max_age_seconds=45)
        init_st = "pending" if node else "queued"
        job = hub.request_media_job_commit(
            post_id=post_id,
            job_id=str(body.get("job_id") or ""),
            candidate_id=str(body.get("candidate_id") or ""),
            eagle_id=str(body.get("eagle_id") or ""),
            created_by=user.get("display_name") or "content",
            initial_status=init_st,
        )
        await broadcast_event("media_job_created", {"job_id": job["id"], "post_id": job["post_id"], "mode": "commit"})
        return JSONResponse({"ok": True, "mac_online": bool(node), "job": job})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_media_revert(request):
    user, err = _require_user(request)
    if err:
        return err
    post_id = request.path_params["post_id"]
    try:
        post = hub.revert_post_media(post_id)
        await broadcast_event("posts_updated", {"post_id": post["id"], "reverted_media": True})
        return JSONResponse({"ok": True, "post": post})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


_DEFAULT_ADS_FB_BOARD = {
    "tool_url": "http://192.168.1.140:8897/",
    "columns": [
        {"id": "task", "name": "Nhiệm vụ / Bài FB", "type": "text"},
        {"id": "page", "name": "Page / Dự án", "type": "text"},
        {"id": "budget", "name": "Ngân sách / Ngày", "type": "text"},
        {"id": "status", "name": "Trạng thái", "type": "status"},
        {"id": "note", "name": "Ghi chú / Mục tiêu", "type": "text"},
    ],
    "rows": [],
}

_STALE_ADS_TOOL_URLS = {"http://192.168.1.113:8000", "http://192.168.1.3:8000"}


async def api_operation_ads_board_get(request):
    user, err = _require_user(request)
    if err:
        return err
    with hub.get_db() as db:
        row = db.execute("SELECT value_json, updated_at FROM remote_kv_config WHERE key='ads_fb_board'").fetchone()
    if row and row["value_json"]:
        try:
            data = json.loads(row["value_json"])
            if isinstance(data, dict):
                merged = {**_DEFAULT_ADS_FB_BOARD, **data}
                if str(merged.get("tool_url") or "").strip().rstrip("/") in _STALE_ADS_TOOL_URLS:
                    merged["tool_url"] = _DEFAULT_ADS_FB_BOARD["tool_url"]
                return JSONResponse({"board": merged, "updated_at": row["updated_at"]})
        except Exception:
            pass
    return JSONResponse({"board": dict(_DEFAULT_ADS_FB_BOARD), "updated_at": ""})


async def api_operation_ads_board_save(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        board = body.get("board") if isinstance(body.get("board"), dict) else body
        clean = {
            "tool_url": str(board.get("tool_url") or _DEFAULT_ADS_FB_BOARD["tool_url"]).strip(),
            "columns": list(board.get("columns") or _DEFAULT_ADS_FB_BOARD["columns"]),
            "rows": list(board.get("rows") or []),
        }
        now = hub._now()
        with hub.get_db() as db:
            db.execute(
                "INSERT INTO remote_kv_config(key, value_json, updated_at) VALUES('ads_fb_board', ?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                (json.dumps(clean, ensure_ascii=False), now),
            )
        await broadcast_event("operation_updated", {"ads_board_updated": True})
        return JSONResponse({"ok": True, "board": clean, "updated_at": now})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# Phase 1B: 60s Auto-Scheduler Loop, 1-Click Publish/Reply & Live Notification APIs
# ---------------------------------------------------------------------------

async def _await_ext_command_completion(cmd_id: str, wait_seconds: float = 32.0, timeout_reason: str = "") -> dict[str, Any]:
    steps = max(1, int(round(wait_seconds / 0.35)))
    for _ in range(steps):
        await asyncio.sleep(0.35)
        cur = hub.get_ext_command(cmd_id)
        if cur and cur.get("status") in ("done", "error", "timeout"):
            return cur
    hub.expire_ext_command_if_pending(
        cmd_id,
        reason=timeout_reason or f"Quá thời gian chờ Chrome Extension phản hồi ({int(wait_seconds)}s).",
    )
    return hub.get_ext_command(cmd_id) or {"id": cmd_id, "status": "timeout"}


async def _execute_scheduled_or_instant_post(
    post: dict[str, Any],
    engine: str,
    device_id: str,
    actor_name: str = "Auto-Scheduler",
    wait_seconds: float = 35.0,
) -> dict[str, Any]:
    pid = post["id"]
    ref = post.get("ref_code") or pid
    plat = (post.get("platform") or "threads").upper()
    title_disp = (post.get("title") or (post.get("caption") or "")[:70] or ref).strip()

    if engine == "graph_api":
        try:
            pub = await asyncio.to_thread(hub.publish_facebook_via_graph_api, pid, False)
            with hub.get_db() as db:
                hub.touch_account_quota_usage_on_conn(db, post["profile_id"], post["platform"], post.get("channel_id", ""), "", "post")
            hub.create_hub_notification(
                category="auto_post_ok",
                severity="success",
                title=f"✅ Đã tự đăng thành công #{ref} ({plat} Graph API)",
                body=title_disp,
                profile_id=post["profile_id"],
                link_url=pub.get("post_url", ""),
                meta={"post_id": pid, "ref_code": ref, "platform": post["platform"]},
            )
            await broadcast_event("posts_updated", pub.get("post") or {"id": pid})
            return {"ok": True, "submitted": True, "engine": "graph_api", "post_id": pid, "post": pub.get("post")}
        except Exception as exc:
            err_str = str(exc)
            is_tok_dead = hub.is_meta_token_auth_error(err_str)
            if is_tok_dead:
                hub.mark_channel_token_health(post["profile_id"], post.get("channel_id", ""), "expired", err_str)
            hub.update_post(pid, {"auto_publish_error": err_str[:300]})
            hub.create_hub_notification(
                category="token_expired" if is_tok_dead else "auto_post_fail",
                severity="critical" if is_tok_dead else "error",
                title=(
                    f"🔑 Token Fanpage hết hạn/mất quyền (#{ref})"
                    if is_tok_dead
                    else f"❌ Lỗi tự đăng bài #{ref} ({plat} Graph API)"
                ),
                body=f"{title_disp} — {err_str[:180]}",
                profile_id=post["profile_id"],
                meta={"post_id": pid, "ref_code": ref, "channel_id": post.get("channel_id", ""), "error": err_str[:200]},
            )
            await broadcast_event("posts_updated", {"id": pid, "error": err_str, "token_expired": is_tok_dead})
            return {"ok": False, "submitted": False, "engine": "graph_api", "post_id": pid, "error": err_str}

    # Chrome Extension auto-submit path:
    # NOTE: Pass post_id WITHOUT pre-filling caption/media_files so background.js resolves full remoteUrl + local_eagle_url!
    cmd = hub.enqueue_ext_command(
        action="inject_post",
        payload={
            "post_id": pid,
            "platform": post["platform"],
            "channel_id": post.get("channel_id", ""),
            "auto_submit": True,
            "source": actor_name,
        },
        device_id=device_id,
        profile_id=post["profile_id"],
        created_by=actor_name,
    )
    finished = await _await_ext_command_completion(
        cmd["id"],
        wait_seconds=wait_seconds,
        timeout_reason=f"Chrome Extension ({device_id}) không phản hồi xác nhận submitted sau {int(wait_seconds)}s.",
    )
    res_obj = finished.get("result") if isinstance(finished.get("result"), dict) else {}
    submitted_ok = (finished.get("status") == "done") and bool(res_obj.get("submitted") is True)
    updated_post = hub.get_post(pid)
    await broadcast_event("posts_updated", updated_post)
    return {
        "ok": submitted_ok,
        "submitted": submitted_ok,
        "engine": "chrome_extension",
        "device_id": device_id,
        "command_id": cmd["id"],
        "command_status": finished.get("status"),
        "error": "" if submitted_ok else (updated_post.get("auto_publish_error") or finished.get("error") or "submitted=False"),
        "post": updated_post,
    }


async def _execute_drip_queued_reply(entry: dict[str, Any], wait_seconds: float = 26.0) -> dict[str, Any]:
    item = entry["item"]
    dev_id = entry["device_id"]
    cid = entry.get("channel_id") or ""
    ch_handle = entry.get("channel_handle") or ""
    cmd = hub.enqueue_ext_command(
        action="reply_comment",
        payload={
            "url": item["post_url"],
            "match_text": "",
            "reply_text": item["drafted_reply"],
            "auto_submit": True,
            "hot_thread_id": item["id"],
            "channel_id": cid,
            "channel_handle": ch_handle,
        },
        device_id=dev_id,
        profile_id=item.get("profile_id") or "",
        created_by="drip_scheduler",
    )
    finished = await _await_ext_command_completion(
        cmd["id"],
        wait_seconds=wait_seconds,
        timeout_reason=f"Chrome Extension ({dev_id}) chưa xác nhận reply Drip Queue sau {int(wait_seconds)}s.",
    )
    res_obj = finished.get("result") if isinstance(finished.get("result"), dict) else {}
    rep_ok = (finished.get("status") == "done") and bool(res_obj.get("submitted") is True or res_obj.get("ok") is True)
    await broadcast_event("hot_threads_updated", {"id": item["id"], "status": "replied" if rep_ok else "batch_ready"})
    return {"id": item["id"], "submitted": rep_ok, "device_id": dev_id, "command_id": cmd["id"]}


async def run_auto_scheduler_tick(wait_seconds: float = 35.0, lookback_days: int | None = None) -> dict[str, Any]:
    async with _AUTO_SCHEDULER_LOCK:
        _SCHEDULER_RUNTIME["last_tick_at"] = hub._now()
        _SCHEDULER_RUNTIME["ticks_count"] = int(_SCHEDULER_RUNTIME.get("ticks_count", 0)) + 1

        # 1. Auto-publish due Wall Posts (`status='approved'`) with decoupled Graph API (parallel) vs Chrome Extension lane
        scan = await asyncio.to_thread(hub.claim_due_scheduled_posts, 3, lookback_days, 2, 20)
        claimed_all = scan.get("claimed") or []
        graph_items = [it for it in claimed_all if it.get("engine") == "graph_api"]
        ext_items = [it for it in claimed_all if it.get("engine") != "graph_api"]
        results: list[dict[str, Any]] = []

        if graph_items:
            sem = asyncio.Semaphore(5)

            async def _run_graph_item(item: dict[str, Any]) -> dict[str, Any]:
                async with sem:
                    return await _execute_scheduled_or_instant_post(
                        post=item["post"],
                        engine="graph_api",
                        device_id=item["device_id"],
                        actor_name="auto_scheduler",
                        wait_seconds=wait_seconds,
                    )

            g_outs = await asyncio.gather(*(_run_graph_item(it) for it in graph_items))
            results.extend(g_outs)

        for item in ext_items:
            out = await _execute_scheduled_or_instant_post(
                post=item["post"],
                engine=item["engine"],
                device_id=item["device_id"],
                actor_name="auto_scheduler",
                wait_seconds=wait_seconds,
            )
            results.append(out)

        for out in results:
            if out.get("submitted"):
                _SCHEDULER_RUNTIME["published_count"] = int(_SCHEDULER_RUNTIME.get("published_count", 0)) + 1
            else:
                _SCHEDULER_RUNTIME["failed_count"] = int(_SCHEDULER_RUNTIME.get("failed_count", 0)) + 1

        # 2. Auto-drip approved Hot Thread replies (`status='drip_queued'`, spaced 3-5 min apart per account)
        drip_scan = await asyncio.to_thread(hub.claim_due_drip_replies, 2)
        drip_results: list[dict[str, Any]] = []
        for d_entry in drip_scan.get("claimed") or []:
            d_out = await _execute_drip_queued_reply(d_entry, wait_seconds=min(wait_seconds, 26.0))
            drip_results.append(d_out)

        # 3. Proactive Auto-Patrol Radar & Own-Post View/Like/Reply Tracker (every ~30 min on online Chrome devices)
        try:
            patrol_scan = await asyncio.to_thread(hub.plan_due_threads_patrol_jobs, False)
        except Exception as p_exc:
            patrol_scan = {"ok": False, "error": str(p_exc), "queued": []}

        # 4. Deliver due/scheduled Facebook First Comments every tick (60s), check Inbox 10-min SLA every 5 ticks (~5m),
        #    sync Reels+Posts comments every 15 ticks (~15m), and sync Insights + Token Health every ~6h (360 ticks)
        fb_fc_out: dict[str, Any] = {}
        try:
            fb_fc_out = await asyncio.to_thread(hub.process_due_facebook_first_comments)
            if fb_fc_out.get("delivered", 0) > 0:
                await broadcast_event("posts_updated", fb_fc_out)
        except Exception:
            pass

        fb_cmt_sync: dict[str, Any] = {"skipped": True}
        fb_sla_sync: dict[str, Any] = {"skipped": True}
        tick_n = int(_SCHEDULER_RUNTIME.get("ticks_count", 0))
        if tick_n == 2 or tick_n % 5 == 2:
            try:
                await asyncio.to_thread(hub.check_facebook_inbox_sla_via_graph_api, "", 10, 24)
                fb_conv_sync = await asyncio.to_thread(fb_inbox.sync_facebook_conversations_via_graph_api, "", "", 20)
                fb_sla_sync = fb_conv_sync.get("sla_snapshot") or {}
                await broadcast_event("fb_inbox_sla_updated", fb_sla_sync)
            except Exception as sla_exc:
                fb_sla_sync = {"ok": False, "error": str(sla_exc)}
        if tick_n % 15 == 1:
            try:
                fb_cmt_sync = await asyncio.to_thread(hub.sync_facebook_comments_via_graph_api, "")
                if fb_cmt_sync.get("new_comments", 0) > 0:
                    await broadcast_event("fb_comments_updated", fb_cmt_sync)
            except Exception as fc_exc:
                fb_cmt_sync = {"ok": False, "error": str(fc_exc)}
        if tick_n == 1 or tick_n % 5 == 0:
            try:
                web_rt = await asyncio.to_thread(hub.sync_all_web_catalogs_realtime)
                if web_rt.get("changed"):
                    await broadcast_event("operation_updated", web_rt)
            except Exception:
                pass
        if tick_n == 3 or tick_n % 360 == 3:
            try:
                await asyncio.to_thread(hub.inspect_facebook_tokens_health, "")
                await asyncio.to_thread(hub.sync_facebook_insights_via_graph_api, "")
            except Exception:
                pass

        # 5. Hourly housekeeping check: daily DB backup + prune stale read notifications & >48h unpicked hot threads
        if int(_SCHEDULER_RUNTIME.get("ticks_count", 0)) % 60 == 2:
            try:
                await asyncio.to_thread(hub.run_daily_housekeeping)
            except Exception:
                pass

        summary = {
            "tick_at": _SCHEDULER_RUNTIME["last_tick_at"],
            "now_slot": scan.get("now_slot", ""),
            "claimed_count": len(scan.get("claimed") or []),
            "skipped": scan.get("skipped") or [],
            "results": results,
            "drip_claimed_count": len(drip_scan.get("claimed") or []),
            "drip_results": drip_results,
            "patrol_queued_count": len(patrol_scan.get("queued") or []),
            "patrol_queued": patrol_scan.get("queued") or [],
            "fb_first_comments": fb_fc_out,
            "fb_inbox_sla": fb_sla_sync,
            "fb_comments_sync": fb_cmt_sync,
        }
        _SCHEDULER_RUNTIME["last_summary"] = summary
        return summary


async def _auto_scheduler_loop() -> None:
    _SCHEDULER_RUNTIME["running"] = True
    try:
        await asyncio.sleep(4.0)
        while True:
            try:
                await run_auto_scheduler_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _SCHEDULER_RUNTIME["last_error"] = str(exc)
            await asyncio.sleep(AUTO_SCHEDULER_INTERVAL_SEC)
    except asyncio.CancelledError:
        pass
    finally:
        _SCHEDULER_RUNTIME["running"] = False


async def api_ext_summary(request):
    user, err = _require_user(request)
    if err:
        return err
    did = request.query_params.get("device_id", "").strip()
    pid = request.query_params.get("profile_id", "").strip()
    if pid and not auth.can_access_profile(user, pid):
        pid = ""
    return JSONResponse(hub.get_extension_live_summary(device_id=did, profile_id=pid))


async def api_fb_comments_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    status = request.query_params.get("status", "").strip()
    limit = int(request.query_params.get("limit", "60") or 60)
    if pid and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem hộp thư Facebook của Dự án này."}, status_code=403)
    items = hub.list_social_comments(profile_id=pid, platform_name="fb", status=status, limit=limit)
    if not auth.can_manage_users(user):
        items = [it for it in items if auth.can_access_profile(user, it["profile_id"])]
    pending_cnt = sum(1 for it in items if it["status"] in ("new", "ai_drafted"))
    return JSONResponse({"pending_count": pending_cnt, "comments": items})


async def api_fb_comments_sync(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền đồng bộ comment của Dự án này."}, status_code=403)
        res = await asyncio.to_thread(hub.sync_facebook_comments_via_graph_api, pid)
        if res.get("new_comments", 0) > 0:
            await broadcast_event("fb_comments_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_comment_reply(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        cid = request.path_params["cid"]
        body = await request.json()
        with hub.get_db() as db:
            row = db.execute("SELECT profile_id FROM social_comments_inbox WHERE id=?", (cid,)).fetchone()
        if not row:
            return JSONResponse({"error": "Không tìm thấy comment."}, status_code=404)
        if not auth.can_access_profile(user, row["profile_id"]):
            return JSONResponse({"error": "Không có quyền trả lời comment Dự án này."}, status_code=403)
        res = await asyncio.to_thread(
            hub.draft_or_send_comment_reply,
            comment_id=cid,
            reply_text=str(body.get("reply_text") or ""),
            action=str(body.get("action") or "send"),
            actor=user["username"],
        )
        await broadcast_event("fb_comments_updated", res.get("comment") or {"id": cid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_reconcile_posts(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if pid and pid != "all" and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền đồng bộ bài của Dự án này."}, status_code=403)
        if bool(body.get("refresh_insights")):
            await asyncio.to_thread(hub.sync_facebook_insights_via_graph_api, pid)
        res = await asyncio.to_thread(
            hub.reconcile_facebook_published_posts_to_hub,
            profile_id=pid,
            import_external=bool(body.get("import_external", True)),
            lookback_days=int(body.get("lookback_days") or 45),
        )
        await broadcast_event("posts_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_promote_post_ads(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        existing = hub.get_post(post_id)
        if not auth.can_access_profile(user, existing["profile_id"]):
            return JSONResponse({"error": "Không có quyền thao tác bài của Dự án này."}, status_code=403)
        body = await request.json() if await request.body() else {}
        res = await asyncio.to_thread(
            hub.promote_fb_post_to_ads_handoff,
            post_id=post_id,
            budget_hint=str(body.get("budget") or "200.000đ/ngày"),
            objective_hint=str(body.get("objective") or ""),
            actor=user.get("display_name") or user.get("username") or "human",
        )
        hub.log_activity(user["display_name"], "promote_fb_ads", "post", post_id, f"Đẩy bài #{existing.get('ref_code') or post_id} sang hàng đợi chạy Ads Facebook", user_id=user["id"])
        await broadcast_event("posts_updated", res.get("post") or {"id": post_id})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_inbox_sla_check(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        sla_min = int(body.get("sla_minutes") or 10)
        await asyncio.to_thread(hub.check_facebook_inbox_sla_via_graph_api, pid, sla_min, 24)
        sync_out = await asyncio.to_thread(fb_inbox.sync_facebook_conversations_via_graph_api, pid, "", 22)
        res = sync_out.get("sla_snapshot") or hub.get_cached_facebook_inbox_sla(pid)
        await broadcast_event("fb_inbox_sla_updated", res)
        await broadcast_event("fb_messenger_updated", {"profile_id": pid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def _allowed_fb_channel_set_for_user(user: dict[str, Any], profile_id: str) -> set[str] | None:
    if user.get("role") in ("admin", "manager"):
        return None
    ch_allowed = user.get("allowed_channels") or []
    if not ch_allowed or "*" in ch_allowed:
        return None
    prof = hub.get_profile(profile_id)
    allowed_raw = set(ch_allowed)
    return {
        str(c["id"])
        for c in (prof.get("channels") or [])
        if c.get("platform") == "fb" and c.get("active", True) and c.get("id") in allowed_raw
    }


async def api_fb_inbox_conversations_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = str(request.query_params.get("profile_id") or "").strip()
    cid = str(request.query_params.get("channel_id") or "").strip()
    f_mode = str(request.query_params.get("filter") or "all").strip()
    q = str(request.query_params.get("q") or "").strip()
    lim = int(request.query_params.get("limit") or 100)
    if not pid or not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem hộp thư Messenger của Dự án này."}, status_code=403)
    if cid and not auth.can_access_channel(user, pid, cid, require_channel=True):
        return JSONResponse({"error": "Không có quyền xem hộp thư Fanpage này."}, status_code=403)
    try:
        allowed_set = _allowed_fb_channel_set_for_user(user, pid)
        res = await asyncio.to_thread(
            fb_inbox.list_facebook_conversations,
            profile_id=pid,
            channel_id=cid,
            filter_mode=f_mode,
            search=q,
            allowed_channel_ids=allowed_set,
            limit=lim,
            auto_sync_if_empty=True,
        )
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_inbox_conversations_sync(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        cid = str(body.get("channel_id") or "").strip()
        if not pid or not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền đồng bộ hộp thư của Dự án này."}, status_code=403)
        if cid and not auth.can_access_channel(user, pid, cid, require_channel=True):
            return JSONResponse({"error": "Không có quyền đồng bộ Fanpage này."}, status_code=403)
        res = await asyncio.to_thread(fb_inbox.sync_facebook_conversations_via_graph_api, pid, cid, 25)
        if res.get("sla_snapshot"):
            await broadcast_event("fb_inbox_sla_updated", res["sla_snapshot"])
        await broadcast_event("fb_messenger_updated", {"profile_id": pid, "channel_id": cid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_inbox_conversation_detail(request):
    user, err = _require_user(request)
    if err:
        return err
    conv_id = str(request.path_params.get("conv_id") or "").strip()
    refresh_live = str(request.query_params.get("refresh", "1")).strip() != "0"
    try:
        pre = await asyncio.to_thread(fb_inbox.get_facebook_conversation_detail, conv_id, False)
        conv_pre = pre["conversation"]
        if not auth.can_access_channel(user, conv_pre["profile_id"], conv_pre["channel_id"], require_channel=True):
            return JSONResponse({"error": "Không có quyền xem hội thoại của Fanpage này."}, status_code=403)
        res = await asyncio.to_thread(fb_inbox.get_facebook_conversation_detail, conv_id, refresh_live) if refresh_live else pre
        return JSONResponse(res)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_inbox_conversation_ai_draft(request):
    user, err = _require_user(request)
    if err:
        return err
    conv_id = str(request.path_params.get("conv_id") or "").strip()
    try:
        pre = await asyncio.to_thread(fb_inbox.get_facebook_conversation_detail, conv_id, False)
        conv_pre = pre["conversation"]
        if not auth.can_access_channel(user, conv_pre["profile_id"], conv_pre["channel_id"], require_channel=True):
            return JSONResponse({"error": "Không có quyền thao tác hội thoại của Fanpage này."}, status_code=403)
        body = await request.json() if await request.body() else {}
        hint = str(body.get("hint") or "").strip()
        res = await asyncio.to_thread(fb_inbox.generate_ai_messenger_reply, conv_id, hint)
        return JSONResponse(res)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_inbox_conversation_send(request):
    user, err = _require_user(request)
    if err:
        return err
    conv_id = str(request.path_params.get("conv_id") or "").strip()
    try:
        pre = await asyncio.to_thread(fb_inbox.get_facebook_conversation_detail, conv_id, False)
        conv_pre = pre["conversation"]
        if not auth.can_access_channel(user, conv_pre["profile_id"], conv_pre["channel_id"], require_channel=True):
            return JSONResponse({"error": "Không có quyền gửi tin nhắn từ Fanpage này."}, status_code=403)
        body = await request.json()
        if body.get("draft_only"):
            res = await asyncio.to_thread(fb_inbox.save_messenger_draft, conv_id, str(body.get("message_text") or ""))
            return JSONResponse(res)
        base_url = _resolve_public_base_url(request)
        img_item = body.get("image_media") if isinstance(body.get("image_media"), dict) else None
        res = await asyncio.to_thread(
            fb_inbox.send_facebook_messenger_reply,
            conversation_id=conv_id,
            message_text=str(body.get("message_text") or ""),
            image_media_item=img_item,
            public_base_url=base_url,
            actor=user.get("username") or "human",
        )
        hub.log_activity(
            user["display_name"],
            "fb_messenger_reply",
            "inbox",
            conv_id,
            f"Trả lời Messenger khách '{conv_pre.get('customer_name')}' trên {conv_pre.get('channel_name')}",
            user_id=user["id"],
        )
        if res.get("sla_snapshot"):
            await broadcast_event("fb_inbox_sla_updated", res["sla_snapshot"])
        await broadcast_event("fb_messenger_updated", {"conversation_id": conv_id, "profile_id": conv_pre["profile_id"]})
        return JSONResponse(res)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_inbox_conversation_resolve(request):
    user, err = _require_user(request)
    if err:
        return err
    conv_id = str(request.path_params.get("conv_id") or "").strip()
    try:
        pre = await asyncio.to_thread(fb_inbox.get_facebook_conversation_detail, conv_id, False)
        conv_pre = pre["conversation"]
        if not auth.can_access_channel(user, conv_pre["profile_id"], conv_pre["channel_id"], require_channel=True):
            return JSONResponse({"error": "Không có quyền thao tác hội thoại của Fanpage này."}, status_code=403)
        body = await request.json() if await request.body() else {}
        resolved_flag = bool(body.get("resolved", True))
        res = await asyncio.to_thread(fb_inbox.mark_facebook_conversation_resolved, conv_id, resolved_flag)
        if res.get("sla_snapshot"):
            await broadcast_event("fb_inbox_sla_updated", res["sla_snapshot"])
        await broadcast_event("fb_messenger_updated", {"conversation_id": conv_id, "profile_id": conv_pre["profile_id"]})
        return JSONResponse(res)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_tokens_inspect(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        res = await asyncio.to_thread(hub.inspect_facebook_tokens_health, pid)
        await broadcast_event("profiles_updated", res)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_post_stage_media(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        res = await asyncio.to_thread(hub.stage_post_eagle_media_to_server, post_id)
        if res.get("staged_local", 0) > 0:
            await broadcast_event("posts_updated", {"id": post_id})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_patrol_now(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        did = str(body.get("device_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền kích hoạt tuần tra cho Dự án này."}, status_code=403)
        res = await asyncio.to_thread(hub.plan_due_threads_patrol_jobs, True, pid, did)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_notifications_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    unread_only = request.query_params.get("unread_only", "0") in ("1", "true", "yes")
    limit = int(request.query_params.get("limit", 40) or 40)
    if pid and pid.lower() != "all" and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền xem thông báo của Dự án này."}, status_code=403)
    allowed = None if auth.can_manage_users(user) else {p["id"] for p in hub.list_profiles() if auth.can_access_profile(user, p["id"])}
    res = hub.list_hub_notifications(profile_id=pid, unread_only=unread_only, limit=limit, allowed_profile_ids=allowed)
    return JSONResponse(res)


async def api_notifications_mark_read(request):
    user, err = _require_user(request)
    if err:
        return err
    body = await request.json() if await request.body() else {}
    nid = str(body.get("id") or body.get("notif_id") or "").strip()
    pid = str(body.get("profile_id") or "").strip()
    if pid and pid.lower() != "all" and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền cập nhật thông báo của Dự án này."}, status_code=403)
    res = hub.mark_hub_notifications_read(notif_id=nid, profile_id=pid)
    return JSONResponse(res)


async def api_quotas_list(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    items = hub.list_account_quotas(profile_id=pid)
    if not auth.can_manage_users(user):
        items = [q for q in items if not q.get("profile_id") or auth.can_access_profile(user, q["profile_id"])]
    return JSONResponse({"ok": True, "quotas": items, "scheduler": dict(_SCHEDULER_RUNTIME)})


async def api_quotas_upsert(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        akey = str(body.get("account_key") or "").strip()
        pid = str(body.get("profile_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền chỉnh quota của Dự án này."}, status_code=403)
        res = hub.upsert_account_quota(akey, body)
        hub.log_activity(user["display_name"], "upsert_quota", "account_quota", akey, f"Quota max_posts={res['max_posts_day']} max_replies={res['max_replies_day']} gap={res['min_reply_gap_min']}m", user_id=user["id"])
        await broadcast_event("quotas_updated", res)
        return JSONResponse({"ok": True, "quota": res})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_scheduler_status(request):
    user, err = _require_user(request)
    if err:
        return err
    return JSONResponse({"ok": True, "scheduler": dict(_SCHEDULER_RUNTIME)})


async def api_scheduler_run_now(request):
    user, err = _require_user(request)
    if err:
        return err
    body = await request.json() if await request.body() else {}
    wait_sec = float(body.get("wait_seconds") or 28.0)
    lb_days = int(body["lookback_days"]) if "lookback_days" in body and body["lookback_days"] is not None else None
    summary = await run_auto_scheduler_tick(wait_seconds=min(max(wait_sec, 1.0), 60.0), lookback_days=lb_days)
    return JSONResponse({"ok": True, "summary": summary, "scheduler": dict(_SCHEDULER_RUNTIME)})


async def api_post_publish_now(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        post_id = request.path_params["post_id"]
        body = await request.json() if await request.body() else {}
        post = hub.get_post(post_id)
        if not auth.can_access_profile(user, post["profile_id"]):
            return JSONResponse({"error": "Bạn không có quyền đăng bài của Dự án này."}, status_code=403)

        prof = hub.get_profile(post["profile_id"])
        all_devs = hub.list_device_bindings()
        _, _, raw_chs = hub._get_raw_profile_channels(post["profile_id"])
        ch_raw = next((c for c in raw_chs if c.get("id") == post.get("channel_id")), None)
        has_fb_api = bool(
            post["platform"] == "fb"
            and ch_raw
            and str(ch_raw.get("access_token") or "").strip()
            and hub._extract_fb_page_id_from_channel(ch_raw)
            and body.get("force_mode") != "extension"
        )
        target_dev, chk_dev = hub.resolve_owning_device_for_channel(post, all_devs, prof)
        if chk_dev and not has_fb_api:
            msg = f"🚨 Thiết bị '{chk_dev.get('machine_label') or chk_dev['device_id']}' đang dính CHECKPOINT — Hệ thống tự ngắt đăng bài để bảo vệ tài khoản!"
            return JSONResponse({"error": msg, "checkpoint_blocked": True}, status_code=423)

        eff_dev_id = str(body.get("device_id") or "").strip() or (target_dev["device_id"] if target_dev else "")
        if not has_fb_api and not eff_dev_id:
            return JSONResponse(
                {"error": "Hiện không có Chrome Profile nào sở hữu kênh này đang Online để bấm Đăng ngay. Hãy mở Chrome gắn Extension của kênh trước."},
                status_code=409,
            )

        ok_q, q_reason, _ = hub.check_account_quota_and_health(
            profile_id=post["profile_id"],
            platform_name=post["platform"],
            channel_id=post.get("channel_id", ""),
            device_id="" if has_fb_api else eff_dev_id,
            action_kind="post",
            enforce_enabled=False,
            ignore_device_checkpoint=has_fb_api,
        )
        if not ok_q:
            return JSONResponse({"error": q_reason, "quota_blocked": True}, status_code=429)

        wait_sec = min(max(float(body.get("wait_seconds") or 28.0), 1.0), 60.0)
        res = await _execute_scheduled_or_instant_post(
            post=post,
            engine="graph_api" if has_fb_api else "chrome_extension",
            device_id=eff_dev_id,
            actor_name=user["username"],
            wait_seconds=wait_sec,
        )
        hub.log_activity(
            user["display_name"],
            "publish_now_ok" if res.get("submitted") else "publish_now_fail",
            "post",
            post["id"],
            f"Đăng ngay #{post.get('ref_code') or post['id']} ({'OK' if res.get('submitted') else res.get('error','')[:90]})",
            user_id=user["id"],
        )
        return JSONResponse(res, status_code=200 if res.get("submitted") else 502)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_hot_feed_send_reply(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        hid = request.path_params["hid"]
        body = await request.json() if await request.body() else {}
        listed = hub.list_hot_threads(status="all", limit=200)
        hot_item = next((it for it in listed["items"] if it["id"] == hid or it.get("post_url") == hid), None)
        if not hot_item:
            return JSONResponse({"error": f"Không tìm thấy Hot Thread '{hid}'."}, status_code=404)
        eff_pid = str(body.get("profile_id") or hot_item.get("profile_id") or "").strip()
        if eff_pid and not auth.can_access_profile(user, eff_pid):
            return JSONResponse({"error": "Không có quyền phản hồi trên Dự án này."}, status_code=403)

        clean_reply = str(body.get("reply_text") or body.get("drafted_reply") or hot_item.get("drafted_reply") or "").strip()
        if not clean_reply:
            return JSONResponse({"error": "Nội dung reply không được để trống."}, status_code=400)

        saved = hub.save_hot_thread_reply(hot_id=hot_item["id"], drafted_reply=clean_reply, status="drafted")["item"]

        all_devs = hub.list_device_bindings()
        eff_cid = ""
        target_dev = None
        chk_dev = None
        if eff_pid:
            prof = hub.get_profile(eff_pid)
            th_chs = [c for c in (prof.get("channels") or []) if c.get("platform") == "threads" and c.get("active", True)]
            ch_h = (hot_item.get("channel_handle") or "").strip().lower().lstrip("@")
            matched_ch = next((c for c in th_chs if ch_h and ch_h in str(c.get("name") or "").lower()), None) or (th_chs[0] if th_chs else None)
            if matched_ch:
                eff_cid = matched_ch.get("id", "")
            pseudo_post = {"profile_id": eff_pid, "platform": "threads", "channel_id": eff_cid}
            target_dev, chk_dev = hub.resolve_owning_device_for_channel(pseudo_post, all_devs, prof)
        if not target_dev and not chk_dev:
            # Fallback to any online Threads device not in checkpoint
            chk_any = next((d for d in all_devs if d.get("auth_state") == "checkpoint" and ("threads" in (d.get("accounts") or {}) or d.get("active_platform") == "threads")), None)
            if chk_any:
                chk_dev = chk_any
            else:
                target_dev = next(
                    (
                        d for d in all_devs
                        if d.get("is_online")
                        and (
                            "threads" in (d.get("accounts") or {})
                            or any(c.get("platform") == "threads" for c in (d.get("channels") or []))
                            or d.get("active_platform") == "threads"
                        )
                    ),
                    None,
                ) or next((d for d in all_devs if d.get("is_online")), None)

        if chk_dev:
            return JSONResponse(
                {"error": f"🚨 Thiết bị '{chk_dev.get('machine_label') or chk_dev['device_id']}' đang dính CHECKPOINT — Đã ngắt bắn reply để bảo vệ nick!", "checkpoint_blocked": True},
                status_code=423,
            )

        target_dev_id = str(body.get("device_id") or "").strip() or (target_dev["device_id"] if target_dev else "")
        if not target_dev_id:
            return JSONResponse(
                {"error": "Đã lưu bản nháp reply, nhưng hiện chưa có Chrome Profile Threads nào đang Online để bắn 1-click.", "item": saved},
                status_code=409,
            )

        ok_q, q_reason, _ = hub.check_account_quota_and_health(
            profile_id=eff_pid or (target_dev.get("profile_id") if target_dev else ""),
            platform_name="threads",
            channel_id=eff_cid,
            device_id=target_dev_id,
            action_kind="reply",
            enforce_enabled=False,
        )
        if not ok_q:
            return JSONResponse({"error": q_reason, "quota_blocked": True, "item": saved}, status_code=429)

        cmd = hub.enqueue_ext_command(
            action="reply_comment",
            payload={
                "url": hot_item["post_url"],
                "match_text": "",
                "reply_text": clean_reply,
                "auto_submit": True,
                "hot_thread_id": hot_item["id"],
                "channel_id": eff_cid,
            },
            device_id=target_dev_id,
            profile_id=eff_pid,
            created_by=user["username"],
        )
        wait_sec = min(max(float(body.get("wait_seconds") or 24.0), 0.5), 55.0)
        finished = await _await_ext_command_completion(
            cmd["id"],
            wait_seconds=wait_sec,
            timeout_reason=f"Chrome Extension ({target_dev_id}) chưa phản hồi xác nhận reply Hot Thread sau {int(wait_sec)}s.",
        )
        res_obj = finished.get("result") if isinstance(finished.get("result"), dict) else {}
        rep_ok = (finished.get("status") == "done") and bool(res_obj.get("submitted") is True or res_obj.get("ok") is True)
        refreshed = next((it for it in hub.list_hot_threads(status="all", limit=200)["items"] if it["id"] == hot_item["id"]), saved)
        hub.log_activity(
            user["display_name"],
            "hot_thread_reply_ok" if rep_ok else "hot_thread_reply_queued",
            "hot_thread",
            hot_item["id"],
            f"Reply Hot Thread {hot_item.get('author_handle','')}: {clean_reply[:80]}",
            user_id=user["id"],
        )
        await broadcast_event("hot_threads_updated", refreshed)
        return JSONResponse(
            {
                "ok": rep_ok,
                "submitted": rep_ok,
                "device_id": target_dev_id,
                "command_id": cmd["id"],
                "command_status": finished.get("status"),
                "error": "" if rep_ok else (finished.get("error") or str(res_obj.get("error") or "Extension chưa xác nhận đóng hộp thoại Reply.")),
                "item": refreshed,
            }
        )
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_workspace_get(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    cid = request.query_params.get("channel_id", "").strip()
    date_str = request.query_params.get("date", "").strip()
    if not pid:
        profs = [p for p in hub.list_profiles() if auth.can_access_profile(user, p["id"])]
        if not profs:
            return JSONResponse({"error": "Chưa có Dự án Content nào."}, status_code=404)
        pid = profs[0]["id"]
    if not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền truy cập Dự án này."}, status_code=403)
    try:
        res = await asyncio.to_thread(hub.get_threads_workspace_data, pid, cid, date_str)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_curate_batch(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền thao tác trên Dự án này."}, status_code=403)
        cid = str(body.get("channel_id") or "").strip()
        if cid == "all":
            cid = ""
        batch_size = int(body.get("batch_size") or 4)
        force_redraft = bool(body.get("force_redraft", False))
        notify = bool(body.get("notify", True))
        res = await asyncio.to_thread(hub.curate_threads_reply_batch, pid, cid, batch_size, force_redraft, notify)
        await broadcast_event("hot_threads_updated", {"profile_id": pid, "batch_count": res["batch_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_batch_approve(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = str(body.get("profile_id") or "").strip()
        if not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền duyệt reply của Dự án này."}, status_code=403)
        cid = str(body.get("channel_id") or "").strip()
        if cid == "all":
            cid = ""
        items = body.get("items") if isinstance(body.get("items"), list) else []
        gap_min = int(body.get("gap_minutes") or 0)
        res = await asyncio.to_thread(
            hub.approve_threads_batch_to_drip_queue,
            items=items,
            profile_id=pid,
            channel_id=cid,
            gap_minutes=gap_min,
            actor=user["display_name"],
        )
        await broadcast_event("hot_threads_updated", {"profile_id": pid, "drip_queued": res["queued_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_batch_swap(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = str(body.get("profile_id") or "").strip()
        if pid and not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền thao tác trên Dự án này."}, status_code=403)
        hid = str(body.get("id") or body.get("hot_id") or "").strip()
        cid = str(body.get("channel_id") or "").strip()
        if cid == "all":
            cid = ""
        res = await asyncio.to_thread(hub.swap_out_batch_hot_thread, hid, pid, cid)
        await broadcast_event("hot_threads_updated", {"profile_id": pid, "swapped_out": hid})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_create_wall_slots(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        pid = str(body.get("profile_id") or "").strip()
        if not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền lên lịch cho Dự án này."}, status_code=403)
        cid = str(body.get("channel_id") or "").strip()
        if cid == "all":
            cid = ""
        date_str = str(body.get("date") or "").strip()
        slots = body.get("slots") if isinstance(body.get("slots"), list) else None
        res = hub.create_daily_threads_wall_slots(pid, cid, date_str, slots=slots, owner_agent=user["username"])
        await broadcast_event("posts_updated", {"profile_id": pid, "created_slots": res["created_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_threads_sanitize(request):
    user, err = _require_user(request)
    if err:
        return err
    body = await request.json() if await request.body() else {}
    pid = str(body.get("profile_id") or "").strip()
    if pid and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền thao tác trên Dự án này."}, status_code=403)
    res = await asyncio.to_thread(hub.sanitize_threads_polluted_data, pid)
    await broadcast_event("hot_threads_updated", res)
    await broadcast_event("threads_comments_updated", res)
    return JSONResponse(res)


async def api_fb_wall_slots(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("profile_id") or "").strip()
        if not auth.can_access_profile(user, pid):
            return JSONResponse({"error": "Không có quyền lên lịch cho Dự án này."}, status_code=403)
        cid = str(body.get("channel_id") or "").strip()
        date_str = str(body.get("date") or "").strip()
        slots = body.get("slots") if isinstance(body.get("slots"), list) else None
        res = await asyncio.to_thread(hub.create_daily_fb_slots, pid, cid, date_str, slots=slots, owner_agent=user["username"])
        await broadcast_event("posts_updated", {"profile_id": pid, "fb_created_slots": res["created_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_clone_pages(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json()
        post_id = str(body.get("post_id") or "").strip()
        src = hub.get_post(post_id)
        if not auth.can_access_channel(user, src["profile_id"], src.get("channel_id", ""), require_channel=True):
            return JSONResponse({"error": "Không có quyền nhân bản bài của Page / Dự án này."}, status_code=403)
        target_ids = body.get("target_channel_ids") if isinstance(body.get("target_channel_ids"), list) else None
        if user.get("role") not in ("admin", "manager") and (user.get("allowed_channels") or []) and "*" not in (user.get("allowed_channels") or []):
            allowed_ch_set = set(user.get("allowed_channels") or [])
            if target_ids is not None:
                target_ids = [str(cid) for cid in target_ids if str(cid) in allowed_ch_set]
            else:
                prof = hub.get_profile(src["profile_id"])
                target_ids = [c["id"] for c in (prof.get("channels") or []) if c.get("platform") == "fb" and c.get("id") in allowed_ch_set]
        res = await asyncio.to_thread(
            hub.clone_fb_post_to_pages,
            post_id=src["id"],
            target_channel_ids=target_ids,
            adapt_persona=bool(body.get("adapt_persona", True)),
            scheduled_date=str(body.get("scheduled_date") or ""),
            scheduled_time=str(body.get("scheduled_time") or ""),
            vary_media=bool(body.get("vary_media", True)),
            stagger_hours=int(body.get("stagger_hours") if body.get("stagger_hours") is not None else 4),
            variant_captions=body.get("variant_captions") if isinstance(body.get("variant_captions"), dict) else None,
        )
        hub.log_activity(user["display_name"], "fb_clone", "post", src["id"], f"Nhân bản sang {res['created_count']} Fanpage", user_id=user["id"])
        await broadcast_event("posts_updated", {"profile_id": src["profile_id"], "fb_cloned": res["created_count"]})
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_audit_post(request):
    user, err = _require_user(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        res = await asyncio.to_thread(
            hub.audit_fb_post_quality,
            caption=str(body.get("caption") or ""),
            first_comment=str(body.get("first_comment") or ""),
            media=body.get("media") if isinstance(body.get("media"), list) else None,
            has_token=bool(body.get("has_token", True)),
        )
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_fb_production_queue(request):
    user, err = _require_user(request)
    if err:
        return err
    pid = request.query_params.get("profile_id", "").strip()
    date_str = request.query_params.get("date", "").strip()
    limit = int(request.query_params.get("limit", 25) or 25)
    if pid and not auth.can_access_profile(user, pid):
        return JSONResponse({"error": "Không có quyền truy cập Dự án này."}, status_code=403)
    res = await asyncio.to_thread(hub.get_fb_production_queue, pid, date_str, limit)
    return JSONResponse(res)


async def api_threads_ai_config(request):
    user, err = _require_user(request)
    if err:
        return err
    if request.method == "GET":
        cfg = hub.get_gemini_ai_config()
        cfg.pop("_raw_key", None)
        return JSONResponse({"ok": True, "config": cfg})
    if not auth.can_manage_profiles(user):
        return JSONResponse({"error": "Chỉ Admin/Manager mới chỉnh được Gemini API Key."}, status_code=403)
    body = await request.json()
    saved = hub.save_gemini_ai_config(
        api_key=body.get("api_key") if "api_key" in body else None,
        model=str(body.get("model") or "gemini-2.5-flash"),
    )
    return JSONResponse({"ok": True, "config": saved})


async def api_local_stub(request):
    """Quietly answer Extension local-agent probe when running against Xeon server (:8896) so docker logs stay clean."""
    return JSONResponse({"ok": False, "found": False, "profiles": [], "local_agent": False})


def _build_ext_tool_api_bridge_script(prefix: str) -> str:
    """Client-side fetch/XHR/EventSource interceptor so embedded LAN apps route `/api/*` through `/ext-tool/{tool}/api/*`."""
    return (
        "<script>(function(){"
        f"var P='{prefix}';"
        "function rw(u){return (typeof u==='string'&&u.startsWith('/api/'))?(P+u):u;}"
        "var _f=window.fetch;"
        "if(_f)window.fetch=function(i,init){"
        "if(typeof i==='string')i=rw(i);"
        "else if(i&&typeof Request!=='undefined'&&i instanceof Request&&i.url){"
        "try{var p=new URL(i.url,location.origin);if(p.origin===location.origin&&p.pathname.startsWith('/api/'))i=new Request(P+p.pathname+p.search,i);}catch(_){}"
        "}"
        "return _f.call(this,i,init);};"
        "var _xo=XMLHttpRequest.prototype.open;"
        "XMLHttpRequest.prototype.open=function(m,u){arguments[1]=rw(u);return _xo.apply(this,arguments);};"
        "if(window.EventSource){var _ES=window.EventSource;window.EventSource=function(u,c){return new _ES(rw(u),c);};window.EventSource.prototype=_ES.prototype;}"
        "})();</script>"
    )


def _extract_proxy_forward_headers(request, req_ct: str) -> dict[str, str]:
    hdrs: dict[str, str] = {"Accept": request.headers.get("accept", "*/*")}
    if req_ct:
        hdrs["Content-Type"] = req_ct
    for h_name in ("cookie", "x-csrf-token", "authorization"):
        h_val = request.headers.get(h_name, "")
        if h_val:
            hdrs[h_name] = h_val
    return hdrs


async def api_proxy_keyword_tool(request):
    """Reverse proxy LAN Scraping Tool Keyword - Pro (shopeepc:8080) onto Hub origin so HTTPS iframe works cleanly."""
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Không có quyền truy cập Tool Từ khóa."}, status_code=403)

    subpath = str(request.path_params.get("subpath") or "").lstrip("/")
    qs = request.url.query
    suffix = f"/{subpath}" if subpath else "/"
    if qs:
        suffix = f"{suffix}?{qs}"

    method = request.method.upper()
    req_body = await request.body() if method in ("POST", "PUT", "PATCH") else None
    req_ct = request.headers.get("content-type", "")
    fwd_headers = _extract_proxy_forward_headers(request, req_ct)

    def _forward():
        import urllib.error
        import urllib.request

        bases = [
            os.environ.get("KEYWORD_TOOL_UPSTREAM", "").strip().rstrip("/"),
            "http://192.168.1.67:8080",
            "http://shopeepc:8080",
        ]
        last_err = None
        for base in [b for b in bases if b]:
            parsed_kw = urllib.parse.urlparse(base)
            kw_host = parsed_kw.hostname or ""
            kw_port = parsed_kw.port or (443 if parsed_kw.scheme == "https" else 80)
            if kw_host:
                try:
                    with socket.create_connection((kw_host, kw_port), timeout=1.2):
                        pass
                except Exception as probe_exc:
                    last_err = probe_exc
                    continue
            url = f"{base}{suffix}"
            r = urllib.request.Request(url, data=req_body, headers=fwd_headers, method=method)
            try:
                with urllib.request.urlopen(r, timeout=18) as resp:
                    raw = resp.read()
                    ct = resp.headers.get("Content-Type", "application/octet-stream")
                    cd = resp.headers.get("Content-Disposition", "")
                    set_cookies = resp.headers.get_all("Set-Cookie") or []
                    return resp.status, raw, ct, cd, set_cookies
            except urllib.error.HTTPError as he:
                return he.code, he.read(), he.headers.get("Content-Type", "text/plain"), "", (he.headers.get_all("Set-Cookie") or [])
            except Exception as exc:
                last_err = exc
                continue
        raise ConnectionError(f"Không kết nối được shopeepc:8080 ({last_err})")

    try:
        status_code, raw_bytes, ct, cd, set_cookies = await asyncio.to_thread(_forward)
    except Exception as exc:
        return HTMLResponse(
            f"<div style='font-family:sans-serif;padding:24px;color:#fca5a5;background:#0b0e17;'><h3>Không kết nối được shopeepc:8080</h3><p>{html.escape(str(exc))}</p></div>",
            status_code=502,
        )

    out_headers = {"Cache-Control": "no-store"}
    if cd:
        out_headers["Content-Disposition"] = cd
    if "text/html" in ct.lower():
        txt = raw_bytes.decode("utf-8", errors="replace")
        txt = txt.replace("'/api/", "'/ext-tool/keyword/api/").replace('"/api/', '"/ext-tool/keyword/api/')
        bridge_head = '<base href="/ext-tool/keyword/">' + _build_ext_tool_api_bridge_script("/ext-tool/keyword")
        if "<head>" in txt.lower():
            idx_open = txt.lower().find("<head>") + len("<head>")
            txt = txt[:idx_open] + "\n" + bridge_head + txt[idx_open:]
        inject_css = (
            "<style>"
            "html,body{margin:0!important;padding:0!important;overflow-x:hidden!important;}"
            ".container,.main-container,.app-container,.wrapper{max-width:100%!important;width:100%!important;padding:10px 14px!important;box-sizing:border-box!important;}"
            ".navbar{padding:8px 14px!important;gap:8px!important;flex-wrap:wrap!important;align-items:center!important;}"
            ".brand-box{gap:8px!important;flex-shrink:0!important;}"
            ".brand-title{font-size:13px!important;white-space:nowrap!important;gap:6px!important;}"
            ".brand-subtitle{display:none!important;}"
            ".nav-tabs{gap:4px!important;flex-wrap:nowrap!important;overflow-x:auto!important;}"
            ".nav-btn{padding:6px 10px!important;font-size:12px!important;white-space:nowrap!important;flex-shrink:0!important;display:inline-flex!important;align-items:center!important;gap:5px!important;}"
            ".tab-label,.model-badge{white-space:nowrap!important;}"
            "</style>"
        )
        if "</head>" in txt.lower():
            idx_h = txt.lower().rfind("</head>")
            txt = txt[:idx_h] + inject_css + txt[idx_h:]
        resp_out: Response = HTMLResponse(txt, status_code=status_code, headers=out_headers)
    else:
        resp_out = Response(raw_bytes, status_code=status_code, media_type=ct.split(";")[0], headers=out_headers)
    for sc in set_cookies:
        resp_out.raw_headers.append((b"set-cookie", sc.encode("latin-1", errors="ignore")))
    return resp_out


async def api_proxy_ads_tool(request):
    """Reverse proxy Khai Hoan Ads Cockpit (:8897 on Xeon / LAN) onto Hub origin so HTTPS iframe works cleanly."""
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "operation"):
        return JSONResponse({"error": "Không có quyền truy cập Tool Ads."}, status_code=403)

    subpath = str(request.path_params.get("subpath") or "").lstrip("/")
    qs = request.url.query
    suffix = f"/{subpath}" if subpath else "/"
    if qs:
        suffix = f"{suffix}?{qs}"

    method = request.method.upper()
    req_body = await request.body() if method in ("POST", "PUT", "PATCH") else None
    req_ct = request.headers.get("content-type", "")
    fwd_headers = _extract_proxy_forward_headers(request, req_ct)

    saved_url = ""
    try:
        with hub.get_db() as db:
            kv = db.execute("SELECT value_json FROM remote_kv_config WHERE key='ads_fb_board'").fetchone()
            if kv and kv["value_json"]:
                cand_u = str(json.loads(kv["value_json"]).get("tool_url") or "").strip().rstrip("/")
                if cand_u and cand_u not in _STALE_ADS_TOOL_URLS:
                    saved_url = cand_u
    except Exception:
        saved_url = ""

    def _forward():
        import urllib.error
        import urllib.request

        bases = list(dict.fromkeys([
            b for b in (
                saved_url,
                os.environ.get("ADS_TOOL_UPSTREAM", "").strip().rstrip("/"),
                "http://host.docker.internal:8897",
                "http://192.168.1.140:8897",
                "http://127.0.0.1:8897",
                "http://192.168.1.113:8000",
            ) if b
        ]))
        last_err = None
        for base in bases:
            parsed_b = urllib.parse.urlparse(base)
            b_host = parsed_b.hostname or ""
            b_port = parsed_b.port or (443 if parsed_b.scheme == "https" else 80)
            if b_host:
                try:
                    with socket.create_connection((b_host, b_port), timeout=1.2):
                        pass
                except Exception as probe_exc:
                    last_err = probe_exc
                    continue
            url = f"{base}{suffix}"
            r = urllib.request.Request(url, data=req_body, headers=fwd_headers, method=method)
            try:
                with urllib.request.urlopen(r, timeout=22) as resp:
                    raw = resp.read()
                    ct = resp.headers.get("Content-Type", "application/octet-stream")
                    cd = resp.headers.get("Content-Disposition", "")
                    set_cookies = resp.headers.get_all("Set-Cookie") or []
                    return resp.status, raw, ct, cd, set_cookies
            except urllib.error.HTTPError as he:
                return he.code, he.read(), he.headers.get("Content-Type", "text/plain"), "", (he.headers.get_all("Set-Cookie") or [])
            except Exception as exc:
                last_err = exc
                continue
        raise ConnectionError(f"Không kết nối được Khai Hoan Ads Tool ({', '.join(bases)}): {last_err}")

    try:
        status_code, raw_bytes, ct, cd, set_cookies = await asyncio.to_thread(_forward)
    except Exception as exc:
        return HTMLResponse(
            f"<div style='font-family:sans-serif;padding:24px;color:#fca5a5;background:#0b0e17;'><h3>Không kết nối được Khai Hoan Ads Tool</h3><p>{html.escape(str(exc))}</p><p style='color:#94a3b8;font-size:13px;'>Hãy kiểm tra tiến trình Ads Cockpit (:8897) trên Server Xeon đã bật chưa hoặc bấm nút ✏️ chỉnh IP/URL ở thanh trên.</p></div>",
            status_code=502,
        )

    out_headers = {"Cache-Control": "no-store"}
    if cd:
        out_headers["Content-Disposition"] = cd
    if "text/html" in ct.lower():
        txt = raw_bytes.decode("utf-8", errors="replace")
        txt = txt.replace("'/api/", "'/ext-tool/ads/api/").replace('"/api/', '"/ext-tool/ads/api/')
        txt = txt.replace("'/static/", "'/ext-tool/ads/static/").replace('"/static/', '"/ext-tool/ads/static/')
        bridge_head = '<base href="/ext-tool/ads/">' + _build_ext_tool_api_bridge_script("/ext-tool/ads")
        if "<head>" in txt.lower():
            idx_open = txt.lower().find("<head>") + len("<head>")
            txt = txt[:idx_open] + "\n" + bridge_head + txt[idx_open:]
        resp_out = HTMLResponse(txt, status_code=status_code, headers=out_headers)
    else:
        resp_out = Response(raw_bytes, status_code=status_code, media_type=ct.split(";")[0], headers=out_headers)
    for sc in set_cookies:
        resp_out.raw_headers.append((b"set-cookie", sc.encode("latin-1", errors="ignore")))
    return resp_out


# ---------------------------------------------------------------------------
# RustDesk Fleet Management, Address Book Sync & HTTPS/WSS WebClient Proxy
# ---------------------------------------------------------------------------

_RUSTDESK_TOKEN_CACHE: dict[str, Any] = {"token": "", "base": "", "expires_at": 0.0}
_RUSTDESK_DEFAULT_PUBLIC_HOST = "khaihoanrd.duckdns.org"
_RUSTDESK_DEFAULT_KEY = "HwZCtj5tqZMeAoVN0G3yezcIS8MLOoOMdttXRwNQueo="


def _require_rustdesk_admin(request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    # WebClient inside the iframe sends its own `Authorization: Bearer <rustdesk_32hex_token>` alongside
    # the Hub Admin session cookie (`ch_session`), so check cookie / Hub token explicitly if Bearer is upstream's.
    user = _get_current_user(request)
    if not user:
        cookie_tok = request.cookies.get(auth.COOKIE_NAME, "").strip()
        if cookie_tok:
            with hub.get_db() as db:
                user = auth.get_user_by_session(db, cookie_tok)
    if not user:
        if not AUTH_REQUIRED:
            with hub.get_db() as db:
                users = auth.list_users(db)
                user = users[0] if users else None
        if not user:
            return None, JSONResponse({"error": "Vui lòng đăng nhập tài khoản Admin trên Ops Hub."}, status_code=401)
    if (user or {}).get("role") != "admin":
        return None, JSONResponse({"error": "Chỉ tài khoản Admin mới có quyền quản lý và điều khiển từ xa RustDesk."}, status_code=403)
    return user, None


def _get_rustdesk_api_bases() -> list[str]:
    env_u = os.environ.get("RUSTDESK_API_UPSTREAM", "").strip().rstrip("/")
    return list(dict.fromkeys([
        b for b in (
            env_u,
            "http://host.docker.internal:21114",
            "http://192.168.1.140:21114",
            "http://127.0.0.1:21114",
        ) if b
    ]))


def _probe_tcp_ms(host: str, port: int, timeout: float = 1.0) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception:
        return False, 0.0


def _resolve_rustdesk_ws_upstream(channel: str) -> tuple[str, int]:
    """Resolve raw TCP/WebSocket upstream for hbbs ('id' -> :21128 / :21118) or hbbr ('relay' -> :21119)."""
    if channel == "id":
        env_ws = os.environ.get("RUSTDESK_HBBS_WS_UPSTREAM", "").strip()
        candidates = [
            ("host.docker.internal", 21128),
            ("192.168.1.140", 21128),
            ("127.0.0.1", 21128),
            ("hbbs", 21118),
        ]
    else:
        env_ws = os.environ.get("RUSTDESK_HBBR_WS_UPSTREAM", "").strip()
        candidates = [
            ("host.docker.internal", 21119),
            ("192.168.1.140", 21119),
            ("127.0.0.1", 21119),
            ("hbbr", 21119),
        ]
    if env_ws and ":" in env_ws:
        hp = env_ws.replace("ws://", "").replace("wss://", "").split("/")[0]
        h, p_str = hp.rsplit(":", 1)
        if p_str.isdigit():
            candidates.insert(0, (h, int(p_str)))
    for h, p in candidates:
        ok, _ = _probe_tcp_ms(h, p, timeout=0.8)
        if ok:
            return h, p
    return candidates[0]


def _rustdesk_build_import_string(id_server: str, relay_server: str, api_server: str, key: str) -> str:
    payload = json.dumps(
        {"host": id_server, "relay": relay_server, "api": api_server, "key": key},
        separators=(",", ":"),
    ).encode("utf-8")
    b64 = base64.b64encode(payload).decode("ascii")
    return b64[::-1]


def _rustdesk_format_id(raw_id: str) -> str:
    digits = re.sub(r"\s+", "", str(raw_id or ""))
    if len(digits) == 9 and digits.isdigit():
        return f"{digits[:3]} {digits[3:6]} {digits[6:]}"
    return str(raw_id or "").strip()


def _rustdesk_load_hub_meta() -> dict[str, dict[str, Any]]:
    try:
        with hub.get_db() as db:
            row = db.execute("SELECT value_json FROM remote_kv_config WHERE key='rustdesk_hub_meta'").fetchone()
            if row and row["value_json"]:
                parsed = json.loads(row["value_json"])
                if isinstance(parsed, dict):
                    return parsed
    except Exception:
        pass
    return {}


def _rustdesk_save_hub_meta(meta: dict[str, dict[str, Any]]) -> None:
    now_iso = hub.now_iso() if hasattr(hub, "now_iso") else time.strftime("%Y-%m-%dT%H:%M:%S")
    raw = json.dumps(meta, ensure_ascii=False)
    with hub.get_db() as db:
        db.execute(
            """
            INSERT INTO remote_kv_config (key, value_json, updated_at)
            VALUES ('rustdesk_hub_meta', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
            """,
            (raw, now_iso),
        )
        db.commit()


def _rustdesk_api_get_session(force_refresh: bool = False) -> tuple[str, str]:
    """Return (active_api_base, bearer_token) for Xeon rustdesk-api."""
    import urllib.request

    now = time.time()
    if (
        not force_refresh
        and _RUSTDESK_TOKEN_CACHE.get("token")
        and _RUSTDESK_TOKEN_CACHE.get("base")
        and float(_RUSTDESK_TOKEN_CACHE.get("expires_at") or 0) > now
    ):
        return str(_RUSTDESK_TOKEN_CACHE["base"]), str(_RUSTDESK_TOKEN_CACHE["token"])

    rd_user = os.environ.get("RUSTDESK_API_USER", "admin").strip() or "admin"
    rd_pass = os.environ.get("RUSTDESK_API_PASS", "KhaiHoan@2026!").strip() or "KhaiHoan@2026!"
    login_payload = json.dumps({
        "username": rd_user,
        "password": rd_pass,
        "id": "khaihoan-ops-hub",
        "uuid": "khaihoan-ops-hub-server",
    }).encode("utf-8")

    last_err: Exception | None = None
    for base in _get_rustdesk_api_bases():
        parsed = urllib.parse.urlparse(base)
        host = parsed.hostname or ""
        port = parsed.port or 21114
        ok, _ = _probe_tcp_ms(host, port, timeout=0.9)
        if not ok:
            continue
        req = urllib.request.Request(
            f"{base}/api/login",
            data=login_payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                tok = str(data.get("access_token") or (data.get("data") or {}).get("access_token") or "").strip()
                if tok:
                    _RUSTDESK_TOKEN_CACHE["base"] = base
                    _RUSTDESK_TOKEN_CACHE["token"] = tok
                    _RUSTDESK_TOKEN_CACHE["expires_at"] = now + 1800.0
                    return base, tok
        except Exception as exc:
            last_err = exc
            continue
    raise ConnectionError(f"Không kết nối hoặc đăng nhập được RustDesk API (:21114): {last_err}")


def _rustdesk_api_json(path: str, method: str = "GET", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    import urllib.error
    import urllib.request

    for attempt in range(2):
        base, tok = _rustdesk_api_get_session(force_refresh=(attempt > 0))
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
        if body_bytes is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{base}{path}", data=body_bytes, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as he:
            if he.code == 401 and attempt == 0:
                continue
            err_txt = he.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"RustDesk API {method} {path} HTTP {he.code}: {err_txt}") from he
    return {}


def _parse_rustdesk_peer_info_str(info_val: Any) -> dict[str, str]:
    """Parse lejianwen peer info dict or '@{device_name=...; os=...; username=...}' string."""
    if isinstance(info_val, dict):
        return {str(k).strip(): str(v).strip() for k, v in info_val.items() if v is not None}
    s = str(info_val or "").strip()
    if s.startswith("@{") and s.endswith("}"):
        s = s[2:-1]
    out: dict[str, str] = {}
    for part in s.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _normalize_platform_label(raw_plat: str) -> str:
    low = str(raw_plat or "").lower()
    if "mac" in low or "darwin" in low or "osx" in low:
        return "Mac OS"
    if "win" in low:
        return "Windows"
    if "linux" in low or "ubuntu" in low or "debian" in low:
        return "Linux"
    if "ios" in low or "iphone" in low or "ipad" in low:
        return "iOS"
    if "android" in low:
        return "Android"
    return str(raw_plat or "Desktop").strip() or "Desktop"


def _collect_rustdesk_overview_sync() -> dict[str, Any]:
    base, tok = _rustdesk_api_get_session(force_refresh=False)
    parsed_api = urllib.parse.urlparse(base)
    probe_host = parsed_api.hostname or "192.168.1.140"

    api_ok, api_ms = _probe_tcp_ms(probe_host, 21114, 0.9)
    hbbs_ok, hbbs_ms = _probe_tcp_ms(probe_host, 21116, 0.9)
    hbbr_ok, hbbr_ms = _probe_tcp_ms(probe_host, 21117, 0.9)
    ws_id_host, ws_id_port = _resolve_rustdesk_ws_upstream("id")
    ws_id_ok, ws_id_ms = _probe_tcp_ms(ws_id_host, ws_id_port, 0.9)
    ws_rl_host, ws_rl_port = _resolve_rustdesk_ws_upstream("relay")
    ws_rl_ok, ws_rl_ms = _probe_tcp_ms(ws_rl_host, ws_rl_port, 0.9)

    srv_cfg_resp = _rustdesk_api_json("/api/server-config", method="POST", payload={})
    srv_data = srv_cfg_resp.get("data") if isinstance(srv_cfg_resp.get("data"), dict) else {}
    pub_host = os.environ.get("RUSTDESK_PUBLIC_HOST", _RUSTDESK_DEFAULT_PUBLIC_HOST).strip() or _RUSTDESK_DEFAULT_PUBLIC_HOST
    id_server = str(srv_data.get("id_server") or f"{pub_host}:21116").strip()
    host_only = id_server.split(":")[0] if ":" in id_server else pub_host
    relay_server = f"{host_only}:21117"
    api_server_public = f"http://{host_only}:21114"
    key = str(srv_data.get("key") or _RUSTDESK_DEFAULT_KEY).strip()
    import_str = _rustdesk_build_import_string(id_server, relay_server, api_server_public, key)

    ab_resp = _rustdesk_api_json("/api/ab", method="GET")
    ab_raw_str = ab_resp.get("data") if isinstance(ab_resp.get("data"), str) else "{}"
    try:
        ab_parsed = json.loads(ab_raw_str) if ab_raw_str else {}
    except Exception:
        ab_parsed = {}
    ab_peers: list[dict[str, Any]] = ab_parsed.get("peers") if isinstance(ab_parsed.get("peers"), list) else []

    reg_resp = _rustdesk_api_json("/api/peers?current=1&pageSize=200", method="GET")
    reg_list: list[dict[str, Any]] = reg_resp.get("data") if isinstance(reg_resp.get("data"), list) else []

    hub_meta = _rustdesk_load_hub_meta()
    fleet_devs = hub.list_devices() if hasattr(hub, "list_devices") else []

    merged: dict[str, dict[str, Any]] = {}

    for p in ab_peers:
        pid = re.sub(r"\s+", "", str(p.get("id") or "")).strip()
        if not pid:
            continue
        meta = hub_meta.get(pid) or {}
        merged[pid] = {
            "id": pid,
            "formatted_id": _rustdesk_format_id(pid),
            "in_ab": True,
            "alias": str(p.get("alias") or meta.get("alias") or "").strip(),
            "hostname": str(p.get("hostname") or "").strip(),
            "username": str(p.get("username") or "").strip(),
            "platform": _normalize_platform_label(str(p.get("platform") or "")),
            "tags": [str(t) for t in (p.get("tags") or []) if str(t).strip()],
            "online": bool(p.get("online")),
            "staff_label": str(meta.get("staff_label") or "").strip(),
            "note": str(meta.get("note") or "").strip(),
            "bound_machine_name": str(meta.get("bound_machine_name") or "").strip(),
            "updated_at": str(p.get("updated_at") or p.get("created_at") or ""),
        }

    for rp in reg_list:
        pid = re.sub(r"\s+", "", str(rp.get("id") or "")).strip()
        if not pid:
            continue
        pinfo = _parse_rustdesk_peer_info_str(rp.get("info"))
        is_online = int(rp.get("status") or 0) == 1
        meta = hub_meta.get(pid) or {}
        if pid in merged:
            item = merged[pid]
            if is_online:
                item["online"] = True
            if not item["hostname"] and pinfo.get("device_name"):
                item["hostname"] = pinfo["device_name"]
            if not item["username"] and pinfo.get("username"):
                item["username"] = pinfo["username"]
            if item["platform"] == "Desktop" and pinfo.get("os"):
                item["platform"] = _normalize_platform_label(pinfo["os"])
            if not item["note"] and rp.get("note"):
                item["note"] = str(rp.get("note") or "").strip()
        else:
            merged[pid] = {
                "id": pid,
                "formatted_id": _rustdesk_format_id(pid),
                "in_ab": False,
                "alias": str(meta.get("alias") or "").strip(),
                "hostname": str(pinfo.get("device_name") or "").strip(),
                "username": str(pinfo.get("username") or "").strip(),
                "platform": _normalize_platform_label(pinfo.get("os") or ""),
                "tags": [],
                "online": is_online,
                "staff_label": str(meta.get("staff_label") or "").strip(),
                "note": str(meta.get("note") or rp.get("note") or "").strip(),
                "bound_machine_name": str(meta.get("bound_machine_name") or "").strip(),
                "updated_at": "",
            }

    # Auto-match Hub Fleet machines (Chrome Extension devices) by bound_machine_name or hostname
    fleet_by_machine: dict[str, list[dict[str, Any]]] = {}
    for fd in fleet_devs:
        mname = str(fd.get("machine_name") or (fd.get("machine_label") or "").split("·")[0] or "").strip()
        if mname:
            fleet_by_machine.setdefault(mname, []).append(fd)

    devices_out: list[dict[str, Any]] = []
    for pid, item in merged.items():
        matched_machine = item["bound_machine_name"]
        if not matched_machine:
            cand_names = [item["alias"].lower(), item["hostname"].lower(), item["hostname"].split(".")[0].lower()]
            for fm_name in fleet_by_machine:
                fl = fm_name.lower()
                if any(c and (c == fl or c in fl or fl in c) for c in cand_names):
                    matched_machine = fm_name
                    break
        f_list = fleet_by_machine.get(matched_machine) or []
        fleet_online = sum(1 for x in f_list if x.get("is_online"))
        display_name = item["alias"] or item["hostname"] or f"Máy {item['formatted_id']}"
        item["display_name"] = display_name
        item["matched_fleet_machine"] = matched_machine
        item["fleet_profiles_total"] = len(f_list)
        item["fleet_profiles_online"] = fleet_online
        item["webclient_url"] = f"/ext-tool/rustdesk/webclient2/?peer_id={urllib.parse.quote(pid)}#/{urllib.parse.quote(pid)}"
        item["app_url"] = f"rustdesk://connection/new/{urllib.parse.quote(pid)}"
        devices_out.append(item)

    devices_out.sort(key=lambda d: (not d["in_ab"], not d["online"], d["display_name"].lower()))

    return {
        "ok": True,
        "server": {
            "id_server": id_server,
            "relay_server": relay_server,
            "api_server": api_server_public,
            "key": key,
            "import_config_string": import_str,
            "webclient_root_url": "/ext-tool/rustdesk/webclient2/",
            "health": {
                "api_21114": {"ok": api_ok, "latency_ms": api_ms},
                "hbbs_21116": {"ok": hbbs_ok, "latency_ms": hbbs_ms},
                "hbbr_21117": {"ok": hbbr_ok, "latency_ms": hbbr_ms},
                "ws_id_21128": {"ok": ws_id_ok, "latency_ms": ws_id_ms, "upstream": f"{ws_id_host}:{ws_id_port}"},
                "ws_relay_21119": {"ok": ws_rl_ok, "latency_ms": ws_rl_ms, "upstream": f"{ws_rl_host}:{ws_rl_port}"},
                "all_ready": bool(api_ok and hbbs_ok and hbbr_ok and ws_id_ok and ws_rl_ok),
            },
        },
        "summary": {
            "total": len(devices_out),
            "in_ab": sum(1 for d in devices_out if d["in_ab"]),
            "online": sum(1 for d in devices_out if d["online"]),
        },
        "fleet_machine_names": sorted(fleet_by_machine.keys()),
        "devices": devices_out,
        "token_ready": bool(tok),
    }


async def api_rustdesk_overview(request):
    _, err = _require_rustdesk_admin(request)
    if err:
        return err
    try:
        data = await asyncio.to_thread(_collect_rustdesk_overview_sync)
        return JSONResponse(data)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)


def _save_rustdesk_peer_sync(body: dict[str, Any]) -> dict[str, Any]:
    pid = re.sub(r"\s+", "", str(body.get("id") or "")).strip()
    if not pid:
        raise ValueError("Vui lòng nhập RustDesk ID (ví dụ: 137836601).")

    alias = str(body.get("alias") or "").strip()
    hostname = str(body.get("hostname") or "").strip()
    username = str(body.get("username") or "").strip()
    platform = _normalize_platform_label(str(body.get("platform") or "Mac OS"))
    raw_tags = body.get("tags")
    if isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    elif isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    else:
        tags = []
    staff_label = str(body.get("staff_label") or "").strip()
    note = str(body.get("note") or "").strip()
    bound_machine_name = str(body.get("bound_machine_name") or "").strip()

    ab_resp = _rustdesk_api_json("/api/ab", method="GET")
    ab_raw_str = ab_resp.get("data") if isinstance(ab_resp.get("data"), str) else "{}"
    try:
        ab_parsed = json.loads(ab_raw_str) if ab_raw_str else {}
    except Exception:
        ab_parsed = {}
    peers: list[dict[str, Any]] = ab_parsed.get("peers") if isinstance(ab_parsed.get("peers"), list) else []
    tag_colors = ab_parsed.get("tag_colors") if "tag_colors" in ab_parsed else "{}"
    all_tags = list(dict.fromkeys([*(ab_parsed.get("tags") or []), *tags]))

    found = False
    for p in peers:
        cur_id = re.sub(r"\s+", "", str(p.get("id") or "")).strip()
        if cur_id == pid:
            p["alias"] = alias
            if hostname:
                p["hostname"] = hostname
            if username:
                p["username"] = username
            if platform:
                p["platform"] = platform
            p["tags"] = tags
            found = True
            break

    if not found:
        peers.append({
            "id": pid,
            "alias": alias,
            "hostname": hostname,
            "username": username,
            "platform": platform,
            "tags": tags,
            "hash": "",
            "password": "",
            "forceAlwaysRelay": False,
            "rdpPort": "",
            "rdpUsername": "",
            "loginName": "",
            "sameServer": True,
        })

    new_ab_str = json.dumps({"peers": peers, "tags": all_tags, "tag_colors": tag_colors}, ensure_ascii=False)
    _rustdesk_api_json("/api/ab", method="POST", payload={"data": new_ab_str})

    meta = _rustdesk_load_hub_meta()
    meta[pid] = {
        "alias": alias,
        "staff_label": staff_label,
        "note": note,
        "bound_machine_name": bound_machine_name,
    }
    _rustdesk_save_hub_meta(meta)
    return _collect_rustdesk_overview_sync()


async def api_rustdesk_peer_save(request):
    user, err = _require_rustdesk_admin(request)
    if err:
        return err
    try:
        body = await request.json()
        res = await asyncio.to_thread(_save_rustdesk_peer_sync, body if isinstance(body, dict) else {})
        hub.log_activity(user.get("display_name") or "admin", "rustdesk_peer_save", "rustdesk", str(body.get("id") or ""), f"Cập nhật máy RustDesk {body.get('alias') or body.get('id')}", user_id=user.get("id", ""))
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


def _delete_rustdesk_peer_sync(pid_raw: str) -> dict[str, Any]:
    pid = re.sub(r"\s+", "", str(pid_raw or "")).strip()
    if not pid:
        raise ValueError("Thiếu ID máy cần xóa khỏi Sổ địa chỉ.")
    ab_resp = _rustdesk_api_json("/api/ab", method="GET")
    ab_raw_str = ab_resp.get("data") if isinstance(ab_resp.get("data"), str) else "{}"
    try:
        ab_parsed = json.loads(ab_raw_str) if ab_raw_str else {}
    except Exception:
        ab_parsed = {}
    peers = [
        p for p in (ab_parsed.get("peers") or [])
        if re.sub(r"\s+", "", str(p.get("id") or "")).strip() != pid
    ]
    ab_parsed["peers"] = peers
    _rustdesk_api_json("/api/ab", method="POST", payload={"data": json.dumps(ab_parsed, ensure_ascii=False)})

    meta = _rustdesk_load_hub_meta()
    if pid in meta:
        meta.pop(pid, None)
        _rustdesk_save_hub_meta(meta)
    return _collect_rustdesk_overview_sync()


async def api_rustdesk_peer_delete(request):
    user, err = _require_rustdesk_admin(request)
    if err:
        return err
    try:
        body = await request.json() if await request.body() else {}
        pid = str(body.get("id") or request.query_params.get("id") or "")
        res = await asyncio.to_thread(_delete_rustdesk_peer_sync, pid)
        hub.log_activity(user.get("display_name") or "admin", "rustdesk_peer_delete", "rustdesk", pid, f"Xóa máy {pid} khỏi Sổ địa chỉ RustDesk", user_id=user.get("id", ""))
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


def _build_rustdesk_webclient_bridge_script(preset_peer_id: str = "") -> str:
    """Intercept WebClient V1/V2 WebSockets (:21118/:21119 -> same-origin /ext-tool/rustdesk-ws/ws/id|relay), /api/* calls & Hub smoothness controls."""
    safe_peer = re.sub(r"[^0-9]", "", str(preset_peer_id or ""))
    return (
        "<script>(function(){"
        "var P='/ext-tool/rustdesk';"
        "var apiOrigin=location.origin+P;"
        "var wsProto=location.protocol==='https:'?'wss://':'ws://';"
        "var wsBase=wsProto+location.host+'/ext-tool/rustdesk-ws';"
        "window.ws_host=wsBase;"
        "localStorage.setItem('api-server',apiOrigin);"
        "localStorage.setItem('wc-api-server',apiOrigin);"
        + (
            f"localStorage.setItem('remote-id','{safe_peer}');"
            f"localStorage.setItem('wc-remote-id','{safe_peer}');"
            f"localStorage.setItem('wc-option:local:last_remote_id','{safe_peer}');"
            if safe_peer else ""
        )
        + "function getDefOpts(){try{return JSON.parse(localStorage.getItem('wc-user-default-options')||'{}')||{};}catch(e){return {};}}"
        "function saveDefOpt(k,v){try{var o=getDefOpts();o[k]=v;localStorage.setItem('wc-user-default-options',JSON.stringify(o));}catch(e){}}"
        "(function initHubDefaults(){"
        "var o=getDefOpts();"
        "if(!o._hub_tuned_v2){"
        "o.view_style='adaptive';"
        "o['codec-preference']='vp8';"
        "o.image_quality='balanced';"
        "o['custom-fps']='30';"
        "o.collapse_toolbar='Y';"
        "o._hub_tuned_v2=1;"
        "try{localStorage.setItem('wc-user-default-options',JSON.stringify(o));}catch(e){}"
        "}"
        "})();"
        "window._hubForcedOpts={};"
        "var _realSetByName=window.setByName;"
        "function _wrapSetByName(fn){"
        "if(typeof fn!=='function'||fn._hubWrapped)return fn;"
        "var w=function(u,e){"
        "var r=fn.apply(this,arguments);"
        "if(u==='session_add_sync'||u==='connect'){"
        "try{"
        "var c=window.curConn;"
        "if(c&&typeof c.setOption==='function'){"
        "var pid=String(c._id||'');"
        "var d=getDefOpts();"
        "var migKey='wc-hub-peer-v2-'+pid;"
        "if(pid&&!localStorage.getItem(migKey)){"
        "c.setOption('view_style',d.view_style||'adaptive');"
        "c.setOption('codec-preference',d['codec-preference']||'vp8');"
        "c.setOption('image_quality',d.image_quality||'balanced');"
        "c.setOption('custom-fps',d['custom-fps']||'30');"
        "c.setOption('collapse_toolbar',d.collapse_toolbar||'Y');"
        "localStorage.setItem(migKey,'1');"
        "}"
        "var fo=window._hubForcedOpts||{};"
        "for(var fk in fo){if(Object.prototype.hasOwnProperty.call(fo,fk))c.setOption(fk,fo[fk]);}"
        "}"
        "}catch(err){}"
        "}"
        "return r;"
        "};"
        "w._hubWrapped=true;"
        "return w;"
        "}"
        "try{"
        "if(_realSetByName)_realSetByName=_wrapSetByName(_realSetByName);"
        "Object.defineProperty(window,'setByName',{"
        "configurable:true,enumerable:true,"
        "get:function(){return _realSetByName;},"
        "set:function(v){_realSetByName=_wrapSetByName(v);}"
        "});"
        "}catch(e){}"
        "window.addEventListener('message',function(ev){"
        "var d=ev&&ev.data;"
        "if(!d||d.src!=='kh_rustdesk_hub')return;"
        "var c=window.curConn;"
        "try{"
        "if(d.cmd==='set_view_style'&&d.value){"
        "saveDefOpt('view_style',d.value);"
        "window._hubForcedOpts.view_style=d.value;"
        "if(c&&c.setOption)c.setOption('view_style',d.value);"
        "}else if(d.cmd==='set_codec'&&d.value){"
        "saveDefOpt('codec-preference',d.value);"
        "window._hubForcedOpts['codec-preference']=d.value;"
        "if(c){"
        "if(c.setOption)c.setOption('codec-preference',d.value);"
        "if(c.changePreferCodec)c.changePreferCodec();"
        "if(c.refresh)setTimeout(function(){try{c.refresh();}catch(x){}},150);"
        "}"
        "}else if(d.cmd==='set_quality'&&d.value){"
        "saveDefOpt('image_quality',d.value);"
        "window._hubForcedOpts.image_quality=d.value;"
        "if(c){"
        "if(c.setImageQuality)c.setImageQuality(d.value);"
        "else if(c.setOption)c.setOption('image_quality',d.value);"
        "if(c.refresh)setTimeout(function(){try{c.refresh();}catch(x){}},150);"
        "}"
        "}else if(d.cmd==='set_fps'&&d.value){"
        "var fps=String(d.value);"
        "saveDefOpt('custom-fps',fps);"
        "window._hubForcedOpts['custom-fps']=fps;"
        "if(c&&c.setCustomFps)c.setCustomFps(Number(fps)||30,true);"
        "}else if(d.cmd==='set_resolution'&&d.width&&d.height){"
        "if(c&&c.changeResolution){"
        "var disp=(c._peerInfo&&typeof c._peerInfo.current_display==='number')?c._peerInfo.current_display:0;"
        "c.changeResolution(JSON.stringify({display:disp,width:Number(d.width),height:Number(d.height)}));"
        "if(c.refresh)setTimeout(function(){try{c.refresh();}catch(x){}},350);"
        "}"
        "}else if(d.cmd==='refresh'){"
        "if(c&&c.refresh)c.refresh();"
        "}"
        "}catch(err){console.warn('Hub RustDesk bridge cmd error:',err);}"
        "});"
        "function rwHttp(u){"
        "if(typeof u!=='string')return u;"
        "if(u.startsWith('/api/'))return P+u;"
        "if(u.indexOf(':21114/api/')>0)return apiOrigin+u.substring(u.indexOf('/api/'));"
        "return u;"
        "}"
        "function rwWs(u){"
        "var s=String(u||'');"
        "if(s.indexOf('/ext-tool/rustdesk-ws/')>=0)return s;"
        "if(s.indexOf('.rustdesk.com')>=0)return s;"
        "if(s.indexOf('/ws/relay')>=0||/:21119(\\/|$|\\?)/.test(s))return wsBase+'/ws/relay';"
        "if(s.indexOf('/ws/id')>=0||/:21118(\\/|$|\\?)/.test(s)||/:21128(\\/|$|\\?)/.test(s))return wsBase+'/ws/id';"
        "return s;"
        "}"
        "var OrigWS=window.WebSocket;"
        "if(OrigWS){"
        "function HubRustDeskWS(url,protocols){"
        "var target=rwWs(url);"
        "return protocols!==undefined?new OrigWS(target,protocols):new OrigWS(target);"
        "}"
        "HubRustDeskWS.prototype=OrigWS.prototype;"
        "HubRustDeskWS.CONNECTING=OrigWS.CONNECTING;"
        "HubRustDeskWS.OPEN=OrigWS.OPEN;"
        "HubRustDeskWS.CLOSING=OrigWS.CLOSING;"
        "HubRustDeskWS.CLOSED=OrigWS.CLOSED;"
        "window.WebSocket=HubRustDeskWS;"
        "}"
        "var _f=window.fetch;"
        "if(_f)window.fetch=function(i,init){"
        "if(typeof i==='string')i=rwHttp(i);"
        "else if(i&&typeof Request!=='undefined'&&i instanceof Request&&i.url){"
        "var nu=rwHttp(i.url);if(nu!==i.url)i=new Request(nu,i);"
        "}"
        "return _f.call(this,i,init);};"
        "var _xo=XMLHttpRequest.prototype.open;"
        "XMLHttpRequest.prototype.open=function(m,u){arguments[1]=rwHttp(u);return _xo.apply(this,arguments);};"
        "})();</script>"
    )


async def api_proxy_rustdesk_tool(request):
    """Admin-only HTTPS-safe reverse proxy for Xeon RustDesk API & Flutter WebClient V2 (:21114)."""
    _, err = _require_rustdesk_admin(request)
    if err:
        return err

    raw_path = str(request.url.path or "")
    subpath = str(request.path_params.get("subpath") or "").lstrip("/")
    if subpath in ("webclient", "webclient2") and not raw_path.endswith("/"):
        qs = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(url=f"/ext-tool/rustdesk/{subpath}/{qs}", status_code=302)

    # Dynamic auto-authenticated /webclient-config/index.js for BOTH WebClient V1 & V2 (v1.4.2 H264/H265/VP8/VP9/AV1)
    if subpath == "webclient-config/index.js":
        def _build_dynamic_wc_config() -> str:
            _, tok = _rustdesk_api_get_session(force_refresh=False)
            srv_resp = _rustdesk_api_json("/api/server-config", method="POST", payload={})
            srv_data = srv_resp.get("data") if isinstance(srv_resp.get("data"), dict) else {}
            pub_host = os.environ.get("RUSTDESK_PUBLIC_HOST", _RUSTDESK_DEFAULT_PUBLIC_HOST).strip() or _RUSTDESK_DEFAULT_PUBLIC_HOST
            id_srv = str(srv_data.get("id_server") or f"{pub_host}:21116").strip()
            host_only = id_srv.split(":")[0] if ":" in id_srv else pub_host
            relay_srv = f"{host_only}:21117"
            key = str(srv_data.get("key") or _RUSTDESK_DEFAULT_KEY).strip()
            u_info = json.dumps({"name": "admin", "email": "", "note": "", "is_admin": True, "status": 1})
            return (
                "var _hubApi = window.location.origin + '/ext-tool/rustdesk';\n"
                "var _wsProto = window.location.protocol === 'https:' ? 'wss://' : 'ws://';\n"
                "window.ws_host = _wsProto + window.location.host + '/ext-tool/rustdesk-ws';\n"
                "window.webclient_magic_queryonline = 1;\n"
                "localStorage.setItem('api-server', _hubApi);\n"
                "localStorage.setItem('wc-api-server', _hubApi);\n"
                f"localStorage.setItem('custom-rendezvous-server', {json.dumps(id_srv)});\n"
                f"localStorage.setItem('wc-custom-rendezvous-server', {json.dumps(id_srv)});\n"
                f"localStorage.setItem('relay-server', {json.dumps(relay_srv)});\n"
                f"localStorage.setItem('wc-relay-server', {json.dumps(relay_srv)});\n"
                f"localStorage.setItem('key', {json.dumps(key)});\n"
                f"localStorage.setItem('wc-key', {json.dumps(key)});\n"
                f"localStorage.setItem('access_token', {json.dumps(tok)});\n"
                f"localStorage.setItem('wc-access_token', {json.dumps(tok)});\n"
                f"localStorage.setItem('wc-option:local:access_token', {json.dumps(tok)});\n"
                f"localStorage.setItem('user_info', {json.dumps(u_info)});\n"
                f"localStorage.setItem('wc-option:local:user_info', {json.dumps(u_info)});\n"
            )

        try:
            js_cfg = await asyncio.to_thread(_build_dynamic_wc_config)
        except Exception:
            js_cfg = (
                "var _hubApi = window.location.origin + '/ext-tool/rustdesk';\n"
                "var _wsProto = window.location.protocol === 'https:' ? 'wss://' : 'ws://';\n"
                "window.ws_host = _wsProto + window.location.host + '/ext-tool/rustdesk-ws';\n"
                "localStorage.setItem('api-server', _hubApi);\n"
                "localStorage.setItem('wc-api-server', _hubApi);\n"
            )
        return Response(js_cfg.encode("utf-8"), media_type="application/javascript", headers={"Cache-Control": "no-store"})

    qs = request.url.query
    if raw_path.endswith("/") and subpath and not subpath.endswith("/"):
        suffix = f"/{subpath}/"
    else:
        suffix = f"/{subpath}" if subpath else "/webclient2/"
    if qs:
        suffix = f"{suffix}?{qs}"

    method = request.method.upper()
    req_body = await request.body() if method in ("POST", "PUT", "PATCH") else None
    req_ct = request.headers.get("content-type", "")
    fwd_headers = _extract_proxy_forward_headers(request, req_ct)
    # Never leak Hub cookie to upstream Go server, and ensure /api/* calls carry a valid RustDesk API Bearer token
    fwd_headers.pop("cookie", None)
    is_rd_api_call = subpath.startswith("api/")

    def _forward():
        import urllib.error
        import urllib.request

        hdrs_local = dict(fwd_headers)
        if is_rd_api_call:
            cur_auth = hdrs_local.get("authorization", "").strip()
            if not cur_auth or cur_auth.lower().startswith("bearer ch_"):
                _, rd_tok = _rustdesk_api_get_session(force_refresh=False)
                hdrs_local["authorization"] = f"Bearer {rd_tok}"

        last_err = None
        for base in _get_rustdesk_api_bases():
            parsed_b = urllib.parse.urlparse(base)
            b_host = parsed_b.hostname or ""
            b_port = parsed_b.port or 21114
            ok, _ = _probe_tcp_ms(b_host, b_port, timeout=0.9)
            if not ok:
                continue
            url = f"{base}{suffix}"
            r = urllib.request.Request(url, data=req_body, headers=hdrs_local, method=method)
            try:
                with urllib.request.urlopen(r, timeout=20) as resp:
                    raw = resp.read()
                    ct = resp.headers.get("Content-Type", "application/octet-stream")
                    cd = resp.headers.get("Content-Disposition", "")
                    return resp.status, raw, ct, cd
            except urllib.error.HTTPError as he:
                # If browser had an expired RustDesk token cached in localStorage, auto-refresh once transparently
                if he.code == 401 and is_rd_api_call:
                    try:
                        _, fresh_tok = _rustdesk_api_get_session(force_refresh=True)
                        hdrs_retry = {**hdrs_local, "authorization": f"Bearer {fresh_tok}"}
                        r2 = urllib.request.Request(url, data=req_body, headers=hdrs_retry, method=method)
                        with urllib.request.urlopen(r2, timeout=20) as resp2:
                            return resp2.status, resp2.read(), resp2.headers.get("Content-Type", "application/octet-stream"), resp2.headers.get("Content-Disposition", "")
                    except urllib.error.HTTPError as he2:
                        return he2.code, he2.read(), he2.headers.get("Content-Type", "text/plain"), ""
                return he.code, he.read(), he.headers.get("Content-Type", "text/plain"), ""
            except Exception as exc:
                last_err = exc
                continue
        raise ConnectionError(f"Không kết nối được RustDesk API (:21114) trên Xeon ({last_err})")

    try:
        status_code, raw_bytes, ct, cd = await asyncio.to_thread(_forward)
    except Exception as exc:
        return HTMLResponse(
            f"<div style='font-family:sans-serif;padding:24px;color:#fca5a5;background:#0b0e17;'><h3>Không kết nối được RustDesk Server trên Xeon</h3><p>{html.escape(str(exc))}</p></div>",
            status_code=502,
        )

    clean_sub = subpath.split("?", 1)[0]
    is_static_wc_asset = (clean_sub.startswith("webclient/") or clean_sub.startswith("webclient2/")) and any(
        clean_sub.endswith(ext) for ext in (".js", ".wasm", ".png", ".svg", ".ttf", ".otf", ".woff2", ".json")
    ) and not clean_sub.endswith("index.html")
    out_headers = {"Cache-Control": "private, max-age=3600" if is_static_wc_asset else "no-store"}
    if cd:
        out_headers["Content-Disposition"] = cd

    if "text/html" in ct.lower():
        txt = raw_bytes.decode("utf-8", errors="replace")
        preset_peer = request.query_params.get("peer_id", "").strip()
        txt = re.sub(r'<base\s+href="/webclient2/"\s*/?>', '<base href="/ext-tool/rustdesk/webclient2/" />', txt)
        txt = re.sub(r'<base\s+href="/webclient/"\s*/?>', '<base href="/ext-tool/rustdesk/webclient/" />', txt)
        txt = txt.replace('src="/webclient-config/index.js"', 'src="/ext-tool/rustdesk/webclient-config/index.js"')
        # Bypass PWA ServiceWorker inside Hub iframe so paths never get hijacked by stale SW cache
        txt = txt.replace("if ('serviceWorker' in navigator)", "if (false && 'serviceWorker' in navigator)")
        txt = txt.replace('if ("serviceWorker" in navigator)', 'if (false && "serviceWorker" in navigator)')
        bridge_js = _build_rustdesk_webclient_bridge_script(preset_peer)
        if "<head>" in txt.lower():
            idx_open = txt.lower().find("<head>") + len("<head>")
            txt = txt[:idx_open] + "\n" + bridge_js + "\n" + txt[idx_open:]
        return HTMLResponse(txt, status_code=status_code, headers={"Cache-Control": "no-store"})

    media_out = "application/wasm" if clean_sub.endswith(".wasm") else ct.split(";")[0]
    return Response(raw_bytes, status_code=status_code, media_type=media_out, headers=out_headers)


def _ws_mask_payload(data: bytes, mask: bytes) -> bytes:
    n = len(data)
    if n == 0:
        return b""
    mask_rep = (mask * ((n // 4) + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(mask_rep, "big")).to_bytes(n, "big")


def _ws_build_client_frame(opcode: int, payload: bytes) -> bytes:
    import struct

    n = len(payload)
    mask = os.urandom(4)
    head = bytearray([0x80 | (opcode & 0x0F)])
    if n < 126:
        head.append(0x80 | n)
    elif n < 65536:
        head.append(0x80 | 126)
        head.extend(struct.pack("!H", n))
    else:
        head.append(0x80 | 127)
        head.extend(struct.pack("!Q", n))
    head.extend(mask)
    return bytes(head) + _ws_mask_payload(payload, mask)


async def _handle_rustdesk_ws_proxy(scope, receive, send) -> None:
    """Zero-dependency RFC 6455 ASGI WebSocket relay between Hub HTTPS/WSS browser client and Xeon hbbs (:21128) / hbbr (:21119)."""
    import struct

    ws = WebSocket(scope=scope, receive=receive, send=send)
    # Authenticate Admin from Cookie / Query / Header BEFORE opening upstream
    token = (ws.cookies.get(auth.COOKIE_NAME) or ws.query_params.get("token") or "").strip()
    if not token:
        auth_hdr = ws.headers.get("authorization", "").strip()
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()

    is_admin = False
    if token:
        with hub.get_db() as db:
            if token.startswith("ch_pat_"):
                u = auth.authenticate_api_token(db, token)
            elif token.startswith("ch_oat_"):
                u = auth.verify_oauth_access_token(db, token)
            else:
                expected_static = auth.get_mcp_token(db)
                if expected_static and hmac.compare_digest(token, expected_static):
                    u = {"role": "admin"}
                else:
                    u = auth.get_user_by_session(db, token)
            is_admin = bool(u and u.get("role") == "admin")
    elif not AUTH_REQUIRED:
        is_admin = True

    if not is_admin:
        await ws.close(code=4403)
        return

    path = str(scope.get("path") or "")
    channel = "relay" if path.rstrip("/").endswith("/relay") else "id"
    up_host, up_port = await asyncio.to_thread(_resolve_rustdesk_ws_upstream, channel)

    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(up_host, up_port), timeout=6.0)
        raw_sock = writer.get_extra_info("socket")
        if raw_sock is not None:
            try:
                raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        subproto_hdr = ws.headers.get("sec-websocket-protocol", "").strip()
        req_lines = [
            "GET / HTTP/1.1",
            f"Host: {up_host}:{up_port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {ws_key}",
            "Sec-WebSocket-Version: 13",
        ]
        if subproto_hdr:
            req_lines.append(f"Sec-WebSocket-Protocol: {subproto_hdr}")
        req_lines.append("\r\n")
        writer.write("\r\n".join(req_lines).encode("latin-1"))
        await writer.drain()

        resp_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=6.0)
        first_line = resp_head.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
        if " 101 " not in first_line:
            writer.close()
            await ws.close(code=1011)
            return

        accepted_subproto = None
        for hline in resp_head.decode("latin-1", errors="replace").split("\r\n")[1:]:
            if hline.lower().startswith("sec-websocket-protocol:"):
                accepted_subproto = hline.split(":", 1)[1].strip() or None
                break
    except Exception:
        await ws.close(code=1011)
        return

    await ws.accept(subprotocol=accepted_subproto)

    async def _browser_to_upstream():
        try:
            while True:
                msg = await ws.receive()
                mtype = msg.get("type")
                if mtype == "websocket.disconnect":
                    writer.write(_ws_build_client_frame(0x8, b""))
                    await writer.drain()
                    break
                b_data = msg.get("bytes")
                if b_data is not None:
                    writer.write(_ws_build_client_frame(0x2, b_data))
                    await writer.drain()
                elif msg.get("text") is not None:
                    writer.write(_ws_build_client_frame(0x1, msg["text"].encode("utf-8")))
                    await writer.drain()
        except (WebSocketDisconnect, Exception):
            pass

    async def _upstream_to_browser():
        frag_op = 0
        frag_buf = bytearray()
        try:
            while True:
                hdr2 = await reader.readexactly(2)
                b0, b1 = hdr2[0], hdr2[1]
                fin = bool(b0 & 0x80)
                opcode = b0 & 0x0F
                masked = bool(b1 & 0x80)
                plen = b1 & 0x7F
                if plen == 126:
                    plen = struct.unpack("!H", await reader.readexactly(2))[0]
                elif plen == 127:
                    plen = struct.unpack("!Q", await reader.readexactly(8))[0]
                mkey = await reader.readexactly(4) if masked else b""
                payload = await reader.readexactly(plen) if plen > 0 else b""
                if masked and payload:
                    payload = _ws_mask_payload(payload, mkey)

                if opcode == 0x8:  # Close
                    break
                if opcode == 0x9:  # Ping -> Pong
                    writer.write(_ws_build_client_frame(0xA, payload))
                    await writer.drain()
                    continue
                if opcode == 0xA:  # Pong
                    continue

                if opcode in (0x1, 0x2):
                    if fin and not frag_buf:
                        if opcode == 0x2:
                            await ws.send_bytes(payload)
                        else:
                            await ws.send_text(payload.decode("utf-8", errors="replace"))
                    else:
                        frag_op = opcode
                        frag_buf.extend(payload)
                        if fin:
                            full = bytes(frag_buf)
                            frag_buf.clear()
                            if frag_op == 0x2:
                                await ws.send_bytes(full)
                            else:
                                await ws.send_text(full.decode("utf-8", errors="replace"))
                elif opcode == 0x0:  # Continuation
                    frag_buf.extend(payload)
                    if fin:
                        full = bytes(frag_buf)
                        frag_buf.clear()
                        if frag_op == 0x2:
                            await ws.send_bytes(full)
                        else:
                            await ws.send_text(full.decode("utf-8", errors="replace"))
        except (asyncio.IncompleteReadError, Exception):
            pass

    t_b2u = asyncio.create_task(_browser_to_upstream())
    t_u2b = asyncio.create_task(_upstream_to_browser())
    try:
        _, pending = await asyncio.wait({t_b2u, t_u2b}, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
    finally:
        try:
            writer.close()
        except Exception:
            pass
        try:
            await ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# GPT Collaboration & OpenAPI 3.1.0 Gateway (Inspect Plan/Posts & Edit Images)
# ---------------------------------------------------------------------------

def _sniff_media_ext(filename: str, content: bytes, content_type: str = "") -> str:
    ext = Path(filename or "").suffix.lower()
    if ext in media.ALLOWED_EXTS:
        return filename
    stem = Path(filename or "gpt_image").stem or "gpt_image"
    ct = (content_type or "").lower()
    if content.startswith(b"\x89PNG\r\n\x1a\n") or "image/png" in ct:
        return f"{stem}.png"
    if content.startswith(b"\xff\xd8") or "image/jpeg" in ct or "image/jpg" in ct:
        return f"{stem}.jpg"
    if (len(content) > 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP") or "image/webp" in ct:
        return f"{stem}.webp"
    if content.startswith(b"GIF8") or "image/gif" in ct:
        return f"{stem}.gif"
    if (len(content) > 12 and content[4:8] == b"ftyp") or "video/mp4" in ct:
        return f"{stem}.mp4"
    return f"{stem}.jpg"


def _resolve_existing_hub_upload_item(raw_ref: str, eagle_id: str = "", filename_hint: str = "") -> dict[str, Any] | None:
    """Safely resolve an existing file inside `/app/uploads` (via `/app/uploads/...`, `/api/media/...`, or `YYYY-MM/...`) without duplicating bytes or hitting external HTTP."""
    s = str(raw_ref or "").strip()
    if not s:
        return None
    rel = ""
    if "/api/media/" in s:
        rel = s.split("/api/media/", 1)[1].split("?", 1)[0].lstrip("/")
    elif "/uploads/" in s.replace("\\", "/"):
        rel = s.replace("\\", "/").split("/uploads/", 1)[1].split("?", 1)[0].lstrip("/")
    elif not s.startswith(("http://", "https://", "/")):
        rel = s.split("?", 1)[0].lstrip("/")
    if not rel:
        return None
    local_fp = media.resolve_uploaded_file(rel)
    if not local_fp or not local_fp.is_file():
        return None
    true_rel = local_fp.resolve().relative_to(media.UPLOADS_DIR.resolve()).as_posix()
    ext = local_fp.suffix.lower()
    raw_name = filename_hint.strip() if filename_hint.strip() else local_fp.name
    # Strip 12-hex prefix `<12hex>_<orig_name>` if no explicit filename hint was given
    if not filename_hint.strip() and len(raw_name) > 13 and raw_name[12] == "_" and all(c in "0123456789abcdef" for c in raw_name[:12].lower()):
        raw_name = raw_name[13:]
    item: dict[str, Any] = {
        "filename": raw_name,
        "rel_path": true_rel,
        "path": str(local_fp),
        "url": f"/api/media/{true_rel}",
        "type": "video" if ext in media.VIDEO_EXTS else "image",
        "size": local_fp.stat().st_size,
        "converted_heic": False,
        "sanitized": False,
        "sanitize_method": "existing_hub_upload",
    }
    if eagle_id.strip():
        item["eagle_id"] = eagle_id.strip()
    return item


def _download_external_media_safe(url: str, self_base_url: str = "") -> tuple[str, bytes]:
    import ipaddress
    import socket
    import urllib.request

    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("URL ảnh trống.")

    # Fast-path if referencing an image already hosted on this Hub (/api/media/... or /app/uploads/...)
    existing_item = _resolve_existing_hub_upload_item(clean_url)
    if existing_item:
        local_fp = Path(existing_item["path"])
        return existing_item["filename"], local_fp.read_bytes()

    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Chỉ hỗ trợ tải ảnh qua giao thức HTTP/HTTPS.")
    host = (parsed.hostname or "").strip()
    if not host:
        raise ValueError("URL ảnh không hợp lệ.")

    # Block private/loopback/link-local SSRF targets
    for info in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80)):
        ip_obj = ipaddress.ip_address(info[4][0])
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved or ip_obj.is_multicast:
            raise ValueError("Từ chối tải URL nội bộ (chỉ nhận URL công khai hoặc /api/media/ của Hub).")

    req_obj = urllib.request.Request(
        clean_url,
        headers={"User-Agent": "KhaiHoanContentHub-MediaFetcher/1.0", "Accept": "image/*,video/*,*/*"},
    )
    with urllib.request.urlopen(req_obj, timeout=35) as resp:
        data = resp.read(media.MAX_UPLOAD_BYTES + 1)
        if len(data) > media.MAX_UPLOAD_BYTES:
            raise ValueError("File tải về vượt quá giới hạn 250MB.")
        ct = resp.headers.get("Content-Type", "")
    raw_name = Path(urllib.parse.unquote(parsed.path)).name or "gpt_image"
    return _sniff_media_ext(raw_name, data, ct), data


def _format_gpt_post_payload(post: dict[str, Any], base_url: str, full: bool = False) -> dict[str, Any]:
    pm = post.get("platform_meta") if isinstance(post.get("platform_meta"), dict) else {}
    media_out = []
    for idx, m in enumerate(post.get("media") or []):
        if not isinstance(m, dict):
            continue
        raw_u = str(m.get("url") or "")
        pub_u = f"{base_url}{raw_u}" if raw_u.startswith("/") else raw_u
        media_out.append({
            "index": idx,
            "type": m.get("type", "image"),
            "filename": m.get("filename", ""),
            "eagle_id": m.get("eagle_id", ""),
            "public_url": pub_u,
        })
    ref = post.get("ref_code") or ""
    item: dict[str, Any] = {
        "id": post["id"],
        "ref_code": f"#{ref}" if ref and not str(ref).startswith("#") else (ref or post["id"]),
        "profile_id": post.get("profile_id", ""),
        "channel_id": post.get("channel_id", ""),
        "platform": post.get("platform", ""),
        "status": post.get("status", ""),
        "scheduled_date": post.get("scheduled_date", ""),
        "scheduled_time": post.get("scheduled_time", ""),
        "pillar": post.get("pillar", ""),
        "post_format": post.get("post_format", ""),
        "layout_preset": pm.get("layout_preset", ""),
        "title": post.get("title", ""),
        "angle_note": post.get("angle_note", ""),
        "photo_brief": pm.get("photo_brief", ""),
        "handoff_note": post.get("handoff_note", ""),
        "next_actor": post.get("next_actor", ""),
        "owner_agent": post.get("owner_agent", ""),
        "media_count": len(media_out),
        "media_urls": [m["public_url"] for m in media_out if m.get("public_url")],
    }
    if full:
        item["caption"] = post.get("caption", "")
        item["first_comment"] = pm.get("first_comment", "")
        item["thread_parts"] = pm.get("thread_parts", [])
        item["video_script"] = pm.get("video_script", "")
        item["notes"] = post.get("notes", "")
        item["media"] = media_out
        item["audit"] = hub.audit_post_content(post.get("caption", ""), post.get("platform", "fb"))
    else:
        cap = str(post.get("caption") or "").strip()
        item["caption_preview"] = cap[:240] + ("..." if len(cap) > 240 else "")
    return item


async def _ingest_gpt_media_to_post(
    post_ref_or_id: str,
    payload: dict[str, Any],
    base_url: str,
    actor_name: str = "gpt",
    user_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    existing = hub.get_post(post_ref_or_id)
    if user_obj and user_obj.get("role") not in ("admin", "manager"):
        if not auth.can_access_channel(user_obj, existing["profile_id"], existing.get("channel_id", ""), require_channel=True):
            raise PermissionError("Tài khoản không có quyền chỉnh sửa hình ảnh của Page / Dự án này.")

    saved_items: list[dict[str, Any]] = []
    hint_name = str(payload.get("filename") or "gpt_edited.jpg").strip() or "gpt_edited.jpg"
    req_eagle_id = str(payload.get("eagle_id") or "").strip()

    # 0. Direct zero-copy re-link of an existing file inside `/app/uploads` (`local_upload_path` or internal `image_url`)
    local_ref = str(payload.get("local_upload_path") or "").strip()
    if local_ref:
        ex_item = _resolve_existing_hub_upload_item(local_ref, eagle_id=req_eagle_id, filename_hint=str(payload.get("filename") or ""))
        if not ex_item:
            raise ValueError(f"Không tìm thấy file nội bộ hợp lệ trong /app/uploads: '{local_ref}'")
        saved_items.append(ex_item)

    # 1. OpenAI Custom GPT Actions file uploads (`openaiFileIdRefs`)
    file_refs = payload.get("openaiFileIdRefs")
    if isinstance(file_refs, list):
        for ref in file_refs:
            if isinstance(ref, dict) and ref.get("download_link"):
                dl_url = str(ref["download_link"]).strip()
                fname, raw = await asyncio.to_thread(_download_external_media_safe, dl_url, base_url)
                eff_name = _sniff_media_ext(str(ref.get("name") or fname), raw, str(ref.get("mime_type") or ""))
                saved_items.append(media.save_uploaded_bytes(eff_name, raw))

    # 2. Explicit image_url / image_urls (zero-copy fast-path if already inside Hub `/app/uploads` or `/api/media/`)
    urls: list[str] = []
    if payload.get("image_url"):
        urls.append(str(payload["image_url"]).strip())
    if isinstance(payload.get("image_urls"), list):
        urls.extend(str(u).strip() for u in payload["image_urls"] if str(u).strip())
    for idx_u, u_str in enumerate(urls):
        ex_u_item = _resolve_existing_hub_upload_item(
            u_str,
            eagle_id=req_eagle_id if len(urls) == 1 else "",
            filename_hint=str(payload.get("filename") or "") if len(urls) == 1 else "",
        )
        if ex_u_item:
            saved_items.append(ex_u_item)
            continue
        fname, raw = await asyncio.to_thread(_download_external_media_safe, u_str, base_url)
        use_name = _sniff_media_ext(hint_name if (len(urls) == 1 and payload.get("filename")) else fname, raw)
        up_item = media.save_uploaded_bytes(use_name, raw)
        if req_eagle_id and len(urls) == 1:
            up_item["eagle_id"] = req_eagle_id
        saved_items.append(up_item)

    # 3. Base64 image bytes (`image_base64`)
    b64_raw = str(payload.get("image_base64") or "").strip()
    if b64_raw:
        ct_hint = ""
        if b64_raw.startswith("data:") and "," in b64_raw:
            header_part, b64_raw = b64_raw.split(",", 1)
            ct_hint = header_part
        decoded = base64.b64decode(b64_raw)
        use_name = _sniff_media_ext(hint_name, decoded, ct_hint)
        saved_items.append(media.save_uploaded_bytes(use_name, decoded))

    # 4. Gemini / Vertex / AI Studio multimodal inline images (`inline_data`, `images_base64`, `parts`)
    for g_name, g_bytes, g_mime in gemini_project_bridge.extract_gemini_inline_media_blobs(payload):
        use_name = _sniff_media_ext(g_name, g_bytes, g_mime)
        saved_items.append(media.save_uploaded_bytes(use_name, g_bytes))

    if not saved_items:
        raise ValueError("Chưa truyền ảnh đầu vào (cần truyền `openaiFileIdRefs`, `inline_data`, `image_url`, `image_urls`, hoặc `image_base64`).")

    cur_media = [dict(m) for m in (existing.get("media") or []) if isinstance(m, dict)]
    mode = str(payload.get("mode") or "replace").strip().lower()
    rep_idx = payload.get("replace_index")

    if rep_idx is not None and str(rep_idx).strip() != "":
        idx_int = int(rep_idx)
        if 0 <= idx_int < len(cur_media):
            cur_media[idx_int:idx_int + 1] = saved_items
            new_media = cur_media
        else:
            new_media = cur_media + saved_items
    elif mode == "append":
        new_media = cur_media + saved_items
    else:
        new_media = saved_items

    has_vid = any(m.get("type") == "video" for m in new_media)
    auto_fmt = "video_reels" if has_vid else ("carousel" if len(new_media) > 1 else "single_image")

    updates: dict[str, Any] = {
        "media": new_media,
        "image_path": new_media[0].get("path", "") if new_media else "",
        "post_format": auto_fmt,
    }
    if req_eagle_id:
        updates["eagle_id"] = req_eagle_id
    elif new_media and new_media[0].get("eagle_id") and not existing.get("eagle_id"):
        updates["eagle_id"] = str(new_media[0]["eagle_id"])
    for str_k in ("title", "caption", "angle_note", "handoff_note", "next_actor", "notes"):
        if str_k in payload and payload[str_k] is not None and str(payload[str_k]).strip() != "":
            updates[str_k] = str(payload[str_k])

    if "status" in payload and str(payload.get("status") or "").strip():
        req_st = str(payload["status"]).strip()
        if not user_obj or auth.can_edit_post_status(user_obj, req_st):
            updates["status"] = req_st

    cur_pm = dict(existing.get("platform_meta") or {})
    pm_changed = False
    for pm_k in ("first_comment", "photo_brief", "layout_preset"):
        if pm_k in payload and payload[pm_k] is not None and str(payload[pm_k]).strip() != "":
            cur_pm[pm_k] = str(payload[pm_k]).strip()
            pm_changed = True
    if pm_changed:
        updates["platform_meta"] = cur_pm

    updated = hub.update_post(existing["id"], updates)
    hub.log_activity(
        actor_name,
        "gpt_attach_media",
        "post",
        updated["id"],
        f"Cập nhật {len(saved_items)} media đã tẩy C2PA/EXIF cho #{updated.get('ref_code') or updated['id']}",
        user_id=(user_obj or {}).get("id", ""),
    )
    await broadcast_event("posts_updated", updated)
    return {
        "ok": True,
        "uploaded_count": len(saved_items),
        "c2pa_exif_stripped": True,
        "post": _format_gpt_post_payload(updated, base_url, full=True),
    }


async def api_gpt_plan_and_posts(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền truy cập Content."}, status_code=403)
    base_url = _resolve_public_base_url(request)
    qp = request.query_params
    pid = str(qp.get("profile_id") or "").strip()
    cid = str(qp.get("channel_id") or "").strip()
    plat = str(qp.get("platform") or "").strip().lower()
    st = str(qp.get("status") or "").strip().lower()
    date_str = str(qp.get("date") or "").strip()
    next_actor = str(qp.get("next_actor") or "").strip().lower()
    limit = min(max(int(qp.get("limit") or 30), 1), 100)

    posts = hub.list_posts(date_str=date_str, profile_id=pid, status=st)
    if user.get("role") not in ("admin", "manager"):
        posts = [p for p in posts if auth.can_access_channel(user, p["profile_id"], p.get("channel_id", ""), require_channel=True)]
    if cid:
        posts = [p for p in posts if p.get("channel_id") == cid]
    if plat:
        posts = [p for p in posts if p.get("platform") == plat]
    if next_actor:
        posts = [p for p in posts if str(p.get("next_actor") or "").lower() == next_actor]

    profs = [
        {
            "id": pr["id"],
            "name": pr["name"],
            "code_prefix": pr.get("code_prefix", ""),
            "channels": [
                {"id": c["id"], "platform": c["platform"], "name": c["name"], "persona": c.get("persona", "")}
                for c in (pr.get("channels") or [])
                if c.get("active", True) and auth.can_access_channel(user, pr["id"], c["id"], require_channel=True)
            ],
        }
        for pr in hub.list_profiles()
        if auth.can_access_profile(user, pr["id"]) and (not pid or pr["id"] == pid)
    ]
    return JSONResponse({
        "ok": True,
        "total_matched": len(posts),
        "profiles": profs,
        "posts": [_format_gpt_post_payload(p, base_url, full=False) for p in posts[:limit]],
    })


async def api_gpt_post_detail(request):
    user, err = _require_user(request)
    if err:
        return err
    base_url = _resolve_public_base_url(request)
    ref_or_id = request.path_params["ref_or_id"]
    try:
        ctx = hub.get_post_context(ref_or_id)
        p_obj = ctx["post"]
        if user.get("role") not in ("admin", "manager"):
            if not auth.can_access_channel(user, p_obj["profile_id"], p_obj.get("channel_id", ""), require_channel=True):
                return JSONResponse({"error": "Bạn không được phân quyền xem bài viết của Page này."}, status_code=403)
        return JSONResponse({
            "ok": True,
            "post": _format_gpt_post_payload(p_obj, base_url, full=True),
            "profile": ctx.get("profile"),
            "cluster_siblings": ctx.get("cluster_siblings") or [],
            "comments_history": ctx.get("comments_history") or [],
        })
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_gpt_post_patch(request):
    user, err = _require_user(request)
    if err:
        return err
    base_url = _resolve_public_base_url(request)
    ref_or_id = request.path_params["ref_or_id"]
    try:
        existing = hub.get_post(ref_or_id)
        if user.get("role") not in ("admin", "manager"):
            if not auth.can_access_channel(user, existing["profile_id"], existing.get("channel_id", ""), require_channel=True):
                return JSONResponse({"error": "Bạn không được phân quyền sửa bài viết của Page này."}, status_code=403)
        body = await request.json()
        updates: dict[str, Any] = {}
        for k in ("title", "caption", "pillar", "scheduled_date", "scheduled_time", "notes", "angle_note", "handoff_note", "next_actor"):
            if k in body and body[k] is not None:
                updates[k] = body[k]
        if "status" in body and body["status"]:
            if not auth.can_edit_post_status(user, str(body["status"])):
                return JSONResponse({"error": f"Vai trò '{user['role']}' không được đặt trạng thái '{body['status']}'."}, status_code=403)
            updates["status"] = str(body["status"])
        cur_pm = dict(existing.get("platform_meta") or {})
        pm_dirty = False
        if isinstance(body.get("platform_meta"), dict):
            cur_pm.update(body["platform_meta"])
            pm_dirty = True
        for pmk in ("first_comment", "photo_brief", "layout_preset", "video_script", "thread_parts"):
            if pmk in body and body[pmk] is not None:
                cur_pm[pmk] = body[pmk]
                pm_dirty = True
        if pm_dirty:
            updates["platform_meta"] = cur_pm

        updated = hub.update_post(existing["id"], updates)
        hub.log_activity(user["display_name"], "gpt_update_post", "post", updated["id"], f"GPT cập nhật bài #{updated.get('ref_code') or updated['id']}", user_id=user["id"])
        await broadcast_event("posts_updated", updated)
        return JSONResponse({"ok": True, "post": _format_gpt_post_payload(updated, base_url, full=True)})
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_gpt_post_media(request):
    user, err = _require_user(request)
    if err:
        return err
    base_url = _resolve_public_base_url(request)
    ref_or_id = request.path_params["ref_or_id"]
    try:
        body = await request.json()
        res = await _ingest_gpt_media_to_post(
            post_ref_or_id=ref_or_id,
            payload=body,
            base_url=base_url,
            actor_name=user.get("display_name") or user.get("username") or "gpt",
            user_obj=user,
        )
        return JSONResponse(res)
    except PermissionError as pe:
        return JSONResponse({"error": str(pe)}, status_code=403)
    except KeyError as ke:
        return JSONResponse({"error": str(ke)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_gemini_project_frame(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền truy cập Khung Dự Án Content."}, status_code=403)
    base_url = _resolve_public_base_url(request)
    qp = request.query_params
    try:
        snap = await asyncio.to_thread(
            gemini_project_bridge.get_project_frame_snapshot,
            user=user,
            profile_id=str(qp.get("profile_id") or ""),
            channel_id=str(qp.get("channel_id") or ""),
            platform=str(qp.get("platform") or ""),
            status=str(qp.get("status") or ""),
            date_str=str(qp.get("date") or ""),
            limit=int(qp.get("limit") or 35),
            include_products=qp.get("include_products", "1") not in ("0", "false"),
            base_url=base_url,
        )
        return JSONResponse(snap)
    except PermissionError as pe:
        return JSONResponse({"error": str(pe)}, status_code=403)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_gemini_posts_save(request):
    user, err = _require_user(request)
    if err:
        return err
    if not auth.can_access_tab(user, "content"):
        return JSONResponse({"error": "Tài khoản không có quyền tạo/sửa bài viết trong Khung Dự Án."}, status_code=403)
    base_url = _resolve_public_base_url(request)
    is_gpt_route = "/api/gpt/" in str(request.url.path or "")
    def_agent = "gpt" if is_gpt_route else "gemini"
    try:
        body = await request.json()
        res = await asyncio.to_thread(
            gemini_project_bridge.save_project_posts,
            user=user,
            payload=body if isinstance(body, dict) else {"items": body},
            default_agent=def_agent,
            base_url=base_url,
        )
        hub.log_activity(
            user.get("display_name") or def_agent,
            f"{def_agent}_save_posts",
            "post",
            (res.get("posts") or [{}])[0].get("id", ""),
            f"{def_agent.upper()} lưu {res.get('saved_count', 0)} bài lên Khung Dự Án",
            user_id=user.get("id", ""),
        )
        await broadcast_event("posts_updated", {"saved_count": res.get("saved_count", 0), "agent": def_agent})
        return JSONResponse(res)
    except PermissionError as pe:
        return JSONResponse({"error": str(pe)}, status_code=403)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_openapi_gemini_schema(request):
    """Strict OpenAPI 3.0.3 Schema for Google Gemini Extensions, Vertex AI Agent Builder & AI Studio."""
    base_url = _resolve_public_base_url(request)
    return JSONResponse(gemini_project_bridge.build_gemini_openapi_schema(base_url))


async def api_openapi_schema(request):
    """OpenAPI Schema: serves 3.0.3 for `?format=gemini` and 3.1.0 for ChatGPT Custom GPTs."""
    base_url = _resolve_public_base_url(request)
    if str(request.query_params.get("format") or "").strip().lower() == "gemini":
        return JSONResponse(gemini_project_bridge.build_gemini_openapi_schema(base_url))
    schema = {
        "openapi": "3.1.0",
        "info": {
            "title": "Khai Hoan Content Hub — GPT Visual Editor & Plan Reviewer",
            "version": "1.0.0",
            "description": "API dành cho ChatGPT vào soi kế hoạch/bài viết Anti đã tạo, xem ảnh thật hiện tại, chỉnh sửa nội dung và đẩy hình ảnh đã xử lý (tự động tẩy C2PA/AI/EXIF) ngược lên bài viết.",
        },
        "servers": [{"url": base_url}],
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "Dán Token cá nhân ch_pat_... lấy từ nút 'Kết nối Anti · GPT & Ext' trên Content Hub.",
                }
            }
        },
        "security": [{"BearerAuth": []}],
        "paths": {
            "/api/gpt/web-products": {
                "get": {
                    "operationId": "searchOrGetWebDermaProducts",
                    "summary": "Đọc kho 225+ sản phẩm dược mỹ phẩm Web Khải Hoàn Derma trong khu Operation (lọc theo từ khóa, danh mục, tồn kho, chưa lên bài Social, hoặc truyền product_ref để lấy toàn bộ thành phần & ảnh HD)",
                    "x-openai-isConsequential": False,
                    "parameters": [
                        {"name": "query", "in": "query", "schema": {"type": "string"}, "description": "Từ khóa tên SP / hoạt chất / tình trạng da"},
                        {"name": "category", "in": "query", "schema": {"type": "string"}, "description": "Danh mục (Trị Mụn, Chống Nắng, Chăm Sóc Da, Thuốc, Làm Sạch Da...)"},
                        {"name": "in_stock_only", "in": "query", "schema": {"type": "boolean", "default": True}},
                        {"name": "unposted_only", "in": "query", "schema": {"type": "boolean", "default": False}},
                        {"name": "product_ref", "in": "query", "schema": {"type": "string"}, "description": "Truyền ID (wc_derma_3537) hoặc tên SP để lấy chi tiết đầy đủ 1 sản phẩm"},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 25}},
                    ],
                    "responses": {"200": {"description": "Danh sách hoặc chi tiết sản phẩm Web Derma"}},
                }
            },
            "/api/gpt/plan-and-posts": {
                "get": {
                    "operationId": "getPlanAndPosts",
                    "summary": "Lấy danh sách kế hoạch & bài viết Anti đã tạo (kèm mã #KH-xxx, photo_brief và link ảnh hiện tại)",
                    "x-openai-isConsequential": False,
                    "parameters": [
                        {"name": "profile_id", "in": "query", "schema": {"type": "string"}, "description": "Mã dự án (vd: khai_hoan)"},
                        {"name": "channel_id", "in": "query", "schema": {"type": "string"}, "description": "Mã Page/Kênh cụ thể (tùy chọn)"},
                        {"name": "platform", "in": "query", "schema": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "web"]}},
                        {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["idea", "draft", "review", "approved", "filled", "posted"]}},
                        {"name": "date", "in": "query", "schema": {"type": "string"}, "description": "Ngày lên lịch YYYY-MM-DD (tùy chọn)"},
                        {"name": "next_actor", "in": "query", "schema": {"type": "string", "enum": ["anti", "gpt", "gemini", "human", "done"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 30}},
                    ],
                    "responses": {"200": {"description": "Danh sách dự án, kênh và bài viết"}},
                }
            },
            "/api/gpt/posts/{ref_or_id}": {
                "get": {
                    "operationId": "getPostDetail",
                    "summary": "Soi chi tiết 1 bài viết theo số hiệu (#KH-028 hoặc KH-028): caption, angle_note, photo_brief, link ảnh HTTPS và cảnh báo duyệt",
                    "x-openai-isConsequential": False,
                    "parameters": [
                        {"name": "ref_or_id", "in": "path", "required": True, "schema": {"type": "string"}, "description": "Số hiệu bài viết (vd: KH-028) hoặc post_id"}
                    ],
                    "responses": {"200": {"description": "Chi tiết bài viết & hình ảnh hiện tại"}},
                },
                "patch": {
                    "operationId": "updatePostAndPlan",
                    "summary": "Chỉnh sửa nội dung bài viết, góc bài, photo_brief hoặc chuyền lượt cho Anti (next_actor='anti')",
                    "x-openai-isConsequential": False,
                    "parameters": [
                        {"name": "ref_or_id", "in": "path", "required": True, "schema": {"type": "string"}}
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "title": {"type": "string"},
                                        "caption": {"type": "string"},
                                        "first_comment": {"type": "string"},
                                        "thread_parts": {"type": "array", "items": {"type": "string"}},
                                        "angle_note": {"type": "string"},
                                        "photo_brief": {"type": "string"},
                                        "layout_preset": {"type": "string"},
                                        "handoff_note": {"type": "string"},
                                        "next_actor": {"type": "string", "enum": ["anti", "gpt", "gemini", "human", "done"]},
                                        "scheduled_date": {"type": "string"},
                                        "scheduled_time": {"type": "string"},
                                        "status": {"type": "string", "enum": ["idea", "draft", "review", "approved"]},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {"200": {"description": "Bài viết sau khi cập nhật"}},
                },
            },
            "/api/gpt/posts/{ref_or_id}/media": {
                "post": {
                    "operationId": "attachPostMedia",
                    "summary": "Gắn hoặc thay thế ảnh GPT vừa chỉnh sửa / thiết kế vào bài viết #KH-xxx (tự động tẩy C2PA/EXIF)",
                    "x-openai-isConsequential": False,
                    "parameters": [
                        {"name": "ref_or_id", "in": "path", "required": True, "schema": {"type": "string"}, "description": "Số hiệu bài viết (vd: KH-028)"}
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "openaiFileIdRefs": {
                                            "type": "array",
                                            "items": {"type": "string"},
                                            "description": "File ảnh GPT vừa tạo/chỉnh sửa trong hội thoại để đẩy thẳng lên bài viết",
                                        },
                                        "image_url": {"type": "string", "description": "Hoặc URL ảnh HTTPS cần gắn vào bài"},
                                        "image_urls": {"type": "array", "items": {"type": "string"}},
                                        "mode": {"type": "string", "enum": ["replace", "append"], "default": "replace"},
                                        "replace_index": {"type": "integer", "description": "Chỉ thay 1 ảnh ở vị trí 0, 1, 2... trong bài nhiều ảnh"},
                                        "photo_brief": {"type": "string"},
                                        "handoff_note": {"type": "string"},
                                        "status": {"type": "string", "enum": ["draft", "review"]},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {"200": {"description": "Đã gắn ảnh mới (đã tẩy C2PA/EXIF) vào bài viết"}},
                }
            },
        },
    }
    return JSONResponse(schema)


routes = [
    Route("/", ui_index, methods=["GET"]),
    Route("/openapi.json", api_openapi_schema, methods=["GET"]),
    Route("/openapi-gemini.json", api_openapi_gemini_schema, methods=["GET"]),
    Route("/api/gpt/web-products", api_gpt_web_products, methods=["GET"]),
    Route("/api/gpt/plan-and-posts", api_gpt_plan_and_posts, methods=["GET"]),
    Route("/api/gpt/posts", api_gemini_posts_save, methods=["POST"]),
    Route("/api/gpt/posts/{ref_or_id}", api_gpt_post_detail, methods=["GET"]),
    Route("/api/gpt/posts/{ref_or_id}", api_gpt_post_patch, methods=["PATCH"]),
    Route("/api/gpt/posts/{ref_or_id}/media", api_gpt_post_media, methods=["POST"]),
    Route("/api/gemini/project-frame", api_gemini_project_frame, methods=["GET"]),
    Route("/api/gemini/web-products", api_gpt_web_products, methods=["GET"]),
    Route("/api/gemini/plan-and-posts", api_gpt_plan_and_posts, methods=["GET"]),
    Route("/api/gemini/posts", api_gemini_posts_save, methods=["POST"]),
    Route("/api/gemini/posts/{ref_or_id}", api_gpt_post_detail, methods=["GET"]),
    Route("/api/gemini/posts/{ref_or_id}", api_gpt_post_patch, methods=["PATCH"]),
    Route("/api/gemini/posts/{ref_or_id}/media", api_gpt_post_media, methods=["POST"]),
    Route("/ext-tool/keyword", api_proxy_keyword_tool, methods=["GET", "POST", "PUT", "DELETE"]),
    Route("/ext-tool/keyword/{subpath:path}", api_proxy_keyword_tool, methods=["GET", "POST", "PUT", "DELETE"]),
    Route("/ext-tool/ads", api_proxy_ads_tool, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
    Route("/ext-tool/ads/{subpath:path}", api_proxy_ads_tool, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
    Route("/ext-tool/rustdesk", api_proxy_rustdesk_tool, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
    Route("/ext-tool/rustdesk/{subpath:path}", api_proxy_rustdesk_tool, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
    Route("/api/rustdesk/overview", api_rustdesk_overview, methods=["GET"]),
    Route("/api/rustdesk/peers/save", api_rustdesk_peer_save, methods=["POST"]),
    Route("/api/rustdesk/peers/delete", api_rustdesk_peer_delete, methods=["POST", "DELETE"]),
    Mount("/static", app=StaticFiles(directory=str(STATIC_DIR)), name="static"),
    Route("/health", api_health, methods=["GET"]),
    Route("/.well-known/oauth-protected-resource", oauth_protected_resource_metadata, methods=["GET"]),
    Route("/.well-known/oauth-protected-resource/mcp", oauth_protected_resource_metadata, methods=["GET"]),
    Route("/.well-known/oauth-authorization-server", oauth_authorization_server_metadata, methods=["GET"]),
    Route("/.well-known/openid-configuration", oauth_authorization_server_metadata, methods=["GET"]),
    Route("/oauth/register", oauth_register_client, methods=["POST"]),
    Route("/oauth/authorize", oauth_authorize, methods=["GET", "POST"]),
    Route("/oauth/token", oauth_token, methods=["POST"]),
    Route("/api/ext/commands/poll", api_ext_commands_poll, methods=["GET"]),
    Route("/api/ext/commands/{cmd_id}/result", api_ext_commands_result, methods=["POST"]),
    Route("/api/kit/info", api_kit_info, methods=["GET"]),
    Route("/api/download/extension", api_download_extension, methods=["GET"]),
    Route("/api/download/mcp-config", api_download_mcp_config, methods=["GET"]),
    Route("/api/auth/login", api_auth_login, methods=["POST"]),
    Route("/api/auth/logout", api_auth_logout, methods=["POST"]),
    Route("/api/auth/me", api_auth_me, methods=["GET"]),
    Route("/api/auth/my-anti-kit", api_auth_my_anti_kit, methods=["POST"]),
    Route("/api/auth/prepare-gemini-connect", api_auth_prepare_gemini_connect, methods=["POST"]),
    Route("/api/auth/change-password", api_auth_change_password, methods=["POST"]),
    Route("/api/users", api_users_list, methods=["GET"]),
    Route("/api/users", api_users_create, methods=["POST"]),
    Route("/api/users/{uid}", api_users_patch, methods=["PATCH"]),
    Route("/api/users/{uid}", api_users_delete, methods=["DELETE"]),
    Route("/api/events", api_events, methods=["GET"]),
    Route("/api/live-rev", api_live_rev, methods=["GET"]),
    Route("/api/state", api_state, methods=["GET"]),
    Route("/api/profiles", api_profiles, methods=["POST"]),
    Route("/api/profiles/{pid}/owners", api_profile_owners_set, methods=["PATCH", "POST"]),
    Route("/api/profiles/{pid}", api_profile_delete, methods=["DELETE"]),
    Route("/api/profiles/open", api_profile_open, methods=["POST"]),
    Route("/api/profiles/{pid}/detect", api_profile_detect, methods=["POST"]),
    Route("/api/anti/dispatch", api_anti_dispatch, methods=["POST"]),
    Route("/api/clusters/spawn", api_clusters_spawn, methods=["POST"]),
    Route("/api/metrics/channels", api_metrics_channels_get, methods=["GET"]),
    Route("/api/metrics/record", api_metrics_channels_record, methods=["POST"]),
    Route("/api/metrics/trigger-scrape", api_metrics_trigger_scrape, methods=["POST"]),
    Route("/api/channels/credentials", api_channel_credentials_set, methods=["POST", "PATCH"]),
    Route("/api/fb/publish", api_fb_smart_publish, methods=["POST"]),
    Route("/api/fb/sync-insights", api_fb_sync_insights, methods=["POST"]),
    Route("/api/fb/comments", api_fb_comments_list, methods=["GET"]),
    Route("/api/fb/comments/sync", api_fb_comments_sync, methods=["POST"]),
    Route("/api/fb/comments/{cid}/reply", api_fb_comment_reply, methods=["POST"]),
    Route("/api/fb/reconcile-posts", api_fb_reconcile_posts, methods=["POST"]),
    Route("/api/fb/posts/{post_id}/promote-ads", api_fb_promote_post_ads, methods=["POST"]),
    Route("/api/fb/inbox-sla/check", api_fb_inbox_sla_check, methods=["POST"]),
    Route("/api/fb/inbox/conversations", api_fb_inbox_conversations_list, methods=["GET"]),
    Route("/api/fb/inbox/sync", api_fb_inbox_conversations_sync, methods=["POST"]),
    Route("/api/fb/inbox/conversations/{conv_id}", api_fb_inbox_conversation_detail, methods=["GET"]),
    Route("/api/fb/inbox/conversations/{conv_id}/ai-draft", api_fb_inbox_conversation_ai_draft, methods=["POST"]),
    Route("/api/fb/inbox/conversations/{conv_id}/send", api_fb_inbox_conversation_send, methods=["POST"]),
    Route("/api/fb/inbox/conversations/{conv_id}/resolve", api_fb_inbox_conversation_resolve, methods=["POST"]),
    Route("/api/fb/tokens/inspect", api_fb_tokens_inspect, methods=["POST"]),
    Route("/api/posts/{post_id}/stage-media", api_post_stage_media, methods=["POST"]),
    Route("/api/fb/wall-slots", api_fb_wall_slots, methods=["POST"]),
    Route("/api/fb/clone-pages", api_fb_clone_pages, methods=["POST"]),
    Route("/api/fb/audit", api_fb_audit_post, methods=["POST"]),
    Route("/api/fb/production-queue", api_fb_production_queue, methods=["GET"]),
    Route("/_local/chrome-profile", api_local_stub, methods=["GET"]),
    Route("/_local/chrome-profiles", api_local_stub, methods=["GET"]),
    Route("/api/ext/summary", api_ext_summary, methods=["GET"]),
    Route("/api/threads/comments", api_threads_comments_list, methods=["GET"]),
    Route("/api/threads/comments/ingest", api_threads_comments_ingest, methods=["POST"]),
    Route("/api/threads/comments/{cid}/reply", api_threads_comment_reply, methods=["POST"]),
    Route("/api/threads/radar-scan", api_threads_radar_scan, methods=["POST"]),
    Route("/api/threads/patrol-now", api_threads_patrol_now, methods=["POST"]),
    Route("/api/threads/hot-feed/ingest", api_threads_hot_feed_ingest, methods=["POST"]),
    Route("/api/threads/hot-feed", api_threads_hot_feed_list, methods=["GET"]),
    Route("/api/threads/hot-feed/{hid}/reply", api_threads_hot_feed_send_reply, methods=["POST"]),
    Route("/api/threads/hot-feed/{hid}", api_threads_hot_feed_patch, methods=["PATCH", "POST"]),
    Route("/api/threads/workspace", api_threads_workspace_get, methods=["GET"]),
    Route("/api/threads/curate-batch", api_threads_curate_batch, methods=["POST"]),
    Route("/api/threads/batch-approve", api_threads_batch_approve, methods=["POST"]),
    Route("/api/threads/batch-swap", api_threads_batch_swap, methods=["POST"]),
    Route("/api/threads/wall-slots", api_threads_create_wall_slots, methods=["POST"]),
    Route("/api/threads/sanitize", api_threads_sanitize, methods=["POST"]),
    Route("/api/threads/ai-config", api_threads_ai_config, methods=["GET", "POST"]),
    Route("/api/notifications", api_notifications_list, methods=["GET"]),
    Route("/api/notifications/read", api_notifications_mark_read, methods=["POST"]),
    Route("/api/quotas", api_quotas_list, methods=["GET"]),
    Route("/api/quotas", api_quotas_upsert, methods=["POST"]),
    Route("/api/scheduler/status", api_scheduler_status, methods=["GET"]),
    Route("/api/scheduler/run-now", api_scheduler_run_now, methods=["POST"]),
    Route("/api/posts/{post_id}/publish-now", api_post_publish_now, methods=["POST"]),
    Route("/api/tiktok/crosspost-reels", api_tiktok_crosspost_reels, methods=["POST"]),
    Route("/api/routing/assets", api_routing_assets_list, methods=["GET"]),
    Route("/api/routing/assets/route", api_routing_asset_set, methods=["POST"]),
    Route("/api/routing/ingest-fleet-scan", api_routing_ingest_fleet_scan, methods=["POST"]),
    Route("/api/routing/trigger-fleet-sweep", api_routing_trigger_fleet_sweep, methods=["POST"]),
    Route("/api/routing/bm", api_routing_bm_upsert, methods=["POST"]),
    Route("/api/routing/bm/{bm_id}/sync", api_routing_bm_sync, methods=["POST"]),
    Route("/api/routing/bm/{bm_id}", api_routing_bm_delete, methods=["DELETE"]),
    Route("/api/posts", api_posts, methods=["POST"]),
    Route("/api/posts/batch", api_posts_batch_create, methods=["POST"]),
    Route("/api/posts/trash", api_posts_trash, methods=["GET"]),
    Route("/api/posts/batch-approve", api_posts_batch_approve, methods=["POST"]),
    Route("/api/posts/reschedule", api_posts_reschedule, methods=["POST"]),
    Route("/api/posts/{post_id}/duplicate", api_post_duplicate, methods=["POST"]),
    Route("/api/posts/{post_id}/restore", api_post_restore, methods=["POST"]),
    Route("/api/posts/{post_id}/restore-revision", api_post_restore_revision, methods=["POST"]),
    Route("/api/posts/{post_id}/permanent", api_post_permanent_delete, methods=["DELETE"]),
    Route("/api/posts/{post_id}/comments", api_post_comments_list, methods=["GET"]),
    Route("/api/posts/{post_id}/comments", api_post_comments_add, methods=["POST"]),
    Route("/api/posts/{post_id}/fill", api_post_fill, methods=["POST"]),
    Route("/api/posts/{post_id}/done", api_post_done, methods=["POST"]),
    Route("/api/search", api_smart_search, methods=["GET"]),
    Route("/api/posts/{post_id}", api_post_get, methods=["GET"]),
    Route("/api/posts/{post_id}", api_post_patch, methods=["PATCH"]),
    Route("/api/posts/{post_id}", api_post_delete, methods=["DELETE"]),
    Route("/api/messages", api_messages, methods=["POST"]),
    Route("/api/anti-tasks", api_anti_tasks_list, methods=["GET"]),
    Route("/api/anti-tasks", api_anti_tasks_create, methods=["POST"]),
    Route("/api/anti-tasks/{tid}", api_anti_task_get, methods=["GET"]),
    Route("/api/anti-tasks/{tid}/claim", api_anti_task_claim, methods=["POST"]),
    Route("/api/anti-tasks/{tid}/complete", api_anti_task_complete, methods=["POST"]),
    Route("/api/media/upload", api_media_upload, methods=["POST"]),
    Route("/api/media/upload-chunk", api_media_upload_chunk, methods=["POST"]),
    Route("/api/local-agent/heartbeat", api_local_agent_heartbeat, methods=["POST"]),
    Route("/api/local-agent/jobs/poll", api_local_agent_jobs_poll, methods=["GET"]),
    Route("/api/local-agent/jobs/{job_id}/suggest", api_local_agent_job_suggest, methods=["POST"]),
    Route("/api/local-agent/jobs/{job_id}/commit", api_local_agent_job_commit, methods=["POST"]),
    Route("/api/performance-summary", api_performance_summary, methods=["GET"]),
    Route("/api/ads-feedback", api_ads_feedback_get, methods=["GET"]),
    Route("/api/ads-feedback", api_ads_feedback_post, methods=["POST"]),
    Route("/api/ads-intelligence", api_ads_intelligence_get, methods=["GET"]),
    Route("/api/ads-intelligence", api_ads_intelligence_post, methods=["POST"]),
    Route("/api/analytics/content-plan", api_content_plan_for_ads, methods=["GET"]),
    Route("/api/analytics/unified-brief", api_unified_strategy_brief, methods=["GET"]),
    Route("/api/analytics/ai-strategy", api_ai_strategy_get, methods=["GET"]),
    Route("/api/analytics/ai-strategy/generate", api_ai_strategy_generate, methods=["POST"]),
    Route("/api/skills/{skill_id}/versions", api_skill_versions, methods=["GET"]),
    Route("/api/skills/{skill_id}/rollback", api_skill_rollback, methods=["POST"]),
    Route("/api/posts/{post_id}/media-commit", api_post_media_commit, methods=["POST"]),
    Route("/api/posts/{post_id}/media-revert", api_post_media_revert, methods=["POST"]),
    Route("/api/media/{rel_path:path}", api_media_serve, methods=["GET"]),
    Route("/api/logs", api_logs, methods=["GET"]),
    Route("/api/admin/settings", api_admin_settings, methods=["GET"]),
    Route("/api/admin/mcp-token/rotate", api_admin_rotate_mcp_token, methods=["POST"]),
    Route("/api/admin/backup", api_admin_backup, methods=["POST"]),
    Route("/api/admin/tokens", api_admin_tokens_list, methods=["GET"]),
    Route("/api/admin/tokens", api_admin_tokens_create, methods=["POST"]),
    Route("/api/admin/tokens/{tid}", api_admin_tokens_delete, methods=["DELETE"]),
    Route("/api/admin/zalo-notify", api_admin_zalo_get, methods=["GET"]),
    Route("/api/admin/zalo-notify", api_admin_zalo_save, methods=["POST"]),
    Route("/api/admin/zalo-notify/test", api_admin_zalo_test, methods=["POST"]),
    Route("/api/operation/overview", api_operation_overview, methods=["GET"]),
    Route("/api/operation/posts/{post_id}", api_operation_post_patch, methods=["PATCH"]),
    Route("/api/operation/ads-board", api_operation_ads_board_get, methods=["GET"]),
    Route("/api/operation/ads-board", api_operation_ads_board_save, methods=["POST"]),
    Route("/api/operation/products", api_operation_products_upsert, methods=["POST"]),
    Route("/api/operation/products/{pid}", api_operation_product_detail, methods=["GET"]),
    Route("/api/operation/products/{pid}", api_operation_products_upsert, methods=["PATCH"]),
    Route("/api/operation/products/{pid}", api_operation_products_delete, methods=["DELETE"]),
    Route("/api/operation/products/{pid}/spawn-social", api_operation_product_spawn_social, methods=["POST"]),
    Route("/api/operation/sync-web-derma", api_operation_sync_web_derma, methods=["POST"]),
    Route("/api/operation/campaigns", api_operation_campaigns_upsert, methods=["POST"]),
    Route("/api/operation/campaigns/{cid}", api_operation_campaigns_upsert, methods=["PATCH"]),
    Route("/api/operation/campaigns/{cid}", api_operation_campaigns_delete, methods=["DELETE"]),
    Route("/api/operation/import-notion", api_operation_import_notion, methods=["POST"]),
    Route("/api/agent/rules", api_agent_rules, methods=["GET"]),
    Route("/api/agent/web-products", api_agent_web_products, methods=["GET"]),
    Route("/api/agent/web-products/{code}", api_agent_web_products, methods=["GET", "PATCH"]),
    Route("/api/webhooks/woocommerce/{channel}", api_woocommerce_realtime_webhook, methods=["POST"]),
    Route("/api/shopee/overview", api_shopee_overview, methods=["GET"]),
    Route("/api/shopee/returns", api_shopee_returns_list, methods=["GET"]),
    Route("/api/shopee/returns/bulk-upsert", api_shopee_returns_bulk_upsert, methods=["POST"]),
    Route("/api/shopee/returns/{order_sn}", api_shopee_return_patch, methods=["PATCH"]),
    Route("/api/shopee/returns/{order_sn}", api_shopee_return_delete, methods=["DELETE"]),
    Route("/api/shopee/inventory", api_shopee_inventory_list, methods=["GET"]),
    Route("/api/shopee/inventory/bulk-upsert", api_shopee_inventory_bulk_upsert, methods=["POST"]),
    Route("/api/shopee/inventory/{inv_id:path}", api_shopee_inventory_patch, methods=["PATCH"]),
    Route("/api/shopee/replacements", api_shopee_replacements_list, methods=["GET"]),
    Route("/api/shopee/replacements", api_shopee_replacements_upsert, methods=["POST"]),
    Route("/api/shopee/replacements/next", api_shopee_replacements_next, methods=["GET"]),
    Route("/api/shopee/replacements/{rep_id}/result", api_shopee_replacements_result, methods=["POST"]),
    Route("/api/shopee/replacements/{rep_id}", api_shopee_replacements_upsert, methods=["PATCH"]),
    Route("/api/shopee/replacements/{rep_id}", api_shopee_replacements_delete, methods=["DELETE"]),
    Route("/api/shopee/insights", api_shopee_insights_list, methods=["GET"]),
    Route("/api/shopee/insights", api_shopee_insights_upsert, methods=["POST"]),
    Route("/api/shopee/insights/{ins_id}", api_shopee_insights_upsert, methods=["PATCH"]),
    Route("/api/shopee/insights/{ins_id}", api_shopee_insights_delete, methods=["DELETE"]),
    Route("/api/shopee/master-products", api_shopee_master_products_list, methods=["GET"]),
    Route("/api/shopee/master-products", api_shopee_master_products_upsert, methods=["POST"]),
    Route("/api/shopee/master-products/{mp_id}", api_shopee_master_products_upsert, methods=["PATCH"]),
    Route("/api/shopee/master-products/{mp_id}", api_shopee_master_products_delete, methods=["DELETE"]),
    Route("/api/shopee/master-products/{mp_id}/distribute", api_shopee_master_products_distribute, methods=["POST"]),
    Route("/api/shopee/listing-pack", api_shopee_listing_pack, methods=["GET"]),
    Route("/api/shopee/import-notion", api_shopee_import_notion, methods=["POST"]),
    Route("/api/dev/overview", api_dev_overview, methods=["GET"]),
    Route("/api/dev/tasks", api_dev_tasks_list, methods=["GET"]),
    Route("/api/dev/tasks", api_dev_tasks_create, methods=["POST"]),
    Route("/api/dev/tasks/{tid}", api_dev_tasks_patch, methods=["PATCH"]),
    Route("/api/dev/tasks/{tid}", api_dev_tasks_delete, methods=["DELETE"]),
    Route("/api/dev/git/connections", api_dev_git_connections_list, methods=["GET"]),
    Route("/api/dev/git/connections", api_dev_git_connections_create, methods=["POST"]),
    Route("/api/dev/git/connections/{cid}/sync", api_dev_git_connections_sync, methods=["POST"]),
    Route("/api/dev/git/connections/{cid}", api_dev_git_connections_delete, methods=["DELETE"]),
    Route("/api/dev/repos/bulk-import", api_dev_repos_bulk_import, methods=["POST"]),
    Route("/api/dev/repos/seed-khaihoan", api_dev_repos_seed_khaihoan, methods=["POST"]),
    Route("/api/dev/repos/refresh-git", api_dev_repos_refresh_git, methods=["POST"]),
    Route("/api/dev/repos/check-health", api_dev_repos_check_health, methods=["POST"]),
    Route("/api/dev/repos", api_dev_repos_upsert, methods=["POST"]),
    Route("/api/dev/repos/{rid}", api_dev_repos_upsert, methods=["PATCH"]),
    Route("/api/dev/repos/{rid}", api_dev_repos_delete, methods=["DELETE"]),
    Route("/api/dev/updates", api_dev_updates_list, methods=["GET"]),
    Route("/api/dev/updates", api_dev_updates_upsert, methods=["POST"]),
    Route("/api/dev/updates/{uid}", api_dev_updates_patch, methods=["PATCH"]),
    Route("/api/dev/updates/{uid}", api_dev_updates_delete, methods=["DELETE"]),
    Route("/api/dev/infra/probe", api_dev_infra_probe, methods=["POST"]),
    Route("/api/dev/projects", api_dev_projects_upsert, methods=["POST"]),
    Route("/api/dev/projects/save", api_dev_projects_upsert, methods=["POST"]),
    Route("/api/dev/projects/{pid}", api_dev_projects_upsert, methods=["PATCH"]),
    Route("/api/dev/projects/{pid}", api_dev_projects_delete, methods=["DELETE"]),
    Route("/api/dev/projects/{pid}/comments", api_dev_project_comments_list, methods=["GET"]),
    Route("/api/dev/projects/{pid}/comments", api_dev_project_comments_create, methods=["POST"]),
    Route("/api/dev/comments", api_dev_project_comments_list, methods=["GET"]),
    Route("/api/dev/comments", api_dev_project_comments_create, methods=["POST"]),
    Route("/api/dev/comments/{cid}", api_dev_project_comments_patch, methods=["PATCH"]),
    Route("/api/dev/comments/{cid}", api_dev_project_comments_delete, methods=["DELETE"]),
    Route("/api/dev/anti-context", api_dev_anti_context, methods=["POST"]),
    Route("/api/dev/databases", api_dev_databases_upsert, methods=["POST"]),
    Route("/api/dev/databases/{db_id}", api_dev_databases_upsert, methods=["PATCH"]),
    Route("/api/dev/databases/{db_id}", api_dev_databases_delete, methods=["DELETE"]),
    Route("/api/notes", api_notes_list, methods=["GET"]),
    Route("/api/notes", api_notes_upsert, methods=["POST"]),
    Route("/api/notes/{nid}", api_notes_delete, methods=["DELETE"]),
    Route("/api/devices/sync", api_devices_sync, methods=["POST"]),
    Route("/api/devices", api_devices_list, methods=["GET"]),
    Route("/api/devices/{device_id}", api_devices_patch, methods=["PATCH"]),
    Route("/api/devices/{device_id}", api_devices_delete, methods=["DELETE"]),
    Route("/api/telemetry", api_telemetry_report, methods=["GET"]),
    Route("/api/selectors", api_selectors_get, methods=["GET"]),
    Route("/api/selectors", api_selectors_save, methods=["POST"]),
    Route("/api/dom-drift", api_dom_drift_post, methods=["POST"]),
    Route("/api/dom-drift", api_dom_drift_list, methods=["GET"]),
    Route("/api/skills", api_skills_list, methods=["GET"]),
    Route("/api/skills", api_skills_upsert, methods=["POST"]),
    Route("/api/skills/versions", api_skill_versions_list, methods=["GET"]),
    Route("/api/skills/{sid}/rollback", api_skill_rollback, methods=["POST"]),
    Route("/api/skills/{sid}", api_skills_delete, methods=["DELETE"]),
    Route("/api/knowledge/categories", api_knowledge_categories_list, methods=["GET"]),
    Route("/api/knowledge/categories", api_knowledge_categories_upsert, methods=["POST"]),
    Route("/api/knowledge/categories/{cid}", api_knowledge_categories_delete, methods=["DELETE"]),
    Route("/api/knowledge", api_knowledge_list, methods=["GET"]),
    Route("/api/knowledge", api_knowledge_upsert, methods=["POST"]),
    Route("/api/knowledge/{kid}", api_knowledge_delete, methods=["DELETE"]),
    Route("/api/eagle", api_eagle, methods=["GET"]),
    Route("/api/eagle/info", api_eagle_info, methods=["GET"]),
    Route("/api/image", api_image, methods=["GET"]),
]

raw_app = server.streamable_http_app(
    host=HOST,
    json_response=True,
    custom_starlette_routes=routes,
)


class MCPAuthMiddleware:
    """
    Protects /mcp while supporting BOTH:
    1) Legacy static Bearer Token (`ch_mcp_...`) for Anti on Mac/Windows & Claude/Cursor Desktop.
    2) OAuth 2.1 + PKCE Access Token (`ch_oat_...`) for Gemini Web (Settings > Connected Apps > Custom MCP),
       emitting RFC 9728 `WWW-Authenticate: Bearer resource_metadata=...` discovery challenge on 401.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        global _MAIN_EVENT_LOOP, _AUTO_SCHEDULER_TASK, _LIVE_REV_TASK
        if scope["type"] == "lifespan":
            _MAIN_EVENT_LOOP = asyncio.get_running_loop()

            async def _wrapped_receive():
                global _AUTO_SCHEDULER_TASK, _LIVE_REV_TASK
                msg = await receive()
                if msg.get("type") == "lifespan.shutdown":
                    for tsk in (_AUTO_SCHEDULER_TASK, _LIVE_REV_TASK):
                        if tsk is not None:
                            tsk.cancel()
                            try:
                                await tsk
                            except (asyncio.CancelledError, Exception):
                                pass
                    _AUTO_SCHEDULER_TASK = None
                    _LIVE_REV_TASK = None
                return msg

            async def _wrapped_send(msg):
                global _AUTO_SCHEDULER_TASK, _LIVE_REV_TASK
                if msg.get("type") == "lifespan.startup.complete":
                    if AUTO_SCHEDULER_ENABLED and (_AUTO_SCHEDULER_TASK is None or _AUTO_SCHEDULER_TASK.done()):
                        _AUTO_SCHEDULER_TASK = asyncio.create_task(_auto_scheduler_loop())
                    if _LIVE_REV_TASK is None or _LIVE_REV_TASK.done():
                        _LIVE_REV_TASK = asyncio.create_task(_db_live_revision_loop())
                await send(msg)

            await self.app(scope, _wrapped_receive, _wrapped_send)
            return

        if scope["type"] == "websocket" and str(scope.get("path") or "").startswith("/ext-tool/rustdesk-ws/"):
            await _handle_rustdesk_ws_proxy(scope, receive, send)
            return

        if scope["type"] == "http" and scope.get("path", "").startswith("/mcp"):
            method = (scope.get("method") or "GET").upper()
            if method == "OPTIONS":
                await self.app(scope, receive, send)
                return

            client = scope.get("client") or ("", 0)
            client_ip = client[0] if isinstance(client, (list, tuple)) and client else ""
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}

            host_hdr = (headers.get("x-forwarded-host") or headers.get("host") or "").split(",")[0].strip()
            host_only = host_hdr.split(":")[0].lower()
            has_proxy_headers = any(k in headers for k in ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "x-forwarded-proto", "cf-visitor"))
            is_local_host = host_only in ("127.0.0.1", "localhost", "::1", "[::1]", "testserver", "")
            is_genuinely_local = (client_ip in ("127.0.0.1", "::1", "localhost", "testclient")) and is_local_host and not has_proxy_headers

            auth_hdr = headers.get("authorization", "")
            provided = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
            if not provided:
                qs = scope.get("query_string", b"").decode("latin-1")
                for part in qs.split("&"):
                    if part.startswith("token="):
                        provided = urllib.parse.unquote(part.split("=", 1)[1]).strip()
                        break

            mcp_user: dict[str, Any] | None = None
            if not is_genuinely_local or MCP_REQUIRE_LOCAL_TOKEN or provided:
                authorized = False
                with hub.get_db() as db:
                    expected_static = auth.get_mcp_token(db)
                    if provided and expected_static and hmac.compare_digest(provided, expected_static):
                        authorized = True
                    elif provided and provided.startswith("ch_pat_"):
                        mcp_user = auth.authenticate_api_token(db, provided)
                        authorized = mcp_user is not None
                    elif provided and provided.startswith("ch_oat_"):
                        mcp_user = auth.verify_oauth_access_token(db, provided)
                        authorized = mcp_user is not None
                    elif not expected_static and not provided and is_genuinely_local:
                        authorized = True

                if not authorized:
                    base_url = _resolve_public_base_url_from_headers(headers)
                    www_auth = f'Bearer realm="mcp", resource_metadata="{base_url}/.well-known/oauth-protected-resource"'
                    resp = JSONResponse(
                        {
                            "error": "unauthorized",
                            "error_description": "Provide static 'Authorization: Bearer <MCP_TOKEN>', personal 'ch_pat_...', or complete OAuth 2.1 + PKCE authorization.",
                            "resource_metadata": f"{base_url}/.well-known/oauth-protected-resource",
                        },
                        status_code=401,
                        headers={"WWW-Authenticate": www_auth},
                    )
                    await resp(scope, receive, send)
                    return

            tok = _CURRENT_MCP_USER.set(mcp_user)
            try:
                await self.app(scope, receive, send)
            finally:
                _CURRENT_MCP_USER.reset(tok)
            return

        await self.app(scope, receive, send)


class NoCacheDynamicMiddleware:
    """Prevent Cloudflare/browser CDN from caching dynamic JSON APIs, HTML, and JS."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        if path.startswith("/api/media/") or (
            (path.startswith("/ext-tool/rustdesk/webclient/") or path.startswith("/ext-tool/rustdesk/webclient2/"))
            and any(path.endswith(ext) for ext in (".js", ".wasm", ".png", ".svg", ".ttf", ".otf", ".woff2", ".json"))
        ):
            await self.app(scope, receive, send)
            return

        # Immutable 1-year browser cache for versioned `/static/*?v=...` assets (0ms reload while HTML stays no-store)
        qs_bytes = bytes(scope.get("query_string") or b"")
        if path.startswith("/static/") and b"v=" in qs_bytes:
            async def send_with_immutable_cache(message):
                if message.get("type") == "http.response.start":
                    headers = [
                        (k, v) for (k, v) in (message.get("headers") or [])
                        if k.lower() not in (b"cache-control", b"pragma")
                    ]
                    headers.append((b"cache-control", b"public, max-age=31536000, immutable"))
                    message = {**message, "headers": headers}
                await send(message)

            await self.app(scope, receive, send_with_immutable_cache)
            return

        async def send_with_nocache(message):
            if message.get("type") == "http.response.start":
                headers = [
                    (k, v) for (k, v) in (message.get("headers") or [])
                    if k.lower() not in (b"cache-control", b"pragma", b"cdn-cache-control", b"cloudflare-cdn-cache-control")
                ]
                headers.extend([
                    (b"cache-control", b"no-store, no-cache, no-transform, must-revalidate, max-age=0"),
                    (b"pragma", b"no-cache"),
                    (b"cdn-cache-control", b"no-store"),
                    (b"cloudflare-cdn-cache-control", b"no-store"),
                ])
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_nocache)


class SelectiveGZipMiddleware:
    """Compress JSON/HTML/JS/CSS payloads >= 1KB with GZip while leaving /api/events SSE untouched."""
    def __init__(self, app):
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=1000, compresslevel=5)

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            path = str(scope.get("path") or "")
            if path not in ("/api/events", "/mcp") and not path.startswith("/api/media/"):
                await self.gzip_app(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = CORSMiddleware(
    SelectiveGZipMiddleware(NoCacheDynamicMiddleware(MCPAuthMiddleware(raw_app))),
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["WWW-Authenticate", "Mcp-Session-Id"],
    allow_private_network=True,
)

if __name__ == "__main__":
    # Initialize DB & perform automatic daily backup on startup
    with hub.get_db() as _db:
        _tok = auth.get_mcp_token(_db)
    try:
        hub.backup_database()
    except Exception:
        pass
    print(f"Content Hub Server: http://{HOST}:{PORT}/")
    print(f"Realtime SSE:       http://{HOST}:{PORT}/api/events")
    print(f"MCP Endpoint:       http://{HOST}:{PORT}/mcp")
    print(f"MCP Bearer Token:   {_tok}")
    uvicorn.run(app, host=HOST, port=PORT, access_log=True)

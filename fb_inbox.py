#!/usr/bin/env python3
"""
Content Hub — Unified Multi-Page Facebook Messenger Inbox & AI Quick-Reply Engine.
Centralizes Messenger conversations across all Fanpages in a Project:
  - Live sync via Meta Graph API v25.0 `/{page_id}/conversations` & `/{conversation_id}`
  - SQLite cache (`fb_conversations_inbox`) for instant multi-page filtering, phone-lead extraction,
    preserved AI drafts, and staff "Mark Resolved" state (auto-reopens when customer sends a new message)
  - Persona-aware AI Pharmacist reply drafting (`hub.call_hub_llm`) reading the last 10 chat turns
  - Direct 1-click reply (text & image attachment) via Meta Messenger Send API `/{page_id}/messages`
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import hub

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY_PATHS: set[str] = set()


def _ensure_inbox_schema(db_path: Path = hub.DB_PATH) -> None:
    key = str(Path(db_path).resolve())
    if key in _SCHEMA_READY_PATHS:
        return
    with _SCHEMA_LOCK:
        if key in _SCHEMA_READY_PATHS:
            return
        with hub.get_db(db_path) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS fb_conversations_inbox (
                    conversation_id TEXT PRIMARY KEY,
                    profile_id TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    channel_name TEXT DEFAULT '',
                    page_id TEXT NOT NULL,
                    customer_id TEXT DEFAULT '',
                    customer_name TEXT DEFAULT 'Khách Messenger',
                    detected_phone TEXT DEFAULT '',
                    last_message TEXT DEFAULT '',
                    last_sender_is_customer INTEGER NOT NULL DEFAULT 0,
                    unread_count INTEGER NOT NULL DEFAULT 0,
                    can_reply INTEGER NOT NULL DEFAULT 1,
                    wait_minutes INTEGER NOT NULL DEFAULT 0,
                    updated_time TEXT NOT NULL DEFAULT '',
                    inbox_url TEXT DEFAULT '',
                    messages_json TEXT NOT NULL DEFAULT '[]',
                    ai_draft_reply TEXT DEFAULT '',
                    resolved_until_time TEXT DEFAULT '',
                    synced_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_fb_conv_profile_updated
                    ON fb_conversations_inbox(profile_id, updated_time DESC);
                CREATE INDEX IF NOT EXISTS idx_fb_conv_channel
                    ON fb_conversations_inbox(profile_id, channel_id);
                """
            )
        _SCHEMA_READY_PATHS.add(key)


def _parse_iso_utc(raw: str) -> dt.datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        norm = s.replace("+0000", "+00:00").replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(norm)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except Exception:
        return None


def _normalize_graph_message(m_obj: dict[str, Any], page_id: str, page_name: str = "") -> dict[str, Any]:
    from_obj = m_obj.get("from") if isinstance(m_obj.get("from"), dict) else {}
    from_id = str(from_obj.get("id") or "").strip()
    from_name = str(from_obj.get("name") or "").strip()
    is_page = bool(
        (from_id and from_id == page_id)
        or (page_name and from_name and from_name.lower() == page_name.strip().lower())
    )
    text = str(m_obj.get("message") or "").strip()
    created_time = str(m_obj.get("created_time") or "").strip()

    attachments: list[dict[str, Any]] = []
    sticker_url = str(m_obj.get("sticker") or "").strip()
    if sticker_url:
        attachments.append({
            "type": "sticker",
            "url": sticker_url,
            "preview_url": sticker_url,
            "name": "Nhãn dán",
        })

    att_wrap = m_obj.get("attachments")
    att_list = (att_wrap.get("data") if isinstance(att_wrap, dict) else None) or []
    for att in att_list:
        if not isinstance(att, dict):
            continue
        mime = str(att.get("mime_type") or "").lower()
        name = str(att.get("name") or "Tệp đính kèm").strip()
        img_d = att.get("image_data") if isinstance(att.get("image_data"), dict) else None
        vid_d = att.get("video_data") if isinstance(att.get("video_data"), dict) else None
        file_u = str(att.get("file_url") or "").strip()
        if img_d and (img_d.get("url") or img_d.get("preview_url")):
            u = str(img_d.get("url") or img_d.get("preview_url") or "")
            p_u = str(img_d.get("preview_url") or u)
            attachments.append({
                "type": "image",
                "url": u,
                "preview_url": p_u,
                "width": int(img_d.get("width") or 0),
                "height": int(img_d.get("height") or 0),
                "name": name,
            })
        elif vid_d and (vid_d.get("url") or vid_d.get("preview_url")):
            attachments.append({
                "type": "video",
                "url": str(vid_d.get("url") or ""),
                "preview_url": str(vid_d.get("preview_url") or ""),
                "name": name,
            })
        elif file_u:
            kind = "image" if mime.startswith("image/") else ("video" if mime.startswith("video/") else "file")
            attachments.append({
                "type": kind,
                "url": file_u,
                "preview_url": file_u if kind == "image" else "",
                "name": name,
            })

    return {
        "id": str(m_obj.get("id") or ""),
        "from_id": from_id,
        "from_name": from_name or (page_name if is_page else "Khách hàng"),
        "is_page": is_page,
        "text": text,
        "created_time": created_time,
        "attachments": attachments,
    }


def _extract_conv_record(
    conv: dict[str, Any],
    profile_id: str,
    channel_id: str,
    channel_name: str,
    page_id: str,
    now_utc: dt.datetime,
) -> dict[str, Any]:
    conv_id = str(conv.get("id") or "").strip()
    upd_raw = str(conv.get("updated_time") or "").strip()
    upd_dt = _parse_iso_utc(upd_raw)
    age_min = max(0, int((now_utc - upd_dt).total_seconds() // 60)) if upd_dt else 0

    customer_id = ""
    customer_name = "Khách hàng Messenger"
    parts = ((conv.get("participants") or {}).get("data")) if isinstance(conv.get("participants"), dict) else []
    for pt in (parts or []):
        if not isinstance(pt, dict):
            continue
        ptid = str(pt.get("id") or "").strip()
        if ptid and ptid != page_id:
            customer_id = ptid
            customer_name = str(pt.get("name") or customer_name).strip()
            break

    raw_msgs = ((conv.get("messages") or {}).get("data")) if isinstance(conv.get("messages"), dict) else []
    norm_desc = [
        _normalize_graph_message(m, page_id=page_id, page_name=channel_name)
        for m in (raw_msgs or [])
        if isinstance(m, dict)
    ]
    # Meta returns newest first -> reverse to chronological order (oldest -> newest) for chat UI
    chronological_msgs = list(reversed(norm_desc))

    unread_cnt = int(conv.get("unread_count") or 0)
    can_reply = 0 if conv.get("can_reply") is False else 1

    last_from_customer = False
    last_preview = ""
    detected_phone = ""

    for m in chronological_msgs:
        if not m["is_page"] and m["text"]:
            ph = hub.detect_customer_phone_in_comment(m["text"])
            if ph:
                detected_phone = ph
        elif not m["is_page"] and not customer_id and m["from_id"]:
            customer_id = m["from_id"]
            if m["from_name"]:
                customer_name = m["from_name"]

    if chronological_msgs:
        newest = chronological_msgs[-1]
        last_from_customer = not bool(newest["is_page"])
        if newest["text"]:
            last_preview = newest["text"][:180]
        elif newest["attachments"]:
            a0 = newest["attachments"][0]["type"]
            lbl = "ảnh" if a0 == "image" else ("video" if a0 == "video" else ("nhãn dán" if a0 == "sticker" else "tệp"))
            last_preview = f"[{('Khách gửi ' if last_from_customer else 'Page gửi ')}{lbl}]"
        else:
            last_preview = "(Tin nhắn đính kèm)"
    elif unread_cnt > 0:
        last_from_customer = True
        last_preview = "(Tin nhắn mới chưa mở)"

    conv_link = str(conv.get("link") or "").strip()
    inbox_url = (
        f"https://www.facebook.com{conv_link}"
        if conv_link.startswith("/")
        else (conv_link or f"https://business.facebook.com/latest/inbox/all?asset_id={page_id}")
    )

    return {
        "conversation_id": conv_id,
        "profile_id": profile_id,
        "channel_id": channel_id,
        "channel_name": channel_name,
        "page_id": page_id,
        "customer_id": customer_id,
        "customer_name": customer_name,
        "detected_phone": detected_phone,
        "last_message": last_preview,
        "last_sender_is_customer": 1 if last_from_customer else 0,
        "unread_count": unread_cnt,
        "can_reply": can_reply,
        "wait_minutes": age_min if last_from_customer else 0,
        "updated_time": upd_raw,
        "inbox_url": inbox_url,
        "messages": chronological_msgs,
    }


def _hydrate_conv_row(row: Any, include_messages: bool = False, now_utc: dt.datetime | None = None) -> dict[str, Any]:
    d = dict(row)
    now_ref = now_utc or dt.datetime.now(dt.timezone.utc)
    upd_dt = _parse_iso_utc(d.get("updated_time", ""))
    live_age_min = max(0, int((now_ref - upd_dt).total_seconds() // 60)) if upd_dt else int(d.get("wait_minutes") or 0)

    resolved_until = str(d.get("resolved_until_time") or "").strip()
    is_resolved = bool(resolved_until and resolved_until >= str(d.get("updated_time") or "").strip())
    within_24h = bool(upd_dt and (now_ref - upd_dt).total_seconds() <= 24 * 3600)
    within_7d = bool(upd_dt and (now_ref - upd_dt).total_seconds() <= 7 * 24 * 3600)
    # Only count conversations within Meta's 7-day HUMAN_AGENT reply window as actionable 'needs_reply';
    # older historical threads remain accessible under 'all' without polluting the active reply queue.
    needs_reply = bool(d.get("last_sender_is_customer")) and not is_resolved and within_7d
    wait_min = live_age_min if needs_reply else 0

    out: dict[str, Any] = {
        "conversation_id": d["conversation_id"],
        "profile_id": d["profile_id"],
        "channel_id": d["channel_id"],
        "channel_name": d.get("channel_name") or d["page_id"],
        "page_id": d["page_id"],
        "customer_id": d.get("customer_id") or "",
        "customer_name": d.get("customer_name") or "Khách Messenger",
        "detected_phone": d.get("detected_phone") or "",
        "last_message": d.get("last_message") or "",
        "last_sender_is_customer": bool(d.get("last_sender_is_customer")),
        "is_resolved": is_resolved,
        "needs_reply": needs_reply,
        "is_sla_breached": bool(needs_reply and 10 <= wait_min <= 24 * 60),
        "unread_count": int(d.get("unread_count") or 0),
        "can_reply": bool(d.get("can_reply", 1)),
        "within_24h": within_24h,
        "age_minutes": live_age_min,
        "wait_minutes": wait_min,
        "updated_time": d.get("updated_time") or "",
        "inbox_url": d.get("inbox_url") or "",
        "ai_draft_reply": d.get("ai_draft_reply") or "",
        "synced_at": d.get("synced_at") or "",
    }
    if include_messages:
        try:
            out["messages"] = json.loads(d.get("messages_json") or "[]")
        except Exception:
            out["messages"] = []
    return out


def refresh_sla_snapshot_from_inbox_cache(profile_id: str = "", sla_minutes: int = 10, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    """Keep `settings('fb_inbox_sla_snapshot')` synchronized immediately when staff replies or resolves a thread."""
    _ensure_inbox_schema(db_path)
    now_utc = dt.datetime.now(dt.timezone.utc)
    sla_min = max(3, int(sla_minutes or 10))
    with hub.get_db(db_path) as db:
        rows = db.execute(
            "SELECT * FROM fb_conversations_inbox WHERE last_sender_is_customer = 1 ORDER BY updated_time DESC LIMIT 200"
        ).fetchall()

    breached: list[dict[str, Any]] = []
    for r in rows:
        item = _hydrate_conv_row(r, include_messages=False, now_utc=now_utc)
        if not item["needs_reply"]:
            continue
        if item["wait_minutes"] < sla_min or item["wait_minutes"] > 24 * 60:
            continue
        breached.append({
            "conversation_id": item["conversation_id"],
            "profile_id": item["profile_id"],
            "channel_id": item["channel_id"],
            "channel_name": item["channel_name"],
            "page_id": item["page_id"],
            "customer_name": item["customer_name"],
            "last_message": item["last_message"],
            "wait_minutes": item["wait_minutes"],
            "unread_count": item["unread_count"],
            "inbox_url": item["inbox_url"],
            "updated_time": item["updated_time"],
        })

    breached.sort(key=lambda x: x["wait_minutes"], reverse=True)
    snap = {
        "ok": True,
        "checked_at": hub._now(),
        "sla_minutes": sla_min,
        "breached_count": len(breached),
        "waiting_threads": breached[:25],
    }
    with hub.get_db(db_path) as db:
        db.execute(
            "INSERT INTO settings(key, value) VALUES('fb_inbox_sla_snapshot', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(snap, ensure_ascii=False),),
        )
    if profile_id and profile_id != "all":
        scoped = [t for t in snap["waiting_threads"] if t.get("profile_id") == profile_id]
        return {**snap, "breached_count": len(scoped), "waiting_threads": scoped}
    return snap


def sync_facebook_conversations_via_graph_api(
    profile_id: str = "",
    channel_id: str = "",
    limit_per_page: int = 22,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    Pull recent Messenger conversations across all tokenized Fanpages in `profile_id` (or a single `channel_id`),
    persist into `fb_conversations_inbox`, and synchronize the SLA snapshot.
    """
    _ensure_inbox_schema(db_path)
    profs = [hub.get_profile(profile_id, db_path=db_path)] if (profile_id or "").strip() else hub.list_profiles(db_path=db_path)
    now_utc = dt.datetime.now(dt.timezone.utc)
    now_str = hub._now()
    lim = max(5, min(int(limit_per_page or 22), 40))

    pages_synced = 0
    convs_synced = 0
    errors: list[dict[str, str]] = []
    upserted_records: list[dict[str, Any]] = []

    fields_full = (
        "id,updated_time,unread_count,can_reply,link,participants,"
        "messages.limit(15){id,from,message,created_time,sticker,attachments{id,mime_type,name,file_url,image_data,video_data}}"
    )
    fields_fallback = "id,updated_time,unread_count,link,participants,messages.limit(12){id,from,message,created_time}"

    for pr in profs:
        pid = pr["id"]
        _, _, raw_chs = hub._get_raw_profile_channels(pid, db_path=db_path)
        for ch in raw_chs:
            if ch.get("platform") != "fb" or ch.get("active") is False or ch.get("token_health") == "expired":
                continue
            if channel_id and str(ch.get("id") or "") != channel_id:
                continue
            tok = str(ch.get("access_token") or "").strip()
            page_id = hub._extract_fb_page_id_from_channel(ch)
            if not tok or not page_id:
                continue
            pages_synced += 1
            ch_name = str(ch.get("name") or page_id).strip()
            try:
                try:
                    resp = hub._graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/conversations",
                        method="GET",
                        form_fields={"fields": fields_full, "limit": str(lim), "access_token": tok},
                        timeout=25,
                    )
                except Exception:
                    resp = hub._graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/conversations",
                        method="GET",
                        form_fields={"fields": fields_fallback, "limit": str(lim), "access_token": tok},
                        timeout=22,
                    )
                for conv in (resp.get("data") if isinstance(resp.get("data"), list) else []):
                    if not isinstance(conv, dict) or not conv.get("id"):
                        continue
                    rec = _extract_conv_record(
                        conv=conv,
                        profile_id=pid,
                        channel_id=str(ch["id"]),
                        channel_name=ch_name,
                        page_id=page_id,
                        now_utc=now_utc,
                    )
                    upserted_records.append(rec)
                    convs_synced += 1
            except Exception as exc:
                err_s = str(exc)[:200]
                if hub.is_meta_token_auth_error(err_s):
                    hub.mark_channel_token_health(pid, str(ch.get("id") or ""), "expired", err_s, db_path=db_path)
                errors.append({"channel": ch_name, "error": err_s})

    if upserted_records:
        with hub.get_db(db_path) as db:
            for rec in upserted_records:
                existing = db.execute(
                    "SELECT updated_time, messages_json, detected_phone FROM fb_conversations_inbox WHERE conversation_id=?",
                    (rec["conversation_id"],),
                ).fetchone()
                msgs_to_save = rec["messages"]
                # Preserve deeper cached history if updated_time hasn't changed and existing had more messages
                if existing and existing["updated_time"] == rec["updated_time"]:
                    try:
                        prev_msgs = json.loads(existing["messages_json"] or "[]")
                        if len(prev_msgs) > len(msgs_to_save):
                            msgs_to_save = prev_msgs
                    except Exception:
                        pass
                eff_phone = rec["detected_phone"] or (existing["detected_phone"] if existing else "")
                db.execute(
                    """
                    INSERT INTO fb_conversations_inbox (
                        conversation_id, profile_id, channel_id, channel_name, page_id,
                        customer_id, customer_name, detected_phone, last_message,
                        last_sender_is_customer, unread_count, can_reply, wait_minutes,
                        updated_time, inbox_url, messages_json, synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(conversation_id) DO UPDATE SET
                        profile_id = excluded.profile_id,
                        channel_id = excluded.channel_id,
                        channel_name = excluded.channel_name,
                        page_id = excluded.page_id,
                        customer_id = CASE WHEN excluded.customer_id != '' THEN excluded.customer_id ELSE fb_conversations_inbox.customer_id END,
                        customer_name = CASE WHEN excluded.customer_name != '' THEN excluded.customer_name ELSE fb_conversations_inbox.customer_name END,
                        detected_phone = ?,
                        last_message = excluded.last_message,
                        last_sender_is_customer = excluded.last_sender_is_customer,
                        unread_count = excluded.unread_count,
                        can_reply = excluded.can_reply,
                        wait_minutes = excluded.wait_minutes,
                        updated_time = excluded.updated_time,
                        inbox_url = excluded.inbox_url,
                        messages_json = ?,
                        synced_at = excluded.synced_at
                    """,
                    (
                        rec["conversation_id"],
                        rec["profile_id"],
                        rec["channel_id"],
                        rec["channel_name"],
                        rec["page_id"],
                        rec["customer_id"],
                        rec["customer_name"],
                        eff_phone,
                        rec["last_message"],
                        rec["last_sender_is_customer"],
                        rec["unread_count"],
                        rec["can_reply"],
                        rec["wait_minutes"],
                        rec["updated_time"],
                        rec["inbox_url"],
                        json.dumps(msgs_to_save, ensure_ascii=False),
                        now_str,
                        eff_phone,
                        json.dumps(msgs_to_save, ensure_ascii=False),
                    ),
                )

    sla_snap = refresh_sla_snapshot_from_inbox_cache(profile_id=profile_id, db_path=db_path)
    return {
        "ok": True,
        "pages_synced": pages_synced,
        "conversations_synced": convs_synced,
        "sla_snapshot": sla_snap,
        "errors": errors,
    }


def list_facebook_conversations(
    profile_id: str,
    channel_id: str = "",
    filter_mode: str = "all",
    search: str = "",
    allowed_channel_ids: set[str] | None = None,
    limit: int = 100,
    auto_sync_if_empty: bool = True,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    _ensure_inbox_schema(db_path)
    now_utc = dt.datetime.now(dt.timezone.utc)
    with hub.get_db(db_path) as db:
        rows = db.execute(
            "SELECT * FROM fb_conversations_inbox WHERE profile_id = ? ORDER BY updated_time DESC LIMIT 250",
            (profile_id,),
        ).fetchall()

    if not rows and auto_sync_if_empty and profile_id:
        try:
            sync_facebook_conversations_via_graph_api(profile_id=profile_id, channel_id=channel_id, limit_per_page=20, db_path=db_path)
            with hub.get_db(db_path) as db:
                rows = db.execute(
                    "SELECT * FROM fb_conversations_inbox WHERE profile_id = ? ORDER BY updated_time DESC LIMIT 250",
                    (profile_id,),
                ).fetchall()
        except Exception:
            rows = []

    all_hydrated = [_hydrate_conv_row(r, include_messages=False, now_utc=now_utc) for r in rows]
    if allowed_channel_ids is not None:
        all_hydrated = [c for c in all_hydrated if c["channel_id"] in allowed_channel_ids]

    # Compute per-channel and global counts BEFORE applying channel/filter/search so filter pills show live badges
    by_channel_counts: dict[str, dict[str, int]] = {}
    unanswered_total = 0
    sla_total = 0
    phone_leads_total = 0
    for c in all_hydrated:
        cid = c["channel_id"]
        b = by_channel_counts.setdefault(cid, {"total": 0, "unanswered": 0, "sla": 0})
        b["total"] += 1
        if c["needs_reply"]:
            b["unanswered"] += 1
            unanswered_total += 1
        if c["is_sla_breached"]:
            b["sla"] += 1
            sla_total += 1
        if c["detected_phone"]:
            phone_leads_total += 1

    filtered = all_hydrated
    if channel_id:
        filtered = [c for c in filtered if c["channel_id"] == channel_id]

    f_mode = (filter_mode or "all").strip().lower()
    if f_mode == "unanswered":
        filtered = [c for c in filtered if c["needs_reply"]]
    elif f_mode == "sla":
        filtered = [c for c in filtered if c["is_sla_breached"]]
    elif f_mode == "phone":
        filtered = [c for c in filtered if bool(c["detected_phone"])]

    q = (search or "").strip().lower()
    if q:
        filtered = [
            c for c in filtered
            if q in c["customer_name"].lower()
            or q in c["last_message"].lower()
            or q in c["detected_phone"].lower()
            or q in c["channel_name"].lower()
        ]

    # Sort: inside 'unanswered' or 'sla', keep newest active threads at top (with <24h prioritized over old stale threads)
    if f_mode in ("unanswered", "sla"):
        filtered.sort(key=lambda c: (1 if c["within_24h"] else 0, c["updated_time"]), reverse=True)
    else:
        filtered.sort(key=lambda c: c["updated_time"], reverse=True)

    return {
        "ok": True,
        "summary": {
            "total": len(all_hydrated),
            "unanswered": unanswered_total,
            "sla_breached": sla_total,
            "phone_leads": phone_leads_total,
            "by_channel": by_channel_counts,
        },
        "conversations": filtered[: max(1, min(int(limit or 100), 200))],
    }


def get_facebook_conversation_detail(
    conversation_id: str,
    refresh_live: bool = True,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    _ensure_inbox_schema(db_path)
    cid = (conversation_id or "").strip()
    with hub.get_db(db_path) as db:
        row = db.execute("SELECT * FROM fb_conversations_inbox WHERE conversation_id=?", (cid,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy hội thoại '{cid}'.")

    existing = dict(row)
    if refresh_live:
        _, _, raw_chs = hub._get_raw_profile_channels(existing["profile_id"], db_path=db_path)
        ch = next((c for c in raw_chs if c.get("id") == existing["channel_id"]), None)
        tok = str((ch or {}).get("access_token") or "").strip()
        page_id = hub._extract_fb_page_id_from_channel(ch) if ch else existing["page_id"]
        if tok and page_id:
            try:
                fields_deep = (
                    "id,updated_time,unread_count,can_reply,link,participants,"
                    "messages.limit(30){id,from,message,created_time,sticker,attachments{id,mime_type,name,file_url,image_data,video_data}}"
                )
                conv = hub._graph_api_request(
                    f"https://graph.facebook.com/v25.0/{cid}",
                    method="GET",
                    form_fields={"fields": fields_deep, "access_token": tok},
                    timeout=20,
                )
                if isinstance(conv, dict) and conv.get("id"):
                    now_utc = dt.datetime.now(dt.timezone.utc)
                    rec = _extract_conv_record(
                        conv=conv,
                        profile_id=existing["profile_id"],
                        channel_id=existing["channel_id"],
                        channel_name=str((ch or {}).get("name") or existing["channel_name"] or page_id),
                        page_id=page_id,
                        now_utc=now_utc,
                    )
                    eff_phone = rec["detected_phone"] or existing.get("detected_phone") or ""
                    with hub.get_db(db_path) as db:
                        db.execute(
                            """
                            UPDATE fb_conversations_inbox
                            SET customer_id = CASE WHEN ? != '' THEN ? ELSE customer_id END,
                                customer_name = CASE WHEN ? != '' THEN ? ELSE customer_name END,
                                detected_phone = ?,
                                last_message = ?,
                                last_sender_is_customer = ?,
                                unread_count = ?,
                                can_reply = ?,
                                wait_minutes = ?,
                                updated_time = ?,
                                inbox_url = ?,
                                messages_json = ?,
                                synced_at = ?
                            WHERE conversation_id = ?
                            """,
                            (
                                rec["customer_id"], rec["customer_id"],
                                rec["customer_name"], rec["customer_name"],
                                eff_phone,
                                rec["last_message"],
                                rec["last_sender_is_customer"],
                                rec["unread_count"],
                                rec["can_reply"],
                                rec["wait_minutes"],
                                rec["updated_time"],
                                rec["inbox_url"],
                                json.dumps(rec["messages"], ensure_ascii=False),
                                hub._now(),
                                cid,
                            ),
                        )
                        row = db.execute("SELECT * FROM fb_conversations_inbox WHERE conversation_id=?", (cid,)).fetchone()
            except Exception:
                pass

    return {"ok": True, "conversation": _hydrate_conv_row(row, include_messages=True)}


def mark_facebook_conversation_resolved(
    conversation_id: str,
    resolved: bool = True,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    Mark a conversation as handled without sending an unnecessary reply (e.g. customer ended with 'cảm ơn shop' or a sticker).
    Automatically reopens if `updated_time` advances later when customer sends a new message.
    """
    _ensure_inbox_schema(db_path)
    cid = (conversation_id or "").strip()
    with hub.get_db(db_path) as db:
        row = db.execute("SELECT * FROM fb_conversations_inbox WHERE conversation_id=?", (cid,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy hội thoại '{cid}'.")
        res_ts = str(row["updated_time"] or hub._now()) if resolved else ""
        db.execute(
            "UPDATE fb_conversations_inbox SET resolved_until_time = ?, unread_count = CASE WHEN ? != '' THEN 0 ELSE unread_count END WHERE conversation_id = ?",
            (res_ts, res_ts, cid),
        )
        updated_row = db.execute("SELECT * FROM fb_conversations_inbox WHERE conversation_id=?", (cid,)).fetchone()

    sla_snap = refresh_sla_snapshot_from_inbox_cache(profile_id=updated_row["profile_id"], db_path=db_path)
    return {
        "ok": True,
        "conversation": _hydrate_conv_row(updated_row, include_messages=True),
        "sla_snapshot": sla_snap,
    }


def generate_ai_messenger_reply(
    conversation_id: str,
    intent_hint: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    Draft a natural, clinical 1:1 Messenger reply tailored to the specific Fanpage's Persona
    and the last 12 messages of the conversation.
    """
    detail = get_facebook_conversation_detail(conversation_id, refresh_live=False, db_path=db_path)["conversation"]
    prof = hub.get_profile(detail["profile_id"], db_path=db_path)
    ch = next((c for c in (prof.get("channels") or []) if c.get("id") == detail["channel_id"]), None)
    persona = str((ch or {}).get("persona") or "").strip()
    b_voice = str(prof.get("brand_voice") or "").strip()

    msgs = (detail.get("messages") or [])[-12:]
    transcript_lines: list[str] = []
    for m in msgs:
        speaker = f"Page ({detail['channel_name']})" if m.get("is_page") else f"Khách ({detail['customer_name']})"
        att_notes = ""
        if m.get("attachments"):
            kinds = [a.get("type", "tệp") for a in m["attachments"]]
            att_notes = f" [Đính kèm: {', '.join(kinds)}]"
        body_txt = str(m.get("text") or "").strip()
        transcript_lines.append(f"- {speaker}: {body_txt}{att_notes}".strip())

    transcript_text = "\n".join(transcript_lines) or f"- Khách ({detail['customer_name']}): {detail.get('last_message', '')}"
    clean_hint = str(intent_hint or "").strip()

    sys_prompt = (
        "Bạn là Dược sĩ / Chuyên viên tư vấn trực hộp thư Messenger thực chiến của hệ thống Nhà thuốc & Spa Da liễu.\n"
        f"- Dự án: {prof.get('name', '')}\n"
        f"- Brand Voice gốc: {b_voice or 'Dược sĩ chuẩn y khoa, tư vấn 1:1 tận tâm, minh bạch giá & sản phẩm chính hãng. 01 Vạn Thuỷ Tú, Phan Thiết · 0964.787.144'}\n"
        f"- Fanpage đang nhắn: {detail['channel_name']}\n"
        f"- Vai diễn riêng của Fanpage này: {persona or 'Dược sĩ tư vấn 1:1 ấm áp, đi thẳng vào tình trạng da và nhu cầu thật của khách.'}\n"
        "QUY TẮC NHẮN TIN MESSENGER 1:1:\n"
        "1. Nhắn tự nhiên như người thật đang chat trên điện thoại: ngắn gọn 2–4 câu ngắn, tách dòng thoáng dễ đọc, tuyệt đối không viết văn bản dài dòng hay liệt kê dấu gạch đầu dòng kiểu robot.\n"
        "2. Trả lời trực diện câu hỏi cuối cùng của khách. Nếu khách hỏi sản phẩm/dịch vụ trị mụn, peel, phục hồi: giải thích ngắn gọn đúng chuyên môn, gợi ý khách gửi ảnh vùng da cam thường hoặc hỏi 1 câu trọng tâm (tình trạng da hiện tại / sản phẩm đang bôi / khung giờ rảnh ghé 01 Vạn Thuỷ Tú để Dược sĩ soi da trực tiếp).\n"
        "3. Không cam kết khỏi 100% / trị dứt điểm vĩnh viễn.\n"
        "4. Chỉ xuất đúng nội dung tin nhắn để gửi cho khách, không bọc ngoặc kép, không giải thích thêm."
    )
    user_prompt = (
        f"Lịch sử chat Messenger gần nhất với khách [{detail['customer_name']}]:\n"
        f"{transcript_text}\n\n"
        + (f"Yêu cầu / ý đồ trả lời cụ thể từ nhân sự trực Page: {clean_hint}\n\n" if clean_hint else "")
        + "Hãy soạn tin nhắn phản hồi tiếp theo chuẩn nhất:"
    )

    reply_txt, model_tag = hub.call_hub_llm(
        system_prompt=sys_prompt,
        user_prompt=user_prompt,
        temperature=0.35,
        max_tokens=360,
        json_mode=False,
        db_path=db_path,
    )
    clean_rep = reply_txt.strip().strip('"').strip("“”")
    with hub.get_db(db_path) as db:
        db.execute(
            "UPDATE fb_conversations_inbox SET ai_draft_reply = ? WHERE conversation_id = ?",
            (clean_rep, detail["conversation_id"]),
        )
    detail["ai_draft_reply"] = clean_rep
    return {
        "ok": True,
        "model_used": model_tag,
        "reply_text": clean_rep,
        "conversation": detail,
    }


def save_messenger_draft(
    conversation_id: str,
    draft_text: str,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    _ensure_inbox_schema(db_path)
    cid = (conversation_id or "").strip()
    with hub.get_db(db_path) as db:
        db.execute("UPDATE fb_conversations_inbox SET ai_draft_reply = ? WHERE conversation_id = ?", (draft_text or "", cid))
    return {"ok": True, "conversation_id": cid, "ai_draft_reply": draft_text or ""}


def _post_meta_json(url: str, payload: dict[str, Any], token: str, timeout: int = 25) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(err_body)
            err_obj = err_json.get("error") or {}
            code = err_obj.get("code", e.code)
            sub = err_obj.get("error_subcode", "")
            msg = err_obj.get("message") or err_body
            raise RuntimeError(f"Meta Send API ({code}/{sub}): {msg}") from e
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError(f"Meta Send API HTTP {e.code}: {err_body[:220]}") from e


def send_facebook_messenger_reply(
    conversation_id: str,
    message_text: str = "",
    image_media_item: dict[str, Any] | None = None,
    public_base_url: str = "",
    actor: str = "human",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    Send a text reply (and/or an image attachment) directly to the customer on Messenger
    via Meta Graph API v25.0 `POST /{page_id}/messages`.
    """
    _ensure_inbox_schema(db_path)
    cid = (conversation_id or "").strip()
    clean_text = (message_text or "").strip()
    has_img = isinstance(image_media_item, dict) and bool(image_media_item.get("url") or image_media_item.get("rel_path"))
    if not clean_text and not has_img:
        raise ValueError("Vui lòng nhập nội dung tin nhắn hoặc đính kèm ảnh trước khi gửi.")

    detail = get_facebook_conversation_detail(cid, refresh_live=False, db_path=db_path)["conversation"]
    _, _, raw_chs = hub._get_raw_profile_channels(detail["profile_id"], db_path=db_path)
    ch = next((c for c in raw_chs if c.get("id") == detail["channel_id"]), None)
    tok = str((ch or {}).get("access_token") or "").strip()
    page_id = hub._extract_fb_page_id_from_channel(ch) if ch else detail["page_id"]
    if not tok or not page_id:
        raise ValueError(f"Fanpage '{detail['channel_name']}' chưa gắn Page Access Token.")

    customer_id = str(detail.get("customer_id") or "").strip()
    if not customer_id:
        refreshed = get_facebook_conversation_detail(cid, refresh_live=True, db_path=db_path)["conversation"]
        customer_id = str(refreshed.get("customer_id") or "").strip()
    if not customer_id:
        raise ValueError("Không xác định được mã người nhận (PSID) của hội thoại này — hãy bấm Mở trên Meta Suite.")

    send_endpoint = f"https://graph.facebook.com/v25.0/{page_id}/messages"
    sent_results: list[dict[str, Any]] = []
    appended_msgs: list[dict[str, Any]] = list(detail.get("messages") or [])
    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")

    def _deliver_one_message_obj(msg_payload: dict[str, Any], file_tuple: tuple[str, str, bytes, str] | None = None) -> dict[str, Any]:
        if file_tuple is not None:
            try:
                return hub._graph_api_request(
                    send_endpoint,
                    method="POST",
                    form_fields={
                        "recipient": json.dumps({"id": customer_id}),
                        "messaging_type": "RESPONSE",
                        "message": json.dumps(msg_payload),
                        "access_token": tok,
                    },
                    file_tuple=file_tuple,
                    timeout=45,
                )
            except Exception as exc:
                err_low = str(exc).lower()
                if "outside of allowed window" in err_low or "2018278" in err_low or "(10/" in err_low or "(#10)" in err_low:
                    try:
                        return hub._graph_api_request(
                            send_endpoint,
                            method="POST",
                            form_fields={
                                "recipient": json.dumps({"id": customer_id}),
                                "messaging_type": "MESSAGE_TAG",
                                "tag": "HUMAN_AGENT",
                                "message": json.dumps(msg_payload),
                                "access_token": tok,
                            },
                            file_tuple=file_tuple,
                            timeout=45,
                        )
                    except Exception:
                        raise ValueError(
                            "Khách nhắn đã quá cửa sổ 24 giờ của Meta API — bấm nút 'Meta Suite ↗' ở góc phải để nhắn trực tiếp."
                        ) from exc
                raise

        base_body = {
            "recipient": {"id": customer_id},
            "messaging_type": "RESPONSE",
            "message": msg_payload,
        }
        try:
            return _post_meta_json(send_endpoint, base_body, token=tok, timeout=25)
        except Exception as exc:
            err_low = str(exc).lower()
            if "outside of allowed window" in err_low or "2018278" in err_low or "(10/" in err_low or "(#10)" in err_low:
                try:
                    tag_body = {
                        "recipient": {"id": customer_id},
                        "messaging_type": "MESSAGE_TAG",
                        "tag": "HUMAN_AGENT",
                        "message": msg_payload,
                    }
                    return _post_meta_json(send_endpoint, tag_body, token=tok, timeout=25)
                except Exception:
                    raise ValueError(
                        "Khách nhắn đã quá cửa sổ 24 giờ của Meta API — bấm nút 'Meta Suite ↗' ở góc phải để nhắn trực tiếp."
                    ) from exc
            raise

    # 1. Send image attachment first (if attached)
    if has_img and image_media_item is not None:
        resolved_img = hub._resolve_local_media_bytes_for_api(image_media_item)
        img_url_disp = str(image_media_item.get("url") or "")
        if resolved_img:
            fname, fbytes, fmime = resolved_img
            img_res = _deliver_one_message_obj(
                {"attachment": {"type": "image", "payload": {"is_reusable": False}}},
                file_tuple=("filedata", fname, fbytes, fmime),
            )
            sent_results.append(img_res)
        elif img_url_disp:
            full_u = img_url_disp if img_url_disp.startswith("http") else f"{public_base_url.rstrip('/')}/{img_url_disp.lstrip('/')}"
            img_res = _deliver_one_message_obj(
                {"attachment": {"type": "image", "payload": {"url": full_u, "is_reusable": False}}}
            )
            sent_results.append(img_res)

        appended_msgs.append({
            "id": str((sent_results[-1] if sent_results else {}).get("message_id") or f"local_img_{int(time.time())}"),
            "from_id": page_id,
            "from_name": detail["channel_name"],
            "is_page": True,
            "text": "",
            "created_time": now_iso,
            "attachments": [{"type": "image", "url": img_url_disp, "preview_url": img_url_disp, "name": "Ảnh gửi khách"}],
        })

    # 2. Send text reply
    if clean_text:
        txt_res = _deliver_one_message_obj({"text": clean_text})
        sent_results.append(txt_res)
        appended_msgs.append({
            "id": str(txt_res.get("message_id") or f"local_msg_{int(time.time())}"),
            "from_id": page_id,
            "from_name": detail["channel_name"],
            "is_page": True,
            "text": clean_text,
            "created_time": now_iso,
            "attachments": [],
        })

    preview_after = clean_text[:180] if clean_text else "[Page gửi ảnh]"
    with hub.get_db(db_path) as db:
        db.execute(
            """
            UPDATE fb_conversations_inbox
            SET last_message = ?,
                last_sender_is_customer = 0,
                unread_count = 0,
                wait_minutes = 0,
                updated_time = ?,
                messages_json = ?,
                ai_draft_reply = '',
                resolved_until_time = ?,
                synced_at = ?
            WHERE conversation_id = ?
            """,
            (
                preview_after,
                now_iso,
                json.dumps(appended_msgs[-40:], ensure_ascii=False),
                now_iso,
                hub._now(),
                cid,
            ),
        )
        updated_row = db.execute("SELECT * FROM fb_conversations_inbox WHERE conversation_id=?", (cid,)).fetchone()

    sla_snap = refresh_sla_snapshot_from_inbox_cache(profile_id=detail["profile_id"], db_path=db_path)
    return {
        "ok": True,
        "delivery": "fb_messenger_api",
        "sent": sent_results,
        "conversation": _hydrate_conv_row(updated_row, include_messages=True),
        "sla_snapshot": sla_snap,
    }

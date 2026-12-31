#!/usr/bin/env python3
"""
Gemini Project Workspace & Collaboration Bridge (1:1 parity with GPT Project/Chat + Gemini-native advantages).

Enables Gemini (Gemini Web Custom MCP + Gemini Gems, Gemini CLI, Google AI Studio, Vertex AI Extensions)
to enter and operate directly inside any user's authorized Khải Hoàn Hub Project Frame ("Khung Dự Án"):
  1) 1-call zero-popup Read-Only Project Frame Snapshot (`get_project_frame_snapshot` / MCP `hub_get_project_frame`
     / `GET /api/gemini/project-frame`): authorized projects, channels & personas, active Skills ([CORE] + [DAILY_LEARNINGS]),
     missing post slots today, active posts (`#KH-xxx`, `photo_brief`, `media_urls`, `next_actor`), Gemini's pending turns,
     and in-stock Web Derma/Pharma products (`WD-*`, `WP-*`).
  2) Unified Single/Batch Post Creator & Editor (`save_project_posts` / `POST /api/gemini/posts` & `POST /api/gpt/posts`
     / MCP `hub_gemini_save_project_work`): tags `owner_agent="gemini"`, runs medical/Hook audit, supports `product_ref`
     auto-image ingestion or `next_actor="anti"` Eagle photo handoff.
  3) Gemini Multimodal Inline Image Extractor (`extract_gemini_media_bytes`): accepts `inline_data` / `inlineData`
     (`{mime_type, data}`), `parts`, `images_base64`, `image_base64`, and `image_url(s)` with 100% C2PA/SynthID-EXIF stripping.
  4) Strict OpenAPI 3.0.3 Schema (`build_gemini_openapi_schema` / `/openapi-gemini.json`) required by Google Gemini
     Extensions, Vertex AI Agent Builder, and AI Studio alongside OpenAPI 3.1.0 (`/openapi.json`) for ChatGPT.
"""

from __future__ import annotations

import base64
import time
from pathlib import Path
from typing import Any

import auth
import hub


def get_gemini_oauth_credentials(conn) -> dict[str, str]:
    """Return pre-registered OAuth 2.1 Client ID & Secret for Gemini Web Manual OAuth mode."""
    sec_row = conn.execute("SELECT value FROM settings WHERE key='oauth_default_client_secret'").fetchone()
    secret = str(sec_row["value"] if sec_row else "").strip()
    return {
        "client_id": "khaihoan_gemini_mcp",
        "client_secret": secret,
    }


def get_user_gemini_connection_status(conn, user_id: str) -> dict[str, Any]:
    """Check whether this user already has an active persistent Gemini OAuth connection on Hub."""
    uid = str(user_id or "").strip()
    if not uid:
        return {"connected": False, "active_tokens": 0, "last_used_at": "", "created_at": ""}
    now_ts = int(time.time())
    rows = conn.execute(
        """
        SELECT client_id, last_used_at, created_at
        FROM oauth_tokens
        WHERE user_id = ? AND revoked = 0 AND expires_at > ?
        ORDER BY COALESCE(NULLIF(last_used_at, ''), created_at) DESC
        """,
        (uid, now_ts),
    ).fetchall()
    if not rows:
        return {"connected": False, "active_tokens": 0, "last_used_at": "", "created_at": ""}
    top = rows[0]
    return {
        "connected": True,
        "active_tokens": len(rows),
        "last_used_at": str(top["last_used_at"] or ""),
        "created_at": str(top["created_at"] or ""),
        "client_id": str(top["client_id"] or ""),
    }


def resolve_default_agent_name(mcp_user: dict[str, Any] | None, explicit_owner: str = "", fallback: str = "anti") -> str:
    clean = str(explicit_owner or "").strip()
    if clean:
        return clean
    if mcp_user:
        if mcp_user.get("oauth_client_id"):
            return "gemini"
        tok_name = str(mcp_user.get("token_name") or "").lower()
        if "gemini" in tok_name:
            return "gemini"
        if "gpt" in tok_name:
            return "gpt"
        return str(mcp_user.get("username") or fallback)
    return fallback


def format_project_post_payload(post: dict[str, Any], base_url: str, full: bool = False) -> dict[str, Any]:
    pm = post.get("platform_meta") if isinstance(post.get("platform_meta"), dict) else {}
    media_out = []
    for idx, m in enumerate(post.get("media") or []):
        if not isinstance(m, dict):
            continue
        raw_u = str(m.get("url") or "")
        pub_u = f"{base_url}{raw_u}" if (base_url and raw_u.startswith("/")) else raw_u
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


def get_project_frame_snapshot(
    user: dict[str, Any] | None,
    profile_id: str = "",
    channel_id: str = "",
    platform: str = "",
    status: str = "",
    date_str: str = "",
    limit: int = 35,
    include_products: bool = True,
    base_url: str = "https://hub.khaihoanderma.com",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    1-Call Read-Only Project Frame ("Khung Dự Án") Snapshot for Gemini / GPT / Anti.
    Strictly scoped to `user`'s `allowed_profiles` and `allowed_channels`.
    """
    pid = str(profile_id or "").strip()
    cid = str(channel_id or "").strip()
    plat = str(platform or "").strip().lower()
    st = str(status or "").strip().lower()
    eff_limit = min(max(int(limit or 35), 1), 100)
    is_mgr = (not user) or (user.get("role") in ("admin", "manager"))

    if pid and user and not is_mgr and not auth.can_access_profile(user, pid):
        raise PermissionError(f"Tài khoản @{user.get('username','')} không được phân quyền Dự án '{pid}'.")

    all_profs = hub.list_profiles(db_path=db_path)
    projects_out: list[dict[str, Any]] = []
    allowed_pids: set[str] = set()

    for pr in all_profs:
        if pid and pr["id"] != pid:
            continue
        if user and not is_mgr and not auth.can_access_profile(user, pr["id"]):
            continue
        allowed_pids.add(pr["id"])
        chs = []
        for c in (pr.get("channels") or []):
            if not c.get("active", True):
                continue
            if user and not is_mgr and not auth.can_access_channel(user, pr["id"], c["id"], require_channel=True):
                continue
            if plat and str(c.get("platform") or "").lower() != plat:
                continue
            if cid and c.get("id") != cid:
                continue
            chs.append({
                "id": c["id"],
                "platform": c.get("platform", "fb"),
                "name": c.get("name", ""),
                "persona": c.get("persona", ""),
                "url": c.get("url", ""),
            })
        projects_out.append({
            "id": pr["id"],
            "name": pr.get("name", pr["id"]),
            "code_prefix": pr.get("code_prefix", ""),
            "eagle_tag": pr.get("eagle_tag", ""),
            "brand_voice": pr.get("brand_voice", ""),
            "channels": chs,
        })

    posts_raw = hub.list_posts(date_str=date_str, profile_id=pid, status=st, db_path=db_path)
    filtered_posts: list[dict[str, Any]] = []
    for p in posts_raw:
        if p.get("profile_id") not in allowed_pids:
            continue
        if user and not is_mgr and not auth.can_access_channel(user, p["profile_id"], p.get("channel_id", ""), require_channel=True):
            continue
        if cid and p.get("channel_id") != cid:
            continue
        if plat and str(p.get("platform") or "").lower() != plat:
            continue
        filtered_posts.append(p)

    # Production queue (missing slots today + anti-duplicate hooks)
    try:
        fb_q = hub.get_fb_production_queue(profile_id=pid, date_str=date_str, limit=25, db_path=db_path)
        missing_pages = [
            m for m in (fb_q.get("missing_pages") or [])
            if m.get("profile_id") in allowed_pids
            and (is_mgr or auth.can_access_channel(user, m.get("profile_id", ""), m.get("channel_id", ""), require_channel=True))
        ]
        recent_hooks = fb_q.get("anti_duplicate_hooks") or []
    except Exception:
        missing_pages = []
        recent_hooks = []

    # Compact Platform Skills ([CORE] + [DAILY_LEARNINGS])
    skills_raw = hub.list_platform_skills(platform_name=plat, db_path=db_path)
    skills_digest = [
        {
            "id": s.get("id", ""),
            "platform": s.get("platform", ""),
            "name": s.get("name", ""),
            "rules": s["rules"][:8] if isinstance(s.get("rules"), list) else (s.get("rules") or {}),
            "daily_learnings": str(s.get("daily_learnings") or "")[:600],
            "prompt_guide": str(s.get("prompt_guide") or "")[:700],
        }
        for s in skills_raw[:8]
    ]

    # Featured Web Derma/Pharma products for E-E-A-T product posts
    web_products_preview: list[dict[str, Any]] = []
    if include_products:
        try:
            wp_res = hub.search_ops_web_products(channel="all", in_stock_only=True, limit=12, auto_sync_if_empty=False, db_path=db_path)
            for wp in (wp_res.get("products") or [])[:12]:
                web_products_preview.append({
                    "ref_code": wp.get("ref_code", ""),
                    "name": wp.get("name", ""),
                    "category": wp.get("category", ""),
                    "price": wp.get("price", ""),
                    "channel": wp.get("channel", ""),
                    "web_url": wp.get("web_url", ""),
                })
        except Exception:
            web_products_preview = []

    gemini_turn = [
        format_project_post_payload(p, base_url, full=False)
        for p in filtered_posts
        if str(p.get("next_actor") or "").lower() == "gemini"
    ][:20]

    status_counts: dict[str, int] = {}
    for p in filtered_posts:
        sk = p.get("status") or "draft"
        status_counts[sk] = status_counts.get(sk, 0) + 1

    return {
        "ok": True,
        "user_scope": {
            "username": user.get("username", "admin") if user else "admin",
            "display_name": user.get("display_name", "Admin") if user else "Admin",
            "role": user.get("role", "admin") if user else "admin",
        },
        "projects": projects_out,
        "summary": {
            "projects_count": len(projects_out),
            "channels_count": sum(len(pr["channels"]) for pr in projects_out),
            "total_posts_matched": len(filtered_posts),
            "missing_fb_channels_today": len(missing_pages),
            "gemini_turn_count": len(gemini_turn),
            "by_status": status_counts,
        },
        "missing_channels_today": missing_pages,
        "recent_hooks_avoid_duplicate": recent_hooks[:20],
        "gemini_turn_posts": gemini_turn,
        "posts": [format_project_post_payload(p, base_url, full=False) for p in filtered_posts[:eff_limit]],
        "skills_digest": skills_digest,
        "web_products_sample": web_products_preview,
        "content_guardrails": [
            "Hook 2 dòng đầu <= 125 ký tự để không gãy chữ 'Xem thêm' trên Mobile.",
            "CẤM tuyệt đối từ ngữ y khoa phóng đại: trị dứt điểm, cam kết khỏi 100%, vĩnh viễn, thần dược.",
            "CẤM chèn link ngoài vào thân bài (Caption) Facebook — luôn đặt link sản phẩm/đặt lịch xuống `first_comment`.",
            "Khi tạo bài cần ảnh phòng khám/khách hàng thật từ kho Eagle 20.918 ảnh: ghi rõ `photo_brief` và đặt `next_actor='anti'`.",
            "Khi tạo bài từ sản phẩm Web (`WD-*` / `WP-*`): truyền `product_ref` để Xeon tự kéo ảnh HD sạch metadata + tự điền `first_comment`.",
        ],
    }


def extract_gemini_inline_media_blobs(payload: dict[str, Any]) -> list[tuple[str, bytes, str]]:
    """
    Extract base64 images sent by Gemini / Vertex / AI Studio in various formats:
      - `inline_data` or `inlineData`: `{"mime_type": "image/png", "data": "..."}`
      - `images_base64`: `["...", "..."]`
      - `parts`: `[{"inlineData": {"mimeType": "image/jpeg", "data": "..."}}]`
    Returns list of `(filename_hint, raw_bytes, mime_type)`.
    """
    out: list[tuple[str, bytes, str]] = []
    hint = str(payload.get("filename") or "gemini_visual.jpg").strip() or "gemini_visual.jpg"

    def _decode_one(b64_str: str, mime: str = "", idx: int = 0) -> None:
        raw_s = str(b64_str or "").strip()
        if not raw_s:
            return
        eff_mime = str(mime or "").strip()
        if raw_s.startswith("data:") and "," in raw_s:
            hdr, raw_s = raw_s.split(",", 1)
            eff_mime = eff_mime or hdr
        decoded = base64.b64decode(raw_s)
        stem = Path(hint).stem or "gemini_visual"
        ext = Path(hint).suffix or ".jpg"
        fname = hint if idx == 0 else f"{stem}_{idx + 1}{ext}"
        out.append((fname, decoded, eff_mime))

    inline_obj = payload.get("inline_data") or payload.get("inlineData")
    if isinstance(inline_obj, dict) and inline_obj.get("data"):
        _decode_one(str(inline_obj["data"]), str(inline_obj.get("mime_type") or inline_obj.get("mimeType") or ""), len(out))

    imgs_b64 = payload.get("images_base64")
    if isinstance(imgs_b64, list):
        for idx_b, b_item in enumerate(imgs_b64):
            if isinstance(b_item, str) and b_item.strip():
                _decode_one(b_item, "", idx_b)
            elif isinstance(b_item, dict) and b_item.get("data"):
                _decode_one(str(b_item["data"]), str(b_item.get("mime_type") or b_item.get("mimeType") or ""), idx_b)

    parts = payload.get("parts")
    if isinstance(parts, list):
        for idx_p, pt in enumerate(parts):
            if not isinstance(pt, dict):
                continue
            inl = pt.get("inline_data") or pt.get("inlineData")
            if isinstance(inl, dict) and inl.get("data"):
                _decode_one(str(inl["data"]), str(inl.get("mime_type") or inl.get("mimeType") or ""), idx_p)

    return out


def save_project_posts(
    user: dict[str, Any] | None,
    payload: dict[str, Any],
    default_agent: str = "gemini",
    base_url: str = "https://hub.khaihoanderma.com",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    Create or update 1 or multiple posts inside the user's authorized Hub Project Frame.
    Supports:
      - Single post payload (`profile_id`, `channel_id`, `platform`, `title`, `caption`, `first_comment`, `photo_brief`, `product_ref`...)
      - Batch payload (`items: [...]`) in 1 single confirmation click!
    """
    is_mgr = (not user) or (user.get("role") in ("admin", "manager"))
    raw_items = payload.get("items") if isinstance(payload.get("items"), list) else [payload]
    if not raw_items:
        raise ValueError("Danh sách bài viết trống.")

    default_pid = str(payload.get("profile_id") or "khai_hoan").strip() or "khai_hoan"
    saved_posts: list[dict[str, Any]] = []

    for it in raw_items:
        if not isinstance(it, dict):
            continue
        pid = str(it.get("profile_id") or default_pid).strip()
        cid = str(it.get("channel_id") or payload.get("channel_id") or "").strip()
        plat = str(it.get("platform") or payload.get("platform") or "fb").strip().lower()
        owner_ag = str(it.get("owner_agent") or payload.get("owner_agent") or default_agent).strip() or default_agent

        if user and not is_mgr:
            if not auth.can_access_profile(user, pid):
                raise PermissionError(f"Bạn không có quyền thao tác trên Dự án '{pid}'.")
            ch_allowed = user.get("allowed_channels") or []
            if ch_allowed and "*" not in ch_allowed:
                if cid:
                    if not auth.can_access_channel(user, pid, cid, require_channel=True):
                        raise PermissionError(f"Bạn không được phân quyền Page '{cid}'.")
                else:
                    prof = hub.get_profile(pid, db_path=db_path)
                    allowed_chs = [c for c in (prof.get("channels") or []) if c.get("active", True) and c.get("id") in set(ch_allowed)]
                    if len(allowed_chs) == 1:
                        cid = str(allowed_chs[0]["id"])
                    else:
                        raise PermissionError("Vui lòng truyền đúng `channel_id` Page được phân công.")

        req_status = str(it.get("status") or payload.get("status") or "review").strip()
        if user and not auth.can_edit_post_status(user, req_status):
            req_status = "review"

        # Fast-path: spawn directly from Web Derma/Pharma product_ref (`WD-*` / `WP-*`) with auto HD clean images!
        prod_ref = str(it.get("product_ref") or "").strip()
        post_ref_id = str(it.get("post_id") or it.get("ref_code") or "").strip()
        if prod_ref and not post_ref_id:
            sp_res = hub.spawn_social_post_from_ops_product(
                product_ref=prod_ref,
                profile_id=pid,
                platform_name=plat,
                channel_id=cid,
                title=str(it.get("title") or ""),
                caption=str(it.get("caption") or ""),
                first_comment=str(it.get("first_comment") or ""),
                thread_parts=it.get("thread_parts") if isinstance(it.get("thread_parts"), list) else None,
                topic_tag=str(it.get("topic_tag") or ""),
                scheduled_date=str(it.get("scheduled_date") or ""),
                scheduled_time=str(it.get("scheduled_time") or "09:30"),
                max_images=int(it.get("max_images") or 3),
                layout_preset=str(it.get("layout_preset") or ""),
                status=req_status if req_status in ("idea", "draft", "review", "approved") else "review",
                owner_agent=owner_ag,
                db_path=db_path,
            )
            p_saved = sp_res.get("post") or {}
            if p_saved:
                saved_posts.append(p_saved)
            continue

        pm: dict[str, Any] = dict(it.get("platform_meta") or {})
        for pmk in ("first_comment", "photo_brief", "layout_preset", "video_script", "thread_parts", "topic_tag"):
            if pmk in it and it[pmk] is not None and it[pmk] != "":
                pm[pmk] = it[pmk]

        if post_ref_id:
            ex = hub.get_post(post_ref_id, db_path=db_path)
            if user and not is_mgr and not auth.can_access_channel(user, ex["profile_id"], ex.get("channel_id", ""), require_channel=True):
                raise PermissionError("Bạn không có quyền sửa bài viết của Page này.")
            if cid and user and not is_mgr and not auth.can_access_channel(user, ex["profile_id"], cid, require_channel=True):
                raise PermissionError(f"Bạn không được phân quyền Page '{cid}'.")

            patch_fields: dict[str, Any] = {"owner_agent": owner_ag}
            if cid:
                patch_fields["channel_id"] = cid
            if "platform" in it and str(it.get("platform") or "").strip():
                patch_fields["platform"] = plat
            if "status" in it or "status" in payload:
                patch_fields["status"] = req_status

            for str_k in (
                "title",
                "caption",
                "pillar",
                "post_format",
                "eagle_id",
                "image_path",
                "scheduled_date",
                "scheduled_time",
                "handoff_note",
                "angle_note",
                "cluster_id",
                "cluster_topic",
                "notes",
            ):
                if str_k in it and it[str_k] is not None:
                    val_s = str(it[str_k])
                    # Never wipe existing non-empty title/eagle_id/image_path/schedule when caller omits or passes blank string
                    if str_k in ("title", "eagle_id", "image_path", "scheduled_date", "scheduled_time", "pillar", "post_format") and not val_s.strip():
                        continue
                    patch_fields[str_k] = val_s

            if "media" in it and isinstance(it.get("media"), list):
                # Protect existing media unless caller passes non-empty media or explicit clear_media=True
                if len(it["media"]) > 0 or bool(it.get("clear_media")):
                    patch_fields["media"] = it["media"]

            if pm:
                patch_fields["platform_meta"] = pm

            explicit_next = str(it.get("next_actor") or "").strip()
            if explicit_next:
                patch_fields["next_actor"] = explicit_next
            else:
                merged_pm = {**(ex.get("platform_meta") or {}), **pm}
                eff_fmt = str(patch_fields.get("post_format") or ex.get("post_format") or "single_image").strip()
                has_any_media = bool(patch_fields.get("media") or ex.get("media") or patch_fields.get("image_path") or ex.get("image_path") or patch_fields.get("eagle_id") or ex.get("eagle_id"))
                if merged_pm.get("photo_brief") and eff_fmt != "text_only" and not has_any_media:
                    patch_fields["next_actor"] = "anti"

            p_saved = hub.update_post(ex["id"], patch_fields, db_path=db_path)
            saved_posts.append(p_saved)
            continue

        fmt = str(it.get("post_format") or ("text_only" if plat == "threads" and not pm.get("photo_brief") else "single_image")).strip()
        next_act = str(it.get("next_actor") or "").strip()
        if not next_act:
            next_act = "anti" if (pm.get("photo_brief") and fmt != "text_only" and not it.get("media")) else "human"

        p_saved = hub.upsert_post(
            profile_id=pid,
            platform_name=plat,
            channel_id=cid,
            title=str(it.get("title") or ""),
            caption=str(it.get("caption") or ""),
            pillar=str(it.get("pillar") or "knowledge"),
            post_format=fmt,
            eagle_id=str(it.get("eagle_id") or ""),
            image_path=str(it.get("image_path") or ""),
            media=it.get("media") if isinstance(it.get("media"), list) else None,
            scheduled_date=str(it.get("scheduled_date") or ""),
            scheduled_time=str(it.get("scheduled_time") or "09:30"),
            status=req_status,
            owner_agent=owner_ag,
            next_actor=next_act,
            handoff_note=str(it.get("handoff_note") or f"Soạn từ khung chat {owner_ag.upper()}"),
            angle_note=str(it.get("angle_note") or ""),
            cluster_id=str(it.get("cluster_id") or ""),
            cluster_topic=str(it.get("cluster_topic") or ""),
            platform_meta=pm,
            notes=str(it.get("notes") or ""),
            post_id="",
            db_path=db_path,
        )
        saved_posts.append(p_saved)

    return {
        "ok": True,
        "saved_count": len(saved_posts),
        "posts": [format_project_post_payload(p, base_url, full=True) for p in saved_posts],
    }


def build_gemini_openapi_schema(base_url: str) -> dict[str, Any]:
    """
    Strict OpenAPI 3.0.3 Schema for Google Gemini Extensions, Vertex AI Agent Builder,
    and AI Studio (alongside ChatGPT Custom GPTs).
    """
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Khai Hoan Content Hub — Gemini Project Workspace & Visual Editor",
            "version": "1.1.0",
            "description": (
                "Cổng API chuẩn OpenAPI 3.0.3 để Gemini vào làm việc trực tiếp trên Khung Dự Án của Khải Hoàn Ops Hub: "
                "đọc trọn bộ dự án/kênh/skill/sản phẩm Web trong 1 lệnh, soi kế hoạch & ảnh thật #KH-xxx, "
                "tạo/sửa bài đơn hoặc hàng loạt, và đính kèm ảnh đã tẩy sạch 100% metadata C2PA/EXIF."
            ),
        },
        "servers": [{"url": base_url}],
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "Dán Token cá nhân ch_pat_... lấy từ nút 'MCP · Anti · GPT · Gemini' trên Content Hub.",
                }
            }
        },
        "security": [{"BearerAuth": []}],
        "paths": {
            "/api/gemini/project-frame": {
                "get": {
                    "operationId": "getProjectFrame",
                    "summary": "Đọc toàn bộ Khung Dự Án trong 1 lệnh: Dự án & Page được phân quyền, kênh thiếu bài hôm nay, Skill chuẩn, bài viết #KH-xxx và sản phẩm Web Derma/Pharma.",
                    "parameters": [
                        {"name": "profile_id", "in": "query", "schema": {"type": "string"}, "description": "Mã dự án (vd: khai_hoan, để trống = mọi dự án được phân quyền)"},
                        {"name": "channel_id", "in": "query", "schema": {"type": "string"}, "description": "Mã Page/Kênh cụ thể (tùy chọn)"},
                        {"name": "platform", "in": "query", "schema": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "web"]}},
                        {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["idea", "draft", "review", "approved", "filled", "posted"]}},
                        {"name": "date", "in": "query", "schema": {"type": "string"}, "description": "Ngày YYYY-MM-DD (tùy chọn)"},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 35}},
                    ],
                    "responses": {"200": {"description": "Trọn bộ dữ liệu Khung Dự Án"}},
                }
            },
            "/api/gemini/plan-and-posts": {
                "get": {
                    "operationId": "getPlanAndPosts",
                    "summary": "Lọc danh sách kế hoạch & bài viết trong dự án (kèm mã #KH-xxx, photo_brief, next_actor và link ảnh hiện tại).",
                    "parameters": [
                        {"name": "profile_id", "in": "query", "schema": {"type": "string"}},
                        {"name": "channel_id", "in": "query", "schema": {"type": "string"}},
                        {"name": "platform", "in": "query", "schema": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "web"]}},
                        {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["idea", "draft", "review", "approved", "filled", "posted"]}},
                        {"name": "date", "in": "query", "schema": {"type": "string"}},
                        {"name": "next_actor", "in": "query", "schema": {"type": "string", "enum": ["anti", "gpt", "gemini", "human", "done"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 30}},
                    ],
                    "responses": {"200": {"description": "Danh sách dự án, kênh và bài viết"}},
                }
            },
            "/api/gemini/posts": {
                "post": {
                    "operationId": "createOrBatchSaveProjectPosts",
                    "summary": "Tạo mới hoặc lưu hàng loạt bài viết vào Khung Dự Án (hỗ trợ tạo từ mã SP Web WD-*/WP-* hoặc bàn giao photo_brief cho Anti gắn ảnh Eagle).",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "profile_id": {"type": "string", "description": "Mã dự án (mặc định 'khai_hoan')"},
                                        "channel_id": {"type": "string", "description": "Mã Page/Kênh đích"},
                                        "platform": {"type": "string", "enum": ["fb", "threads", "tiktok", "ig", "web"]},
                                        "product_ref": {"type": "string", "description": "Mã sản phẩm Web (vd: WD-3638, WP-1842) để tự tải ảnh HD sạch metadata"},
                                        "title": {"type": "string"},
                                        "caption": {"type": "string"},
                                        "first_comment": {"type": "string"},
                                        "thread_parts": {"type": "array", "items": {"type": "string"}},
                                        "angle_note": {"type": "string"},
                                        "photo_brief": {"type": "string"},
                                        "layout_preset": {"type": "string"},
                                        "scheduled_date": {"type": "string"},
                                        "scheduled_time": {"type": "string"},
                                        "status": {"type": "string", "enum": ["idea", "draft", "review", "approved"]},
                                        "next_actor": {"type": "string", "enum": ["anti", "gpt", "gemini", "human", "done"]},
                                        "handoff_note": {"type": "string"},
                                        "items": {
                                            "type": "array",
                                            "description": "Mảng nhiều bài viết nếu muốn lên lịch cả tuần / đa Page trong 1 lệnh",
                                            "items": {"type": "object"},
                                        },
                                    },
                                }
                            }
                        },
                    },
                    "responses": {"200": {"description": "Danh sách bài viết đã lưu lên Khung Dự Án"}},
                }
            },
            "/api/gemini/posts/{ref_or_id}": {
                "get": {
                    "operationId": "getPostDetail",
                    "summary": "Soi chi tiết 1 bài viết theo số hiệu (#KH-028 hoặc KH-028): caption, angle_note, photo_brief, link ảnh HTTPS và điểm kiểm duyệt y khoa.",
                    "parameters": [
                        {"name": "ref_or_id", "in": "path", "required": True, "schema": {"type": "string"}}
                    ],
                    "responses": {"200": {"description": "Chi tiết bài viết & hình ảnh"}},
                },
                "patch": {
                    "operationId": "updatePostAndPlan",
                    "summary": "Chỉnh sửa nội dung bài viết #KH-xxx, góc bài, photo_brief, lịch đăng hoặc chuyền lượt cho Anti / Người duyệt.",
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
            "/api/gemini/posts/{ref_or_id}/media": {
                "post": {
                    "operationId": "attachPostMedia",
                    "summary": "Gắn hoặc thay thế ảnh Gemini vừa thiết kế / chỉnh sửa vào bài #KH-xxx (tự động tẩy 100% C2PA/SynthID-EXIF).",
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
                                        "image_url": {"type": "string"},
                                        "image_urls": {"type": "array", "items": {"type": "string"}},
                                        "image_base64": {"type": "string"},
                                        "inline_data": {
                                            "type": "object",
                                            "properties": {
                                                "mime_type": {"type": "string"},
                                                "data": {"type": "string"},
                                            },
                                        },
                                        "mode": {"type": "string", "enum": ["replace", "append"], "default": "replace"},
                                        "replace_index": {"type": "integer"},
                                        "photo_brief": {"type": "string"},
                                        "handoff_note": {"type": "string"},
                                        "status": {"type": "string", "enum": ["draft", "review"]},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {"200": {"description": "Đã gắn ảnh sạch metadata lên bài viết"}},
                }
            },
            "/api/gemini/web-products": {
                "get": {
                    "operationId": "searchOrGetWebDermaProducts",
                    "summary": "Tra cứu kho sản phẩm Web Khải Hoàn Derma & Pharma (WD-*, WP-*) lấy hoạt chất, công dụng, giá niêm yết & ảnh HD.",
                    "parameters": [
                        {"name": "query", "in": "query", "schema": {"type": "string"}},
                        {"name": "category", "in": "query", "schema": {"type": "string"}},
                        {"name": "product_ref", "in": "query", "schema": {"type": "string"}},
                        {"name": "in_stock_only", "in": "query", "schema": {"type": "boolean", "default": True}},
                        {"name": "unposted_only", "in": "query", "schema": {"type": "boolean", "default": False}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 25}},
                    ],
                    "responses": {"200": {"description": "Danh sách hoặc chi tiết sản phẩm Web"}},
                }
            },
        },
    }

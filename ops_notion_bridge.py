#!/usr/bin/env python3
"""
Operation Hub — Full Notion Migration & Traffic/Seeding/Google Ads Module.
Migrates ALL Operation databases from Notion into Content Hub SQLite (idempotent):
  1) Shopee Hub: Master Products, Returns, Inventory, Insight Library (3 shops + legacy)
  2) Web Products: Web KhaiHoanDerma & Web KhaiHoanPharma -> ops_products
  3) Traffic / Seeding / Google Ads:
     - Giao việc bơm Traffic TikTok
     - 💬 Quản lý Seeding bình luận
     - Camp google ADS
     - Báo Cáo Camp Google Ads
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sqlite3
import time
from pathlib import Path
from typing import Any

import hub
import shopee_hub

DEFAULT_NOTION_OPS_DBS = {
    "web_derma": "9788b8a0-31cc-42d3-91be-4e26d6b8c8e8",
    "web_pharma": "40870655-a9aa-8150-a9c0-e01105450e7e",
    "shopee_work_dermaskin": "a3289a37-7220-4a3e-a265-28a6ab3b370e",
    "shopee_work_daily": "41b70655-a9aa-8196-9fb1-f69673a5b3b0",
    "traffic_tiktok": "654a56cd-7cf5-416f-b65f-9b934a62ec45",
    "seeding": "1064bf0f-8197-48a7-97c1-95247b2ea14e",
    "google_ads": "40270655-a9aa-81a0-93d6-dae93c86f895",
    "google_ads_report": "40770655-a9aa-81b6-ac74-ef25f66c239a",
    "meta_campaigns": "3dd70655-a9aa-81c2-8c34-e3d2d57ff660",
    "research_topics": "5276aaed-baa9-43c9-8851-f67c4bb22151",
    "tiktok_tasks": "65b7e54e-ea9e-4154-ad5c-84567d42b3b0",
}

CAMPAIGN_KINDS = ("traffic_tiktok", "seeding", "google_ads", "google_ads_report", "research", "tiktok_ops")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def init_ops_campaign_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS ops_campaigns (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'seeding',
            title TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            target_url TEXT DEFAULT '',
            status TEXT DEFAULT '',
            budget REAL NOT NULL DEFAULT 0,
            clicks INTEGER NOT NULL DEFAULT 0,
            impressions INTEGER NOT NULL DEFAULT 0,
            cpc REAL NOT NULL DEFAULT 0,
            cost REAL NOT NULL DEFAULT 0,
            conversions INTEGER NOT NULL DEFAULT 0,
            target_count INTEGER NOT NULL DEFAULT 0,
            done_count INTEGER NOT NULL DEFAULT 0,
            keywords_or_script TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            applied_date TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );
        """
    )


def list_ops_campaigns(
    kind: str = "",
    status: str = "",
    q: str = "",
    limit: int = 400,
    db_path: Path = hub.DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(title LIKE ? OR source_channel LIKE ? OR keywords_or_script LIKE ? OR notes LIKE ?)")
        params.extend([like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with hub.get_db(db_path) as db:
        rows = db.execute(
            f"SELECT * FROM ops_campaigns {where} ORDER BY COALESCE(NULLIF(applied_date, ''), updated_at) DESC LIMIT ?",
            [*params, max(1, min(int(limit), 1000))],
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_ops_campaign(
    title: str,
    kind: str = "seeding",
    source_channel: str = "",
    target_url: str = "",
    status: str = "",
    budget: float = 0,
    clicks: int = 0,
    impressions: int = 0,
    cpc: float = 0,
    cost: float = 0,
    conversions: int = 0,
    target_count: int = 0,
    done_count: int = 0,
    keywords_or_script: str = "",
    notes: str = "",
    applied_date: str = "",
    campaign_id: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Tiêu đề chiến dịch / công việc không được rỗng.")
    k = kind if kind in CAMPAIGN_KINDS else "seeding"
    cid = campaign_id or f"opsc_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    with hub.get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ops_campaigns(
                id, kind, title, source_channel, target_url, status,
                budget, clicks, impressions, cpc, cost, conversions,
                target_count, done_count, keywords_or_script, notes, applied_date, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                kind=excluded.kind,
                title=excluded.title,
                source_channel=excluded.source_channel,
                target_url=excluded.target_url,
                status=excluded.status,
                budget=excluded.budget,
                clicks=excluded.clicks,
                impressions=excluded.impressions,
                cpc=excluded.cpc,
                cost=excluded.cost,
                conversions=excluded.conversions,
                target_count=excluded.target_count,
                done_count=excluded.done_count,
                keywords_or_script=excluded.keywords_or_script,
                notes=excluded.notes,
                applied_date=excluded.applied_date,
                updated_at=excluded.updated_at
            """,
            (
                cid, k, clean_title, source_channel.strip(), target_url.strip(), status.strip(),
                float(budget or 0), int(clicks or 0), int(impressions or 0), float(cpc or 0),
                float(cost or 0), int(conversions or 0), int(target_count or 0), int(done_count or 0),
                keywords_or_script.strip(), notes.strip(), applied_date.strip(), _now(),
            ),
        )
        row = db.execute("SELECT * FROM ops_campaigns WHERE id=?", (cid,)).fetchone()
    return dict(row)


def delete_ops_campaign(campaign_id: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    with hub.get_db(db_path) as db:
        cur = db.execute("DELETE FROM ops_campaigns WHERE id=?", (campaign_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy mục Operation '{campaign_id}'")
    return {"deleted": campaign_id}


def _nt_bool(props: dict[str, Any], name: str) -> bool:
    p = props.get(name) or {}
    return bool(p.get("checkbox")) if p.get("type") == "checkbox" else False


def _nt_formula_str(props: dict[str, Any], name: str) -> str:
    p = props.get(name) or {}
    if p.get("type") == "formula":
        f = p.get("formula") or {}
        return str(f.get("string") or f.get("number") or "").strip()
    return shopee_hub._nt_prop_text(props, name)


def _map_web_product_status(status_txt: str, content_done: bool, it_done: bool) -> str:
    low = (status_txt or "").lower()
    if it_done or "đã đăng" in low or "hoàn thành" in low or "published" in low:
        return "published"
    if "lỗi" in low or "thiếu" in low or "cần sửa" in low:
        return "issue"
    if "đang lên" in low or "đang đăng" in low:
        return "it_processing"
    if content_done or "chờ it" in low:
        return "waiting_it"
    return "content_writing"


def migrate_all_operation_from_notion(
    notion_token: str,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """One-shot full idempotent migration of ALL Operation databases from Notion into Content Hub."""
    token = (notion_token or "").strip()
    if not token:
        raise ValueError("Cần nhập Notion Access Token (ntn_...).")

    report: dict[str, Any] = {
        "shopee": {},
        "web_derma": 0,
        "web_pharma": 0,
        "shopee_work_products": 0,
        "meta_ads_board": 0,
        "traffic_tiktok": 0,
        "seeding": 0,
        "google_ads": 0,
        "google_ads_report": 0,
        "research_topics": 0,
        "tiktok_ops": 0,
        "linked_insights": 0,
        "errors": [],
    }

    # 1. Shopee Hub (Master Products, Returns, Inventory, Insights)
    sp_res = shopee_hub.sync_from_notion(
        token,
        targets=["products", "returns", "inventory", "insights"],
        db_path=db_path,
    )
    report["shopee"] = sp_res
    if sp_res.get("errors"):
        report["errors"].extend(sp_res["errors"])

    # Auto-link imported insights to master_products by name prefix/contains
    try:
        with hub.get_db(db_path) as db:
            masters = db.execute("SELECT id, name FROM shopee_master_products").fetchall()
            ins_rows = db.execute("SELECT id, post_title, product_name FROM shopee_insights WHERE master_product_id = ''").fetchall()
            linked = 0
            # Sort longest master name first for accurate matching
            m_sorted = sorted([(m["id"], m["name"], m["name"].strip().lower()) for m in masters if m["name"].strip()], key=lambda x: len(x[2]), reverse=True)
            for ir in ins_rows:
                hay = f"{ir['post_title']} {ir['product_name']}".lower()
                for mid, mname, mlow in m_sorted:
                    # Match full name or first significant token (>=5 chars)
                    tok = mlow.split()[0] if mlow.split() else ""
                    if (len(mlow) >= 4 and mlow in hay) or (len(tok) >= 6 and tok in hay):
                        db.execute("UPDATE shopee_insights SET master_product_id=?, product_name=CASE WHEN product_name='' THEN ? ELSE product_name END WHERE id=?", (mid, mname, ir["id"]))
                        linked += 1
                        break
            report["linked_insights"] = linked
    except Exception as exc:
        report["errors"].append(f"auto_link_insights: {exc}")

    # 2. Web KhaiHoanDerma & Web KhaiHoanPharma -> ops_products
    for ch_key in ("web_derma", "web_pharma"):
        try:
            rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS[ch_key], max_pages=15)
            cnt = 0
            for r in rows:
                pr = r.get("properties", {})
                pname = shopee_hub._nt_prop_text(pr, "Tên sản phẩm")
                if not pname:
                    continue
                st_txt = shopee_hub._nt_prop_text(pr, "Trạng thái")
                st_mapped = _map_web_product_status(st_txt, _nt_bool(pr, "Content xong"), _nt_bool(pr, "IT đã đăng"))
                notes_parts = []
                fb_st = shopee_hub._nt_prop_text(pr, "Facebook")
                if fb_st:
                    notes_parts.append(f"FB: {fb_st}")
                ts_url = shopee_hub._nt_prop_text(pr, "Link thuốc sĩ")
                if ts_url:
                    notes_parts.append(f"Thuocsi: {ts_url}")
                hub.upsert_ops_product(
                    product_id=f"ntweb_{ch_key}_{r['id'].replace('-', '')}",
                    name=pname,
                    channel=ch_key,
                    insight_hook=shopee_hub._nt_prop_text(pr, "Từ khóa SEO Rank Math"),
                    media_link=shopee_hub._nt_prop_text(pr, "Media sản phẩm"),
                    live_url=shopee_hub._nt_prop_text(pr, "Link web"),
                    status=st_mapped,
                    notes=" | ".join(notes_parts),
                    created_by="notion_sync",
                    db_path=db_path,
                )
                cnt += 1
            report[ch_key] = cnt
        except Exception as exc:
            report["errors"].append(f"{ch_key}: {exc}")

    # 3. Giao việc bơm Traffic TikTok
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["traffic_tiktok"], max_pages=5)
        cnt = 0
        for r in rows:
            pr = r.get("properties", {})
            title = shopee_hub._nt_prop_text(pr, "Tên lịch")
            if not title:
                continue
            kw1 = shopee_hub._nt_prop_text(pr, "Từ khóa - Khải Hoàn Skincare PT")
            kw2 = shopee_hub._nt_prop_text(pr, "Từ khóa - Khải Hoàn & 101 Nốt Mụn")
            kws = "\n".join([x for x in [f"[Skincare PT] {kw1}" if kw1 else "", f"[101 Nốt Mụn] {kw2}" if kw2 else ""] if x])
            upsert_ops_campaign(
                campaign_id=f"nttr_{r['id'].replace('-', '')}",
                kind="traffic_tiktok",
                title=title,
                source_channel=shopee_hub._nt_prop_text(pr, "TikTok - Kênh mục tiêu") or "TikTok",
                target_url=shopee_hub._nt_prop_text(pr, "Link bài / video"),
                status=shopee_hub._nt_prop_text(pr, "Trạng thái bơm") or ("Đang áp dụng" if _nt_bool(pr, "Đang áp dụng") else "Chờ chạy"),
                keywords_or_script=kws,
                notes=shopee_hub._nt_prop_text(pr, "Ghi chú Admin"),
                applied_date=shopee_hub._nt_prop_text(pr, "Thời gian áp dụng"),
                db_path=db_path,
            )
            cnt += 1
        report["traffic_tiktok"] = cnt
    except Exception as exc:
        report["errors"].append(f"traffic_tiktok: {exc}")

    # 4. 💬 Quản lý Seeding bình luận
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["seeding"], max_pages=10)
        cnt = 0
        for r in rows:
            pr = r.get("properties", {})
            title = shopee_hub._nt_prop_text(pr, "Bài viết / video") or shopee_hub._nt_prop_text(pr, "Link bài đăng")
            if not title:
                continue
            upsert_ops_campaign(
                campaign_id=f"ntsd_{r['id'].replace('-', '')}",
                kind="seeding",
                title=title,
                source_channel=_nt_formula_str(pr, "Nền tảng") or "Social",
                target_url=shopee_hub._nt_prop_text(pr, "Link bài đăng"),
                status=shopee_hub._nt_prop_text(pr, "Trạng thái") or "Chờ chạy",
                target_count=int(shopee_hub._nt_prop_num(pr, "Số cmt dự kiến")),
                done_count=int(shopee_hub._nt_prop_num(pr, "Đã đăng")),
                notes=shopee_hub._nt_prop_text(pr, "Thời gian hoàn thành"),
                db_path=db_path,
            )
            cnt += 1
        report["seeding"] = cnt
    except Exception as exc:
        report["errors"].append(f"seeding: {exc}")

    # 5. Camp google ADS
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["google_ads"], max_pages=10)
        cnt = 0
        for r in rows:
            pr = r.get("properties", {})
            title = shopee_hub._nt_prop_text(pr, "Tên Chiến Dịch / Sản Phẩm")
            if not title:
                continue
            note_bits = []
            for lbl, key in (("Danh mục", "Danh Mục"), ("Giá", "Giá Bán"), ("CSV", "File CSV")):
                val = shopee_hub._nt_prop_text(pr, key)
                if val:
                    note_bits.append(f"{lbl}: {val}")
            upsert_ops_campaign(
                campaign_id=f"ntga_{r['id'].replace('-', '')}",
                kind="google_ads",
                title=title,
                source_channel=shopee_hub._nt_prop_text(pr, "Nguồn Web") or "Google Ads",
                target_url=shopee_hub._nt_prop_text(pr, "URL Sản Phẩm"),
                status=shopee_hub._nt_prop_text(pr, "Trạng Thái") or "Đang chạy",
                budget=shopee_hub._nt_prop_num(pr, "Ngân Sách Ngày"),
                notes=" | ".join(note_bits),
                applied_date=shopee_hub._nt_prop_text(pr, "Ngày Cập Nhật"),
                db_path=db_path,
            )
            cnt += 1
        report["google_ads"] = cnt
    except Exception as exc:
        report["errors"].append(f"google_ads: {exc}")

    # 6. Báo Cáo Camp Google Ads
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["google_ads_report"], max_pages=10)
        cnt = 0
        for r in rows:
            pr = r.get("properties", {})
            title = shopee_hub._nt_prop_text(pr, "Tên Chiến Dịch")
            if not title:
                continue
            upsert_ops_campaign(
                campaign_id=f"ntgr_{r['id'].replace('-', '')}",
                kind="google_ads_report",
                title=title,
                source_channel=shopee_hub._nt_prop_text(pr, "Nguồn Web") or "Google Ads",
                status=shopee_hub._nt_prop_text(pr, "Trạng Thái") or "Đang chạy",
                budget=shopee_hub._nt_prop_num(pr, "Ngân Sách Ngày"),
                clicks=int(shopee_hub._nt_prop_num(pr, "Lượt Click")),
                impressions=int(shopee_hub._nt_prop_num(pr, "Lượt Hiển Thị")),
                cpc=shopee_hub._nt_prop_num(pr, "CPC (VNĐ)"),
                cost=shopee_hub._nt_prop_num(pr, "Chi Phí (VNĐ)"),
                conversions=int(shopee_hub._nt_prop_num(pr, "Chuyển Đổi")),
                applied_date=shopee_hub._nt_prop_text(pr, "Ngày Cập Nhật"),
                db_path=db_path,
            )
            cnt += 1
        report["google_ads_report"] = cnt
    except Exception as exc:
        report["errors"].append(f"google_ads_report: {exc}")

    # 7. Shopee - Xử lý sản phẩm đăng (dermaskin86 + daily_house) -> ops_products
    sp_work_cnt = 0
    for db_key, ch_key in (("shopee_work_dermaskin", "shopee_chinh"), ("shopee_work_daily", "shopee_daily")):
        try:
            rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS[db_key], max_pages=5)
            for r in rows:
                pr = r.get("properties", {})
                pname = shopee_hub._nt_prop_text(pr, "Tên sản phẩm")
                if not pname:
                    continue
                st_mapped = _map_web_product_status(
                    shopee_hub._nt_prop_text(pr, "Trạng thái"),
                    _nt_bool(pr, "Content xong"),
                    shopee_hub._nt_prop_text(pr, "Trạng thái").lower() in ("đã đăng", "hoàn thành"),
                )
                hub.upsert_ops_product(
                    product_id=f"ntspw_{ch_key}_{r['id'].replace('-', '')}",
                    name=pname,
                    channel=ch_key,
                    status=st_mapped,
                    notes=shopee_hub._nt_prop_text(pr, "Ghi chú"),
                    created_by="notion_sync",
                    db_path=db_path,
                )
                sp_work_cnt += 1
        except Exception as exc:
            report["errors"].append(f"{db_key}: {exc}")
    report["shopee_work_products"] = sp_work_cnt

    # 8. Bảng quản lý Campaign (Meta Ads) -> merge into remote_kv_config['ads_fb_board']
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["meta_campaigns"], max_pages=5)
        with hub.get_db(db_path) as db:
            kv = db.execute("SELECT value_json FROM remote_kv_config WHERE key='ads_fb_board'").fetchone()
            board = json.loads(kv["value_json"]) if kv and kv["value_json"] else {
                "tool_url": "http://192.168.1.113:8000/",
                "columns": [
                    {"id": "task", "name": "Nhiệm vụ / Bài FB", "type": "text"},
                    {"id": "page", "name": "Page / Dự án", "type": "text"},
                    {"id": "budget", "name": "Ngân sách / Ngày", "type": "text"},
                    {"id": "status", "name": "Trạng thái", "type": "status"},
                    {"id": "note", "name": "Ghi chú / Mục tiêu", "type": "text"},
                ],
                "rows": [],
            }
            existing_rows = [x for x in (board.get("rows") or []) if not str(x.get("id", "")).startswith("ntmeta_")]
            meta_rows = []
            for r in rows:
                pr = r.get("properties", {})
                cname = shopee_hub._nt_prop_text(pr, "Campaign")
                if not cname:
                    continue
                cid_meta = shopee_hub._nt_prop_text(pr, "Campaign ID Meta")
                open_url = shopee_hub._nt_prop_text(pr, "Mở phiếu")
                meta_rows.append({
                    "id": f"ntmeta_{r['id'].replace('-', '')}",
                    "task": cname,
                    "page": cid_meta or "Meta Ads",
                    "budget": "",
                    "status": "Đang chạy",
                    "note": open_url,
                })
            board["rows"] = [*existing_rows, *meta_rows]
            db.execute(
                "INSERT INTO remote_kv_config(key, value_json, updated_at) VALUES('ads_fb_board', ?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                (json.dumps(board, ensure_ascii=False), _now()),
            )
            report["meta_ads_board"] = len(meta_rows)
    except Exception as exc:
        report["errors"].append(f"meta_campaigns: {exc}")

    # 9. Danh sách chủ đề Research -> ops_campaigns(kind='research')
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["research_topics"], max_pages=5)
        cnt = 0
        for r in rows:
            pr = r.get("properties", {})
            title = shopee_hub._nt_prop_text(pr, "Chủ đề cần tìm từ khóa")
            if not title:
                continue
            upsert_ops_campaign(
                campaign_id=f"ntrs_{r['id'].replace('-', '')}",
                kind="research",
                title=title,
                source_channel="Research đa nền tảng",
                status=shopee_hub._nt_prop_text(pr, "Trạng thái") or "Chờ duyệt",
                keywords_or_script=shopee_hub._nt_prop_text(pr, "Kết luận ngắn"),
                applied_date=shopee_hub._nt_prop_text(pr, "Ngày cập nhật"),
                db_path=db_path,
            )
            cnt += 1
        report["research_topics"] = cnt
    except Exception as exc:
        report["errors"].append(f"research_topics: {exc}")

    # 10. Công việc TikTok -> ops_campaigns(kind='tiktok_ops')
    try:
        rows = shopee_hub._notion_query_all(token, DEFAULT_NOTION_OPS_DBS["tiktok_tasks"], max_pages=10)
        cnt = 0
        for r in rows:
            pr = r.get("properties", {})
            title = shopee_hub._nt_prop_text(pr, "Tên tài liệu")
            if not title:
                continue
            src = shopee_hub._nt_prop_text(pr, "Kênh TikTok") or shopee_hub._nt_prop_text(pr, "Nhóm Lịch Tiktok") or "TikTok"
            st = shopee_hub._nt_prop_text(pr, "Status") or shopee_hub._nt_prop_text(pr, "Trạng thái dựng") or "Chờ dựng"
            url = shopee_hub._nt_prop_text(pr, "Link bài") or shopee_hub._nt_prop_text(pr, "Link video dựng") or shopee_hub._nt_prop_text(pr, "Link source")
            hook = shopee_hub._nt_prop_text(pr, "Hook")
            kw = shopee_hub._nt_prop_text(pr, "Keyword chính")
            body_txt = "\n".join([x for x in [f"Hook: {hook}" if hook else "", f"KW: {kw}" if kw else "", shopee_hub._nt_prop_text(pr, "Nội dung triển khai")[:250]] if x])
            upsert_ops_campaign(
                campaign_id=f"nttt_{r['id'].replace('-', '')}",
                kind="tiktok_ops",
                title=title,
                source_channel=src,
                target_url=url,
                status=st,
                keywords_or_script=body_txt,
                notes=shopee_hub._nt_prop_text(pr, "Ghi chú") or shopee_hub._nt_prop_text(pr, "Feedback dựng"),
                applied_date=shopee_hub._nt_prop_text(pr, "Ngày đăng") or shopee_hub._nt_prop_text(pr, "Deadline dựng"),
                db_path=db_path,
            )
            cnt += 1
        report["tiktok_ops"] = cnt
    except Exception as exc:
        report["errors"].append(f"tiktok_tasks: {exc}")

    return report

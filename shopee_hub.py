#!/usr/bin/env python3
"""
Shopee Hub — Dedicated module inside Operation Hub.
- Manages 4 core tables matching external Shopee bots & Content Insight workflows:
  1) shopee_returns       (Theo dõi hoàn huỷ Shopee + đối soát Sheet)
  2) shopee_inventory     (Kho sản phẩm Shopee: item_id, model_id, stock, price)
  3) shopee_replacements  (Hàng đợi Sản phẩm thay thế cho bot re-up)
  4) shopee_insights      (Shopee Insight Library & Đăng bài theo shop)
- Provides idempotent Bulk-Upsert APIs for external bots + 1-click Notion import.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sqlite3
import time
import urllib.request
from pathlib import Path
from typing import Any

import hub

SHOPEE_SHOPS = {
    "dermaskin86": "dermaskin86 - Shop chính",
    "btderma.86": "btderma.86 - Shop backup",
    "daily_house": "daily house",
    "general": "Dùng chung",
}

RETURN_HANDLE_STATUSES = ("Chưa xử lý", "Đang kiểm tra", "Đã nhận lại hàng", "Khiếu nại", "Đã đóng")
REPLACEMENT_STATUSES = ("queued", "running", "done", "error")
INSIGHT_IMG_STATUSES = ("Chưa tạo", "Đang tạo", "Đã xong")
INSIGHT_APPROVE_STATUSES = ("Nháp", "Chờ duyệt", "Đã duyệt")
INSIGHT_POST_STATUSES = ("Chưa đăng", "Sẵn sàng", "Đã đăng")

# Default Notion DB IDs from Khai Hoan workspace (token is NEVER hardcoded)
DEFAULT_NOTION_SHOPEE_DBS = {
    "returns": "3f070655-a9aa-814f-8dda-ce4aae761006",
    "inventory": "3e070655-a9aa-816c-98f4-dc2c863fa5bb",
    "replacements": "3ec70655-a9aa-8170-99c5-d877cdb5daa9",
    "master_products": "9c3a3cdf-3640-4d63-85a2-2fdc45b3c83d",
    "insights_dermaskin86": "87208694-504c-434a-8018-dea13b979025",
    "insights_btderma": "bd88ef76-993c-4fee-9035-293366f98c76",
    "insights_daily": "41b70655-a9aa-817e-8008-f672f32b7a5f",
    "insights_legacy": "88159c90-46fb-426d-b3c9-a0d79358e76c",
}


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def init_shopee_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS shopee_returns (
            order_sn TEXT PRIMARY KEY,
            tracking_number TEXT DEFAULT '',
            profile_name TEXT DEFAULT '',
            delivery_status TEXT DEFAULT '',
            shopee_status TEXT DEFAULT '',
            sheet_status TEXT DEFAULT '',
            sheet_checked_at TEXT DEFAULT '',
            color_flag TEXT DEFAULT '',
            handle_status TEXT NOT NULL DEFAULT 'Chưa xử lý',
            note TEXT DEFAULT '',
            source TEXT DEFAULT 'bot',
            detected_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shopee_inventory (
            id TEXT PRIMARY KEY,
            shop_name TEXT DEFAULT '',
            item_id TEXT DEFAULT '',
            model_id TEXT DEFAULT '',
            product_name TEXT NOT NULL,
            variation TEXT DEFAULT '',
            price REAL NOT NULL DEFAULT 0,
            stock INTEGER NOT NULL DEFAULT 0,
            needs_replace TEXT DEFAULT '',
            replace_url TEXT DEFAULT '',
            replace_note TEXT DEFAULT '',
            note TEXT DEFAULT '',
            scanned_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shopee_replacements (
            id TEXT PRIMARY KEY,
            task_code TEXT DEFAULT '',
            shop_name TEXT DEFAULT '',
            item_id TEXT DEFAULT '',
            model_id TEXT DEFAULT '',
            original_product TEXT DEFAULT '',
            source_product TEXT DEFAULT '',
            new_product_name TEXT NOT NULL,
            price REAL NOT NULL DEFAULT 0,
            image_folder_url TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'queued',
            result_url TEXT DEFAULT '',
            error TEXT DEFAULT '',
            created_by TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shopee_master_products (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sku TEXT DEFAULT '',
            category TEXT DEFAULT 'Dược mỹ phẩm',
            brand TEXT DEFAULT '',
            variants_text TEXT DEFAULT '',
            price_min REAL NOT NULL DEFAULT 0,
            price_max REAL NOT NULL DEFAULT 0,
            keywords TEXT DEFAULT '',
            drive_folder_url TEXT DEFAULT '',
            target_shops_json TEXT DEFAULT '[]',
            shop_folders_json TEXT DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'Đang bán',
            notes TEXT DEFAULT '',
            created_by TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shopee_insights (
            id TEXT PRIMARY KEY,
            master_product_id TEXT DEFAULT '',
            shop_key TEXT NOT NULL DEFAULT 'dermaskin86',
            product_name TEXT DEFAULT '',
            post_title TEXT NOT NULL,
            record_type TEXT DEFAULT 'insight',
            insight TEXT DEFAULT '',
            angle TEXT DEFAULT '',
            hook TEXT DEFAULT '',
            keywords TEXT DEFAULT '',
            content_body TEXT DEFAULT '',
            prompt_img TEXT DEFAULT '',
            drive_folder_url TEXT DEFAULT '',
            product_url TEXT DEFAULT '',
            format_type TEXT DEFAULT '',
            status_img TEXT DEFAULT 'Chưa tạo',
            status_approve TEXT DEFAULT 'Nháp',
            status_post TEXT DEFAULT 'Chưa đăng',
            notes TEXT DEFAULT '',
            assignee TEXT DEFAULT '',
            created_by TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );
        """
    )
    for alter_sql in (
        "ALTER TABLE shopee_insights ADD COLUMN master_product_id TEXT DEFAULT ''",
    ):
        try:
            conn.execute(alter_sql)
        except sqlite3.OperationalError:
            pass


# ---------------------------------------------------------------------------
# 1. Shopee Returns (Hoàn huỷ Shopee)
# ---------------------------------------------------------------------------

def list_returns(
    profile_name: str = "",
    handle_status: str = "",
    color_flag: str = "",
    q: str = "",
    limit: int = 300,
    db_path: Path = hub.DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if profile_name:
        clauses.append("profile_name = ?")
        params.append(profile_name)
    if handle_status:
        clauses.append("handle_status = ?")
        params.append(handle_status)
    if color_flag:
        clauses.append("color_flag = ?")
        params.append(color_flag)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(order_sn LIKE ? OR tracking_number LIKE ? OR shopee_status LIKE ? OR note LIKE ?)")
        params.extend([like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with hub.get_db(db_path) as db:
        rows = db.execute(
            f"""
            SELECT * FROM shopee_returns {where}
            ORDER BY
                CASE handle_status
                    WHEN 'Chưa xử lý' THEN 1
                    WHEN 'Đang kiểm tra' THEN 2
                    WHEN 'Khiếu nại' THEN 3
                    WHEN 'Đã nhận lại hàng' THEN 4
                    ELSE 5
                END,
                COALESCE(NULLIF(detected_at, ''), updated_at) DESC
            LIMIT ?
            """,
            [*params, max(1, min(int(limit), 1000))],
        ).fetchall()
    return [dict(r) for r in rows]


def bulk_upsert_returns(
    items: list[dict[str, Any]],
    source: str = "bot",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """Idempotent upsert by order_sn. Preserves human-set handle_status & note if bot doesn't override."""
    now = _now()
    upserted = 0
    new_red_orders: list[dict[str, Any]] = []
    with hub.get_db(db_path) as db:
        for raw in items:
            if not isinstance(raw, dict):
                continue
            order_sn = str(raw.get("order_sn") or raw.get("Mã đơn hàng") or "").strip()
            if not order_sn:
                continue
            existing = db.execute("SELECT * FROM shopee_returns WHERE order_sn=?", (order_sn,)).fetchone()
            tracking = str(raw.get("tracking_number") or raw.get("Mã vận đơn") or (existing["tracking_number"] if existing else "")).strip()
            profile = str(raw.get("profile_name") or raw.get("Profile") or (existing["profile_name"] if existing else "")).strip()
            delivery = str(raw.get("delivery_status") or raw.get("Vận chuyển chiều giao hàng") or (existing["delivery_status"] if existing else "")).strip()
            sp_status = str(raw.get("shopee_status") or raw.get("Trạng thái Shopee") or (existing["shopee_status"] if existing else "")).strip()
            sheet_st = str(raw.get("sheet_status") if raw.get("sheet_status") is not None else (raw.get("Tình trạng Sheet") if raw.get("Tình trạng Sheet") is not None else (existing["sheet_status"] if existing else ""))).strip()
            sheet_at = str(raw.get("sheet_checked_at") or raw.get("Kiểm tra Sheet lúc") or (existing["sheet_checked_at"] if existing else "")).strip()
            color = str(raw.get("color_flag") or raw.get("Màu") or (existing["color_flag"] if existing else "")).strip()
            incoming_handle = str(raw.get("handle_status") or raw.get("Xử lý") or "").strip()
            # Keep human handle_status if already handled unless explicitly overridden
            if existing and existing["handle_status"] and existing["handle_status"] != "Chưa xử lý" and (not incoming_handle or incoming_handle == "Chưa xử lý"):
                handle_st = existing["handle_status"]
            else:
                handle_st = incoming_handle or (existing["handle_status"] if existing else "Chưa xử lý")
            note = str(raw.get("note") if raw.get("note") is not None else (existing["note"] if existing else "")).strip()
            detected = str(raw.get("detected_at") or raw.get("Phát hiện lúc") or (existing["detected_at"] if existing else now)).strip()
            upd = str(raw.get("updated_at") or raw.get("Cập nhật lúc") or now).strip()

            db.execute(
                """
                INSERT INTO shopee_returns(
                    order_sn, tracking_number, profile_name, delivery_status, shopee_status,
                    sheet_status, sheet_checked_at, color_flag, handle_status, note, source, detected_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(order_sn) DO UPDATE SET
                    tracking_number=excluded.tracking_number,
                    profile_name=excluded.profile_name,
                    delivery_status=excluded.delivery_status,
                    shopee_status=excluded.shopee_status,
                    sheet_status=excluded.sheet_status,
                    sheet_checked_at=excluded.sheet_checked_at,
                    color_flag=excluded.color_flag,
                    handle_status=excluded.handle_status,
                    note=excluded.note,
                    source=excluded.source,
                    detected_at=excluded.detected_at,
                    updated_at=excluded.updated_at
                """,
                (order_sn, tracking, profile, delivery, sp_status, sheet_st, sheet_at, color, handle_st, note, source, detected, upd),
            )
            upserted += 1
            if not existing and color.lower() in ("đỏ", "red") and handle_st == "Chưa xử lý":
                new_red_orders.append({"order_sn": order_sn, "profile_name": profile, "tracking_number": tracking, "shopee_status": sp_status})
    return {"upserted": upserted, "new_red_orders": new_red_orders}


def update_return(order_sn: str, updates: dict[str, Any], db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    allowed = ("handle_status", "color_flag", "note", "sheet_status", "sheet_checked_at", "delivery_status", "shopee_status", "tracking_number", "profile_name")
    sets, params = [], []
    for k in allowed:
        if k in updates:
            sets.append(f"{k}=?")
            params.append(str(updates[k] or "").strip())
    if not sets:
        raise ValueError("Không có trường nào để cập nhật.")
    sets.append("updated_at=?")
    params.append(_now())
    params.append(order_sn.strip())
    with hub.get_db(db_path) as db:
        cur = db.execute(f"UPDATE shopee_returns SET {', '.join(sets)} WHERE order_sn=?", params)
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy đơn hoàn huỷ '{order_sn}'")
        row = db.execute("SELECT * FROM shopee_returns WHERE order_sn=?", (order_sn.strip(),)).fetchone()
    return dict(row)


def delete_return(order_sn: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    with hub.get_db(db_path) as db:
        cur = db.execute("DELETE FROM shopee_returns WHERE order_sn=?", (order_sn.strip(),))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy đơn hoàn huỷ '{order_sn}'")
    return {"deleted": order_sn}


# ---------------------------------------------------------------------------
# 2. Shopee Inventory (Kho sản phẩm Shopee)
# ---------------------------------------------------------------------------

def _make_inv_id(shop_name: str, item_id: str, model_id: str, product_name: str) -> str:
    s = (shop_name or "shop").strip().lower()
    iid = (item_id or "").strip()
    mid = (model_id or "0").strip()
    if iid:
        return f"{s}::{iid}::{mid}"
    return f"{s}::name::{product_name.strip().lower()[:60]}"


def list_inventory(
    shop_name: str = "",
    needs_replace: str = "",
    q: str = "",
    limit: int = 400,
    db_path: Path = hub.DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if shop_name:
        clauses.append("shop_name = ?")
        params.append(shop_name)
    if needs_replace:
        clauses.append("needs_replace = ?")
        params.append(needs_replace)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(product_name LIKE ? OR item_id LIKE ? OR model_id LIKE ? OR variation LIKE ?)")
        params.extend([like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with hub.get_db(db_path) as db:
        rows = db.execute(
            f"""
            SELECT * FROM shopee_inventory {where}
            ORDER BY
                CASE WHEN needs_replace != '' THEN 1 ELSE 2 END,
                stock ASC,
                updated_at DESC
            LIMIT ?
            """,
            [*params, max(1, min(int(limit), 1000))],
        ).fetchall()
    return [dict(r) for r in rows]


def bulk_upsert_inventory(items: list[dict[str, Any]], db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    now = _now()
    upserted = 0
    with hub.get_db(db_path) as db:
        for raw in items:
            if not isinstance(raw, dict):
                continue
            pname = str(raw.get("product_name") or raw.get("Tên sản phẩm") or "").strip()
            if not pname:
                continue
            shop = str(raw.get("shop_name") or raw.get("Tên shop") or "").strip()
            iid = str(raw.get("item_id") or raw.get("ID sản phẩm") or "").strip()
            mid = str(raw.get("model_id") or raw.get("Model ID") or "").strip()
            inv_id = str(raw.get("id") or _make_inv_id(shop, iid, mid, pname)).strip()
            existing = db.execute("SELECT * FROM shopee_inventory WHERE id=?", (inv_id,)).fetchone()
            variation = str(raw.get("variation") or raw.get("Phân loại") or (existing["variation"] if existing else "")).strip()
            try:
                price = float(raw.get("price") if raw.get("price") is not None else (raw.get("Giá bán") if raw.get("Giá bán") is not None else (existing["price"] if existing else 0)))
            except Exception:
                price = 0.0
            try:
                stock = int(raw.get("stock") if raw.get("stock") is not None else (raw.get("Kho hàng") if raw.get("Kho hàng") is not None else (existing["stock"] if existing else 0)))
            except Exception:
                stock = 0
            needs_rep = str(raw.get("needs_replace") if raw.get("needs_replace") is not None else (raw.get("Cần thay thế") if raw.get("Cần thay thế") is not None else (existing["needs_replace"] if existing else ""))).strip()
            rep_url = str(raw.get("replace_url") or raw.get("Sản phẩm thay thế") or (existing["replace_url"] if existing else "")).strip()
            rep_note = str(raw.get("replace_note") or raw.get("Ghi chú thay thế") or (existing["replace_note"] if existing else "")).strip()
            note = str(raw.get("note") or raw.get("Ghi chú") or (existing["note"] if existing else "")).strip()
            scanned = str(raw.get("scanned_at") or raw.get("Quét lúc") or now).strip()

            db.execute(
                """
                INSERT INTO shopee_inventory(
                    id, shop_name, item_id, model_id, product_name, variation,
                    price, stock, needs_replace, replace_url, replace_note, note, scanned_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    shop_name=excluded.shop_name,
                    item_id=excluded.item_id,
                    model_id=excluded.model_id,
                    product_name=excluded.product_name,
                    variation=excluded.variation,
                    price=excluded.price,
                    stock=excluded.stock,
                    needs_replace=excluded.needs_replace,
                    replace_url=excluded.replace_url,
                    replace_note=excluded.replace_note,
                    note=excluded.note,
                    scanned_at=excluded.scanned_at,
                    updated_at=excluded.updated_at
                """,
                (inv_id, shop, iid, mid, pname, variation, price, stock, needs_rep, rep_url, rep_note, note, scanned, now),
            )
            upserted += 1
    return {"upserted": upserted}


def update_inventory(inv_id: str, updates: dict[str, Any], db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    allowed = ("needs_replace", "replace_url", "replace_note", "note", "price", "stock", "variation")
    sets, params = [], []
    for k in allowed:
        if k in updates:
            sets.append(f"{k}=?")
            if k == "price":
                params.append(float(updates[k] or 0))
            elif k == "stock":
                params.append(int(updates[k] or 0))
            else:
                params.append(str(updates[k] or "").strip())
    if not sets:
        raise ValueError("Không có trường nào để cập nhật.")
    sets.append("updated_at=?")
    params.append(_now())
    params.append(inv_id.strip())
    with hub.get_db(db_path) as db:
        cur = db.execute(f"UPDATE shopee_inventory SET {', '.join(sets)} WHERE id=?", params)
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy sản phẩm kho '{inv_id}'")
        row = db.execute("SELECT * FROM shopee_inventory WHERE id=?", (inv_id.strip(),)).fetchone()
    return dict(row)


# ---------------------------------------------------------------------------
# 3. Shopee Replacements Queue (Hàng đợi Sản phẩm thay thế)
# ---------------------------------------------------------------------------

def list_replacements(shop_name: str = "", status: str = "", db_path: Path = hub.DB_PATH) -> list[dict[str, Any]]:
    clauses, params = [], []
    if shop_name:
        clauses.append("shop_name = ?")
        params.append(shop_name)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with hub.get_db(db_path) as db:
        rows = db.execute(
            f"""
            SELECT * FROM shopee_replacements {where}
            ORDER BY CASE status WHEN 'queued' THEN 1 WHEN 'running' THEN 2 WHEN 'error' THEN 3 ELSE 4 END, updated_at DESC
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_replacement(
    new_product_name: str,
    shop_name: str = "",
    item_id: str = "",
    model_id: str = "",
    original_product: str = "",
    source_product: str = "",
    price: float = 0,
    image_folder_url: str = "",
    task_code: str = "",
    status: str = "queued",
    result_url: str = "",
    error: str = "",
    created_by: str = "",
    rep_id: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    clean_name = (new_product_name or original_product or "").strip()
    if not clean_name:
        raise ValueError("Tên sản phẩm thay thế không được rỗng.")
    st = status if status in REPLACEMENT_STATUSES else "queued"
    now = _now()
    rid = rep_id or f"rep_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    tcode = (task_code or f"REP-{int(time.time()) % 100000}").strip()
    with hub.get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO shopee_replacements(
                id, task_code, shop_name, item_id, model_id, original_product, source_product,
                new_product_name, price, image_folder_url, status, result_url, error, created_by, created_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                task_code=excluded.task_code,
                shop_name=excluded.shop_name,
                item_id=excluded.item_id,
                model_id=excluded.model_id,
                original_product=excluded.original_product,
                source_product=excluded.source_product,
                new_product_name=excluded.new_product_name,
                price=excluded.price,
                image_folder_url=excluded.image_folder_url,
                status=excluded.status,
                result_url=excluded.result_url,
                error=excluded.error,
                updated_at=excluded.updated_at
            """,
            (rid, tcode, shop_name.strip(), item_id.strip(), model_id.strip(), original_product.strip(), source_product.strip(), clean_name, float(price or 0), image_folder_url.strip(), st, result_url.strip(), error.strip(), created_by, now, now),
        )
        row = db.execute("SELECT * FROM shopee_replacements WHERE id=?", (rid,)).fetchone()
    return dict(row)


def claim_next_replacement(shop_name: str = "", db_path: Path = hub.DB_PATH) -> dict[str, Any] | None:
    with hub.get_db(db_path) as db:
        if shop_name:
            row = db.execute(
                "SELECT * FROM shopee_replacements WHERE status='queued' AND shop_name=? ORDER BY created_at ASC LIMIT 1",
                (shop_name.strip(),),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM shopee_replacements WHERE status='queued' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        db.execute("UPDATE shopee_replacements SET status='running', updated_at=? WHERE id=?", (_now(), row["id"]))
        updated = db.execute("SELECT * FROM shopee_replacements WHERE id=?", (row["id"],)).fetchone()
    return dict(updated)


def complete_replacement(rep_id: str, status: str = "done", result_url: str = "", error: str = "", db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    st = "done" if status == "done" else "error"
    with hub.get_db(db_path) as db:
        cur = db.execute(
            "UPDATE shopee_replacements SET status=?, result_url=?, error=?, updated_at=? WHERE id=?",
            (st, str(result_url or "").strip(), str(error or "").strip(), _now(), rep_id),
        )
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy tác vụ thay thế '{rep_id}'")
        row = db.execute("SELECT * FROM shopee_replacements WHERE id=?", (rep_id,)).fetchone()
    return dict(row)


def delete_replacement(rep_id: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    with hub.get_db(db_path) as db:
        cur = db.execute("DELETE FROM shopee_replacements WHERE id=?", (rep_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy tác vụ thay thế '{rep_id}'")
    return {"deleted": rep_id}


# ---------------------------------------------------------------------------
# 4. Master Products (Sản phẩm gốc -> Phân bổ sang Shop -> Insight & Drive)
# ---------------------------------------------------------------------------

def _hydrate_master_product(row: sqlite3.Row, insight_counts: dict[str, dict[str, int]] | None = None) -> dict[str, Any]:
    d = dict(row)
    try:
        shops = json.loads(d.pop("target_shops_json", "[]") or "[]")
        d["target_shops"] = [str(s) for s in shops if str(s) in SHOPEE_SHOPS] if isinstance(shops, list) else []
    except Exception:
        d["target_shops"] = []
    try:
        sfolders = json.loads(d.pop("shop_folders_json", "{}") or "{}")
        d["shop_folders"] = sfolders if isinstance(sfolders, dict) else {}
    except Exception:
        d["shop_folders"] = {}
    counts_map = (insight_counts or {}).get(d["id"], {})
    d["insight_counts_by_shop"] = counts_map
    d["total_insights"] = sum(counts_map.values())
    return d


def list_master_products(
    shop_key: str = "",
    status: str = "",
    q: str = "",
    limit: int = 300,
    db_path: Path = hub.DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(name LIKE ? OR sku LIKE ? OR brand LIKE ? OR keywords LIKE ? OR variants_text LIKE ?)")
        params.extend([like, like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with hub.get_db(db_path) as db:
        rows = db.execute(
            f"SELECT * FROM shopee_master_products {where} ORDER BY updated_at DESC LIMIT ?",
            [*params, max(1, min(int(limit), 1000))],
        ).fetchall()
        cnt_rows = db.execute(
            "SELECT master_product_id, shop_key, COUNT(*) AS cnt FROM shopee_insights WHERE master_product_id != '' GROUP BY master_product_id, shop_key"
        ).fetchall()
    insight_counts: dict[str, dict[str, int]] = {}
    for cr in cnt_rows:
        mpid = cr["master_product_id"]
        insight_counts.setdefault(mpid, {})[cr["shop_key"]] = int(cr["cnt"])
    out = [_hydrate_master_product(r, insight_counts) for r in rows]
    if shop_key:
        out = [p for p in out if shop_key in p["target_shops"]]
    return out


def upsert_master_product(
    name: str,
    sku: str = "",
    category: str = "Dược mỹ phẩm",
    brand: str = "",
    variants_text: str = "",
    price_min: float = 0,
    price_max: float = 0,
    keywords: str = "",
    drive_folder_url: str = "",
    target_shops: list[str] | None = None,
    shop_folders: dict[str, str] | None = None,
    status: str = "Đang bán",
    notes: str = "",
    created_by: str = "",
    product_id: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên sản phẩm gốc không được rỗng.")
    pid = product_id or f"mp_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    shops_clean = [str(s).strip() for s in (target_shops or []) if str(s).strip() in SHOPEE_SHOPS]
    folders_clean = {str(k).strip(): str(v).strip() for k, v in (shop_folders or {}).items() if str(k).strip() in SHOPEE_SHOPS and str(v or "").strip()}
    with hub.get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO shopee_master_products(
                id, name, sku, category, brand, variants_text, price_min, price_max,
                keywords, drive_folder_url, target_shops_json, shop_folders_json, status, notes, created_by, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                sku=excluded.sku,
                category=excluded.category,
                brand=excluded.brand,
                variants_text=excluded.variants_text,
                price_min=excluded.price_min,
                price_max=excluded.price_max,
                keywords=excluded.keywords,
                drive_folder_url=excluded.drive_folder_url,
                target_shops_json=excluded.target_shops_json,
                shop_folders_json=excluded.shop_folders_json,
                status=excluded.status,
                notes=excluded.notes,
                updated_at=excluded.updated_at
            """,
            (
                pid, clean_name, sku.strip(), category.strip() or "Dược mỹ phẩm", brand.strip(),
                variants_text.strip(), float(price_min or 0), float(price_max or 0),
                keywords.strip(), drive_folder_url.strip(),
                json.dumps(shops_clean, ensure_ascii=False),
                json.dumps(folders_clean, ensure_ascii=False),
                status.strip() or "Đang bán", notes.strip(), created_by, _now(),
            ),
        )
        row = db.execute("SELECT * FROM shopee_master_products WHERE id=?", (pid,)).fetchone()
    return _hydrate_master_product(row)


def distribute_master_product_to_shops(
    product_id: str,
    shop_keys: list[str],
    create_starter_insights: bool = True,
    created_by: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    valid_shops = [s for s in (shop_keys or []) if s in SHOPEE_SHOPS and s != "general"]
    if not valid_shops:
        raise ValueError("Cần chọn ít nhất 1 shop Shopee (dermaskin86, btderma.86, daily_house).")
    with hub.get_db(db_path) as db:
        row = db.execute("SELECT * FROM shopee_master_products WHERE id=?", (product_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy sản phẩm gốc '{product_id}'")
        mp = _hydrate_master_product(row)
        merged_shops = list(dict.fromkeys([*mp["target_shops"], *valid_shops]))
        db.execute(
            "UPDATE shopee_master_products SET target_shops_json=?, updated_at=? WHERE id=?",
            (json.dumps(merged_shops, ensure_ascii=False), _now(), product_id),
        )
        created_insights: list[dict[str, Any]] = []
        if create_starter_insights:
            for sk in valid_shops:
                exists = db.execute(
                    "SELECT id FROM shopee_insights WHERE master_product_id=? AND shop_key=? LIMIT 1",
                    (product_id, sk),
                ).fetchone()
                if exists:
                    continue
                iid = f"ins_{int(time.time() * 1000)}_{random.randint(100, 999)}"
                shop_drive = mp["shop_folders"].get(sk) or mp["drive_folder_url"]
                title = f"{mp['name']} · [{sk}]"
                db.execute(
                    """
                    INSERT INTO shopee_insights(
                        id, master_product_id, shop_key, product_name, post_title, record_type,
                        keywords, drive_folder_url, status_img, status_approve, status_post, created_by, updated_at
                    ) VALUES(?,?,?,?,?,'insight',?,?,'Chưa tạo','Nháp','Chưa đăng',?,?)
                    """,
                    (iid, product_id, sk, mp["name"], title, mp["keywords"], shop_drive, created_by, _now()),
                )
                created_insights.append(dict(db.execute("SELECT * FROM shopee_insights WHERE id=?", (iid,)).fetchone()))
        updated_mp = _hydrate_master_product(db.execute("SELECT * FROM shopee_master_products WHERE id=?", (product_id,)).fetchone())
    return {"product": updated_mp, "created_insights": created_insights, "created_count": len(created_insights)}


def delete_master_product(product_id: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    with hub.get_db(db_path) as db:
        cur = db.execute("DELETE FROM shopee_master_products WHERE id=?", (product_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy sản phẩm gốc '{product_id}'")
        db.execute("UPDATE shopee_insights SET master_product_id='' WHERE master_product_id=?", (product_id,))
    return {"deleted": product_id}


# ---------------------------------------------------------------------------
# 5. Shopee Insight Library & Đăng bài Shopee (gắn Sản phẩm gốc + Drive)
# ---------------------------------------------------------------------------

def list_insights(
    shop_key: str = "",
    status_post: str = "",
    status_approve: str = "",
    master_product_id: str = "",
    q: str = "",
    limit: int = 300,
    db_path: Path = hub.DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if shop_key:
        clauses.append("i.shop_key = ?")
        params.append(shop_key)
    if status_post:
        clauses.append("i.status_post = ?")
        params.append(status_post)
    if status_approve:
        clauses.append("i.status_approve = ?")
        params.append(status_approve)
    if master_product_id:
        clauses.append("i.master_product_id = ?")
        params.append(master_product_id)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(i.post_title LIKE ? OR i.product_name LIKE ? OR i.insight LIKE ? OR i.hook LIKE ? OR i.keywords LIKE ? OR m.name LIKE ?)")
        params.extend([like, like, like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with hub.get_db(db_path) as db:
        rows = db.execute(
            f"""
            SELECT i.*, m.name AS _mp_name, m.drive_folder_url AS _mp_drive, m.shop_folders_json AS _mp_shop_folders,
                   m.sku AS _mp_sku, m.variants_text AS _mp_variants, m.price_min AS _mp_pmin, m.price_max AS _mp_pmax
            FROM shopee_insights i
            LEFT JOIN shopee_master_products m ON m.id = i.master_product_id
            {where}
            ORDER BY
                CASE i.status_post WHEN 'Sẵn sàng' THEN 1 WHEN 'Chưa đăng' THEN 2 ELSE 3 END,
                i.updated_at DESC
            LIMIT ?
            """,
            [*params, max(1, min(int(limit), 1000))],
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        mp_name = d.pop("_mp_name", "") or ""
        mp_drive = d.pop("_mp_drive", "") or ""
        mp_sf_raw = d.pop("_mp_shop_folders", "{}") or "{}"
        d["master_sku"] = d.pop("_mp_sku", "") or ""
        d["master_variants"] = d.pop("_mp_variants", "") or ""
        d["master_price_min"] = d.pop("_mp_pmin", 0) or 0
        d["master_price_max"] = d.pop("_mp_pmax", 0) or 0
        try:
            mp_sf = json.loads(mp_sf_raw) if isinstance(mp_sf_raw, str) else {}
        except Exception:
            mp_sf = {}
        shop_drive = mp_sf.get(d.get("shop_key", ""), "") if isinstance(mp_sf, dict) else ""
        ins_drive = (d.get("drive_folder_url") or "").strip()
        if ins_drive:
            eff_drive, drive_src = ins_drive, "insight"
        elif shop_drive:
            eff_drive, drive_src = shop_drive, "shop"
        elif mp_drive:
            eff_drive, drive_src = mp_drive, "master"
        else:
            eff_drive, drive_src = "", ""
        d["master_product_name"] = mp_name
        d["master_drive_folder_url"] = mp_drive
        d["effective_drive_folder_url"] = eff_drive
        d["drive_source"] = drive_src
        out.append(d)
    return out


def upsert_insight(
    post_title: str,
    shop_key: str = "dermaskin86",
    master_product_id: str = "",
    product_name: str = "",
    record_type: str = "insight",
    insight: str = "",
    angle: str = "",
    hook: str = "",
    keywords: str = "",
    content_body: str = "",
    prompt_img: str = "",
    drive_folder_url: str = "",
    product_url: str = "",
    format_type: str = "",
    status_img: str = "Chưa tạo",
    status_approve: str = "Nháp",
    status_post: str = "Chưa đăng",
    notes: str = "",
    assignee: str = "",
    created_by: str = "",
    insight_id: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    clean_title = (post_title or "").strip()
    if not clean_title:
        raise ValueError("Tên post / Insight Shopee không được rỗng.")
    iid = insight_id or f"ins_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    sk = shop_key if shop_key in SHOPEE_SHOPS else "dermaskin86"
    mpid = (master_product_id or "").strip()
    final_pname = (product_name or "").strip()
    final_kw = (keywords or "").strip()
    with hub.get_db(db_path) as db:
        if mpid:
            mprow = db.execute("SELECT name, keywords FROM shopee_master_products WHERE id=?", (mpid,)).fetchone()
            if mprow:
                if not final_pname:
                    final_pname = mprow["name"]
                if not final_kw:
                    final_kw = mprow["keywords"]
        db.execute(
            """
            INSERT INTO shopee_insights(
                id, master_product_id, shop_key, product_name, post_title, record_type, insight, angle, hook, keywords,
                content_body, prompt_img, drive_folder_url, product_url, format_type,
                status_img, status_approve, status_post, notes, assignee, created_by, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                master_product_id=excluded.master_product_id,
                shop_key=excluded.shop_key,
                product_name=excluded.product_name,
                post_title=excluded.post_title,
                record_type=excluded.record_type,
                insight=excluded.insight,
                angle=excluded.angle,
                hook=excluded.hook,
                keywords=excluded.keywords,
                content_body=excluded.content_body,
                prompt_img=excluded.prompt_img,
                drive_folder_url=excluded.drive_folder_url,
                product_url=excluded.product_url,
                format_type=excluded.format_type,
                status_img=excluded.status_img,
                status_approve=excluded.status_approve,
                status_post=excluded.status_post,
                notes=excluded.notes,
                assignee=excluded.assignee,
                updated_at=excluded.updated_at
            """,
            (
                iid, mpid, sk, final_pname, clean_title, record_type.strip() or "insight",
                insight.strip(), angle.strip(), hook.strip(), final_kw,
                content_body, prompt_img.strip(), drive_folder_url.strip(), product_url.strip(), format_type.strip(),
                status_img.strip() or "Chưa tạo", status_approve.strip() or "Nháp", status_post.strip() or "Chưa đăng",
                notes.strip(), assignee.strip(), created_by, _now(),
            ),
        )
        row = db.execute("SELECT * FROM shopee_insights WHERE id=?", (iid,)).fetchone()
    return dict(row)


def get_listing_pack(
    shop_key: str = "",
    status_post: str = "",
    master_product_id: str = "",
    limit: int = 100,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """Bot-ready payload combining Insight content + Master Product variants + resolved Drive folder URL."""
    items = list_insights(
        shop_key=shop_key,
        status_post=status_post,
        master_product_id=master_product_id,
        limit=limit,
        db_path=db_path,
    )
    pack = []
    for it in items:
        pack.append({
            "insight_id": it["id"],
            "shop_key": it["shop_key"],
            "shop_label": SHOPEE_SHOPS.get(it["shop_key"], it["shop_key"]),
            "master_product_id": it.get("master_product_id", ""),
            "product_name": it.get("product_name") or it.get("master_product_name", ""),
            "sku": it.get("master_sku", ""),
            "variants_text": it.get("master_variants", ""),
            "price_min": it.get("master_price_min", 0),
            "price_max": it.get("master_price_max", 0),
            "post_title": it["post_title"],
            "hook": it.get("hook", ""),
            "angle": it.get("angle", ""),
            "insight": it.get("insight", ""),
            "keywords": it.get("keywords", ""),
            "content_body": it.get("content_body", ""),
            "prompt_img": it.get("prompt_img", ""),
            "effective_drive_folder_url": it.get("effective_drive_folder_url", ""),
            "drive_source": it.get("drive_source", ""),
            "insight_drive_folder_url": it.get("drive_folder_url", ""),
            "master_drive_folder_url": it.get("master_drive_folder_url", ""),
            "product_url": it.get("product_url", ""),
            "status_img": it.get("status_img", ""),
            "status_approve": it.get("status_approve", ""),
            "status_post": it.get("status_post", ""),
        })
    return {"count": len(pack), "shop_key": shop_key, "status_post": status_post, "items": pack}


def delete_insight(insight_id: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    with hub.get_db(db_path) as db:
        cur = db.execute("DELETE FROM shopee_insights WHERE id=?", (insight_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy Insight '{insight_id}'")
    return {"deleted": insight_id}


# ---------------------------------------------------------------------------
# Overview & Summary Stats
# ---------------------------------------------------------------------------

def get_shopee_summary_stats(db_path: Path = hub.DB_PATH) -> dict[str, int]:
    with hub.get_db(db_path) as db:
        ret_total = db.execute("SELECT COUNT(*) FROM shopee_returns").fetchone()[0]
        ret_pending = db.execute("SELECT COUNT(*) FROM shopee_returns WHERE handle_status IN ('Chưa xử lý', 'Đang kiểm tra', 'Khiếu nại')").fetchone()[0]
        ret_red = db.execute("SELECT COUNT(*) FROM shopee_returns WHERE LOWER(color_flag) IN ('đỏ', 'red') AND handle_status = 'Chưa xử lý'").fetchone()[0]
        inv_total = db.execute("SELECT COUNT(*) FROM shopee_inventory").fetchone()[0]
        inv_replace = db.execute("SELECT COUNT(*) FROM shopee_inventory WHERE needs_replace != ''").fetchone()[0]
        rep_queued = db.execute("SELECT COUNT(*) FROM shopee_replacements WHERE status IN ('queued', 'running')").fetchone()[0]
        ins_total = db.execute("SELECT COUNT(*) FROM shopee_insights").fetchone()[0]
        ins_ready = db.execute("SELECT COUNT(*) FROM shopee_insights WHERE status_post IN ('Chưa đăng', 'Sẵn sàng')").fetchone()[0]
        mp_total = db.execute("SELECT COUNT(*) FROM shopee_master_products").fetchone()[0]
    return {
        "master_products_total": mp_total,
        "returns_total": ret_total,
        "returns_pending": ret_pending,
        "returns_red_pending": ret_red,
        "inventory_total": inv_total,
        "inventory_needs_replace": inv_replace,
        "replacements_queued": rep_queued,
        "insights_total": ins_total,
        "insights_pending": ins_ready,
    }


def get_shopee_overview(db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    return {
        "stats": get_shopee_summary_stats(db_path=db_path),
        "master_products": list_master_products(limit=250, db_path=db_path),
        "returns": list_returns(limit=250, db_path=db_path),
        "inventory": list_inventory(limit=300, db_path=db_path),
        "replacements": list_replacements(db_path=db_path),
        "insights": list_insights(limit=250, db_path=db_path),
        "shops": SHOPEE_SHOPS,
    }


# ---------------------------------------------------------------------------
# 1-Click Notion Historical Import (never stores token)
# ---------------------------------------------------------------------------

def _notion_query_all(token: str, db_id: str, max_pages: int = 15) -> list[dict[str, Any]]:
    headers = {
        "Authorization": f"Bearer {token.strip()}",
        "Notion-Version": "2022-06-28",
        "Content-Type": "application/json",
    }
    results: list[dict[str, Any]] = []
    cursor = None
    for _ in range(max_pages):
        payload: dict[str, Any] = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor
        req = urllib.request.Request(
            f"https://api.notion.com/v1/databases/{db_id}/query",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read().decode("utf-8"))
        results.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return results


def _nt_prop_text(props: dict[str, Any], name: str) -> str:
    p = props.get(name) or {}
    t = p.get("type")
    if t == "title":
        return "".join(x.get("plain_text", "") for x in p.get("title", [])).strip()
    if t == "rich_text":
        return "".join(x.get("plain_text", "") for x in p.get("rich_text", [])).strip()
    if t == "select" and p.get("select"):
        return str(p["select"].get("name") or "").strip()
    if t == "status" and p.get("status"):
        return str(p["status"].get("name") or "").strip()
    if t == "url":
        return str(p.get("url") or "").strip()
    if t == "date" and p.get("date"):
        return str(p["date"].get("start") or "").strip()
    if t == "number" and p.get("number") is not None:
        return str(p["number"])
    return ""


def _nt_prop_num(props: dict[str, Any], name: str) -> float:
    p = props.get(name) or {}
    if p.get("type") == "number" and p.get("number") is not None:
        return float(p["number"])
    return 0.0


def sync_from_notion(
    notion_token: str,
    targets: list[str] | None = None,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    token = (notion_token or "").strip()
    if not token:
        raise ValueError("Cần nhập Notion Access Token (ntn_... hoặc secret_...).")
    wanted = set(targets or ["products", "returns", "inventory", "insights"])
    summary: dict[str, Any] = {"products": 0, "returns": 0, "inventory": 0, "insights": 0, "errors": []}

    if "products" in wanted:
        try:
            rows = _notion_query_all(token, DEFAULT_NOTION_SHOPEE_DBS["master_products"], max_pages=5)
            p_cnt = 0
            for r in rows:
                pr = r.get("properties", {})
                pname = _nt_prop_text(pr, "Tên sản phẩm")
                if not pname:
                    continue
                upsert_master_product(
                    product_id=f"ntmp_{r['id'].replace('-', '')}",
                    name=pname,
                    sku=_nt_prop_text(pr, "SKU"),
                    category=_nt_prop_text(pr, "Nhóm sản phẩm") or "Dược mỹ phẩm",
                    brand=_nt_prop_text(pr, "Thương hiệu"),
                    variants_text=_nt_prop_text(pr, "Biến thể & giá bán"),
                    price_min=_nt_prop_num(pr, "Giá từ") or _nt_prop_num(pr, "Giá biến thể 1"),
                    price_max=_nt_prop_num(pr, "Giá đến") or _nt_prop_num(pr, "Giá biến thể 1"),
                    keywords=_nt_prop_text(pr, "Từ khóa chính"),
                    drive_folder_url=_nt_prop_text(pr, "Media chung"),
                    target_shops=["dermaskin86"],
                    status=_nt_prop_text(pr, "Trạng thái kinh doanh") or _nt_prop_text(pr, "Trạng thái xử lý sản phẩm") or "Đang bán",
                    notes=_nt_prop_text(pr, "Ghi chú"),
                    created_by="notion_sync",
                    db_path=db_path,
                )
                p_cnt += 1
            summary["products"] = p_cnt
        except Exception as exc:
            summary["errors"].append(f"products: {exc}")

    if "returns" in wanted:
        try:
            rows = _notion_query_all(token, DEFAULT_NOTION_SHOPEE_DBS["returns"], max_pages=15)
            items = []
            for r in rows:
                pr = r.get("properties", {})
                order_sn = _nt_prop_text(pr, "Mã đơn hàng")
                if not order_sn:
                    continue
                items.append({
                    "order_sn": order_sn,
                    "tracking_number": _nt_prop_text(pr, "Mã vận đơn"),
                    "profile_name": _nt_prop_text(pr, "Profile"),
                    "delivery_status": _nt_prop_text(pr, "Vận chuyển chiều giao hàng"),
                    "shopee_status": _nt_prop_text(pr, "Trạng thái Shopee"),
                    "sheet_status": _nt_prop_text(pr, "Tình trạng Sheet"),
                    "sheet_checked_at": _nt_prop_text(pr, "Kiểm tra Sheet lúc"),
                    "color_flag": _nt_prop_text(pr, "Màu"),
                    "handle_status": _nt_prop_text(pr, "Xử lý") or "Chưa xử lý",
                    "detected_at": _nt_prop_text(pr, "Phát hiện lúc"),
                    "updated_at": _nt_prop_text(pr, "Cập nhật lúc") or _now(),
                })
            res = bulk_upsert_returns(items, source="notion", db_path=db_path)
            summary["returns"] = res["upserted"]
        except Exception as exc:
            summary["errors"].append(f"returns: {exc}")

    if "inventory" in wanted:
        try:
            rows = _notion_query_all(token, DEFAULT_NOTION_SHOPEE_DBS["inventory"], max_pages=15)
            items = []
            for r in rows:
                pr = r.get("properties", {})
                pname = _nt_prop_text(pr, "Tên sản phẩm")
                if not pname:
                    continue
                items.append({
                    "shop_name": _nt_prop_text(pr, "Tên shop"),
                    "item_id": _nt_prop_text(pr, "ID sản phẩm"),
                    "model_id": _nt_prop_text(pr, "Model ID"),
                    "product_name": pname,
                    "variation": _nt_prop_text(pr, "Phân loại"),
                    "price": _nt_prop_num(pr, "Giá bán"),
                    "stock": int(_nt_prop_num(pr, "Kho hàng")),
                    "needs_replace": _nt_prop_text(pr, "Cần thay thế"),
                    "replace_url": _nt_prop_text(pr, "Sản phẩm thay thế"),
                    "replace_note": _nt_prop_text(pr, "Ghi chú thay thế"),
                    "note": _nt_prop_text(pr, "Ghi chú"),
                    "scanned_at": _nt_prop_text(pr, "Quét lúc"),
                })
            res = bulk_upsert_inventory(items, db_path=db_path)
            summary["inventory"] = res["upserted"]
        except Exception as exc:
            summary["errors"].append(f"inventory: {exc}")

    if "insights" in wanted:
        ins_sources = [
            ("dermaskin86", DEFAULT_NOTION_SHOPEE_DBS["insights_dermaskin86"]),
            ("btderma.86", DEFAULT_NOTION_SHOPEE_DBS["insights_btderma"]),
            ("daily_house", DEFAULT_NOTION_SHOPEE_DBS["insights_daily"]),
            ("general", DEFAULT_NOTION_SHOPEE_DBS["insights_legacy"]),
        ]
        count = 0
        for shop_key, db_id in ins_sources:
            try:
                rows = _notion_query_all(token, db_id, max_pages=3)
                for r in rows:
                    pr = r.get("properties", {})
                    title = _nt_prop_text(pr, "Tên post Shopee") or _nt_prop_text(pr, "Tên sản phẩm")
                    if not title:
                        continue
                    upsert_insight(
                        insight_id=f"nt_{r['id'].replace('-', '')}",
                        shop_key=shop_key,
                        post_title=title,
                        record_type=_nt_prop_text(pr, "Loại bản ghi") or "insight",
                        insight=_nt_prop_text(pr, "Insight"),
                        angle=_nt_prop_text(pr, "Angle"),
                        hook=_nt_prop_text(pr, "Hook"),
                        keywords=_nt_prop_text(pr, "Từ khóa chính cho insight"),
                        content_body=_nt_prop_text(pr, "Nội dung đăng Shopee"),
                        prompt_img=_nt_prop_text(pr, "Prompt hình"),
                        drive_folder_url=_nt_prop_text(pr, "Link Drive bộ ảnh"),
                        product_url=_nt_prop_text(pr, "Đường dẫn sản phẩm") or _nt_prop_text(pr, "URL"),
                        format_type=_nt_prop_text(pr, "Format"),
                        status_img=_nt_prop_text(pr, "Trạng thái tạo hình") or "Chưa tạo",
                        status_approve=_nt_prop_text(pr, "Trạng thái duyệt") or "Nháp",
                        status_post=_nt_prop_text(pr, "Trạng thái đăng Shopee") or "Chưa đăng",
                        notes=_nt_prop_text(pr, "Ghi chú"),
                        created_by="notion_sync",
                        db_path=db_path,
                    )
                    count += 1
            except Exception as exc:
                summary["errors"].append(f"insights_{shop_key}: {exc}")
        summary["insights"] = count

    return summary

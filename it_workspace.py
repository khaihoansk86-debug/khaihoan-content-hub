#!/usr/bin/env python3
"""
IT Multi-Dev Project Hierarchy, Project Work Comments & Anti Cross-Project Architecture Engine.

Organizes Tab IT cleanly around:
  1) Parent Projects -> Sub-Projects (`parent_id`) + Cross-Project Links (`linked_project_ids`),
     assigned to specific IT Developers (e.g. "IT Đạt", "Admin") with accompanying Git Repos,
     Server runtime endpoints, and Database locations.
  2) Direct Project Work Comments (`dev_project_comments`): leave a comment right on any project
     when an update/fix/feature is needed; IT sees it immediately and hands it to Anti in 1 click.
  3) Cross-Project Anti Context (`build_anti_project_context` / MCP `hub_get_project_anti_context`):
     gives Anti exact Git repo URLs, local & Xeon folder paths, server IPs/ports, reverse-proxy routes,
     databases, and open work comments across 1 or multiple linked projects (e.g. Ops Hub + Keyword Tool).
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

import hub

VALID_COMMENT_KINDS = ("task", "update", "bug", "note")
VALID_COMMENT_STATUSES = ("open", "doing", "done")

# Hierarchical Project Blueprint: 5 Parent Projects + 8 Sub-Projects
_HIERARCHICAL_PROJECTS_SEED: list[dict[str, Any]] = [
    # -----------------------------------------------------------------------
    # 1. ROOT: KHẢI HOÀN OPS HUB & ECOSYSTEM SUB-PROJECTS
    # -----------------------------------------------------------------------
    {
        "id": "prj_ops_hub_root",
        "code": "PRJ-01",
        "parent_id": "",
        "project_group": "Content Hub",
        "display_title": "Khải Hoàn Ops Hub (Trung Tâm Điều Hành & 69 MCP)",
        "summary": "Trục trung tâm kết nối toàn bộ hệ thống: Quản lý lịch bài đa kênh, hộp thư Messenger/Comment AI Dược sĩ, Shopee Hub, Tab IT và cổng reverse-proxy nhúng các công cụ con (Ads Cockpit, Keyword Tool).",
        "data_flow": "HTTPS hub.khaihoanderma.com (Cloudflare Tunnel) -> Xeon Docker khaihoan-content-hub (:8896) -> SQLite /app/data/content_hub.sqlite + Proxy sang Ads (:8897) & Keyword Tool (192.168.1.67:8080).",
        "connection_spec": (
            "- Server chạy chính: Xeon 192.168.1.140:8896 (Docker container `khaihoan-content-hub`, `khaihoan-cloudflared`, `khaihoan-chrome-sandbox` :6080).\n"
            "- Thư mục trên Xeon: `C:\\khaihoan-content-hub` | Thư mục trên Máy Dev (192.168.1.58): `C:\\Users\\Admin\\Documents\\antigravity\\amazing-curie\\content_hub_mac`.\n"
            "- Database: `#DB-01` SQLite `/app/data/content_hub.sqlite` (`C:\\khaihoan-content-hub\\data\\content_hub.sqlite`).\n"
            "- Điểm nối sang Dự án con:\n"
            "  1) Meta Ads Cockpit: Reverse proxy `/ext-tool/ads/{subpath}` -> `http://192.168.1.140:8897/` + API `/api/ads-feedback`, `/api/ads-intelligence` (`mcp_server.py`).\n"
            "  2) Keyword Tool: Reverse proxy `/ext-tool/keyword/{subpath}` -> biến `KEYWORD_TOOL_UPSTREAM` / `http://192.168.1.67:8080` (`shopeepc:8080`) trong `mcp_server.py`.\n"
            "  3) Eagle Media: `/api/local-agent/*` nhận ảnh 2 làn từ `mac_inverter.py` (:41595 / :8898).\n"
            "  4) Web Derma/Pharma: `/api/webhooks/woocommerce` đồng bộ sản phẩm `WD-*` & `WP-*`.\n"
            "  5) RustDesk Remote Control (Admin-only): Reverse proxy `/ext-tool/rustdesk/*` -> `http://192.168.1.140:21114` + WSS `/ext-tool/rustdesk-ws/id|relay` -> `hbbs:21128` / `hbbr:21119` + API `/api/rustdesk/*`.\n"
            "- Lệnh Deploy lên Xeon: `ssh xeon \"Set-Location 'C:\\khaihoan-content-hub'; git pull origin main; docker compose up -d content-hub\"`"
        ),
        "primary_server": "Server Xeon (192.168.1.140:8896)",
        "repo_names": ["khaihoan-content-hub"],
        "db_codes": ["DB-01"],
        "linked_ids": ["prj_sub_ads_cockpit", "prj_sub_keyword_tool", "prj_sub_shopee_watcher", "prj_sub_eagle_media", "prj_web_ecom"],
        "sort_order": 10,
    },
    {
        "id": "prj_sub_ads_cockpit",
        "code": "PRJ-01A",
        "parent_id": "prj_ops_hub_root",
        "project_group": "Ads & Marketing",
        "display_title": "Meta Ads Cockpit v25.0 (Dự án con nhúng vào Hub)",
        "summary": "Hệ thống đọc số liệu & tự động tối ưu ngân sách Meta Ads 24/24 (gộp T1+T2, khóa geo=0), cảnh báo SLA Inbox và trả dữ liệu thông minh về Ops Hub.",
        "data_flow": "Xeon :8897 (C:\\code facebook ads khaihoan) <-> Hub Proxy `/ext-tool/ads/*` & `/api/ads-intelligence` <-> Tab Operation -> Ads Facebook.",
        "connection_spec": (
            "- Server chạy: Xeon `http://192.168.1.140:8897/` (thư mục Xeon: `C:\\code facebook ads khaihoan`, thư mục Máy Dev: `D:\\code facebook ads khaihoan`).\n"
            "- Liên thông với Ops Hub (`PRJ-01`): Hub nhúng giao diện qua `api_proxy_ads_tool` (`/ext-tool/ads/*` trong `mcp_server.py` + `static/js/operation.js`) và trao đổi tín hiệu Ads-Content qua `/api/ads-feedback`, `/api/ads-intelligence`, `/api/analytics/unified-brief`.\n"
            "- Database: `#DB-05` Local SQLite/Store tại `C:\\code facebook ads khaihoan` trên Xeon."
        ),
        "primary_server": "Server Xeon (192.168.1.140:8897)",
        "repo_names": ["Facebook-ads-campaign"],
        "db_codes": ["DB-05"],
        "linked_ids": ["prj_ops_hub_root"],
        "sort_order": 11,
    },
    {
        "id": "prj_sub_keyword_tool",
        "code": "PRJ-01B",
        "parent_id": "prj_ops_hub_root",
        "project_group": "Shopee & E-com",
        "display_title": "Keyword Tool & Insight Shopee/Thuocsi (Dự án con liên thông Hub)",
        "summary": "Công cụ cào & đào từ khóa ngách, phân tích đánh giá đối thủ Shopee / Thuocsi (Scraping Tool Keyword Pro + MCP keyword-hunter), nhúng trực tiếp vào Operation & Shopee Hub.",
        "data_flow": "Máy shopeepc (192.168.1.67:8080) + MCP keyword-hunter (Máy Dev D:\\insight shopee) <-> Hub Reverse Proxy `/ext-tool/keyword/*` & `/api/shopee/listing-pack`.",
        "connection_spec": (
            "- Server Web Tool chạy tại: `http://192.168.1.67:8080` (`http://shopeepc:8080`, cấu hình qua biến `KEYWORD_TOOL_UPSTREAM` trên Xeon).\n"
            "- Mã nguồn & MCP `keyword-hunter`: Repo `khanhle0294/insight-shopee`, thư mục trên Máy Dev (192.168.1.58): `D:\\insight shopee`.\n"
            "- Database: `#DB-09` Keyword Hunter & Thuocsi Gold Vault.\n"
            "- Cách nối với Ops Hub (`PRJ-01`):\n"
            "  + Backend Hub (`mcp_server.py` hàm `api_proxy_keyword_tool` dòng ~8856): forward mọi request `/ext-tool/keyword/{subpath}` (kèm cookie/headers) về `http://192.168.1.67:8080`.\n"
            "  + Frontend Hub (`static/js/operation.js` mục `keyword_tool` & `static/js/shopee_hub.js` mục `spNav_keyword_tool`): render iframe `/ext-tool/keyword/` + gọi dữ liệu Insight sản phẩm trong `shopee_hub.py`."
        ),
        "primary_server": "Máy shopeepc (192.168.1.67:8080) & Máy Dev (192.168.1.58)",
        "repo_names": ["insight-shopee"],
        "db_codes": ["DB-09"],
        "linked_ids": ["prj_ops_hub_root", "prj_sub_shopee_watcher"],
        "sort_order": 12,
    },
    {
        "id": "prj_sub_shopee_watcher",
        "code": "PRJ-01C",
        "parent_id": "prj_ops_hub_root",
        "project_group": "Shopee & E-com",
        "display_title": "Shopee Return Watcher & Đồng Bộ Kho 3 Shop",
        "summary": "Theo dõi tự động đơn hoàn huỷ, tồn kho & hàng thay thế của 3 shop (dermaskin86, btderma.86, daily_house) đẩy trực tiếp về phân hệ Shopee trên Hub.",
        "data_flow": "Watcher Worker (D:\\shopee-return-watcher) -> POST `/api/shopee/returns/bulk` & `/api/shopee/inventory/bulk` trên Xeon Hub (:8896).",
        "connection_spec": (
            "- Repo: `khaihoansk86-debug/shopee-return-watcher` | Thư mục Máy Dev: `D:\\shopee-return-watcher`.\n"
            "- Kết nối thẳng vào `shopee_hub.py` của Ops Hub (`PRJ-01`) tại `https://hub.khaihoanderma.com/api/shopee/*`, ghi vào bảng `shopee_returns`, `shopee_inventory`, `shopee_replacements` trong `#DB-01`."
        ),
        "primary_server": "Máy vận hành Shopee -> Xeon (:8896)",
        "repo_names": ["shopee-return-watcher"],
        "db_codes": ["DB-01"],
        "linked_ids": ["prj_ops_hub_root", "prj_sub_keyword_tool"],
        "sort_order": 13,
    },
    {
        "id": "prj_sub_eagle_media",
        "code": "PRJ-01D",
        "parent_id": "prj_ops_hub_root",
        "project_group": "AI & Media Studio",
        "display_title": "Eagle DAM, Vision AI & Cầu Nối Ảnh MacInverter",
        "summary": "Phân loại ảnh/clip phòng khám thật trên Eagle Desktop (:41595) bằng AI Vision (:8898), lọc trùng 30 ngày, tẩy sạch metadata C2PA và bơm ảnh lên Hub.",
        "data_flow": "Eagle (:41595) + Vision MCP (:8898) <-> `local_agent/mac_inverter.py` <-> Xeon Hub `/api/local-agent/heartbeat|jobs` + SSE `media_job_created`.",
        "connection_spec": (
            "- Repo: `khaihoansk86-debug/gphotos-eagle-ai` | Thư mục: `C:\\Users\\Admin\\Documents\\antigravity\\amazing-curie\\gphotos_eagle_ai` + `content_hub_mac/local_agent/mac_inverter.py`.\n"
            "- Cổng dịch vụ: Eagle Local API `127.0.0.1:41595`, MCP `gphotos-content-vision` `127.0.0.1:8898/mcp`.\n"
            "- Phối hợp với Ops Hub (`PRJ-01`): Làn nhanh `suggest` trả thumbnail 480px trong 2-5s; làn `commit` tẩy EXIF/C2PA bằng Pillow và upload ảnh gốc vào `/api/media/upload`."
        ),
        "primary_server": "Mac Mini / Máy Media (:41595 · :8898)",
        "repo_names": ["gphotos-eagle-ai"],
        "db_codes": ["DB-08"],
        "linked_ids": ["prj_ops_hub_root"],
        "sort_order": 14,
    },

    # -----------------------------------------------------------------------
    # 2. ROOT: HỆ THỐNG POS NHÀ THUỐC, SPA CLINIC & ZALO CSKH
    # -----------------------------------------------------------------------
    {
        "id": "prj_pos_root",
        "code": "PRJ-02",
        "parent_id": "",
        "project_group": "POS & Cửa Hàng",
        "display_title": "Hệ Thống POS Bán Hàng, Spa Clinic & Chăm Sóc Khách",
        "summary": "Toàn bộ phần mềm vận hành tại điểm bán Khải Hoàn: POS Nhà thuốc, POS Skincare & Spa Clinic, Zalo Bot gửi tin CSKH/khuyến mãi và Smart Parking.",
        "data_flow": "Apps POS -> 2 cụm Supabase PostgreSQL 17 độc lập trên Server Xeon (:8000/:5432 & :8010/:5433) -> Zalo Gateway (:3000).",
        "connection_spec": (
            "- Cụm Backend đặt hoàn toàn trên Server Xeon `192.168.1.140`:\n"
            "  + Cụm Pharma POS: `supabase-envoy` `:8000`, `supabase-db` `:5432`, `supabase-pooler` `:6543` (`#DB-02`).\n"
            "  + Cụm Spa Clinic POS: `spapos-envoy` `:8010`, `spapos-db` `:5433`, `spapos-pooler` `:6544` (`#DB-03`).\n"
            "  + Quản trị DB trực quan: Adminer `http://192.168.1.140:8080`."
        ),
        "primary_server": "Server Xeon (192.168.1.140 :8000 / :8010)",
        "repo_names": [],
        "db_codes": ["DB-02", "DB-03"],
        "linked_ids": ["prj_sub_pharma_pos", "prj_sub_spa_pos", "prj_sub_zalo_bot"],
        "sort_order": 20,
    },
    {
        "id": "prj_sub_pharma_pos",
        "code": "PRJ-02A",
        "parent_id": "prj_pos_root",
        "project_group": "POS & Cửa Hàng",
        "display_title": "POS Nhà Thuốc Khải Hoàn (Pharma POS)",
        "summary": "Bán lẻ thuốc & dược mỹ phẩm tại quầy, kiểm soát lô/hạn dùng, xuất hóa đơn, công nợ nhà cung cấp và lịch sử khách mua thuốc.",
        "data_flow": "Frontend/Monorepo POS -> Xeon Supabase `:8000` / Postgres `:5432` (`#DB-02`) -> Zalo Bot CSKH.",
        "connection_spec": (
            "- Repo: `khaihoansk86-debug/Khaihoanpharmapos`.\n"
            "- Thư mục trên Xeon: `C:\\KhaiHoan\\app_extracted` | Thư mục trên Máy Dev (192.168.1.58): `D:\\KhaiHoanPOS\\pos` và `D:\\Khaihoanpharmapos\\monorepo`.\n"
            "- Database: `#DB-02` Supabase PostgreSQL 17 tại `192.168.1.140:5432` (Pooler `:6543`, Envoy API `:8000`)."
        ),
        "primary_server": "Server Xeon (:8000 / PG :5432)",
        "repo_names": ["Khaihoanpharmapos"],
        "db_codes": ["DB-02"],
        "linked_ids": ["prj_pos_root", "prj_sub_zalo_bot"],
        "sort_order": 21,
    },
    {
        "id": "prj_sub_spa_pos",
        "code": "PRJ-02B",
        "parent_id": "prj_pos_root",
        "project_group": "POS & Cửa Hàng",
        "display_title": "POS Khải Hoàn Skincare & Spa Clinic (SpaPOS)",
        "summary": "Quản lý hồ sơ soi da, phác đồ điều trị, thẻ liệu trình nhiều buổi, đặt lịch hẹn và tính tour/hoa hồng kỹ thuật viên Spa.",
        "data_flow": "SpaPOS Web/App -> Xeon SpaPOS Supabase `:8010` / Postgres `:5433` (`#DB-03`) -> Zalo Promotions.",
        "connection_spec": (
            "- Repo: `khaihoansk86-debug/khaihoan-skincare-pos` (Private).\n"
            "- Thư mục trên Xeon: `C:\\KhaiHoanSpaPOS` & `C:\\Project Anti\\khaihoan-skincare-pos` | Thư mục trên Máy Dev: `D:\\KhaiHoanSpaPOS`.\n"
            "- Database: `#DB-03` Supabase PostgreSQL 17 tại `192.168.1.140:5433` (Pooler `:6544`, Envoy API `:8010`)."
        ),
        "primary_server": "Server Xeon (:8010 / PG :5433)",
        "repo_names": ["khaihoan-skincare-pos"],
        "db_codes": ["DB-03"],
        "linked_ids": ["prj_pos_root", "prj_sub_zalo_bot"],
        "sort_order": 22,
    },
    {
        "id": "prj_sub_zalo_bot",
        "code": "PRJ-02C",
        "parent_id": "prj_pos_root",
        "project_group": "Zalo & Automation",
        "display_title": "Zalo Gateway & Chiến Dịch CSKH / Khuyến Mãi",
        "summary": "Cổng gửi tin nhắn Zalo tự động nhắc lịch tái khám, gửi ưu đãi chia đợt 30 phút/lần chống khóa tài khoản từ POS và bắn thông báo giao việc từ Ops Hub.",
        "data_flow": "POS (`#DB-02`, `#DB-03`) + Ops Hub (`zalo_notify.py`) -> POST Zalo Gateway (`/api/send-message`) -> Zalo Khách hàng & Nhân sự.",
        "connection_spec": (
            "- Repo: `khaihoansk86-debug/Khaihoan-zalo-bot` (Private).\n"
            "- Thư mục trên Xeon: `C:\\Project Anti\\zalo pos spa` & `C:\\KhaiHoan\\zalo-bot-b8002dd` | Thư mục Máy Dev: `D:\\KhaiHoanPOS\\zalo-bot`.\n"
            "- Phối hợp liên thông: Nhận API `POST /api/send-message` (`{phone, message, account_id}`) từ `zalo_notify.py` của Ops Hub (`PRJ-01`) và đọc/ghi tiến độ gửi chiến dịch vào DB POS (`PRJ-02A`, `PRJ-02B`)."
        ),
        "primary_server": "Xeon / Máy Vận Hành Zalo (:3000)",
        "repo_names": ["Khaihoan-zalo-bot"],
        "db_codes": ["DB-02", "DB-03"],
        "linked_ids": ["prj_pos_root", "prj_ops_hub_root"],
        "sort_order": 23,
    },
    {
        "id": "prj_sub_parking",
        "code": "PRJ-02D",
        "parent_id": "prj_pos_root",
        "project_group": "POS & Cửa Hàng",
        "display_title": "Smart Parking (Bãi Xe Thông Minh Cửa Hàng)",
        "summary": "Quản lý xe khách ra vào tại cửa hàng Khải Hoàn.",
        "data_flow": "Camera / Máy quầy -> Smart Parking App.",
        "connection_spec": "- Repo: `khaihoansk86-debug/Khai-hoan-smart-parking` | Thư mục Máy Dev: `D:\\Khai-hoan-smart-parking`.",
        "primary_server": "Máy quầy cửa hàng",
        "repo_names": ["Khai-hoan-smart-parking"],
        "db_codes": [],
        "linked_ids": ["prj_pos_root"],
        "sort_order": 24,
    },

    # -----------------------------------------------------------------------
    # 3. ROOT: WEBSITE THƯƠNG MẠI ĐIỆN TỬ DERMA & PHARMA
    # -----------------------------------------------------------------------
    {
        "id": "prj_web_ecom",
        "code": "PRJ-03",
        "parent_id": "",
        "project_group": "Web Derma/Pharma",
        "display_title": "Website TMĐT Khải Hoàn Derma & Khải Hoàn Pharma",
        "summary": "2 website WordPress + WooCommerce (`khaihoanderma.com` & `khaihoanpharma.com`), đồng bộ danh mục sản phẩm `WD-*` và `WP-*` realtime về Ops Hub.",
        "data_flow": "Cloud Hosting MySQL (`#DB-06`, `#DB-07`) -> WooCommerce Webhook & Cron 5p -> Ops Hub `/api/webhooks/woocommerce` (`ops_products`).",
        "connection_spec": (
            "- Repo: `khaihoansk86-debug/webkhaihoanderma`.\n"
            "- Hosting Production: `https://khaihoanderma.com` (`#DB-06`) và `https://khaihoanpharma.com` (`#DB-07`).\n"
            "- Liên thông với Ops Hub (`PRJ-01`): Hàm `sync_khaihoanderma_catalog` & `ingest_woocommerce_webhook` trong `hub.py` đồng bộ sản phẩm về bảng `ops_products` để AI tra giá/thành phần qua `/api/agent/web-products`."
        ),
        "primary_server": "Cloud Web Hosting (khaihoanderma.com / khaihoanpharma.com)",
        "repo_names": ["webkhaihoanderma"],
        "db_codes": ["DB-06", "DB-07"],
        "linked_ids": ["prj_ops_hub_root"],
        "sort_order": 30,
    },

    # -----------------------------------------------------------------------
    # 4. ROOT: AI VIDEO STUDIO & BROWSER AUTOMATION
    # -----------------------------------------------------------------------
    {
        "id": "prj_ai_studio_root",
        "code": "PRJ-04",
        "parent_id": "",
        "project_group": "AI & Media Studio",
        "display_title": "AI Video Studio, CapCut Render & Browser Automation",
        "summary": "Tổ hợp dựng video tự động DannyStudio/pyCapCut, lồng tiếng AI (Vietdub/F5-TTS), đồ thị nội dung Content Graph và điều khiển trình duyệt OmniLogin / Auto Hub.",
        "data_flow": "Tư liệu Eagle -> DannyStudio / Vietdub / Content Graph (Máy Dev 192.168.1.58) -> Xuất MP4 / Project CapCut.",
        "connection_spec": (
            "- Chạy trên Máy Dev & AI Workstation (`192.168.1.58`):\n"
            "  + `DannyStudio-CapCut-Pipeline`: `C:\\Users\\Admin\\Documents\\antigravity\\amazing-curie`\n"
            "  + `content-graph-ai`: `D:\\content-graph-ai` (`khanhle0294/content-graph-ai`)\n"
            "  + `Antigravity-Auto-Hub`: `D:\\Antigravity-Auto-Hub` (`datdtpl-maker/Antigravity-Auto-Hub`)\n"
            "  + `Vietdub-Ai` & `automation-browser-omnilogin-` (`khaihoansk86-debug`)."
        ),
        "primary_server": "Máy Trạm Dev & AI (192.168.1.58)",
        "repo_names": ["DannyStudio-CapCut-Pipeline", "Vietdub-Ai", "content-graph-ai", "Antigravity-Auto-Hub", "automation-browser-omnilogin-"],
        "db_codes": [],
        "linked_ids": ["prj_sub_eagle_media"],
        "sort_order": 40,
    },

    # -----------------------------------------------------------------------
    # 5. ROOT: HẠ TẦNG SERVER XEON, N8N, PROXY & RUSTDESK
    # -----------------------------------------------------------------------
    {
        "id": "prj_infra_root",
        "code": "PRJ-05",
        "parent_id": "",
        "project_group": "Hạ Tầng & Proxy",
        "display_title": "Hạ Tầng Server Xeon, n8n Workflow, RustDesk & Proxy",
        "summary": "Dịch vụ nền tảng trên Xeon: Hệ thống workflow n8n (:5678), điều khiển từ xa nội bộ RustDesk (:21114–21119), FlareSolverr (:8191), Adminer (:8080) và 3proxy.",
        "data_flow": "Docker Engine trên Xeon `192.168.1.140` + Cloudflare Tunnels.",
        "connection_spec": (
            "- Server Xeon `192.168.1.140` (`ssh xeon`):\n"
            "  + `n8n` (`:5678`, DB `#DB-04` `n8n-postgres`), `adminer` (`:8080`), `flaresolverr` (`:8191`).\n"
            "  + `rustdesk-server` (`C:\\rustdesk-server`, ports `21114-21119`).\n"
            "  + `3proxy` (`C:\\3proxy`, repo `khanhle0294/3proxy`)."
        ),
        "primary_server": "Server Xeon (192.168.1.140)",
        "repo_names": ["rustdesk-server-xeon", "3proxy"],
        "db_codes": ["DB-04"],
        "linked_ids": ["prj_ops_hub_root", "prj_pos_root"],
        "sort_order": 50,
    },
]

_SCHEMA_READY_PATHS: set[str] = set()


def ensure_it_workspace_schema_and_seed(db_path: Path = hub.DB_PATH) -> None:
    db_key = str(db_path.resolve())
    hub._ensure_dev_infrastructure_seeded(db_path=db_path)

    with hub.get_db(db_path) as db:
        if db_key not in _SCHEMA_READY_PATHS:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS dev_project_comments (
                    id TEXT PRIMARY KEY,
                    ref_code TEXT DEFAULT '',
                    project_id TEXT NOT NULL,
                    repo_id TEXT DEFAULT '',
                    author_id TEXT DEFAULT '',
                    author_name TEXT NOT NULL,
                    assignee_id TEXT DEFAULT '',
                    assignee_name TEXT DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'task',
                    status TEXT NOT NULL DEFAULT 'open',
                    content TEXT NOT NULL,
                    resolution_note TEXT DEFAULT '',
                    commit_sha TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_dev_proj_comments_proj ON dev_project_comments(project_id, status, created_at DESC)")

            # Upgrade dev_projects so multiple sub-projects can share a project_group
            # Check if old UNIQUE(project_group) constraint exists on dev_projects
            tbl_sql_row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='dev_projects'").fetchone()
            tbl_sql = (tbl_sql_row["sql"] if tbl_sql_row else "") or ""
            if "project_group TEXT UNIQUE" in tbl_sql:
                old_rows = [dict(r) for r in db.execute("SELECT * FROM dev_projects").fetchall()]
                db.execute("DROP TABLE dev_projects")
                db.execute(
                    """
                    CREATE TABLE dev_projects (
                        id TEXT PRIMARY KEY,
                        code TEXT DEFAULT '',
                        parent_id TEXT DEFAULT '',
                        project_group TEXT NOT NULL DEFAULT 'Chung',
                        display_title TEXT NOT NULL,
                        summary TEXT DEFAULT '',
                        data_flow TEXT DEFAULT '',
                        connection_spec TEXT DEFAULT '',
                        primary_server TEXT DEFAULT '',
                        owner_user_id TEXT DEFAULT '',
                        owner_name TEXT DEFAULT '',
                        status TEXT DEFAULT 'active',
                        repo_ids_json TEXT DEFAULT '[]',
                        database_ids_json TEXT DEFAULT '[]',
                        linked_project_ids_json TEXT DEFAULT '[]',
                        owner_note TEXT DEFAULT '',
                        sort_order INTEGER NOT NULL DEFAULT 50,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                for orow in old_rows:
                    # Only carry over custom user-created projects not replaced by the hierarchical seed
                    if not str(orow.get("id", "")).startswith("proj_"):
                        db.execute(
                            """
                            INSERT OR IGNORE INTO dev_projects(id, project_group, display_title, summary, data_flow, primary_server, owner_note, sort_order, updated_at)
                            VALUES(?,?,?,?,?,?,?,?,?)
                            """,
                            (
                                orow["id"],
                                orow.get("project_group", "Chung"),
                                orow.get("display_title", ""),
                                orow.get("summary", ""),
                                orow.get("data_flow", ""),
                                orow.get("primary_server", ""),
                                orow.get("owner_note", ""),
                                int(orow.get("sort_order") or 50),
                                orow.get("updated_at") or hub._now(),
                            ),
                        )
            else:
                for alter in (
                    "ALTER TABLE dev_projects ADD COLUMN code TEXT DEFAULT ''",
                    "ALTER TABLE dev_projects ADD COLUMN parent_id TEXT DEFAULT ''",
                    "ALTER TABLE dev_projects ADD COLUMN connection_spec TEXT DEFAULT ''",
                    "ALTER TABLE dev_projects ADD COLUMN owner_user_id TEXT DEFAULT ''",
                    "ALTER TABLE dev_projects ADD COLUMN owner_name TEXT DEFAULT ''",
                    "ALTER TABLE dev_projects ADD COLUMN status TEXT DEFAULT 'active'",
                    "ALTER TABLE dev_projects ADD COLUMN repo_ids_json TEXT DEFAULT '[]'",
                    "ALTER TABLE dev_projects ADD COLUMN database_ids_json TEXT DEFAULT '[]'",
                    "ALTER TABLE dev_projects ADD COLUMN linked_project_ids_json TEXT DEFAULT '[]'",
                ):
                    try:
                        db.execute(alter)
                    except sqlite3.OperationalError:
                        pass
            _SCHEMA_READY_PATHS.add(db_key)

        # Ensure DB-09 points accurately to shopeepc 192.168.1.67:8080 + Dev 192.168.1.58
        db.execute(
            """
            UPDATE dev_databases
            SET machine_name='Máy shopeepc (192.168.1.67:8080) & Máy Dev (192.168.1.58)',
                host_ip='192.168.1.67',
                port=8080,
                storage_path='shopeepc:8080 (/ext-tool/keyword) + Dev: D:\\insight shopee',
                admin_url='https://hub.khaihoanderma.com/ext-tool/keyword/'
            WHERE id='db_keyword_vault' AND (port=0 OR admin_url='')
            """
        )

        # Map repo names -> repo IDs and DB codes -> DB IDs
        repo_rows = db.execute("SELECT id, name FROM dev_repos").fetchall()
        repo_by_low = {str(r["name"]).lower(): str(r["id"]) for r in repo_rows}
        db_rows = db.execute("SELECT id, ref_code FROM dev_databases").fetchall()
        db_by_code = {str(d["ref_code"]).upper(): str(d["id"]) for d in db_rows}

        now = hub._now()
        existing_ids = {str(r["id"]) for r in db.execute("SELECT id FROM dev_projects").fetchall()}
        # Remove legacy flat proj_* rows if hierarchical prj_* rows are being seeded
        if "prj_ops_hub_root" not in existing_ids:
            db.execute("DELETE FROM dev_projects WHERE id LIKE 'proj_%'")

        for item in _HIERARCHICAL_PROJECTS_SEED:
            r_ids = [repo_by_low[nm.lower()] for nm in item.get("repo_names", []) if nm.lower() in repo_by_low]
            d_ids = [db_by_code[cd.upper()] for cd in item.get("db_codes", []) if cd.upper() in db_by_code]
            if item["id"] not in existing_ids:
                db.execute(
                    """
                    INSERT INTO dev_projects(
                        id, code, parent_id, project_group, display_title, summary, data_flow,
                        connection_spec, primary_server, owner_user_id, owner_name, status,
                        repo_ids_json, database_ids_json, linked_project_ids_json, sort_order, updated_at
                    )
                    VALUES(?,?,?,?,?,?,?,?,?,'','','active',?,?,?,?,?)
                    """,
                    (
                        item["id"],
                        item["code"],
                        item["parent_id"],
                        item["project_group"],
                        item["display_title"],
                        item["summary"],
                        item["data_flow"],
                        item["connection_spec"],
                        item["primary_server"],
                        json.dumps(r_ids, ensure_ascii=False),
                        json.dumps(d_ids, ensure_ascii=False),
                        json.dumps(item.get("linked_ids", []), ensure_ascii=False),
                        item["sort_order"],
                        now,
                    ),
                )
            else:
                # Backfill newly synced repos into seeded projects if repo_ids_json was empty
                cur_p = db.execute("SELECT repo_ids_json, database_ids_json, connection_spec FROM dev_projects WHERE id=?", (item["id"],)).fetchone()
                if cur_p:
                    cur_r = json.loads(cur_p["repo_ids_json"] or "[]")
                    cur_d = json.loads(cur_p["database_ids_json"] or "[]")
                    if (not cur_r and r_ids) or (not cur_d and d_ids) or not (cur_p["connection_spec"] or "").strip():
                        db.execute(
                            """
                            UPDATE dev_projects
                            SET repo_ids_json=CASE WHEN ? != '[]' AND (repo_ids_json='' OR repo_ids_json='[]') THEN ? ELSE repo_ids_json END,
                                database_ids_json=CASE WHEN ? != '[]' AND (database_ids_json='' OR database_ids_json='[]') THEN ? ELSE database_ids_json END,
                                connection_spec=CASE WHEN connection_spec='' THEN ? ELSE connection_spec END
                            WHERE id=?
                            """,
                            (
                                json.dumps(r_ids),
                                json.dumps(r_ids),
                                json.dumps(d_ids),
                                json.dumps(d_ids),
                                item["connection_spec"],
                                item["id"],
                            ),
                        )


def _resolve_project_id(conn: sqlite3.Connection, ref: str) -> str:
    clean = str(ref or "").strip().lstrip("#")
    if not clean:
        return ""
    row = conn.execute(
        "SELECT id FROM dev_projects WHERE id=? OR UPPER(code)=? OR LOWER(display_title)=LOWER(?)",
        (clean, clean.upper(), clean),
    ).fetchone()
    if row:
        return str(row["id"])
    # Fuzzy keyword match for Anti MCP convenience (e.g. "hub", "keyword", "ads", "pharma pos", "spa pos")
    low = clean.lower()
    all_p = conn.execute("SELECT id, code, display_title, project_group FROM dev_projects ORDER BY sort_order ASC").fetchall()
    for p in all_p:
        blob = f"{p['code']} {p['display_title']} {p['project_group']}".lower()
        if low in blob:
            return str(p["id"])
    return clean


def _hydrate_project_row(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for j_col, out_col in (
        ("repo_ids_json", "repo_ids"),
        ("database_ids_json", "database_ids"),
        ("linked_project_ids_json", "linked_project_ids"),
    ):
        raw = d.pop(j_col, "[]") or "[]"
        try:
            d[out_col] = json.loads(raw) if isinstance(raw, str) else []
        except Exception:
            d[out_col] = []
    d.setdefault("code", "")
    d.setdefault("parent_id", "")
    d.setdefault("connection_spec", "")
    d.setdefault("owner_user_id", "")
    d.setdefault("owner_name", "")
    d.setdefault("status", "active")
    return d


def list_project_comments(
    project_id: str = "",
    status: str = "",
    assignee: str = "",
    limit: int = 250,
    db_path: Path = hub.DB_PATH,
) -> list[dict[str, Any]]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    clauses, params = [], []
    with hub.get_db(db_path) as db:
        if project_id:
            eff_pid = _resolve_project_id(db, project_id)
            # Also include comments on child sub-projects when querying a parent project if requested? Keep exact here, tree aggregates children!
            clauses.append("project_id = ?")
            params.append(eff_pid)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if assignee:
            clauses.append("(assignee_id = ? OR LOWER(assignee_name) LIKE ?)")
            params.extend([assignee, f"%{assignee.lower().strip()}%"])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = db.execute(
            f"""
            SELECT * FROM dev_project_comments {where}
            ORDER BY
                CASE status WHEN 'doing' THEN 0 WHEN 'open' THEN 1 ELSE 2 END,
                created_at DESC
            LIMIT ?
            """,
            [*params, max(1, min(int(limit or 250), 500))],
        ).fetchall()
    return [dict(r) for r in rows]


def add_project_comment(
    project_id: str,
    content: str,
    author_name: str,
    author_id: str = "",
    kind: str = "task",
    status: str = "open",
    assignee_id: str = "",
    assignee_name: str = "",
    repo_id: str = "",
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    clean_txt = str(content or "").strip()
    if not clean_txt:
        raise ValueError("Nội dung comment công việc không được để trống.")
    hub._assert_not_corrupted_utf8(clean_txt, author_name, assignee_name)
    eff_kind = kind if kind in VALID_COMMENT_KINDS else "task"
    eff_status = status if status in VALID_COMMENT_STATUSES else "open"
    now = hub._now()

    with hub.get_db(db_path) as db:
        eff_pid = _resolve_project_id(db, project_id)
        proj = db.execute("SELECT * FROM dev_projects WHERE id=?", (eff_pid,)).fetchone()
        if not proj:
            raise KeyError(f"Không tìm thấy dự án '{project_id}'")

        # Inherit project's owner Dev automatically if assignee is not explicitly overridden
        eff_ass_id = assignee_id.strip() or (proj["owner_user_id"] or "")
        eff_ass_name = assignee_name.strip() or (proj["owner_name"] or "")
        if eff_ass_id and not eff_ass_name:
            u_row = db.execute("SELECT display_name FROM users WHERE id=?", (eff_ass_id,)).fetchone()
            if u_row:
                eff_ass_name = u_row["display_name"]

        eff_rid = hub._resolve_dev_entity_id(db, "dev_repos", repo_id) if repo_id else ""
        cid = f"cmt_{int(time.time() * 1000)}_{random.randint(100, 999)}"
        ref_code = hub._next_seq_code(db, "dev_project_comments", "CMT", pad=3)

        db.execute(
            """
            INSERT INTO dev_project_comments(
                id, ref_code, project_id, repo_id, author_id, author_name,
                assignee_id, assignee_name, kind, status, content,
                resolution_note, commit_sha, created_at, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,'','',?,?)
            """,
            (
                cid,
                ref_code,
                eff_pid,
                eff_rid,
                author_id,
                author_name or "Admin",
                eff_ass_id,
                eff_ass_name,
                eff_kind,
                eff_status,
                clean_txt,
                now,
                now,
            ),
        )
        db.execute("UPDATE dev_projects SET updated_at=? WHERE id=?", (now, eff_pid))
        row = db.execute("SELECT * FROM dev_project_comments WHERE id=?", (cid,)).fetchone()
    return dict(row)


def update_project_comment(
    comment_id: str,
    fields: dict[str, Any],
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    allowed = {"content", "kind", "status", "assignee_id", "assignee_name", "repo_id", "resolution_note", "commit_sha"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if "status" in updates and updates["status"] not in VALID_COMMENT_STATUSES:
        raise ValueError("Trạng thái comment không hợp lệ.")
    if "kind" in updates and updates["kind"] not in VALID_COMMENT_KINDS:
        raise ValueError("Loại comment không hợp lệ.")
    if not updates:
        raise ValueError("Không có trường nào để cập nhật.")
    hub._assert_not_corrupted_utf8(updates.get("content"), updates.get("resolution_note"))
    now = hub._now()
    with hub.get_db(db_path) as db:
        eff_cid = hub._resolve_dev_entity_id(db, "dev_project_comments", comment_id)
        ex = db.execute("SELECT * FROM dev_project_comments WHERE id=?", (eff_cid,)).fetchone()
        if not ex:
            raise KeyError(f"Không tìm thấy comment '{comment_id}'")
        updates["updated_at"] = now
        sets = ", ".join(f"{k}=?" for k in updates)
        db.execute(f"UPDATE dev_project_comments SET {sets} WHERE id=?", [*updates.values(), eff_cid])
        row = db.execute("SELECT * FROM dev_project_comments WHERE id=?", (eff_cid,)).fetchone()
    return dict(row)


def delete_project_comment(comment_id: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    with hub.get_db(db_path) as db:
        eff_cid = hub._resolve_dev_entity_id(db, "dev_project_comments", comment_id)
        cur = db.execute("DELETE FROM dev_project_comments WHERE id=?", (eff_cid,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy comment '{comment_id}'")
    return {"deleted": eff_cid}


def save_it_project(body: dict[str, Any], db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    title = str(body.get("display_title") or "").strip()
    if not title and not body.get("id"):
        raise ValueError("Tên Dự án không được để trống.")
    hub._assert_not_corrupted_utf8(title, body.get("summary"), body.get("data_flow"), body.get("connection_spec"), body.get("owner_name"))
    now = hub._now()

    with hub.get_db(db_path) as db:
        raw_id = str(body.get("id") or "").strip()
        eff_id = _resolve_project_id(db, raw_id) if raw_id else ""
        ex = db.execute("SELECT * FROM dev_projects WHERE id=?", (eff_id,)).fetchone() if eff_id else None
        pid = ex["id"] if ex else (raw_id or f"prj_{int(time.time() * 1000)}_{random.randint(100, 999)}")

        if ex and not title:
            title = ex["display_title"]

        code = str(body.get("code") if "code" in body else (ex["code"] if ex else "")).strip().upper()
        if not code:
            rows = db.execute("SELECT code FROM dev_projects WHERE code LIKE 'PRJ-%'").fetchall()
            mx = 5
            for r in rows:
                m = re.match(r"^PRJ-(\d+)$", str(r["code"] or ""))
                if m:
                    mx = max(mx, int(m.group(1)))
            code = f"PRJ-{mx + 1:02d}"

        parent_id = str(body.get("parent_id") if "parent_id" in body else (ex["parent_id"] if ex else "")).strip()
        if parent_id == pid:
            parent_id = ""

        p_group = str(body.get("project_group") if "project_group" in body else (ex["project_group"] if ex else title)).strip() or "Chung"
        summary = str(body.get("summary") if "summary" in body else (ex["summary"] if ex else "")).strip()
        data_flow = str(body.get("data_flow") if "data_flow" in body else (ex["data_flow"] if ex else "")).strip()
        conn_spec = str(body.get("connection_spec") if "connection_spec" in body else (ex["connection_spec"] if ex else "")).strip()
        primary_srv = str(body.get("primary_server") if "primary_server" in body else (ex["primary_server"] if ex else "")).strip()
        owner_uid = str(body.get("owner_user_id") if "owner_user_id" in body else (ex["owner_user_id"] if ex else "")).strip()
        owner_nm = str(body.get("owner_name") if "owner_name" in body else (ex["owner_name"] if ex else "")).strip()
        if owner_uid and not owner_nm:
            urow = db.execute("SELECT display_name FROM users WHERE id=?", (owner_uid,)).fetchone()
            if urow:
                owner_nm = urow["display_name"]
        status = str(body.get("status") if "status" in body else (ex["status"] if ex else "active")).strip() or "active"
        sort_order = int(body.get("sort_order") if "sort_order" in body else (ex["sort_order"] if ex else 60))

        if "repo_ids" in body and isinstance(body["repo_ids"], list):
            r_ids = [hub._resolve_dev_entity_id(db, "dev_repos", str(x)) for x in body["repo_ids"] if str(x).strip()]
        elif ex:
            r_ids = json.loads(ex["repo_ids_json"] or "[]")
        else:
            r_ids = []

        if "database_ids" in body and isinstance(body["database_ids"], list):
            d_ids = [hub._resolve_dev_entity_id(db, "dev_databases", str(x)) for x in body["database_ids"] if str(x).strip()]
        elif ex:
            d_ids = json.loads(ex["database_ids_json"] or "[]")
        else:
            d_ids = []

        if "linked_project_ids" in body and isinstance(body["linked_project_ids"], list):
            l_ids = [_resolve_project_id(db, str(x)) for x in body["linked_project_ids"] if str(x).strip() and str(x) != pid]
        elif ex:
            l_ids = json.loads(ex["linked_project_ids_json"] or "[]")
        else:
            l_ids = []

        db.execute(
            """
            INSERT INTO dev_projects(
                id, code, parent_id, project_group, display_title, summary, data_flow,
                connection_spec, primary_server, owner_user_id, owner_name, status,
                repo_ids_json, database_ids_json, linked_project_ids_json, sort_order, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                code=excluded.code,
                parent_id=excluded.parent_id,
                project_group=excluded.project_group,
                display_title=excluded.display_title,
                summary=excluded.summary,
                data_flow=excluded.data_flow,
                connection_spec=excluded.connection_spec,
                primary_server=excluded.primary_server,
                owner_user_id=excluded.owner_user_id,
                owner_name=excluded.owner_name,
                status=excluded.status,
                repo_ids_json=excluded.repo_ids_json,
                database_ids_json=excluded.database_ids_json,
                linked_project_ids_json=excluded.linked_project_ids_json,
                sort_order=excluded.sort_order,
                updated_at=excluded.updated_at
            """,
            (
                pid,
                code,
                parent_id,
                p_group,
                title,
                summary,
                data_flow,
                conn_spec,
                primary_srv,
                owner_uid,
                owner_nm,
                status,
                json.dumps(r_ids, ensure_ascii=False),
                json.dumps(d_ids, ensure_ascii=False),
                json.dumps(l_ids, ensure_ascii=False),
                sort_order,
                now,
            ),
        )
        row = db.execute("SELECT * FROM dev_projects WHERE id=?", (pid,)).fetchone()
    return _hydrate_project_row(row)


def delete_it_project(project_id: str, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    with hub.get_db(db_path) as db:
        eff_id = _resolve_project_id(db, project_id)
        db.execute("UPDATE dev_projects SET parent_id='' WHERE parent_id=?", (eff_id,))
        cur = db.execute("DELETE FROM dev_projects WHERE id=?", (eff_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dự án '{project_id}'")
    return {"deleted": eff_id}


def get_it_workspace_payload(force_probe: bool = False, fast_state: bool = False, db_path: Path = hub.DB_PATH) -> dict[str, Any]:
    ensure_it_workspace_schema_and_seed(db_path=db_path)
    base = hub.get_dev_it_overview(force_probe=force_probe, fast_state=fast_state, db_path=db_path)
    repos = base["repos"]
    databases = base["databases"]
    servers = base["servers"]
    tasks = base["tasks"]
    updates = base["updates"]
    conns = base["connections"]

    with hub.get_db(db_path) as db:
        raw_projs = [_hydrate_project_row(r) for r in db.execute("SELECT * FROM dev_projects ORDER BY sort_order ASC, code ASC").fetchall()]
        all_comments = [
            dict(r)
            for r in db.execute(
                """
                SELECT * FROM dev_project_comments
                ORDER BY CASE status WHEN 'doing' THEN 0 WHEN 'open' THEN 1 ELSE 2 END, created_at DESC
                LIMIT 300
                """
            ).fetchall()
        ]
        user_rows = [
            dict(r)
            for r in db.execute("SELECT id, username, display_name, role, allowed_tabs_json FROM users WHERE is_active=1").fetchall()
        ]

    # Auto-assign any unattached repos into matching project by project_group so zero repos are ever orphaned
    claimed_repo_ids = {rid for p in raw_projs for rid in p["repo_ids"]}
    for r in repos:
        if r["id"] not in claimed_repo_ids:
            target_p = next((p for p in raw_projs if p["project_group"] == r.get("project_group") and p["parent_id"]), None)
            if not target_p:
                target_p = next((p for p in raw_projs if p["project_group"] == r.get("project_group")), None)
            if target_p:
                target_p["repo_ids"].append(r["id"])

    proj_by_id = {p["id"]: p for p in raw_projs}
    children_by_parent: dict[str, list[dict[str, Any]]] = {}
    roots: list[dict[str, Any]] = []
    for p in raw_projs:
        par = p.get("parent_id") or ""
        if par and par in proj_by_id:
            children_by_parent.setdefault(par, []).append(p)
        else:
            roots.append(p)

    comments_by_proj: dict[str, list[dict[str, Any]]] = {}
    for c in all_comments:
        comments_by_proj.setdefault(c["project_id"], []).append(c)

    def _enrich_node(p: dict[str, Any], depth: int) -> dict[str, Any]:
        kids = children_by_parent.get(p["id"], [])
        own_cmts = comments_by_proj.get(p["id"], [])
        open_cmts = [c for c in own_cmts if c["status"] != "done"]
        child_open_cnt = sum(
            len([c for c in comments_by_proj.get(k["id"], []) if c["status"] != "done"])
            for k in kids
        )
        return {
            **p,
            "depth": depth,
            "child_ids": [k["id"] for k in kids],
            "children_count": len(kids),
            "open_comments_count": len(open_cmts),
            "tree_open_comments_count": len(open_cmts) + child_open_cnt,
            "total_comments_count": len(own_cmts),
            "latest_open_comment": open_cmts[0] if open_cmts else (own_cmts[0] if own_cmts else None),
        }

    ordered_tree: list[dict[str, Any]] = []
    for rt in roots:
        ordered_tree.append(_enrich_node(rt, 0))
        for kd in children_by_parent.get(rt["id"], []):
            ordered_tree.append(_enrich_node(kd, 1))

    # Build Dev Staff Roster (real Dev/Admin/Manager accounts + preset/assigned Dev names like "IT Đạt")
    roster_names: list[dict[str, str]] = []
    seen_low: set[str] = set()
    for u in user_rows:
        tabs = json.loads(u.get("allowed_tabs_json") or "[]") if u.get("allowed_tabs_json") else []
        if u["role"] in ("admin", "manager", "dev") or "dev" in tabs:
            nm = u["display_name"]
            if nm.lower() not in seen_low:
                seen_low.add(nm.lower())
                roster_names.append({"user_id": u["id"], "name": nm, "role": u["role"]})

    # Always ensure "IT Đạt" & any assigned owner_name appear in quick assignment/filter roster
    extra_owners = ["IT Đạt"] + [p["owner_name"] for p in raw_projs if p.get("owner_name")] + [c["assignee_name"] for c in all_comments if c.get("assignee_name")]
    for nm in extra_owners:
        clean_nm = str(nm or "").strip()
        if clean_nm and clean_nm.lower() not in seen_low:
            seen_low.add(clean_nm.lower())
            roster_names.append({"user_id": "", "name": clean_nm, "role": "dev"})

    open_comments_total = sum(1 for c in all_comments if c["status"] != "done")
    base["summary"]["projects_total"] = len(ordered_tree)
    base["summary"]["root_projects_total"] = len(roots)
    base["summary"]["open_comments_total"] = open_comments_total

    return {
        "projects": ordered_tree,
        "comments": all_comments,
        "dev_roster": roster_names,
        "databases": databases,
        "servers": servers,
        "connections": conns,
        "repos": repos,
        "tasks": tasks,
        "updates": updates,
        "summary": base["summary"],
    }


def build_anti_project_context(
    project_refs: list[str] | str,
    comment_id: str = "",
    extra_instruction: str = "",
    include_linked: bool = True,
    db_path: Path = hub.DB_PATH,
) -> dict[str, Any]:
    """
    Build a complete cross-project architecture & task pack so Anti can read multiple linked
    projects/repos (e.g. Ops Hub + Keyword Tool), understand where each server/port/DB runs,
    how they connect, and execute open work comments end-to-end.
    """
    ws = get_it_workspace_payload(force_probe=False, fast_state=True, db_path=db_path)
    proj_map = {p["id"]: p for p in ws["projects"]}
    repo_map = {r["id"]: r for r in ws["repos"]}
    db_map = {d["id"]: d for d in ws["databases"]}

    if isinstance(project_refs, str):
        raw_refs = [x.strip() for x in re.split(r"[,;]+", project_refs) if x.strip()]
    else:
        raw_refs = [str(x).strip() for x in (project_refs or []) if str(x).strip()]

    target_Comment = None
    if comment_id:
        clean_cid = comment_id.strip().lstrip("#")
        target_Comment = next(
            (c for c in ws["comments"] if c["id"] == clean_cid or str(c.get("ref_code", "")).upper() == clean_cid.upper()),
            None,
        )
        if target_Comment and target_Comment["project_id"] not in raw_refs:
            raw_refs.insert(0, target_Comment["project_id"])

    primary_ids: list[str] = []
    with hub.get_db(db_path) as db:
        for rf in raw_refs:
            pid = _resolve_project_id(db, rf)
            if pid in proj_map and pid not in primary_ids:
                primary_ids.append(pid)

    if not primary_ids and ws["projects"]:
        primary_ids = [ws["projects"][0]["id"]]

    expanded_ids: list[str] = list(primary_ids)
    if include_linked:
        for pid in list(primary_ids):
            p = proj_map[pid]
            if p.get("parent_id") and p["parent_id"] in proj_map and p["parent_id"] not in expanded_ids:
                expanded_ids.append(p["parent_id"])
            for cid_child in p.get("child_ids", []):
                if cid_child in proj_map and cid_child not in expanded_ids:
                    expanded_ids.append(cid_child)
            for lid in p.get("linked_project_ids", []):
                if lid in proj_map and lid not in expanded_ids:
                    expanded_ids.append(lid)

    selected_projects = [proj_map[pid] for pid in expanded_ids if pid in proj_map]

    # Collect unique repos & databases across the selected/linked projects
    collected_repos: list[dict[str, Any]] = []
    seen_r: set[str] = set()
    collected_dbs: list[dict[str, Any]] = []
    seen_d: set[str] = set()
    open_comments: list[dict[str, Any]] = []

    for p in selected_projects:
        for rid in p.get("repo_ids", []):
            if rid in repo_map and rid not in seen_r:
                seen_r.add(rid)
                collected_repos.append(repo_map[rid])
        for did in p.get("database_ids", []):
            if did in db_map and did not in seen_d:
                seen_d.add(did)
                collected_dbs.append(db_map[did])

    primary_set = set(primary_ids)
    for c in ws["comments"]:
        if c["status"] != "done" and (c["project_id"] in primary_set or (target_Comment and c["id"] == target_Comment["id"])):
            open_comments.append(c)

    # Compose crisp Markdown prompt for Anti
    primary_titles = " + ".join(f"[{proj_map[pid]['code']}] {proj_map[pid]['display_title']}" for pid in primary_ids)
    lines: list[str] = [
        f"# YÊU CẦU XỬ LÝ KỸ THUẬT & KIẾN TRÚC LIÊN THÔNG: {primary_titles}",
        "",
    ]
    if target_Comment:
        lines.extend([
            f"## 1. Comment giao việc cần xử lý ngay (#{target_Comment['ref_code']} · {target_Comment['kind'].upper()})",
            f"- Người giao: {target_Comment['author_name']} | Phụ trách: {target_Comment.get('assignee_name') or 'IT'}",
            f"- Nội dung yêu cầu:\n> {target_Comment['content']}",
            "",
        ])
    elif open_comments:
        lines.append("## 1. Các Comment công việc / yêu cầu Update đang mở:")
        for c in open_comments[:8]:
            p_tag = proj_map.get(c["project_id"], {}).get("code", "")
            lines.append(f"- [#{c['ref_code']} · {p_tag} · {c['kind']}] ({c['status']}): {c['content']}")
        lines.append("")

    if extra_instruction.strip():
        lines.extend(["## Ghi chú bổ sung:", extra_instruction.strip(), ""])

    lines.append("## 2. Bản đồ Dự án, Server chạy & Giao thức kết nối liên thông:")
    for p in selected_projects:
        role_lbl = "DỰ ÁN CHÍNH" if p["id"] in primary_set else "DỰ ÁN LIÊN THÔNG / CHA-CON"
        lines.append(f"### [{p['code']}] {p['display_title']} ({role_lbl})")
        if p.get("primary_server"):
            lines.append(f"- Server chạy: {p['primary_server']}")
        if p.get("data_flow"):
            lines.append(f"- Luồng dữ liệu: {p['data_flow']}")
        if p.get("connection_spec"):
            lines.append(p["connection_spec"])
        lines.append("")

    if collected_repos:
        lines.append("## 3. Các Git Repository cần đọc / chỉnh sửa:")
        for r in collected_repos:
            lines.append(
                f"- **[#{r.get('ref_code','')}] {r['name']}** ({r.get('provider','git')}/{r.get('account_label','')})"
                f"\n  + Git URL: {r.get('html_url') or r.get('clone_url') or 'Local'} (branch `{r.get('default_branch','main')}`)"
                f"{chr(10) + '  + Đường dẫn Server / Máy Dev: ' + r['server_path'] if r.get('server_path') else ''}"
                f"{chr(10) + '  + Lệnh Update / Deploy: `' + r['update_commands'] + '`' if r.get('update_commands') else ''}"
            )
        lines.append("")

    if collected_dbs:
        lines.append("## 4. Database liên quan & Máy lưu trữ:")
        for d in collected_dbs:
            lines.append(
                f"- **[#{d.get('ref_code','')}] {d['name']}** — Máy: **{d['machine_name']}** ({d['engine']})"
                f" | Lưu tại: `{d.get('storage_path') or (d.get('host_ip','') + ':' + str(d.get('port','')))}`"
                f" | Trạng thái: {d.get('status','unknown').upper()}"
            )
        lines.append("")

    lines.append(
        "## 5. Quy trình thực hiện cho Anti:\n"
        "1. Đọc trực tiếp mã nguồn các Repo ở đường dẫn trên (hoặc gọi MCP `hub_get_project_anti_context` trên `https://hub.khaihoanderma.com/mcp` để lấy dữ liệu live).\n"
        "2. Xử lý trọn vẹn yêu cầu, kiểm tra kết nối liên thông giữa các Server/Port liên quan, test kỹ trước khi deploy.\n"
        "3. Khi hoàn tất, gọi MCP `hub_post_project_comment` cập nhật trạng thái comment sang `done` kèm mã commit và tóm tắt kết quả."
    )

    return {
        "ok": True,
        "primary_project_ids": primary_ids,
        "projects": selected_projects,
        "repos": collected_repos,
        "databases": collected_dbs,
        "open_comments": open_comments,
        "target_comment": target_Comment,
        "anti_prompt": "\n".join(lines),
    }

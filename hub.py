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
import hashlib
import json
import os
import platform
import random
import re
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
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
VALID_NEXT_ACTORS = ("human", "anti", "gpt", "gemini", "done")
KNOWLEDGE_CATEGORIES = ("eeat", "planning", "voice", "sop")
VALID_DEV_STATUSES = ("backlog", "in_progress", "testing", "done")
VALID_DEV_TYPES = ("feature", "bug", "update", "hotfix", "automation", "infra")
VALID_DEV_PRIORITIES = ("high", "medium", "low")
VALID_UPDATE_STATUSES = ("planned", "deploying", "verifying", "deployed", "rolled_back")
VALID_UPDATE_TYPES = ("release", "hotfix", "config_env", "db_migration", "sync_pull")
VALID_GIT_PROVIDERS = ("github", "gitlab", "gitea", "custom")
VALID_NOTE_CATEGORIES = ("note", "structure", "checklist", "sop")


# ---------------------------------------------------------------------------
# SQLite Database (Single source of truth: Social Content Board + Auth + Logs)
# ---------------------------------------------------------------------------

_INITIALIZED_DB_PATHS: set[str] = set()


def _init_db_schema_once(conn: sqlite3.Connection) -> None:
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

        CREATE TABLE IF NOT EXISTS anti_tasks (
            id TEXT PRIMARY KEY,
            post_id TEXT DEFAULT '',
            ref_code TEXT DEFAULT '',
            profile_id TEXT DEFAULT '',
            channel_id TEXT DEFAULT '',
            requested_by TEXT DEFAULT 'gpt',
            task_type TEXT DEFAULT 'attach_media',
            brief TEXT DEFAULT '',
            media_type TEXT DEFAULT 'image',
            status TEXT NOT NULL DEFAULT 'pending',
            result_json TEXT DEFAULT '{}',
            reply_text TEXT DEFAULT '',
            device_id TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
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
            notifications_json TEXT DEFAULT '{}',
            metrics_json TEXT DEFAULT '{}',
            telemetry_updated_at TEXT DEFAULT '',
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

        CREATE TABLE IF NOT EXISTS git_connections (
            id TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT 'github',
            username_or_org TEXT DEFAULT '',
            token TEXT DEFAULT '',
            last_synced_at TEXT DEFAULT '',
            repo_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dev_repos (
            id TEXT PRIMARY KEY,
            connection_id TEXT DEFAULT '',
            name TEXT NOT NULL,
            full_name TEXT DEFAULT '',
            project_group TEXT DEFAULT 'Chung',
            html_url TEXT DEFAULT '',
            clone_url TEXT DEFAULT '',
            default_branch TEXT DEFAULT 'main',
            language TEXT DEFAULT '',
            is_private INTEGER NOT NULL DEFAULT 0,
            description TEXT DEFAULT '',
            deploy_url TEXT DEFAULT '',
            linked_repos_json TEXT DEFAULT '[]',
            architecture_doc TEXT DEFAULT '',
            pushed_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ext_commands (
            id TEXT PRIMARY KEY,
            device_id TEXT DEFAULT '',
            profile_id TEXT DEFAULT '',
            action TEXT NOT NULL,
            payload_json TEXT DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            result_json TEXT DEFAULT '{}',
            error TEXT DEFAULT '',
            created_by TEXT DEFAULT 'agent',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS remote_kv_config (
            key TEXT PRIMARY KEY,
            value_json TEXT DEFAULT '{}',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dom_drift_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            action TEXT NOT NULL,
            missing_key TEXT DEFAULT '',
            url TEXT DEFAULT '',
            staff_name TEXT DEFAULT '',
            snapshot_json TEXT DEFAULT '{}',
            status TEXT DEFAULT 'open',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS channel_metrics_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            channel_name TEXT DEFAULT '',
            platform TEXT NOT NULL,
            device_id TEXT DEFAULT '',
            followers INTEGER NOT NULL DEFAULT 0,
            views INTEGER NOT NULL DEFAULT 0,
            likes INTEGER NOT NULL DEFAULT 0,
            posts_count INTEGER NOT NULL DEFAULT 0,
            engagement INTEGER NOT NULL DEFAULT 0,
            extra_json TEXT DEFAULT '{}',
            updated_at TEXT NOT NULL,
            UNIQUE(snapshot_date, profile_id, channel_id)
        );

        CREATE TABLE IF NOT EXISTS social_comments_inbox (
            id TEXT PRIMARY KEY,
            dedupe_hash TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            channel_id TEXT DEFAULT '',
            channel_name TEXT DEFAULT '',
            platform TEXT NOT NULL DEFAULT 'threads',
            post_id TEXT DEFAULT '',
            thread_url TEXT DEFAULT '',
            external_comment_id TEXT DEFAULT '',
            author_handle TEXT DEFAULT '',
            comment_text TEXT NOT NULL,
            risk_level TEXT NOT NULL DEFAULT 'low',
            reply_mode TEXT NOT NULL DEFAULT 'copilot',
            ai_draft_reply TEXT DEFAULT '',
            final_reply TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new',
            replied_by TEXT DEFAULT '',
            device_id TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            replied_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE(profile_id, platform, dedupe_hash)
        );

        CREATE TABLE IF NOT EXISTS meta_bm_connections (
            id TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            access_token TEXT NOT NULL,
            business_name TEXT DEFAULT '',
            pages_count INTEGER NOT NULL DEFAULT 0,
            last_synced_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS social_assets_pool (
            asset_key TEXT PRIMARY KEY,
            platform TEXT NOT NULL,
            external_id TEXT DEFAULT '',
            name TEXT NOT NULL,
            url TEXT DEFAULT '',
            category TEXT DEFAULT '',
            source TEXT NOT NULL DEFAULT 'chrome_fleet_scan',
            bm_id TEXT DEFAULT '',
            access_token TEXT DEFAULT '',
            device_id TEXT DEFAULT '',
            chrome_profile_dir TEXT DEFAULT '',
            chrome_profile_name TEXT DEFAULT '',
            machine_name TEXT DEFAULT '',
            assigned_profile_id TEXT DEFAULT '',
            channel_id TEXT DEFAULT '',
            routing_mode TEXT NOT NULL DEFAULT 'ai',
            routing_confidence INTEGER NOT NULL DEFAULT 0,
            routing_reason TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS skill_versions (
            id TEXT PRIMARY KEY,
            skill_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            content_before TEXT DEFAULT '',
            content_after TEXT DEFAULT '',
            change_note TEXT DEFAULT '',
            updated_by TEXT DEFAULT 'human',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_skill_versions_skill
        ON skill_versions(skill_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS ai_strategy_digests (
            id TEXT PRIMARY KEY,
            scope_key TEXT UNIQUE NOT NULL,
            profile_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            channel_id TEXT DEFAULT '',
            window_days INTEGER NOT NULL DEFAULT 14,
            model_used TEXT DEFAULT '',
            evidence_json TEXT DEFAULT '{}',
            digest_json TEXT DEFAULT '{}',
            updated_by TEXT DEFAULT 'ai',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS threads_hot_feed (
            id TEXT PRIMARY KEY,
            profile_id TEXT DEFAULT '',
            channel_handle TEXT DEFAULT '',
            post_url TEXT UNIQUE NOT NULL,
            author_handle TEXT DEFAULT '',
            content TEXT DEFAULT '',
            keyword_matched TEXT DEFAULT '',
            likes INTEGER NOT NULL DEFAULT 0,
            replies INTEGER NOT NULL DEFAULT 0,
            reposts INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'new',
            drafted_reply TEXT DEFAULT '',
            scraped_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_threads_hot_feed_lookup
        ON threads_hot_feed(profile_id, status, scraped_at DESC);

        CREATE TABLE IF NOT EXISTS hub_notifications (
            id TEXT PRIMARY KEY,
            profile_id TEXT DEFAULT '',
            category TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'info',
            title TEXT NOT NULL,
            body TEXT DEFAULT '',
            link_url TEXT DEFAULT '',
            meta_json TEXT DEFAULT '{}',
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_hub_notifications_unread
        ON hub_notifications(is_read, created_at DESC);

        CREATE TABLE IF NOT EXISTS account_quotas (
            account_key TEXT PRIMARY KEY,
            profile_id TEXT DEFAULT '',
            platform TEXT DEFAULT 'threads',
            channel_id TEXT DEFAULT '',
            device_id TEXT DEFAULT '',
            label TEXT DEFAULT '',
            max_posts_day INTEGER NOT NULL DEFAULT 6,
            max_replies_day INTEGER NOT NULL DEFAULT 25,
            min_reply_gap_min INTEGER NOT NULL DEFAULT 3,
            auto_schedule_enabled INTEGER NOT NULL DEFAULT 1,
            paused_reason TEXT DEFAULT '',
            last_post_at TEXT DEFAULT '',
            last_reply_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS local_agent_nodes (
            node_id TEXT PRIMARY KEY,
            machine_name TEXT DEFAULT '',
            eagle_mcp_ok INTEGER NOT NULL DEFAULT 0,
            capabilities_json TEXT DEFAULT '[]',
            active_suggest_count INTEGER NOT NULL DEFAULT 0,
            active_commit_count INTEGER NOT NULL DEFAULT 0,
            last_seen_at TEXT NOT NULL,
            meta_json TEXT DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS media_jobs (
            id TEXT PRIMARY KEY,
            post_id TEXT NOT NULL,
            ref_code TEXT DEFAULT '',
            profile_id TEXT DEFAULT '',
            channel_id TEXT DEFAULT '',
            platform TEXT DEFAULT '',
            mode TEXT NOT NULL DEFAULT 'suggest',
            instruction TEXT DEFAULT '',
            media_type TEXT DEFAULT 'any',
            funnel_role TEXT DEFAULT '',
            customer_hint TEXT DEFAULT '',
            eagle_folder_scope TEXT DEFAULT '',
            exclude_eagle_ids_json TEXT DEFAULT '[]',
            candidate_id TEXT DEFAULT '',
            selected_eagle_id TEXT DEFAULT '',
            candidates_json TEXT DEFAULT '[]',
            previous_media_json TEXT DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'pending',
            target_node_id TEXT DEFAULT '',
            error TEXT DEFAULT '',
            created_by TEXT DEFAULT 'gemini',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_media_jobs_status
        ON media_jobs(status, created_at ASC);

        CREATE INDEX IF NOT EXISTS idx_media_jobs_post
        ON media_jobs(post_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS dev_project_updates (
            id TEXT PRIMARY KEY,
            ref_code TEXT DEFAULT '',
            repo_id TEXT DEFAULT '',
            project_group TEXT DEFAULT 'Chung',
            version_tag TEXT DEFAULT '',
            commit_sha TEXT DEFAULT '',
            branch_name TEXT DEFAULT 'main',
            environment TEXT DEFAULT 'production',
            update_type TEXT DEFAULT 'release',
            status TEXT NOT NULL DEFAULT 'planned',
            title TEXT NOT NULL,
            changelog TEXT DEFAULT '',
            run_commands TEXT DEFAULT '',
            rollback_plan TEXT DEFAULT '',
            steps_json TEXT DEFAULT '[]',
            verify_url TEXT DEFAULT '',
            verify_status TEXT DEFAULT '',
            assignee_id TEXT DEFAULT '',
            deployed_by TEXT DEFAULT '',
            scheduled_at TEXT DEFAULT '',
            deployed_at TEXT DEFAULT '',
            linked_task_ids_json TEXT DEFAULT '[]',
            created_by TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_dev_updates_repo
        ON dev_project_updates(repo_id, updated_at DESC);

        CREATE INDEX IF NOT EXISTS idx_dev_updates_status
        ON dev_project_updates(status, updated_at DESC);

        CREATE TABLE IF NOT EXISTS dev_projects (
            id TEXT PRIMARY KEY,
            project_group TEXT UNIQUE NOT NULL,
            display_title TEXT NOT NULL,
            summary TEXT DEFAULT '',
            data_flow TEXT DEFAULT '',
            primary_server TEXT DEFAULT '',
            owner_note TEXT DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 50,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dev_databases (
            id TEXT PRIMARY KEY,
            ref_code TEXT DEFAULT '',
            name TEXT NOT NULL,
            engine TEXT NOT NULL DEFAULT 'PostgreSQL 17',
            machine_name TEXT NOT NULL,
            host_ip TEXT DEFAULT '',
            port INTEGER NOT NULL DEFAULT 0,
            storage_path TEXT DEFAULT '',
            admin_url TEXT DEFAULT '',
            project_group TEXT DEFAULT 'Chung',
            linked_repos_json TEXT DEFAULT '[]',
            probe_kind TEXT DEFAULT 'tcp',
            probe_target TEXT DEFAULT '',
            status TEXT DEFAULT 'unknown',
            latency_ms INTEGER NOT NULL DEFAULT 0,
            size_mb REAL NOT NULL DEFAULT 0,
            tables_count INTEGER NOT NULL DEFAULT 0,
            backup_note TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            checked_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dev_servers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            role_summary TEXT DEFAULT '',
            host_ip TEXT DEFAULT '',
            os_platform TEXT DEFAULT '',
            location_kind TEXT DEFAULT 'on_prem',
            services_json TEXT DEFAULT '[]',
            status TEXT DEFAULT 'unknown',
            telemetry_json TEXT DEFAULT '{}',
            notes TEXT DEFAULT '',
            checked_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ads_feedback_events (
            id TEXT PRIMARY KEY,
            profile_id TEXT DEFAULT '',
            project_id TEXT DEFAULT '',
            page_id TEXT DEFAULT '',
            channel_id TEXT DEFAULT '',
            source TEXT DEFAULT 'ads_cockpit',
            payload_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_ads_feedback_scope
            ON ads_feedback_events(project_id, page_id, channel_id, created_at);

        CREATE TABLE IF NOT EXISTS ads_intelligence_snapshots (
            project_id TEXT PRIMARY KEY,
            project_name TEXT DEFAULT '',
            profile_id TEXT DEFAULT '',
            page_ids_json TEXT DEFAULT '[]',
            channel_ids_json TEXT DEFAULT '[]',
            routing_json TEXT DEFAULT '{}',
            payload_json TEXT NOT NULL DEFAULT '{}',
            synced_at TEXT NOT NULL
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
        "ALTER TABLE posts ADD COLUMN ref_code TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN cluster_id TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN cluster_topic TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN platform_meta_json TEXT DEFAULT '{}'",
        "ALTER TABLE posts ADD COLUMN auto_attempt_count INTEGER DEFAULT 0",
        "ALTER TABLE posts ADD COLUMN last_auto_attempt_at TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN auto_publish_error TEXT DEFAULT ''",
        "ALTER TABLE profiles ADD COLUMN channels_json TEXT DEFAULT '[]'",
        "ALTER TABLE profiles ADD COLUMN owner_user_ids_json TEXT DEFAULT '[]'",
        "ALTER TABLE profiles ADD COLUMN code_prefix TEXT DEFAULT ''",
        "ALTER TABLE profiles ADD COLUMN routing_keywords TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN repo_id TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN branch_name TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN checklist_json TEXT DEFAULT '[]'",
        "ALTER TABLE dev_tasks ADD COLUMN env_commands TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN notifications_json TEXT DEFAULT '{}'",
        "ALTER TABLE profile_bindings ADD COLUMN metrics_json TEXT DEFAULT '{}'",
        "ALTER TABLE profile_bindings ADD COLUMN telemetry_updated_at TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN machine_name TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN machine_info_json TEXT DEFAULT '{}'",
        "ALTER TABLE profile_bindings ADD COLUMN chrome_profile_dir TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN chrome_profile_name TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN channels_json TEXT DEFAULT '[]'",
        "ALTER TABLE threads_hot_feed ADD COLUMN time_label TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN age_minutes INTEGER DEFAULT -1",
        "ALTER TABLE threads_hot_feed ADD COLUMN assigned_channel_id TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN assigned_handle TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN batch_id TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN drip_scheduled_at TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN replied_at TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN replied_by TEXT DEFAULT ''",
        "ALTER TABLE threads_hot_feed ADD COLUMN reply_error TEXT DEFAULT ''",
        "ALTER TABLE social_comments_inbox ADD COLUMN is_priority INTEGER DEFAULT 0",
        "ALTER TABLE social_comments_inbox ADD COLUMN priority_keywords TEXT DEFAULT ''",
        "ALTER TABLE meta_bm_connections ADD COLUMN app_id TEXT DEFAULT ''",
        "ALTER TABLE meta_bm_connections ADD COLUMN token_kind TEXT DEFAULT 'user_token'",
        "ALTER TABLE meta_bm_connections ADD COLUMN owner_name TEXT DEFAULT ''",
        "ALTER TABLE meta_bm_connections ADD COLUMN token_expires_at TEXT DEFAULT ''",
        "ALTER TABLE posts ADD COLUMN metrics_views INTEGER DEFAULT 0",
        "ALTER TABLE posts ADD COLUMN metrics_likes INTEGER DEFAULT 0",
        "ALTER TABLE posts ADD COLUMN metrics_replies INTEGER DEFAULT 0",
        "ALTER TABLE posts ADD COLUMN metrics_reposts INTEGER DEFAULT 0",
        "ALTER TABLE posts ADD COLUMN metrics_updated_at TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN last_patrol_at TEXT DEFAULT ''",
        "ALTER TABLE profile_bindings ADD COLUMN device_role TEXT DEFAULT 'primary'",
        "ALTER TABLE social_comments_inbox ADD COLUMN is_hidden_on_fb INTEGER DEFAULT 0",
        "ALTER TABLE social_comments_inbox ADD COLUMN has_phone INTEGER DEFAULT 0",
        "ALTER TABLE social_comments_inbox ADD COLUMN detected_phone TEXT DEFAULT ''",
        "ALTER TABLE social_comments_inbox ADD COLUMN post_kind TEXT DEFAULT ''",
        "ALTER TABLE ops_products ADD COLUMN wc_id INTEGER DEFAULT 0",
        "ALTER TABLE ops_products ADD COLUMN category TEXT DEFAULT ''",
        "ALTER TABLE ops_products ADD COLUMN price_vnd INTEGER DEFAULT 0",
        "ALTER TABLE ops_products ADD COLUMN regular_price_vnd INTEGER DEFAULT 0",
        "ALTER TABLE ops_products ADD COLUMN in_stock INTEGER DEFAULT 1",
        "ALTER TABLE ops_products ADD COLUMN thumb_url TEXT DEFAULT ''",
        "ALTER TABLE ops_products ADD COLUMN images_json TEXT DEFAULT '[]'",
        "ALTER TABLE ops_products ADD COLUMN short_desc TEXT DEFAULT ''",
        "ALTER TABLE ops_products ADD COLUMN synced_at TEXT DEFAULT ''",
        "ALTER TABLE ops_products ADD COLUMN ref_code TEXT DEFAULT ''",
        "ALTER TABLE git_connections ADD COLUMN base_url TEXT DEFAULT ''",
        "ALTER TABLE git_connections ADD COLUMN default_group TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN ref_code TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN provider TEXT DEFAULT 'github'",
        "ALTER TABLE dev_repos ADD COLUMN account_label TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN deploy_target TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN server_path TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN update_commands TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN health_url TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN health_status TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN health_latency_ms INTEGER DEFAULT 0",
        "ALTER TABLE dev_repos ADD COLUMN health_checked_at TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN last_commit_sha TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN last_commit_msg TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN last_commit_author TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN last_commit_at TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN deployed_commit_sha TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN last_deployed_at TEXT DEFAULT ''",
        "ALTER TABLE dev_repos ADD COLUMN current_version TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN ref_code TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN target_env TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN related_repos_json TEXT DEFAULT '[]'",
        "ALTER TABLE dev_tasks ADD COLUMN started_at TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN completed_at TEXT DEFAULT ''",
        "ALTER TABLE dev_tasks ADD COLUMN result_summary TEXT DEFAULT ''",
    ):
        try:
            conn.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    auth.init_auth_tables(conn)
    try:
        import shopee_hub
        shopee_hub.init_shopee_tables(conn)
    except Exception:
        pass
    try:
        import ops_notion_bridge
        ops_notion_bridge.init_ops_campaign_tables(conn)
    except Exception:
        pass
    _seed_default_platform_skills(conn)
    _seed_default_knowledge(conn)
    _backfill_ref_codes(conn)
    _backfill_ops_product_codes(conn)
    _backfill_dev_ref_codes(conn)


_DB_INIT_LOCK = threading.Lock()
_DB_TLS = threading.local()


@contextlib.contextmanager
def get_db(db_path: Path = DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_key = str(db_path.resolve())
    default_key = str(DB_PATH.resolve())

    # Fast path: reuse thread-local persistent WAL connection + deferred transaction for production DB_PATH
    # (Eliminates ~45ms/call connect+close & ~4.5ms/query autocommit lock RPCs on Docker Windows bind mounts)
    if db_key == default_key:
        conns: dict[str, sqlite3.Connection] = getattr(_DB_TLS, "conns", None)
        depths: dict[str, int] = getattr(_DB_TLS, "depths", None)
        if conns is None:
            conns = {}
            _DB_TLS.conns = conns
        if depths is None:
            depths = {}
            _DB_TLS.depths = depths

        with _DB_INIT_LOCK:
            need_schema = (db_key not in _INITIALIZED_DB_PATHS) or (not db_path.exists()) or (db_path.stat().st_size == 0)
            if need_schema:
                init_conn = sqlite3.connect(str(db_path), timeout=30.0)
                init_conn.row_factory = sqlite3.Row
                try:
                    init_conn.execute("PRAGMA busy_timeout=15000")
                    init_conn.execute("PRAGMA journal_mode=WAL")
                    init_conn.execute("PRAGMA synchronous=NORMAL")
                    _init_db_schema_once(init_conn)
                    init_conn.commit()
                    _INITIALIZED_DB_PATHS.add(db_key)
                finally:
                    init_conn.close()
                for stale_c in list(conns.values()):
                    try:
                        stale_c.close()
                    except Exception:
                        pass
                conns.clear()
                depths.clear()

        conn = conns.get(db_key)
        if conn is None:
            conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=15000")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-16000")
            conn.execute("PRAGMA temp_store=MEMORY")
            conns[db_key] = conn

        cur_depth = depths.get(db_key, 0)
        depths[db_key] = cur_depth + 1
        sp_name = f"sp_hub_{cur_depth}"
        try:
            if cur_depth == 0:
                if not conn.in_transaction:
                    conn.execute("BEGIN")
            else:
                conn.execute(f"SAVEPOINT {sp_name}")
            yield conn
            if cur_depth == 0:
                if conn.in_transaction:
                    conn.execute("COMMIT")
            else:
                if conn.in_transaction:
                    conn.execute(f"RELEASE SAVEPOINT {sp_name}")
        except Exception:
            try:
                if cur_depth == 0:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                elif conn.in_transaction:
                    conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                    conn.execute(f"RELEASE SAVEPOINT {sp_name}")
            except Exception:
                pass
            raise
        finally:
            depths[db_key] = cur_depth
        return

    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA synchronous=NORMAL")
    if db_key not in _INITIALIZED_DB_PATHS or not db_path.exists() or db_path.stat().st_size == 0:
        conn.execute("PRAGMA journal_mode=WAL")
        _init_db_schema_once(conn)
        conn.commit()
        _INITIALIZED_DB_PATHS.add(db_key)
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


def _derive_code_prefix(profile_id: str, name: str = "", used: set[str] | None = None) -> str:
    import re
    import unicodedata

    def _ascii_words(txt: str) -> list[str]:
        norm = unicodedata.normalize("NFD", (txt or "").replace("đ", "d").replace("Đ", "D"))
        clean = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
        return [w for w in re.split(r"[^A-Za-z0-9]+", clean.upper()) if w]

    words = _ascii_words(name) or _ascii_words(profile_id)
    if not words:
        base = "PRJ"
    elif len(words) == 1:
        base = words[0][:3] if len(words[0]) >= 2 else (words[0] + "P")
    else:
        # Take initials of up to first 3 words (or 2 words for clean 2-letter call-sign like KH)
        initials = "".join(w[0] for w in words[:2])
        if used and initials in used and len(words) >= 3:
            initials = "".join(w[0] for w in words[:3])
        base = initials
    cand = base
    idx = 2
    while used and cand in used:
        cand = f"{base}{idx}"
        idx += 1
    return cand


def _ensure_profile_prefix(conn: sqlite3.Connection, profile_id: str) -> str:
    row = conn.execute("SELECT id, name, code_prefix FROM profiles WHERE id=?", (profile_id,)).fetchone()
    if not row:
        return "POST"
    cur = (row["code_prefix"] or "").strip().upper()
    if cur:
        return cur
    existing_rows = conn.execute("SELECT id, code_prefix FROM profiles WHERE id != ?", (profile_id,)).fetchall()
    used = {(r["code_prefix"] or "").strip().upper() for r in existing_rows if (r["code_prefix"] or "").strip()}
    prefix = _derive_code_prefix(row["id"], row["name"] or "", used)
    conn.execute("UPDATE profiles SET code_prefix=? WHERE id=?", (prefix, profile_id))
    return prefix


def _next_ref_code(conn: sqlite3.Connection, profile_id: str) -> str:
    prefix = _ensure_profile_prefix(conn, profile_id)
    rows = conn.execute("SELECT ref_code FROM posts WHERE profile_id=? AND COALESCE(ref_code, '') != ''", (profile_id,)).fetchall()
    max_num = 0
    tag = f"{prefix}-"
    for r in rows:
        rc = (r["ref_code"] or "").strip().upper()
        if rc.startswith(tag):
            tail = rc[len(tag):]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return f"{prefix}-{max_num + 1:03d}"


def _backfill_ref_codes(conn: sqlite3.Connection) -> None:
    need_prof = conn.execute("SELECT 1 FROM profiles WHERE COALESCE(code_prefix, '') = '' LIMIT 1").fetchone()
    need_post = conn.execute("SELECT 1 FROM posts WHERE COALESCE(ref_code, '') = '' LIMIT 1").fetchone()
    if not need_prof and not need_post:
        return
    for pr in conn.execute("SELECT id FROM profiles ORDER BY id").fetchall():
        _ensure_profile_prefix(conn, pr["id"])
    empty_posts = conn.execute(
        "SELECT id, profile_id FROM posts WHERE COALESCE(ref_code, '') = '' ORDER BY scheduled_date ASC, scheduled_time ASC, id ASC"
    ).fetchall()
    for p in empty_posts:
        code = _next_ref_code(conn, p["profile_id"])
        conn.execute("UPDATE posts SET ref_code=? WHERE id=?", (code, p["id"]))


def _compute_ops_product_code(channel: str, prod_id: str, wc_id: int, draft_seq: int = 0) -> str:
    ch = (channel or "web_derma").strip().lower()
    prefix = "WP" if ch == "web_pharma" else ("WD" if ch == "web_derma" else "SP")
    pid_s = str(prod_id or "")
    w_int = int(wc_id or 0)
    if pid_s.startswith("wp_blog_") and w_int > 0:
        return f"{prefix}B-{w_int}"
    if w_int > 0:
        return f"{prefix}-{w_int}"
    if draft_seq > 0:
        return f"{prefix}-N{draft_seq:03d}"
    return f"{prefix}-N001"


def _backfill_ops_product_codes(conn: sqlite3.Connection) -> None:
    need = conn.execute("SELECT 1 FROM ops_products WHERE COALESCE(ref_code, '') = '' LIMIT 1").fetchone()
    if not need:
        return
    used_codes = {
        str(r["ref_code"]).upper()
        for r in conn.execute("SELECT ref_code FROM ops_products WHERE COALESCE(ref_code, '') != ''").fetchall()
    }
    seq_by_ch: dict[str, int] = {}
    empty_rows = conn.execute(
        "SELECT id, channel, wc_id FROM ops_products WHERE COALESCE(ref_code, '') = '' ORDER BY channel ASC, wc_id DESC, updated_at ASC, id ASC"
    ).fetchall()
    for r in empty_rows:
        ch = str(r["channel"] or "web_derma")
        w_int = int(r["wc_id"] or 0)
        if w_int > 0:
            code = _compute_ops_product_code(ch, str(r["id"]), w_int)
        else:
            seq = seq_by_ch.get(ch, 1)
            while True:
                cand = _compute_ops_product_code(ch, str(r["id"]), 0, draft_seq=seq)
                seq += 1
                if cand.upper() not in used_codes:
                    code = cand
                    break
            seq_by_ch[ch] = seq
        used_codes.add(code.upper())
        conn.execute("UPDATE ops_products SET ref_code=? WHERE id=?", (code, r["id"]))


def _next_seq_code(conn: sqlite3.Connection, table: str, prefix: str, pad: int = 3) -> str:
    rows = conn.execute(f"SELECT ref_code FROM {table} WHERE COALESCE(ref_code, '') != ''").fetchall()
    max_num = 0
    tag = f"{prefix.upper()}-"
    for r in rows:
        rc = str(r["ref_code"] or "").strip().upper()
        if rc.startswith(tag):
            tail = rc[len(tag):]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return f"{prefix.upper()}-{max_num + 1:0{pad}d}"


def _backfill_dev_ref_codes(conn: sqlite3.Connection) -> None:
    for tbl, pfx, pad, order_col in (
        ("dev_repos", "RP", 2, "updated_at ASC, id ASC"),
        ("dev_tasks", "IT", 3, "updated_at ASC, id ASC"),
        ("dev_project_updates", "UP", 3, "updated_at ASC, id ASC"),
    ):
        try:
            need = conn.execute(f"SELECT 1 FROM {tbl} WHERE COALESCE(ref_code, '') = '' LIMIT 1").fetchone()
            if not need:
                continue
            empty_rows = conn.execute(f"SELECT id FROM {tbl} WHERE COALESCE(ref_code, '') = '' ORDER BY {order_col}").fetchall()
            for r in empty_rows:
                code = _next_seq_code(conn, tbl, pfx, pad=pad)
                conn.execute(f"UPDATE {tbl} SET ref_code=? WHERE id=?", (code, r["id"]))
        except sqlite3.OperationalError:
            pass


def _resolve_ops_product_row(conn: sqlite3.Connection, product_ref: str) -> sqlite3.Row | None:
    raw = str(product_ref or "").strip()
    if not raw:
        return None
    clean = raw.lstrip("#").strip()
    upper_code = clean.upper()
    # Normalize variants like WD3638 -> WD-3638, DERMA-3638 -> WD-3638, PHARMA-1420 -> WP-1420
    m_alias = re.match(r"^(?:WD|DERMA)[\-\s_]?([A-Z]?\d+)$", upper_code)
    if m_alias:
        upper_code = f"WD-{m_alias.group(1)}"
    else:
        m_ph = re.match(r"^(?:WP|PHARMA)[\-\s_]?([A-Z]?\d+)$", upper_code)
        if m_ph:
            upper_code = f"WP-{m_ph.group(1)}"

    row = conn.execute("SELECT * FROM ops_products WHERE UPPER(ref_code)=? OR id=?", (upper_code, clean)).fetchone()
    if row:
        return row
    if clean.isdigit():
        row = conn.execute(
            "SELECT * FROM ops_products WHERE wc_id=? OR id IN (?, ?) ORDER BY CASE channel WHEN 'web_derma' THEN 0 ELSE 1 END LIMIT 1",
            (int(clean), f"wc_derma_{clean}", f"wc_pharma_{clean}"),
        ).fetchone()
        if row:
            return row
    if clean.lower().startswith("http"):
        row = conn.execute("SELECT * FROM ops_products WHERE lower(rtrim(live_url, '/')) = ?", (clean.rstrip("/").lower(),)).fetchone()
        if row:
            return row
    return conn.execute(
        "SELECT * FROM ops_products WHERE lower(name) LIKE ? ORDER BY in_stock DESC, wc_id DESC LIMIT 1",
        (f"%{clean.lower()}%",),
    ).fetchone()


def _resolve_profile_id(conn: sqlite3.Connection, ref_or_id: str) -> str:
    raw = (ref_or_id or "").strip()
    if not raw:
        return ""
    exact = conn.execute("SELECT id FROM profiles WHERE id=?", (raw,)).fetchone()
    if exact:
        return exact["id"]
    norm = raw.lstrip("#").strip().upper()
    by_code = conn.execute("SELECT id FROM profiles WHERE UPPER(code_prefix)=?", (norm,)).fetchone()
    return by_code["id"] if by_code else raw


def _resolve_post_id(conn: sqlite3.Connection, ref_or_id: str) -> str:
    import re

    raw = (ref_or_id or "").strip()
    if not raw:
        return ""
    exact = conn.execute("SELECT id FROM posts WHERE id=?", (raw,)).fetchone()
    if exact:
        return exact["id"]
    norm = raw.lstrip("#").strip().upper()
    candidates = [norm]
    m_hyph = re.match(r"^([A-Z0-9]{2,6})-(\d+)$", norm)
    if m_hyph:
        candidates.append(f"{m_hyph.group(1)}-{int(m_hyph.group(2)):03d}")
    else:
        m_compact = re.match(r"^([A-Z]{2,5})(\d+)$", norm)
        if m_compact:
            candidates.append(f"{m_compact.group(1)}-{int(m_compact.group(2)):03d}")
    for cand in dict.fromkeys(candidates):
        row = conn.execute("SELECT id FROM posts WHERE UPPER(ref_code)=?", (cand,)).fetchone()
        if row:
            return row["id"]
    return raw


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
    # Sanitize channels (never leak raw access_token in hydrated profile objects) & keep accounts dict synced
    sanitized_channels = []
    for ch in channels:
        if not isinstance(ch, dict):
            continue
        c_copy = dict(ch)
        raw_tok = str(c_copy.pop("access_token", "") or "").strip()
        c_copy["has_token"] = bool(raw_tok)
        c_copy["token_preview"] = (f"{raw_tok[:6]}...{raw_tok[-4:]}" if len(raw_tok) > 12 else ("***" if raw_tok else ""))
        c_copy["page_id"] = str(c_copy.get("page_id") or c_copy.get("asset_id") or "").strip()
        rm = str(c_copy.get("reply_mode") or "copilot").strip().lower()
        c_copy["reply_mode"] = rm if rm in ("autopilot", "copilot") else "copilot"
        sanitized_channels.append(c_copy)
    channels = sanitized_channels
    if channels:
        synced_accs = dict(accounts)
        for ch in channels:
            p = ch.get("platform", "")
            if p in PLATFORMS and ch.get("name"):
                synced_accs[p] = ch["name"]
        accounts = synced_accs
    raw_owners = d.pop("owner_user_ids_json", "[]") or "[]"
    try:
        owners = json.loads(raw_owners)
        d["owner_user_ids"] = [str(x).strip() for x in owners if str(x).strip()] if isinstance(owners, list) else []
    except Exception:
        d["owner_user_ids"] = []
    d["code_prefix"] = (d.get("code_prefix") or "").strip().upper() or _derive_code_prefix(d.get("id", ""), d.get("name", ""))
    d["routing_keywords"] = (d.get("routing_keywords") or "").strip()
    d["channels"] = channels
    d["accounts"] = accounts
    d["urls"] = urls
    return d


def list_profiles(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM profiles ORDER BY name").fetchall()
    return [_hydrate_profile(r) for r in rows]


_UTF8_QMARK_CORRUPT_RE = re.compile(r"[A-Za-z]\?[a-z]|\?\?[a-z]")
_UTF8_MOJIBAKE_RE = re.compile(r"(?:Ã[\xa1-\xbf]|áº[\xa0-\xbf]|á»[\x80-\xbf])")


def _assert_not_corrupted_utf8(*texts: Any) -> None:
    """Reject Windows PowerShell CP1252/ASCII '?' lossy corruption ('D??c s? Da li?u') and UTF-8->Latin1 mojibake."""
    for raw in texts:
        if not isinstance(raw, str) or not raw.strip():
            continue
        no_url = re.sub(r"https?://\S+", "", raw)
        if "\ufffd" in no_url:
            raise ValueError("Phát hiện ký tự lỗi font (U+FFFD). Hãy gửi dữ liệu chuẩn mã hóa UTF-8.")
        if len(_UTF8_QMARK_CORRUPT_RE.findall(no_url)) >= 2:
            raise ValueError("Phát hiện lỗi mã hóa font tiếng Việt bị biến thành dấu '?' (do client/PowerShell chưa bật UTF-8). Đã chặn ghi đè để bảo vệ dữ liệu.")
        if len(_UTF8_MOJIBAKE_RE.findall(no_url)) >= 3:
            raise ValueError("Phát hiện lỗi mojibake mã hóa tiếng Việt (Latin-1/CP1252 thay vì UTF-8). Hãy gửi payload chuẩn UTF-8.")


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
    owner_user_ids: list[str] | None = None,
    routing_keywords: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    pid = profile_id.strip()
    if not pid:
        raise ValueError("profile_id không được rỗng")
    _assert_not_corrupted_utf8(name, brand_voice, routing_keywords)
    default_urls = {k: v["composer_url"] for k, v in PLATFORMS.items()}
    merged_urls = {**default_urls, **(urls or {})}
    with get_db(db_path) as db:
        existing = db.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone()
        prev_accounts = json.loads(existing["accounts_json"]) if existing else {}
        prev_urls = json.loads(existing["urls_json"]) if existing else default_urls
        prev_channels = json.loads(existing["channels_json"] or "[]") if existing and "channels_json" in existing.keys() else []
        prev_owners = json.loads(existing["owner_user_ids_json"] or "[]") if existing and "owner_user_ids_json" in existing.keys() else []
        final_accounts = {**prev_accounts, **(accounts or {})}
        final_urls = {**prev_urls, **(urls or {})} if existing else merged_urls
        final_owners = [str(u).strip() for u in owner_user_ids if str(u).strip()] if isinstance(owner_user_ids, list) else prev_owners
        prev_rkw = (existing["routing_keywords"] or "") if existing and "routing_keywords" in existing.keys() else ""
        final_rkw = str(routing_keywords).strip() if routing_keywords is not None else prev_rkw
        if channels is not None:
            prev_by_id = {str(pc.get("id") or ""): pc for pc in prev_channels if isinstance(pc, dict) and pc.get("id")}
            prev_by_name = {f"{pc.get('platform','')}::{str(pc.get('name','')).lower()}": pc for pc in prev_channels if isinstance(pc, dict)}
            clean_channels = []
            for idx, ch in enumerate(channels):
                plat = str(ch.get("platform", "")).strip().lower()
                if plat not in PLATFORMS:
                    continue
                cname = str(ch.get("name", "")).strip() or PLATFORMS[plat]["label"]
                cid = str(ch.get("id", "")).strip() or f"ch_{plat}_{int(time.time()*1000)}_{idx}"
                old_ch = prev_by_id.get(cid) or prev_by_name.get(f"{plat}::{cname.lower()}") or {}
                if ch.get("clear_token"):
                    tok_val = ""
                elif "access_token" in ch and str(ch.get("access_token") or "").strip():
                    tok_val = str(ch.get("access_token")).strip()
                else:
                    tok_val = str(old_ch.get("access_token") or "").strip()
                rm_raw = str(ch.get("reply_mode") or old_ch.get("reply_mode") or "copilot").strip().lower()
                page_id_val = str(ch.get("page_id") if "page_id" in ch else (old_ch.get("page_id") or ch.get("asset_id") or old_ch.get("asset_id") or "")).strip()
                asset_id_val = str(ch.get("asset_id") if "asset_id" in ch else (old_ch.get("asset_id") or page_id_val)).strip()
                persona_val = str(ch.get("persona") if "persona" in ch else (old_ch.get("persona") or "")).strip()
                _assert_not_corrupted_utf8(cname, persona_val)
                clean_channels.append({
                    **old_ch,
                    "id": cid,
                    "platform": plat,
                    "name": cname,
                    "url": str(ch.get("url", "")).strip() or str(old_ch.get("url") or "").strip() or PLATFORMS[plat]["composer_url"],
                    "active": bool(ch.get("active", True)),
                    "persona": persona_val,
                    "device_id": str(ch.get("device_id") if "device_id" in ch else (old_ch.get("device_id") or "")).strip(),
                    "chrome_profile_dir": str(ch.get("chrome_profile_dir") if "chrome_profile_dir" in ch else (old_ch.get("chrome_profile_dir") or "")).strip(),
                    "asset_id": asset_id_val,
                    "page_id": page_id_val,
                    "access_token": tok_val,
                    "reply_mode": rm_raw if rm_raw in ("autopilot", "copilot") else "copilot",
                })
                final_accounts[plat] = cname
            final_channels = clean_channels
        else:
            final_channels = prev_channels
        db.execute(
            """
            INSERT INTO profiles(id, name, chrome_profile_dir, chrome_profile_name, eagle_tag, brand_voice, accounts_json, urls_json, channels_json, owner_user_ids_json, routing_keywords, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                chrome_profile_dir=excluded.chrome_profile_dir,
                chrome_profile_name=excluded.chrome_profile_name,
                eagle_tag=excluded.eagle_tag,
                brand_voice=excluded.brand_voice,
                accounts_json=excluded.accounts_json,
                urls_json=excluded.urls_json,
                channels_json=excluded.channels_json,
                owner_user_ids_json=excluded.owner_user_ids_json,
                routing_keywords=excluded.routing_keywords,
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
                json.dumps(final_owners, ensure_ascii=False),
                final_rkw,
                _now(),
            ),
        )
    return get_profile(pid, db_path)


def set_profile_owners(profile_id: str, owner_user_ids: list[str], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Assign responsible Content staff accounts to a project and 2-way sync their allowed_profiles scope."""
    pid = profile_id.strip()
    clean_uids = list(dict.fromkeys(str(u).strip() for u in (owner_user_ids or []) if str(u).strip()))
    now = _now()
    with get_db(db_path) as db:
        prow = db.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone()
        if not prow:
            raise KeyError(f"Không tìm thấy dự án '{pid}'")
        prev_owners = set(json.loads(prow["owner_user_ids_json"] or "[]") if "owner_user_ids_json" in prow.keys() else [])
        db.execute("UPDATE profiles SET owner_user_ids_json=?, updated_at=? WHERE id=?", (json.dumps(clean_uids, ensure_ascii=False), now, pid))

        # Two-way sync allowed_profiles_json for non-admin/non-manager staff
        all_p_rows = db.execute("SELECT id, owner_user_ids_json FROM profiles").fetchall()
        owned_by_user: dict[str, list[str]] = {}
        for pr in all_p_rows:
            for uid in json.loads(pr["owner_user_ids_json"] or "[]"):
                owned_by_user.setdefault(uid, []).append(pr["id"])

        affected_uids = prev_owners | set(clean_uids)
        try:
            for uid in affected_uids:
                u_row = db.execute("SELECT id, role, allowed_profiles_json FROM users WHERE id=?", (uid,)).fetchone()
                if not u_row or u_row["role"] in ("admin", "manager"):
                    continue
                try:
                    cur_allowed = list(json.loads(u_row["allowed_profiles_json"] or "[]"))
                except Exception:
                    cur_allowed = []
                if uid in clean_uids:
                    if not cur_allowed:
                        cur_allowed = list(dict.fromkeys(owned_by_user.get(uid, [pid])))
                    elif pid not in cur_allowed:
                        cur_allowed.append(pid)
                else:
                    cur_allowed = [x for x in cur_allowed if x != pid]
                    if not cur_allowed and owned_by_user.get(uid):
                        cur_allowed = list(dict.fromkeys(owned_by_user[uid]))
                db.execute(
                    "UPDATE users SET allowed_profiles_json=?, updated_at=? WHERE id=?",
                    (json.dumps(cur_allowed, ensure_ascii=False), now, uid),
                )
        except sqlite3.OperationalError:
            pass
    prof = get_profile(pid, db_path)
    prof["newly_assigned"] = [u for u in clean_uids if u not in prev_owners]
    return prof


def get_profile(profile_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        resolved = _resolve_profile_id(db, profile_id)
        row = db.execute("SELECT * FROM profiles WHERE id=?", (resolved,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy profile '{profile_id}'")
    return _hydrate_profile(row)


def delete_profile(profile_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    pid = profile_id.strip()
    now = _now()
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM profiles WHERE id=?", (pid,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dự án '{pid}'")
        db.execute("DELETE FROM post_comments WHERE post_id IN (SELECT id FROM posts WHERE profile_id=?)", (pid,))
        try:
            db.execute("DELETE FROM channel_metrics_daily WHERE profile_id=?", (pid,))
            db.execute("DELETE FROM social_comments_inbox WHERE profile_id=?", (pid,))
            db.execute("DELETE FROM threads_hot_feed WHERE profile_id=?", (pid,))
            db.execute(
                "UPDATE social_assets_pool SET assigned_profile_id='', channel_id='', routing_reason='Dự án cũ đã xóa — chờ AI phân lại', updated_at=? WHERE assigned_profile_id=?",
                (now, pid),
            )
        except sqlite3.OperationalError:
            pass
        deleted_posts = db.execute("DELETE FROM posts WHERE profile_id=?", (pid,)).rowcount
        db.execute("DELETE FROM channel_metrics_daily WHERE profile_id=?", (pid,))
        try:
            db.execute("DELETE FROM workspace_notes WHERE scope='shop' AND profile_id=?", (pid,))
        except sqlite3.OperationalError:
            pass
        db.execute("UPDATE profile_bindings SET profile_id='', updated_at=? WHERE profile_id=?", (now, pid))
        try:
            for u_row in db.execute("SELECT id, allowed_profiles_json FROM users").fetchall():
                try:
                    allowed = json.loads(u_row["allowed_profiles_json"] or "[]")
                except Exception:
                    allowed = []
                if pid in allowed:
                    next_allowed = [x for x in allowed if x != pid]
                    db.execute("UPDATE users SET allowed_profiles_json=?, updated_at=? WHERE id=?", (json.dumps(next_allowed, ensure_ascii=False), now, u_row["id"]))
        except sqlite3.OperationalError:
            pass
    return {"deleted": pid, "deleted_posts": deleted_posts}


def dispatch_anti_task(
    mode: str,
    actor_user_id: str,
    actor_name: str,
    profile_id: str = "",
    post_id: str = "",
    post_ids: list[str] | None = None,
    instruction: str = "",
    days: int = 7,
    target_platforms: list[str] | None = None,
    device_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Direct UI-to-Anti workflow dispatcher for Content staff (fill missing, plan week, batch write, revise, smart clone, push Chrome)."""
    today_str = dt.date.today().isoformat()
    note = (instruction or "").strip()

    if mode in ("fill_missing_today", "plan_week"):
        prof = get_profile(profile_id, db_path)
        active_chs = [c for c in (prof.get("channels") or []) if c.get("active", True)]
        if not active_chs:
            active_chs = [{"id": "", "platform": "fb", "name": prof["name"]}]
        existing_today = list_posts(date_str=today_str, profile_id=profile_id, db_path=db_path)
        created = []
        if mode == "fill_missing_today":
            for ch in active_chs:
                has_post = any(
                    (p.get("channel_id") and p.get("channel_id") == ch.get("id"))
                    or (not p.get("channel_id") and p.get("platform") == ch["platform"])
                    for p in existing_today
                )
                if not has_post:
                    created.append(
                        upsert_post(
                            profile_id=profile_id,
                            platform_name=ch["platform"],
                            channel_id=ch.get("id", ""),
                            title=f"[Giao Anti] {ch['name']} ({today_str})",
                            caption="",
                            scheduled_date=today_str,
                            status="idea",
                            owner_agent="anti",
                            assignee_id=actor_user_id,
                            next_actor="anti",
                            handoff_note=note or f"Viết bài hôm nay cho kênh {ch['name']} chuẩn Brand Voice & E-E-A-T của dự án {prof['name']}.",
                            angle_note=note,
                            db_path=db_path,
                        )
                    )
        else:
            span = min(max(int(days or 7), 1), 14)
            plats_filter = set(target_platforms or [])
            chs = [c for c in active_chs if not plats_filter or c["platform"] in plats_filter] or active_chs[:3]
            for d_off in range(span):
                d_str = (dt.date.today() + dt.timedelta(days=d_off)).isoformat()
                ch = chs[d_off % len(chs)]
                created.append(
                    upsert_post(
                        profile_id=profile_id,
                        platform_name=ch["platform"],
                        channel_id=ch.get("id", ""),
                        title=f"[Khung ngày {d_off + 1}] {ch['name']}",
                        caption="",
                        scheduled_date=d_str,
                        status="idea",
                        owner_agent="anti",
                        assignee_id=actor_user_id,
                        next_actor="anti",
                        handoff_note=note or f"Lên nội dung chiến dịch tuần cho dự án {prof['name']}.",
                        angle_note=note,
                        db_path=db_path,
                    )
                )
        msg = post_agent_message(
            sender=actor_name,
            recipient="anti",
            topic=mode,
            content=f"[{prof['name']}] Đã tạo {len(created)} khung bài giao Anti xử lý. Yêu cầu: {note or 'Bám sát Kho Tri Thức & Brand Voice dự án.'}",
            db_path=db_path,
        )
        return {"ok": True, "mode": mode, "created_count": len(created), "posts": created, "message": msg}

    if mode == "write_selected":
        pids = [str(x).strip() for x in (post_ids or ([post_id] if post_id else [])) if str(x).strip()]
        if not pids:
            raise ValueError("Chưa chọn bài viết nào để giao Anti.")
        updated = []
        h_note = note or "Viết hoàn thiện nội dung bài này theo Brand Voice & chuẩn E-E-A-T của dự án."
        for pid in pids:
            p = handoff_work(post_id=pid, next_actor="anti", handoff_note=h_note, owner_agent="anti", db_path=db_path)
            add_comment(pid, f"🤖 Giao Anti viết: {h_note}", user_id=actor_user_id, author_name=actor_name, db_path=db_path)
            updated.append(p)
        post_agent_message(sender=actor_name, recipient="anti", topic="write_selected", post_id=pids[0], content=f"Giao Anti viết {len(updated)} bài: {h_note}", db_path=db_path)
        return {"ok": True, "mode": mode, "updated_count": len(updated), "posts": updated}

    if mode == "revise_post":
        if not post_id:
            raise ValueError("Thiếu post_id cần sửa.")
        h_note = note or "Chỉnh sửa lại bài viết mạch lạc, thu hút và chuẩn nền tảng hơn."
        add_comment(post_id, f"🤖 Yêu cầu Anti sửa bài: {h_note}", user_id=actor_user_id, author_name=actor_name, db_path=db_path)
        p = handoff_work(post_id=post_id, next_actor="anti", handoff_note=h_note, db_path=db_path)
        post_agent_message(sender=actor_name, recipient="anti", topic="revise_post", post_id=post_id, content=f"Yêu cầu sửa bài '{p.get('title') or post_id}': {h_note}", db_path=db_path)
        return {"ok": True, "mode": mode, "post": p}

    if mode == "smart_clone":
        if not post_id:
            raise ValueError("Thiếu post_id gốc để nhân bản chuyển thể.")
        orig = get_post(post_id, db_path)
        plats = [pl for pl in (target_platforms or ["threads", "tiktok", "ig"]) if pl in PLATFORMS and pl != orig["platform"]]
        if not plats:
            plats = [pl for pl in ("threads", "fb") if pl != orig["platform"]][:1]
        cloned = []
        for pl in plats:
            dup = duplicate_post(post_id=post_id, target_platform=pl, target_profile_id=orig["profile_id"], db_path=db_path)
            c_note = f"Chuyển thể thông minh từ bài gốc ({orig['platform'].upper()}) sang văn phong & độ dài chuẩn {PLATFORMS[pl]['label']}. {note}".strip()
            dup = handoff_work(post_id=dup["id"], next_actor="anti", handoff_note=c_note, owner_agent="anti", db_path=db_path)
            cloned.append(dup)
        post_agent_message(sender=actor_name, recipient="anti", topic="smart_clone", post_id=post_id, content=f"Nhân bản chuyển thể {len(cloned)} kênh ({', '.join(plats)}) từ bài {post_id}.", db_path=db_path)
        return {"ok": True, "mode": mode, "created_count": len(cloned), "posts": cloned}

    if mode == "push_chrome":
        if not post_id:
            raise ValueError("Thiếu post_id để đẩy sang Chrome.")
        post = get_post(post_id, db_path)
        target_dev = resolve_target_device_for_post(post, explicit_device_id=device_id, db_path=db_path)
        cmd = enqueue_ext_command(
            action="inject_post",
            payload={"post_id": post["id"]},
            device_id=target_dev,
            profile_id=post["profile_id"],
            created_by=actor_name,
            db_path=db_path,
        )
        return {"ok": True, "mode": mode, "command": cmd, "device_id": target_dev}

    if mode == "batch_push_chrome":
        return batch_push_posts_to_chrome(
            profile_id=profile_id,
            post_ids=post_ids,
            actor_name=actor_name,
            db_path=db_path,
        )

    raise ValueError(f"Chế độ điều khiển Anti '{mode}' không hợp lệ.")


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


def resolve_eagle_thumb(library_path: Path, item: dict[str, Any]) -> Path | None:
    info_dir = library_path / "images" / f"{item['id']}.info"
    if not info_dir.is_dir():
        return None
    exact = info_dir / f"{item.get('name', '')}_thumbnail.png"
    if exact.is_file():
        return exact
    for candidate in info_dir.glob("*_thumbnail.png"):
        if candidate.is_file():
            return candidate
    return None


def _format_eagle_item_meta(lib_path: Path, it: dict[str, Any]) -> dict[str, Any]:
    ext = str(it.get("ext") or "").lower().lstrip(".")
    is_vid = ext in {"mp4", "mov", "webm", "m4v"}
    file_path = resolve_eagle_file(lib_path, it)
    thumb_path = resolve_eagle_thumb(lib_path, it)
    return {
        "eagle_id": it["id"],
        "eagle_link": f"eagle://item/{it['id']}",
        "name": it.get("name", ""),
        "ext": ext,
        "type": "video" if is_vid else "image",
        "duration": float(it.get("duration") or 0),
        "size": int(it.get("size") or 0),
        "tags": it.get("tags") or [],
        "annotation": it.get("annotation", ""),
        "file_path": str(file_path) if file_path else "",
        "thumb_path": str(thumb_path) if thumb_path else "",
    }


def eagle_item_info(eagle_id: str, base_url: str = EAGLE_BASE_URL) -> dict[str, Any]:
    clean_id = eagle_id.strip()
    if "eagle://item/" in clean_id:
        clean_id = clean_id.split("eagle://item/", 1)[1].split("?")[0].split("/")[0].strip()
    lib_path = eagle_library_path(base_url=base_url)
    it = eagle_request(f"/api/item/info?id={urllib.parse.quote(clean_id)}", base_url=base_url) or {}
    if not it or not it.get("id"):
        raise KeyError(f"Không tìm thấy Eagle ID '{clean_id}'")
    return _format_eagle_item_meta(lib_path, it)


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
        results.append(_format_eagle_item_meta(lib_path, it))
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
    d["ref_code"] = (d.get("ref_code") or "").strip().upper()
    d["cluster_id"] = (d.get("cluster_id") or "").strip()
    d["cluster_topic"] = (d.get("cluster_topic") or "").strip()
    raw_pmeta = d.pop("platform_meta_json", "{}") or "{}"
    try:
        pmeta = json.loads(raw_pmeta)
        if not isinstance(pmeta, dict):
            pmeta = {}
    except Exception:
        pmeta = {}
    t_parts = pmeta.get("thread_parts")
    t_pmedia = pmeta.get("thread_part_media")
    s_notes = pmeta.get("slide_notes")
    clean_parts = [str(x) for x in t_parts if str(x).strip()] if isinstance(t_parts, list) else []
    cap_trim = str(d.get("caption") or "").strip()
    if clean_parts and cap_trim and clean_parts[0].strip() == cap_trim:
        clean_parts = clean_parts[1:]
    d["platform_meta"] = {
        **pmeta,
        "thread_parts": clean_parts,
        "thread_part_media": [x if isinstance(x, list) else [] for x in t_pmedia] if isinstance(t_pmedia, list) else [],
        "topic_tag": str(pmeta.get("topic_tag") or "").strip().lstrip("#"),
        "first_comment": str(pmeta.get("first_comment") or ""),
        "photo_brief": str(pmeta.get("photo_brief") or ""),
        "video_script": str(pmeta.get("video_script") or ""),
        "slide_notes": [str(x) for x in s_notes] if isinstance(s_notes, list) else [],
        "fb_graph_post_id": str(pmeta.get("fb_graph_post_id") or ""),
        "first_comment_posted": bool(pmeta.get("first_comment_posted", False)),
    }
    d["auto_attempt_count"] = int(d.get("auto_attempt_count") or 0)
    d["last_auto_attempt_at"] = str(d.get("last_auto_attempt_at") or "")
    d["auto_publish_error"] = str(d.get("auto_publish_error") or "")
    d["metrics_views"] = int(d.get("metrics_views") or 0)
    d["metrics_likes"] = int(d.get("metrics_likes") or 0)
    d["metrics_replies"] = int(d.get("metrics_replies") or 0)
    d["metrics_reposts"] = int(d.get("metrics_reposts") or 0)
    d["metrics_updated_at"] = str(d.get("metrics_updated_at") or "")
    d["revisions"] = revs
    return d


def get_post(post_id: str, include_deleted: bool = False, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        row = db.execute("SELECT * FROM posts WHERE id=?", (resolved_id,)).fetchone()
    if not row or (not include_deleted and (row["deleted_at"] or "")):
        raise KeyError(f"Không tìm thấy bài viết '{post_id}'")
    return _hydrate_post(row)


def list_posts(
    date_str: str = "",
    profile_id: str = "",
    status: str = "",
    include_deleted: bool = False,
    start_date: str = "",
    end_date: str = "",
    include_active_unfinished: bool = False,
    limit: int | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if not include_deleted:
        clauses.append("COALESCE(deleted_at, '') = ''")
    if date_str:
        clauses.append("scheduled_date = ?")
        params.append(date_str)
    elif start_date or end_date:
        win_parts = []
        if start_date and end_date:
            win_parts.append("(scheduled_date >= ? AND scheduled_date <= ?)")
            params.extend([start_date, end_date])
        elif start_date:
            win_parts.append("scheduled_date >= ?")
            params.append(start_date)
        elif end_date:
            win_parts.append("scheduled_date <= ?")
            params.append(end_date)
        if include_active_unfinished:
            win_parts.append("status IN ('idea', 'draft', 'review', 'approved', 'filled')")
        if win_parts:
            clauses.append("(" + " OR ".join(win_parts) + ")")
    if profile_id:
        with get_db(db_path) as _db:
            profile_id = _resolve_profile_id(_db, profile_id)
        clauses.append("profile_id = ?")
        params.append(profile_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    lim_sql = ""
    if limit is not None and int(limit) > 0:
        lim_sql = " LIMIT ?"
        params.append(int(limit))
    with get_db(db_path) as db:
        rows = db.execute(f"SELECT * FROM posts {where} ORDER BY scheduled_date, scheduled_time, updated_at DESC{lim_sql}", params).fetchall()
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


def _normalize_platform_meta(raw: dict[str, Any] | None, caption: str = "") -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if isinstance(raw.get("thread_parts"), list):
        parts = [str(x) for x in raw["thread_parts"] if str(x).strip()]
        cap_trim = (caption or "").strip()
        if parts and cap_trim and parts[0].strip() == cap_trim:
            parts = parts[1:]
        out["thread_parts"] = parts
    if isinstance(raw.get("thread_part_media"), list):
        out["thread_part_media"] = [
            [m for m in slot if isinstance(m, dict)] if isinstance(slot, list) else []
            for slot in raw["thread_part_media"]
        ]
    if "topic_tag" in raw:
        out["topic_tag"] = str(raw.get("topic_tag") or "").strip().lstrip("#")
    if "first_comment" in raw:
        out["first_comment"] = str(raw.get("first_comment") or "").strip()
    if "photo_brief" in raw:
        out["photo_brief"] = str(raw.get("photo_brief") or "").strip()
    if "video_script" in raw:
        out["video_script"] = str(raw.get("video_script") or "").strip()
    if isinstance(raw.get("slide_notes"), list):
        out["slide_notes"] = [str(x) for x in raw["slide_notes"]]
    if "fb_graph_post_id" in raw:
        out["fb_graph_post_id"] = str(raw.get("fb_graph_post_id") or "").strip()
    if "first_comment_posted" in raw:
        out["first_comment_posted"] = bool(raw.get("first_comment_posted"))
    if "layout_preset" in raw:
        out["layout_preset"] = str(raw.get("layout_preset") or "").strip().upper()
    if "format_style" in raw:
        out["format_style"] = str(raw.get("format_style") or "").strip()
    if "quality_score" in raw:
        out["quality_score"] = str(raw.get("quality_score") or "").strip()
    if "web_product_id" in raw:
        out["web_product_id"] = str(raw.get("web_product_id") or "").strip()
    if "web_product_url" in raw:
        out["web_product_url"] = str(raw.get("web_product_url") or "").strip()
    return out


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
    cluster_id: str = "",
    cluster_topic: str = "",
    platform_meta: dict[str, Any] | None = None,
    post_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    prof = get_profile(profile_id, db_path)
    profile_id = prof["id"]
    _assert_not_corrupted_utf8(
        title,
        caption,
        notes,
        handoff_note,
        angle_note,
        (platform_meta or {}).get("first_comment") if isinstance(platform_meta, dict) else "",
        *(list((platform_meta or {}).get("thread_parts") or []) if isinstance(platform_meta, dict) else []),
    )
    if platform_name not in PLATFORMS:
        raise ValueError(f"Nền tảng '{platform_name}' chưa hỗ trợ. Chọn: {list(PLATFORMS)}")
    if status not in VALID_STATUSES:
        raise ValueError(f"Trạng thái '{status}' không hợp lệ. Chọn: {VALID_STATUSES}")
    sdate = scheduled_date or dt.date.today().isoformat()
    pillar_val = pillar.strip() or "knowledge"
    if pillar_val == "promotion":
        pillar_val = "promo"
    fmt_val = post_format if post_format in VALID_FORMATS else "single_image"
    actor_val = next_actor if next_actor in VALID_NEXT_ACTORS else ("done" if status == "posted" else "human")
    media_list = media if isinstance(media, list) else []
    if media_list and not image_path:
        image_path = media_list[0].get("thumb_url", "") or media_list[0].get("path", "") or media_list[0].get("url", "")
    media_json = json.dumps(media_list, ensure_ascii=False)
    with get_db(db_path) as db:
        resolved_existing = _resolve_post_id(db, post_id) if post_id else ""
        pid = resolved_existing or f"post_{int(time.time() * 1000)}_{random.randint(100, 999)}"
        prev_row = db.execute("SELECT caption, angle_note, owner_agent, revisions_json, ref_code, cluster_id, cluster_topic, platform_meta_json FROM posts WHERE id=?", (pid,)).fetchone() if post_id else None
        ref_code_val = (prev_row["ref_code"] if prev_row and (prev_row["ref_code"] or "").strip() else _next_ref_code(db, profile_id))
        final_cluster_id = cluster_id.strip() if cluster_id else ((prev_row["cluster_id"] or "") if prev_row else "")
        final_cluster_topic = cluster_topic.strip() if cluster_topic else ((prev_row["cluster_topic"] or "") if prev_row else "")
        prev_pmeta = json.loads((prev_row["platform_meta_json"] or "{}") if prev_row else "{}")
        merged_pmeta = {**prev_pmeta, **_normalize_platform_meta(platform_meta)} if platform_meta is not None else prev_pmeta
        pmeta_json = json.dumps(merged_pmeta, ensure_ascii=False)
        new_revs_json = _append_revision(prev_row, caption)
        revs_sql_val = new_revs_json if new_revs_json is not None else (prev_row["revisions_json"] if prev_row else "[]")
        db.execute(
            """
            INSERT INTO posts(id, ref_code, profile_id, platform, channel_id, title, caption, pillar, post_format, eagle_id, image_path, media_json, scheduled_date, scheduled_time, status, owner_agent, assignee_id, notes, next_actor, handoff_note, angle_note, cluster_id, cluster_topic, platform_meta_json, revisions_json, deleted_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?)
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
                cluster_id=excluded.cluster_id,
                cluster_topic=excluded.cluster_topic,
                platform_meta_json=excluded.platform_meta_json,
                revisions_json=excluded.revisions_json,
                updated_at=excluded.updated_at
            """,
            (pid, ref_code_val, profile_id, platform_name, channel_id, title, caption, pillar_val, fmt_val, eagle_id, image_path, media_json, sdate, scheduled_time, status, owner_agent, assignee_id, notes, actor_val, handoff_note, angle_note, final_cluster_id, final_cluster_topic, pmeta_json, revs_sql_val, _now()),
        )
        row = db.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    return _hydrate_post(row)


def update_post(post_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as _rdb:
        post_id = _resolve_post_id(_rdb, post_id)
    allowed = {
        "title", "caption", "pillar", "post_format", "eagle_id", "image_path",
        "scheduled_date", "scheduled_time", "status", "owner_agent", "assignee_id",
        "post_url", "notes", "platform", "profile_id", "channel_id",
        "ops_handoff", "ops_status", "ops_notes", "next_actor", "handoff_note", "angle_note",
        "cluster_id", "cluster_topic", "auto_attempt_count", "last_auto_attempt_at", "auto_publish_error",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    _assert_not_corrupted_utf8(
        updates.get("title"),
        updates.get("caption"),
        updates.get("notes"),
        updates.get("handoff_note"),
        updates.get("angle_note"),
        (fields.get("platform_meta") or {}).get("first_comment") if isinstance(fields.get("platform_meta"), dict) else "",
    )
    if updates.get("status") == "approved" and "auto_attempt_count" not in fields:
        updates["auto_attempt_count"] = 0
        if "auto_publish_error" not in fields:
            updates["auto_publish_error"] = ""
    if "platform_meta" in fields and isinstance(fields["platform_meta"], dict):
        with get_db(db_path) as _db:
            prow = _db.execute("SELECT platform_meta_json FROM posts WHERE id=?", (post_id,)).fetchone()
        prev_pm = json.loads((prow["platform_meta_json"] or "{}") if prow else "{}")
        updates["platform_meta_json"] = json.dumps({**prev_pm, **_normalize_platform_meta(fields["platform_meta"])}, ensure_ascii=False)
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


def batch_approve_posts(
    date_str: str = "",
    profile_id: str = "",
    cluster_id: str = "",
    only_review: bool = True,
    include_overdue: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Approve posts in 1 click (by date, profile, or entire topic cluster), safely skipping past-due schedules unless include_overdue=True."""
    clauses = ["COALESCE(deleted_at, '') = ''"]
    clauses.append("status = 'review'" if only_review else "status IN ('review', 'draft', 'idea')")
    params: list[Any] = []
    if date_str:
        clauses.append("scheduled_date = ?")
        params.append(date_str)
    if profile_id:
        with get_db(db_path) as _db:
            profile_id = _resolve_profile_id(_db, profile_id)
        clauses.append("profile_id = ?")
        params.append(profile_id)
    if cluster_id:
        clauses.append("cluster_id = ?")
        params.append(cluster_id.strip())
    where = "WHERE " + " AND ".join(clauses)
    now_slot = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    with get_db(db_path) as db:
        cand_rows = db.execute(
            f"SELECT id, ref_code, profile_id, scheduled_date, scheduled_time FROM posts {where} ORDER BY scheduled_date ASC, scheduled_time ASC",
            params,
        ).fetchall()
        future_ids: list[str] = []
        overdue_refs: list[str] = []
        for r in cand_rows:
            sd = str(r["scheduled_date"] or "").strip()
            st = str(r["scheduled_time"] or "09:00").strip()[:5] or "09:00"
            slot_str = f"{sd} {st}" if sd else ""
            if include_overdue or (sd and slot_str > now_slot):
                future_ids.append(str(r["id"]))
            else:
                overdue_refs.append(str(r["ref_code"] or r["id"]))

        count = 0
        if future_ids:
            q_marks = ",".join("?" for _ in future_ids)
            cur = db.execute(
                f"UPDATE posts SET status='approved', auto_attempt_count=0, auto_publish_error='', updated_at=? WHERE id IN ({q_marks})",
                [_now(), *future_ids],
            )
            count = cur.rowcount

    return {
        "approved_count": count,
        "skipped_overdue_count": len(overdue_refs),
        "skipped_overdue_refs": overdue_refs[:15],
        "date": date_str,
        "profile_id": profile_id,
        "cluster_id": cluster_id,
    }


def reschedule_posts(
    items: list[dict[str, Any]] | None = None,
    post_id: str = "",
    scheduled_date: str = "",
    scheduled_time: str = "",
    post_ids: list[str] | None = None,
    profile_id: str = "",
    channel_id: str = "",
    platform: str = "",
    only_overdue: bool = False,
    start_date: str = "",
    time_slots: list[str] | None = None,
    also_approve: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Reschedule 1 post, an explicit list of {post_id, scheduled_date, scheduled_time, status?},
    or auto-spread a list of posts (or all overdue unposted posts of a profile/channel) across conflict-free daily time slots.
    Accepts post_id as either internal ID ('post_...') or ref_code ('#KH-049', 'KH-049').
    """
    now_dt = dt.datetime.now()
    now_slot = now_dt.strftime("%Y-%m-%d %H:%M")
    updated: list[dict[str, Any]] = []

    with get_db(db_path) as db:
        if profile_id:
            profile_id = _resolve_profile_id(db, profile_id)

        # Mode A: Explicit per-item schedule updates
        explicit_items: list[dict[str, Any]] = []
        if isinstance(items, list) and items:
            explicit_items.extend([x for x in items if isinstance(x, dict) and x.get("post_id")])
        elif post_id and (scheduled_date or scheduled_time):
            explicit_items.append({
                "post_id": post_id,
                "scheduled_date": scheduled_date,
                "scheduled_time": scheduled_time,
            })

        if explicit_items:
            for it in explicit_items:
                rid = _resolve_post_id(db, str(it["post_id"]).strip())
                row = db.execute("SELECT * FROM posts WHERE id=? AND COALESCE(deleted_at, '') = ''", (rid,)).fetchone()
                if not row:
                    raise KeyError(f"Không tìm thấy bài '{it['post_id']}'")
                new_date = str(it.get("scheduled_date") or row["scheduled_date"] or "").strip()
                new_time = str(it.get("scheduled_time") or row["scheduled_time"] or "09:00").strip()[:5] or "09:00"
                new_status = str(it.get("status") or ("approved" if also_approve and row["status"] != "posted" else row["status"])).strip()
                if new_status not in VALID_STATUSES:
                    new_status = row["status"]
                old_slot = f"{row['scheduled_date'] or ''} {(row['scheduled_time'] or '')[:5]}".strip()
                db.execute(
                    """
                    UPDATE posts
                    SET scheduled_date=?, scheduled_time=?, status=?, auto_attempt_count=0, auto_publish_error='', updated_at=?
                    WHERE id=?
                    """,
                    (new_date, new_time, new_status, _now(), rid),
                )
                updated.append({
                    "id": rid,
                    "ref_code": row["ref_code"] or rid,
                    "title": row["title"] or "",
                    "profile_id": row["profile_id"],
                    "channel_id": row["channel_id"] or "",
                    "platform": row["platform"],
                    "old_slot": old_slot,
                    "scheduled_date": new_date,
                    "scheduled_time": new_time,
                    "status": new_status,
                })
            return {"ok": True, "mode": "explicit", "updated_count": len(updated), "updated": updated}

        # Mode B: Smart Auto-Spread across daily time_slots
        clean_slots: list[str] = []
        for s in (time_slots or ["11:30", "19:30"]):
            ts = str(s or "").strip()[:5]
            if len(ts) == 5 and ts[2] == ":" and ts not in clean_slots:
                clean_slots.append(ts)
        if not clean_slots:
            clean_slots = ["11:30", "19:30"]

        target_rows: list[Any] = []
        if isinstance(post_ids, list) and post_ids:
            for raw_pid in post_ids:
                if not str(raw_pid or "").strip():
                    continue
                rid = _resolve_post_id(db, str(raw_pid).strip())
                r = db.execute("SELECT * FROM posts WHERE id=? AND COALESCE(deleted_at, '') = ''", (rid,)).fetchone()
                if r and r["status"] != "posted":
                    target_rows.append(r)
        else:
            q_clauses = ["COALESCE(deleted_at, '') = ''", "status != 'posted'"]
            q_params: list[Any] = []
            if profile_id:
                q_clauses.append("profile_id = ?")
                q_params.append(profile_id)
            if channel_id:
                q_clauses.append("channel_id = ?")
                q_params.append(channel_id)
            if platform:
                q_clauses.append("platform = ?")
                q_params.append(platform)
            cand = db.execute(
                f"SELECT * FROM posts WHERE {' AND '.join(q_clauses)} ORDER BY scheduled_date ASC, scheduled_time ASC, id ASC",
                q_params,
            ).fetchall()
            for r in cand:
                sd = str(r["scheduled_date"] or "").strip()
                st = str(r["scheduled_time"] or "09:00").strip()[:5] or "09:00"
                is_ov = (not sd) or (f"{sd} {st}" <= now_slot)
                if (not only_overdue) or is_ov:
                    target_rows.append(r)

        if not target_rows:
            return {"ok": True, "mode": "auto_spread", "updated_count": 0, "updated": []}

        try:
            base_date = dt.date.fromisoformat(start_date.strip()) if start_date and start_date.strip() else now_dt.date()
        except Exception:
            base_date = now_dt.date()
        if base_date < now_dt.date():
            base_date = now_dt.date()

        target_id_set = {str(r["id"]) for r in target_rows}
        occ_rows = db.execute(
            "SELECT id, profile_id, channel_id, platform, scheduled_date, scheduled_time FROM posts WHERE COALESCE(deleted_at, '') = '' AND scheduled_date >= ?",
            (base_date.isoformat(),),
        ).fetchall()
        occupied: set[tuple[str, str, str, str]] = set()
        for oc in occ_rows:
            if str(oc["id"]) in target_id_set:
                continue
            ch_key = str(oc["channel_id"] or oc["platform"] or "")
            st_key = str(oc["scheduled_time"] or "09:00").strip()[:5] or "09:00"
            occupied.add((str(oc["profile_id"]), ch_key, str(oc["scheduled_date"]), st_key))

        # Keep independent slot cursors per (profile_id, channel_key) so multi-page batches spread in parallel
        cursors: dict[tuple[str, str], tuple[dt.date, int]] = {}
        for r in target_rows:
            rid = str(r["id"])
            ch_key = str(r["channel_id"] or r["platform"] or "")
            c_key = (str(r["profile_id"]), ch_key)
            cur_d, cur_idx = cursors.get(c_key, (base_date, 0))
            assigned_d = cur_d
            assigned_t = clean_slots[0]
            for _guard in range(730):
                cand_t = clean_slots[cur_idx]
                cand_d_str = cur_d.isoformat()
                cand_slot_str = f"{cand_d_str} {cand_t}"
                # Require at least +15 minutes ahead of current wall-clock
                min_future = (now_dt + dt.timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M")
                if cand_slot_str > min_future and (str(r["profile_id"]), ch_key, cand_d_str, cand_t) not in occupied:
                    assigned_d = cur_d
                    assigned_t = cand_t
                    occupied.add((str(r["profile_id"]), ch_key, cand_d_str, cand_t))
                    # Advance cursor to next slot
                    nxt_idx = cur_idx + 1
                    if nxt_idx >= len(clean_slots):
                        cursors[c_key] = (cur_d + dt.timedelta(days=1), 0)
                    else:
                        cursors[c_key] = (cur_d, nxt_idx)
                    break
                cur_idx += 1
                if cur_idx >= len(clean_slots):
                    cur_d = cur_d + dt.timedelta(days=1)
                    cur_idx = 0

            new_date = assigned_d.isoformat()
            new_status = "approved" if (also_approve and r["status"] != "posted") else r["status"]
            old_slot = f"{r['scheduled_date'] or ''} {(r['scheduled_time'] or '')[:5]}".strip()
            db.execute(
                """
                UPDATE posts
                SET scheduled_date=?, scheduled_time=?, status=?, auto_attempt_count=0, auto_publish_error='', updated_at=?
                WHERE id=?
                """,
                (new_date, assigned_t, new_status, _now(), rid),
            )
            updated.append({
                "id": rid,
                "ref_code": r["ref_code"] or rid,
                "title": r["title"] or "",
                "profile_id": r["profile_id"],
                "channel_id": r["channel_id"] or "",
                "platform": r["platform"],
                "old_slot": old_slot,
                "scheduled_date": new_date,
                "scheduled_time": assigned_t,
                "status": new_status,
            })

    return {
        "ok": True,
        "mode": "auto_spread",
        "time_slots": clean_slots,
        "updated_count": len(updated),
        "updated": updated,
    }


def duplicate_post(post_id: str, target_platform: str = "", target_date: str = "", target_profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """Duplicate an existing post, optionally targeting a different profile, platform, or date."""
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        row = db.execute("SELECT * FROM posts WHERE id=? AND COALESCE(deleted_at, '') = ''", (resolved_id,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy post_id='{post_id}'")
    orig = dict(row)
    new_pid = f"post_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    prof_id = target_profile_id.strip() if target_profile_id and target_profile_id.strip() else orig["profile_id"]
    plat = target_platform if target_platform in PLATFORMS else orig["platform"]
    sdate = target_date or orig["scheduled_date"]
    new_title = orig["title"]
    if not target_platform and not target_date and prof_id == orig["profile_id"]:
        new_title = f"{orig['title']} (Bản sao)"
    elif target_platform and target_platform != orig["platform"]:
        new_title = f"[{plat.upper()}] {orig['title']}"

    with get_db(db_path) as db:
        prof_id = _resolve_profile_id(db, prof_id)
        new_ref = _next_ref_code(db, prof_id)
        db.execute(
            """
            INSERT INTO posts(id, ref_code, profile_id, platform, title, caption, pillar, post_format, eagle_id, image_path, media_json, scheduled_date, scheduled_time, status, owner_agent, assignee_id, angle_note, notes, deleted_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'',?)
            """,
            (
                new_pid,
                new_ref,
                prof_id,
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
                orig.get("angle_note", ""),
                f"Sao chép từ {orig.get('ref_code') or orig['id']}",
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
        resolved_id = _resolve_post_id(db, post_id)
        rows = db.execute("SELECT * FROM post_comments WHERE post_id=? ORDER BY id ASC", (resolved_id,)).fetchall()
    return [dict(r) for r in rows]


def add_comment(post_id: str, content: str, user_id: str = "", author_name: str = "Hệ thống", db_path: Path = DB_PATH) -> dict[str, Any]:
    text = content.strip()
    if not text:
        raise ValueError("Nội dung bình luận không được rỗng.")
    with get_db(db_path) as db:
        resolved_id = _resolve_post_id(db, post_id)
        cur = db.execute(
            "INSERT INTO post_comments(post_id, user_id, author_name, content, created_at) VALUES(?,?,?,?,?)",
            (resolved_id, user_id, author_name.strip() or "User", text, _now()),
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


def run_daily_housekeeping(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Run 24/7 maintenance: daily DB backup + prune stale notifications (>30d) & old unpicked Hot Threads (>48h)."""
    today_name = f"content_hub_{dt.date.today().isoformat()}.sqlite"
    backup_dest = db_path.parent / "backups" / today_name
    backed_up = False
    if not backup_dest.exists():
        backup_database(db_path=db_path, keep=14)
        backed_up = True

    cutoff_read = (dt.datetime.now() - dt.timedelta(days=30)).isoformat(timespec="seconds")
    cutoff_unread = (dt.datetime.now() - dt.timedelta(days=45)).isoformat(timespec="seconds")
    cutoff_hot = (dt.datetime.now() - dt.timedelta(hours=48)).isoformat(timespec="seconds")
    with get_db(db_path) as db:
        del_notifs = db.execute(
            "DELETE FROM hub_notifications WHERE (is_read = 1 AND created_at < ?) OR created_at < ?",
            (cutoff_read, cutoff_unread),
        ).rowcount
        del_hots = db.execute(
            "DELETE FROM threads_hot_feed WHERE status = 'new' AND COALESCE(scraped_at, '') != '' AND scraped_at < ?",
            (cutoff_hot,),
        ).rowcount
    return {"ok": True, "backed_up": backed_up, "pruned_notifications": del_notifs, "pruned_hot_threads": del_hots}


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


def _strip_wp_html_to_clean_text(raw_html: str) -> str:
    import html as _html

    s = str(raw_html or "").strip()
    if not s:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", s)
    s = re.sub(r"(?is)<h2[^>]*>(.*?)</h2>", r"\n\n## \1\n", s)
    s = re.sub(r"(?is)<h3[^>]*>(.*?)</h3>", r"\n### \1\n", s)
    s = re.sub(r"(?is)<h4[^>]*>(.*?)</h4>", r"\n#### \1\n", s)
    s = re.sub(r"(?is)<li[^>]*>", "\n- ", s)
    s = re.sub(r"(?is)</(p|div|tr|ul|ol|blockquote|section)>", "\n", s)
    s = re.sub(r"(?is)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)<[^>]+>", "", s)
    s = _html.unescape(s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _format_vnd_price(price_vnd: int, regular_vnd: int = 0) -> str:
    if price_vnd <= 0:
        return ""
    p_str = f"{price_vnd:,}".replace(",", ".") + "đ"
    if regular_vnd > price_vnd:
        r_str = f"{regular_vnd:,}".replace(",", ".") + "đ"
        return f"{p_str} (Gốc {r_str})"
    return p_str


def _build_product_social_coverage_index(db: sqlite3.Connection) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_prod_id: dict[str, dict[str, Any]] = {}
    by_url: dict[str, dict[str, Any]] = {}
    try:
        rows = db.execute(
            "SELECT id, ref_code, platform, status, scheduled_date, caption, platform_meta_json "
            "FROM posts WHERE (deleted_at IS NULL OR deleted_at = '') "
            "AND (caption LIKE '%khaihoan%' OR platform_meta_json LIKE '%web_product%' OR platform_meta_json LIKE '%khaihoan%')"
        ).fetchall()
    except Exception:
        return by_prod_id, by_url

    def _bump(bucket: dict[str, dict[str, Any]], key: str, r: sqlite3.Row) -> None:
        if not key:
            return
        cur = bucket.setdefault(key, {"count": 0, "refs": [], "last_date": "", "platforms": set()})
        cur["count"] += 1
        rc = str(r["ref_code"] or r["id"] or "")
        if rc and len(cur["refs"]) < 6 and rc not in cur["refs"]:
            cur["refs"].append(rc)
        sd = str(r["scheduled_date"] or "")
        if sd and sd > cur["last_date"]:
            cur["last_date"] = sd
        pl = str(r["platform"] or "")
        if pl:
            cur["platforms"].add(pl)

    for r in rows:
        pm_raw = r["platform_meta_json"] or "{}"
        try:
            pm = json.loads(pm_raw) if isinstance(pm_raw, str) else {}
        except Exception:
            pm = {}
        wpid = str((pm or {}).get("web_product_id") or "").strip()
        if wpid:
            _bump(by_prod_id, wpid, r)
        text_blob = f"{r['caption'] or ''}\n{(pm or {}).get('first_comment') or ''}\n{(pm or {}).get('web_product_url') or ''}"
        for m in re.findall(r"https?://(?:www\.)?(?:khaihoanderma|khaihoanpharma)\.com/[^\s\"'<>)]+", text_blob, flags=re.I):
            norm_u = m.rstrip("/").lower()
            _bump(by_url, norm_u, r)
    return by_prod_id, by_url


def _hydrate_ops_product_row(
    row: sqlite3.Row | dict[str, Any],
    by_prod_id: dict[str, dict[str, Any]] | None = None,
    by_url: dict[str, dict[str, Any]] | None = None,
    slim: bool = False,
) -> dict[str, Any]:
    d = dict(row)
    pre_img_cnt = d.get("image_count")
    raw_imgs = d.pop("images_json", None)
    if raw_imgs is not None:
        try:
            imgs = json.loads(raw_imgs or "[]") if isinstance(raw_imgs, str) else (raw_imgs or [])
        except Exception:
            imgs = []
        if not isinstance(imgs, list):
            imgs = []
        d["images"] = [] if slim else imgs
        d["image_count"] = len(imgs)
        if not d.get("thumb_url") and imgs and isinstance(imgs[0], dict):
            d["thumb_url"] = str(imgs[0].get("thumb") or imgs[0].get("src") or "")
    else:
        d["image_count"] = int(pre_img_cnt or 0)
    d["in_stock"] = bool(int(d.get("in_stock", 1) if d.get("in_stock") is not None else 1))
    d["wc_id"] = int(d.get("wc_id") or 0)
    if not str(d.get("ref_code") or "").strip():
        d["ref_code"] = _compute_ops_product_code(str(d.get("channel") or "web_derma"), str(d.get("id") or ""), d["wc_id"], 1)
    d["price_vnd"] = int(d.get("price_vnd") or 0)
    d["regular_price_vnd"] = int(d.get("regular_price_vnd") or 0)

    cov = None
    if by_prod_id and d.get("id") in by_prod_id:
        cov = by_prod_id[d["id"]]
    elif by_url and d.get("live_url"):
        norm_u = str(d["live_url"]).rstrip("/").lower()
        cov = by_url.get(norm_u)
    d["social_post_count"] = int(cov["count"]) if cov else 0
    d["social_post_refs"] = list(cov["refs"]) if cov else []
    d["last_social_date"] = str(cov["last_date"]) if cov else ""
    d["social_platforms"] = sorted(list(cov["platforms"])) if cov else []

    if slim:
        for drop_k in ("notes", "created_by", "synced_at", "assignee", "regular_price_vnd"):
            d.pop(drop_k, None)
        if "content_body_len" not in d:
            raw_body = str(d.get("content_body") or "")
            d["content_body_len"] = len(raw_body)
            if not d.get("short_desc") and raw_body:
                d["short_desc"] = re.sub(r"\s+", " ", raw_body).strip()[:140]
        if isinstance(d.get("short_desc"), str):
            d["short_desc"] = re.sub(r"\s+", " ", d["short_desc"]).strip()
            if len(d["short_desc"]) > 150:
                d["short_desc"] = d["short_desc"][:150] + "…"
        if isinstance(d.get("insight_hook"), str) and len(d["insight_hook"]) > 140:
            d["insight_hook"] = d["insight_hook"][:140] + "…"
        d.pop("content_body", None)
        d.pop("images", None)
    return d


def list_ops_products(
    channel: str = "",
    status: str = "",
    slim: bool = False,
    web_only: bool = True,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if channel and channel != "all":
        clauses.append("channel = ?")
        params.append(channel)
    elif web_only:
        clauses.append("channel LIKE 'web_%'")
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        by_pid, by_url = _build_product_social_coverage_index(db)
        cols_sql = (
            "id, ref_code, name, channel, sku_or_price, substr(COALESCE(insight_hook, ''), 1, 150) AS insight_hook, "
            "media_link, live_url, status, updated_at, wc_id, category, price_vnd, in_stock, "
            "COALESCE(NULLIF(thumb_url, ''), json_extract(COALESCE(NULLIF(images_json, ''), '[]'), '$[0].thumb'), '') AS thumb_url, "
            "json_array_length(COALESCE(NULLIF(images_json, ''), '[]')) AS image_count, "
            "LENGTH(COALESCE(content_body, '')) AS content_body_len, "
            "CASE WHEN COALESCE(short_desc, '') != '' THEN substr(short_desc, 1, 160) ELSE substr(COALESCE(content_body, ''), 1, 160) END AS short_desc"
            if slim
            else "*"
        )
        rows = db.execute(
            f"SELECT {cols_sql} FROM ops_products {where} "
            "ORDER BY in_stock DESC, CASE WHEN wc_id > 0 AND id NOT LIKE 'wp_blog_%' THEN 0 WHEN id NOT LIKE 'wp_blog_%' THEN 1 ELSE 2 END, wc_id DESC, updated_at DESC",
            params,
        ).fetchall()
    return [_hydrate_ops_product_row(r, by_pid, by_url, slim=slim) for r in rows]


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
    category: str = "",
    in_stock: bool | int = True,
    thumb_url: str = "",
    short_desc: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên sản phẩm không được để trống.")
    if status not in OPS_PRODUCT_STATUSES:
        status = "content_writing"
    pid = product_id or f"prod_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    in_stock_int = 1 if bool(in_stock) else 0
    with get_db(db_path) as db:
        existing = _resolve_ops_product_row(db, pid) if product_id else None
        if existing:
            pid = str(existing["id"])
        ex_dict = dict(existing) if existing else {}
        eff_cat = category.strip() if category else str(ex_dict.get("category") or "")
        eff_thumb = thumb_url.strip() if thumb_url else str(ex_dict.get("thumb_url") or "")
        eff_short = short_desc.strip() if short_desc else str(ex_dict.get("short_desc") or "")
        eff_body = content_body if (content_body or not ex_dict.get("content_body")) else str(ex_dict.get("content_body") or "")
        eff_code = str(ex_dict.get("ref_code") or "").strip()
        if not eff_code:
            used_c = {str(r["ref_code"]).upper() for r in db.execute("SELECT ref_code FROM ops_products WHERE COALESCE(ref_code, '') != ''").fetchall()}
            seq = 1
            while True:
                cand = _compute_ops_product_code(channel or "web_derma", pid, int(ex_dict.get("wc_id") or 0), draft_seq=seq)
                seq += 1
                if cand.upper() not in used_c:
                    eff_code = cand
                    break
        db.execute(
            """
            INSERT INTO ops_products(
                id, ref_code, name, channel, sku_or_price, insight_hook, content_body, media_link, live_url,
                status, assignee, notes, created_by, updated_at, category, in_stock, thumb_url, short_desc
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                ref_code=COALESCE(NULLIF(ops_products.ref_code, ''), excluded.ref_code),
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
                category=excluded.category,
                in_stock=excluded.in_stock,
                thumb_url=excluded.thumb_url,
                short_desc=excluded.short_desc,
                updated_at=excluded.updated_at
            """,
            (
                pid,
                eff_code,
                clean_name,
                channel or "web_derma",
                sku_or_price.strip(),
                insight_hook.strip(),
                eff_body,
                media_link.strip(),
                live_url.strip(),
                status,
                assignee.strip(),
                notes.strip(),
                created_by,
                _now(),
                eff_cat,
                in_stock_int,
                eff_thumb,
                eff_short,
            ),
        )
        by_pid, by_url = _build_product_social_coverage_index(db)
        row = db.execute("SELECT * FROM ops_products WHERE id=?", (pid,)).fetchone()
    return _hydrate_ops_product_row(row, by_pid, by_url, slim=False)


def sync_khaihoanderma_catalog(
    base_url: str = "https://khaihoanderma.com",
    max_pages: int = 12,
    channel: str = "",
    include_blog_posts: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Live-sync WooCommerce products (and WordPress blog posts) from https://khaihoanderma.com (`web_derma`)
    or https://khaihoanpharma.com (`web_pharma`) directly into Operation -> Sản phẩm lên Web (`ops_products`).
    """
    import html as _html

    root = (base_url or "https://khaihoanderma.com").strip().rstrip("/")
    is_pharma = (channel == "web_pharma") or ("khaihoanpharma" in root.lower())
    target_ch = "web_pharma" if is_pharma else (channel or "web_derma")
    id_prefix = "wc_pharma_" if target_ch == "web_pharma" else "wc_derma_"
    blog_prefix = "wp_blog_pharma_" if target_ch == "web_pharma" else "wp_blog_derma_"
    sync_kv_key = "web_pharma_last_sync" if target_ch == "web_pharma" else "web_derma_last_sync"
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; KhaiHoanContentHub/3.2; +https://hub.khaihoanderma.com)",
        "Accept": "application/json",
    }
    fetched_items: list[dict[str, Any]] = []
    complete_fetch = False
    for page_num in range(1, max_pages + 1):
        api_url = f"{root}/wp-json/wc/store/v1/products?per_page=80&page={page_num}"
        req_obj = urllib.request.Request(api_url, headers=headers)
        try:
            with urllib.request.urlopen(req_obj, timeout=22) as resp:
                raw_bytes = resp.read()
            batch = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as he:
            if he.code == 400 and fetched_items:
                complete_fetch = True
                break
            raise RuntimeError(f"Lỗi gọi API {root} (HTTP {he.code}): {he}") from he
        except Exception as exc:
            if fetched_items:
                break
            raise RuntimeError(f"Không kết nối được {root}: {exc}") from exc

        if not isinstance(batch, list) or not batch:
            complete_fetch = True
            break
        fetched_items.extend(batch)
        if len(batch) < 80:
            complete_fetch = True
            break

    # Optional WordPress blog posts (`/wp-json/wp/v2/posts`) — off by default so blog articles don't pollute the Product catalog
    blog_items: list[dict[str, Any]] = []
    if include_blog_posts:
        try:
            blog_req = urllib.request.Request(f"{root}/wp-json/wp/v2/posts?per_page=50&_embed=1", headers=headers)
            with urllib.request.urlopen(blog_req, timeout=12) as bresp:
                bdata = json.loads(bresp.read().decode("utf-8", errors="replace"))
                if isinstance(bdata, list):
                    blog_items = bdata
        except Exception:
            blog_items = []

    def _norm_title_key(txt: str) -> str:
        s = re.sub(r"[^a-z0-9à-ỹ]+", " ", (txt or "").lower()).strip()
        return s[:30]

    now_iso = _now()
    inserted_cnt = 0
    updated_cnt = 0
    changed_cnt = 0
    removed_cnt = 0
    in_stock_cnt = 0
    cat_counter: dict[str, int] = {}
    live_wc_pids: set[str] = set()

    with get_db(db_path) as db:
        existing_rows = db.execute(
            "SELECT id, ref_code, name, sku_or_price, category, in_stock, thumb_url, live_url, media_link, short_desc, insight_hook, assignee, notes, status FROM ops_products WHERE channel=?",
            (target_ch,),
        ).fetchall()
        existing_map = {str(r["id"]): dict(r) for r in existing_rows}
        stub_by_url: dict[str, dict[str, Any]] = {}
        stub_by_name: dict[str, dict[str, Any]] = {}
        for r in existing_rows:
            rid = str(r["id"])
            if not rid.startswith("ntweb_"):
                continue
            rd = dict(r)
            u_norm = str(rd.get("live_url") or "").strip().rstrip("/").lower()
            if u_norm:
                stub_by_url[u_norm] = rd
            n_norm = _norm_title_key(str(rd.get("name") or ""))
            if len(n_norm) >= 10:
                stub_by_name[n_norm] = rd

        for item in fetched_items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            wc_id = int(item["id"])
            pid = f"{id_prefix}{wc_id}"
            p_code = _compute_ops_product_code(target_ch, pid, wc_id)
            live_wc_pids.add(pid)
            raw_name = _html.unescape(str(item.get("name") or "")).strip()
            if not raw_name:
                continue

            cats = [
                _html.unescape(str(c.get("name") or "")).strip()
                for c in (item.get("categories") or [])
                if isinstance(c, dict) and str(c.get("name") or "").strip()
            ]
            cat_str = ", ".join(cats)
            for c_name in cats:
                cat_counter[c_name] = cat_counter.get(c_name, 0) + 1

            prices_obj = item.get("prices") if isinstance(item.get("prices"), dict) else {}
            minor = int(prices_obj.get("currency_minor_unit") or 0)
            div = 10 ** minor if minor > 0 else 1
            try:
                price_vnd = int(str(prices_obj.get("price") or "0")) // div
            except Exception:
                price_vnd = 0
            try:
                reg_vnd = int(str(prices_obj.get("regular_price") or "0")) // div
            except Exception:
                reg_vnd = price_vnd

            price_label = _format_vnd_price(price_vnd, reg_vnd)
            in_stock = 1 if bool(item.get("is_in_stock", True)) else 0
            if in_stock:
                in_stock_cnt += 1

            imgs_out = []
            for img in (item.get("images") or []):
                if not isinstance(img, dict):
                    continue
                src_u = str(img.get("src") or "").strip()
                th_u = str(img.get("thumbnail") or src_u).strip()
                if src_u or th_u:
                    imgs_out.append({
                        "id": int(img.get("id") or 0),
                        "src": src_u or th_u,
                        "thumb": th_u or src_u,
                        "alt": str(img.get("alt") or raw_name).strip(),
                    })
            thumb_url = imgs_out[0]["thumb"] if imgs_out else ""
            media_link = imgs_out[0]["src"] if imgs_out else ""
            permalink = str(item.get("permalink") or "").strip()

            short_txt = _strip_wp_html_to_clean_text(str(item.get("short_description") or ""))
            desc_txt = _strip_wp_html_to_clean_text(str(item.get("description") or ""))
            combined_body = desc_txt
            if short_txt and short_txt[:80] not in desc_txt:
                combined_body = f"Tóm tắt nhanh:\n{short_txt}\n\n{desc_txt}".strip()

            ex = existing_map.get(pid)
            norm_perm = permalink.rstrip("/").lower() if permalink else ""
            old_stub = (stub_by_url.get(norm_perm) if norm_perm else None) or stub_by_name.get(_norm_title_key(raw_name))
            src_ex = ex or old_stub
            auto_hook = short_txt.replace("\n", " ").strip()[:210]
            eff_hook = str(src_ex.get("insight_hook") or "").strip() if src_ex and str(src_ex.get("insight_hook") or "").strip() else auto_hook
            eff_assignee = str(src_ex.get("assignee") or "") if src_ex else ""
            eff_notes = str(src_ex.get("notes") or "") if src_ex else ""
            if old_stub and str(old_stub.get("media_link") or "").startswith("https://drive.google.com"):
                media_link = str(old_stub["media_link"]).strip()
            if old_stub and old_stub["id"] != pid:
                db.execute("DELETE FROM ops_products WHERE id=?", (old_stub["id"],))
                removed_cnt += 1

            if ex:
                updated_cnt += 1
                is_diff = (
                    ex.get("ref_code") != p_code
                    or ex.get("name") != raw_name
                    or ex.get("sku_or_price") != price_label
                    or int(ex.get("in_stock") if ex.get("in_stock") is not None else 1) != in_stock
                    or ex.get("category") != cat_str
                    or ex.get("thumb_url") != thumb_url
                    or ex.get("live_url") != permalink
                    or (ex.get("short_desc") or "")[:160] != short_txt[:160]
                )
                if is_diff:
                    changed_cnt += 1
            else:
                inserted_cnt += 1
                changed_cnt += 1

            db.execute(
                """
                INSERT INTO ops_products(
                    id, ref_code, name, channel, sku_or_price, insight_hook, content_body, media_link, live_url,
                    status, assignee, notes, created_by, updated_at,
                    wc_id, category, price_vnd, regular_price_vnd, in_stock, thumb_url, images_json, short_desc, synced_at
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    ref_code=excluded.ref_code,
                    name=excluded.name,
                    channel=excluded.channel,
                    sku_or_price=excluded.sku_or_price,
                    insight_hook=excluded.insight_hook,
                    content_body=excluded.content_body,
                    media_link=excluded.media_link,
                    live_url=excluded.live_url,
                    status='published',
                    wc_id=excluded.wc_id,
                    category=excluded.category,
                    price_vnd=excluded.price_vnd,
                    regular_price_vnd=excluded.regular_price_vnd,
                    in_stock=excluded.in_stock,
                    thumb_url=excluded.thumb_url,
                    images_json=excluded.images_json,
                    short_desc=excluded.short_desc,
                    synced_at=excluded.synced_at,
                    updated_at=CASE WHEN (
                        ops_products.name != excluded.name
                        OR ops_products.sku_or_price != excluded.sku_or_price
                        OR ops_products.in_stock != excluded.in_stock
                        OR ops_products.category != excluded.category
                        OR ops_products.thumb_url != excluded.thumb_url
                    ) THEN excluded.updated_at ELSE ops_products.updated_at END
                """,
                (
                    pid,
                    p_code,
                    raw_name,
                    target_ch,
                    price_label,
                    eff_hook,
                    combined_body,
                    media_link,
                    permalink,
                    "published",
                    eff_assignee,
                    eff_notes,
                    "web_sync",
                    now_iso,
                    wc_id,
                    cat_str,
                    price_vnd,
                    reg_vnd,
                    in_stock,
                    thumb_url,
                    json.dumps(imgs_out, ensure_ascii=False),
                    short_txt,
                    now_iso,
                ),
            )

        blog_synced = 0
        for b in blog_items:
            if not isinstance(b, dict) or not b.get("id"):
                continue
            bid = int(b["id"])
            pid = f"{blog_prefix}{bid}"
            b_code = _compute_ops_product_code(target_ch, pid, bid)
            btitle = _strip_wp_html_to_clean_text(str((b.get("title") or {}).get("rendered") or ""))
            if not btitle:
                continue
            bexcerpt = _strip_wp_html_to_clean_text(str((b.get("excerpt") or {}).get("rendered") or ""))
            bcontent = _strip_wp_html_to_clean_text(str((b.get("content") or {}).get("rendered") or ""))
            blink = str(b.get("link") or "").strip()
            db.execute(
                """
                INSERT INTO ops_products(
                    id, ref_code, name, channel, sku_or_price, insight_hook, content_body, media_link, live_url,
                    status, assignee, notes, created_by, updated_at,
                    wc_id, category, price_vnd, regular_price_vnd, in_stock, thumb_url, images_json, short_desc, synced_at
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    ref_code=excluded.ref_code,
                    name=excluded.name,
                    channel=excluded.channel,
                    insight_hook=excluded.insight_hook,
                    content_body=excluded.content_body,
                    live_url=excluded.live_url,
                    synced_at=excluded.synced_at,
                    updated_at=excluded.updated_at
                """,
                (
                    pid,
                    b_code,
                    f"[Bài Web] {btitle}",
                    target_ch,
                    "Bài viết Web",
                    bexcerpt[:210],
                    bcontent,
                    "",
                    blink,
                    "published",
                    "",
                    "",
                    "web_sync",
                    now_iso,
                    bid,
                    "Bài viết Blog Web",
                    0,
                    0,
                    1,
                    "",
                    "[]",
                    bexcerpt,
                    now_iso,
                ),
            )
            blog_synced += 1

        # Clean up removed WooCommerce products + obsolete published Notion snapshots + blog posts when excluded
        if complete_fetch and live_wc_pids:
            for ex_id, ex_d in existing_map.items():
                if ex_id.startswith(id_prefix) and ex_id not in live_wc_pids:
                    db.execute("DELETE FROM ops_products WHERE id=?", (ex_id,))
                    removed_cnt += 1
                    changed_cnt += 1
                elif ex_id.startswith("ntweb_") and ex_d.get("status") == "published":
                    db.execute("DELETE FROM ops_products WHERE id=?", (ex_id,))
                    removed_cnt += 1
                    changed_cnt += 1
                elif not include_blog_posts and ex_id.startswith(blog_prefix):
                    db.execute("DELETE FROM ops_products WHERE id=?", (ex_id,))
                    removed_cnt += 1
                    changed_cnt += 1

        _backfill_ops_product_codes(db)

        db.execute(
            "INSERT INTO remote_kv_config(key, value_json, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (
                sync_kv_key,
                json.dumps(
                    {
                        "synced_at": now_iso,
                        "total_products": len(fetched_items),
                        "in_stock": in_stock_cnt,
                        "out_of_stock": max(0, len(fetched_items) - in_stock_cnt),
                        "blog_posts": blog_synced,
                        "changed_count": changed_cnt,
                        "removed_count": removed_cnt,
                        "categories": cat_counter,
                    },
                    ensure_ascii=False,
                ),
                now_iso,
            ),
        )

    return {
        "ok": True,
        "channel": target_ch,
        "source": root,
        "synced_at": now_iso,
        "total_products": len(fetched_items),
        "inserted": inserted_cnt,
        "updated": updated_cnt,
        "changed_count": changed_cnt,
        "removed_count": removed_cnt,
        "in_stock": in_stock_cnt,
        "out_of_stock": max(0, len(fetched_items) - in_stock_cnt),
        "blog_posts_synced": blog_synced,
        "categories": dict(sorted(cat_counter.items(), key=lambda kv: kv[1], reverse=True)),
    }


def sync_all_web_catalogs_realtime(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Realtime background sync for both khaihoanderma.com (`WD-*`) and khaihoanpharma.com (`WP-*`)."""
    out: dict[str, Any] = {"ok": True, "changed": False, "total_changed": 0, "catalogs": {}, "errors": {}}
    for ch_key, url in (("web_derma", "https://khaihoanderma.com"), ("web_pharma", "https://khaihoanpharma.com")):
        try:
            res = sync_khaihoanderma_catalog(base_url=url, max_pages=12, channel=ch_key, db_path=db_path)
            out["catalogs"][ch_key] = {
                "total_products": res.get("total_products", 0),
                "in_stock": res.get("in_stock", 0),
                "changed_count": res.get("changed_count", 0),
                "removed_count": res.get("removed_count", 0),
                "synced_at": res.get("synced_at", ""),
            }
            out["total_changed"] += int(res.get("changed_count") or 0)
        except Exception as exc:
            out["errors"][ch_key] = str(exc)[:180]
    out["changed"] = out["total_changed"] > 0
    return out


def ingest_woocommerce_webhook(
    channel: str,
    payload: dict[str, Any],
    topic: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Instant <50ms WooCommerce Webhook receiver (`product.created`, `product.updated`, `product.deleted`)."""
    import html as _html

    target_ch = "web_pharma" if "pharma" in (channel or "").lower() else "web_derma"
    id_prefix = "wc_pharma_" if target_ch == "web_pharma" else "wc_derma_"
    wc_id = int(payload.get("id") or 0)
    if wc_id <= 0:
        return {"ok": False, "ignored": True, "reason": "missing_wc_id"}
    pid = f"{id_prefix}{wc_id}"
    p_code = _compute_ops_product_code(target_ch, pid, wc_id)
    top_l = (topic or "").lower()
    st_wc = str(payload.get("status") or "publish").lower()

    if "deleted" in top_l or "trashed" in top_l or st_wc in ("trash", "draft", "private"):
        with get_db(db_path) as db:
            db.execute("DELETE FROM ops_products WHERE id=?", (pid,))
        return {"ok": True, "action": "deleted", "id": pid, "ref_code": p_code, "channel": target_ch}

    raw_name = _html.unescape(str(payload.get("name") or "")).strip()
    if not raw_name:
        # Webhook ping or minimal payload -> trigger quick channel sync
        url = "https://khaihoanpharma.com" if target_ch == "web_pharma" else "https://khaihoanderma.com"
        return sync_khaihoanderma_catalog(base_url=url, channel=target_ch, db_path=db_path)

    try:
        price_vnd = int(float(str(payload.get("price") or "0")))
    except Exception:
        price_vnd = 0
    try:
        reg_vnd = int(float(str(payload.get("regular_price") or price_vnd or "0")))
    except Exception:
        reg_vnd = price_vnd
    price_label = _format_vnd_price(price_vnd, reg_vnd)
    stock_st = str(payload.get("stock_status") or "instock").lower()
    in_stock = 0 if (payload.get("is_in_stock") is False or stock_st == "outofstock") else 1
    cats = [
        _html.unescape(str(c.get("name") or "")).strip()
        for c in (payload.get("categories") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    imgs_out = []
    for img in (payload.get("images") or []):
        if isinstance(img, dict) and (img.get("src") or img.get("thumbnail")):
            s_u = str(img.get("src") or img.get("thumbnail")).strip()
            t_u = str(img.get("thumbnail") or s_u).strip()
            imgs_out.append({"id": int(img.get("id") or 0), "src": s_u, "thumb": t_u, "alt": str(img.get("alt") or raw_name)})
    thumb_url = imgs_out[0]["thumb"] if imgs_out else ""
    media_link = imgs_out[0]["src"] if imgs_out else ""
    permalink = str(payload.get("permalink") or "").strip()
    short_txt = _strip_wp_html_to_clean_text(str(payload.get("short_description") or ""))
    desc_txt = _strip_wp_html_to_clean_text(str(payload.get("description") or ""))
    combined_body = f"Tóm tắt nhanh:\n{short_txt}\n\n{desc_txt}".strip() if (short_txt and short_txt[:80] not in desc_txt) else desc_txt
    now_iso = _now()

    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ops_products(
                id, ref_code, name, channel, sku_or_price, insight_hook, content_body, media_link, live_url,
                status, assignee, notes, created_by, updated_at,
                wc_id, category, price_vnd, regular_price_vnd, in_stock, thumb_url, images_json, short_desc, synced_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,'published','','','wc_webhook',?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                ref_code=excluded.ref_code,
                name=excluded.name,
                sku_or_price=excluded.sku_or_price,
                content_body=excluded.content_body,
                media_link=excluded.media_link,
                live_url=excluded.live_url,
                status='published',
                wc_id=excluded.wc_id,
                category=excluded.category,
                price_vnd=excluded.price_vnd,
                regular_price_vnd=excluded.regular_price_vnd,
                in_stock=excluded.in_stock,
                thumb_url=excluded.thumb_url,
                images_json=excluded.images_json,
                short_desc=excluded.short_desc,
                synced_at=excluded.synced_at,
                updated_at=excluded.updated_at
            """,
            (
                pid, p_code, raw_name, target_ch, price_label, short_txt[:210], combined_body, media_link, permalink,
                now_iso, wc_id, ", ".join(cats), price_vnd, reg_vnd, in_stock, thumb_url,
                json.dumps(imgs_out, ensure_ascii=False), short_txt, now_iso,
            ),
        )
    return {"ok": True, "action": "upserted", "id": pid, "ref_code": p_code, "channel": target_ch, "name": raw_name}


def search_ops_web_products(
    query: str = "",
    category: str = "",
    channel: str = "web_derma",
    in_stock_only: bool = True,
    unposted_only: bool = False,
    limit: int = 30,
    auto_sync_if_empty: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    ch_norm = (channel or "").strip().lower()
    eff_ch = "" if ch_norm in ("", "all") else ch_norm
    all_items = list_ops_products(channel=eff_ch, slim=True, web_only=True, db_path=db_path)
    if not all_items and eff_ch in ("", "web_derma") and auto_sync_if_empty:
        try:
            sync_all_web_catalogs_realtime(db_path=db_path)
            all_items = list_ops_products(channel=eff_ch, slim=True, web_only=True, db_path=db_path)
        except Exception:
            pass

    cat_counts: dict[str, int] = {}
    for it in all_items:
        for c_part in str(it.get("category") or "").split(","):
            cn = c_part.strip()
            if cn:
                cat_counts[cn] = cat_counts.get(cn, 0) + 1

    filtered = all_items
    if in_stock_only:
        filtered = [x for x in filtered if x.get("in_stock", True)]
    if unposted_only:
        filtered = [x for x in filtered if int(x.get("social_post_count") or 0) == 0]
    if category and category.strip():
        cq = category.strip().lower()
        filtered = [x for x in filtered if cq in str(x.get("category") or "").lower()]
    if query and query.strip():
        tokens = [t.lstrip("#") for t in query.strip().lower().split() if t]
        scored: list[tuple[int, dict[str, Any]]] = []
        for x in filtered:
            code_l = str(x.get("ref_code") or "").lower()
            wcid_l = str(x.get("wc_id") or "")
            name_l = str(x.get("name") or "").lower()
            cat_l = str(x.get("category") or "").lower()
            short_l = f"{x.get('short_desc') or ''} {x.get('insight_hook') or ''}".lower()
            body_l = str(x.get("content_body") or "").lower()
            score = 0
            for tok in tokens:
                if tok == code_l or tok == code_l.replace("-", "") or (wcid_l and tok == wcid_l):
                    score += 50
                elif tok in code_l:
                    score += 20
                elif tok in name_l:
                    score += 8
                elif tok in cat_l:
                    score += 5
                elif tok in short_l:
                    score += 3
                elif tok in body_l:
                    score += 1
            if score > 0:
                scored.append((score, x))
        scored.sort(key=lambda pair: (-pair[0], pair[1].get("social_post_count", 0), -int(pair[1].get("wc_id") or 0)))
        filtered = [pair[1] for pair in scored]

    lim = max(1, min(int(limit or 30), 150))
    items_out = [
        {
            "ref_code": x.get("ref_code", ""),
            "id": x["id"],
            "channel": x.get("channel", "web_derma"),
            "wc_id": x.get("wc_id", 0),
            "name": x["name"],
            "category": x.get("category", ""),
            "sku_or_price": x.get("sku_or_price", ""),
            "price_vnd": x.get("price_vnd", 0),
            "in_stock": x.get("in_stock", True),
            "status": x.get("status", "published"),
            "short_desc": x.get("short_desc") or x.get("insight_hook") or "",
            "live_url": x.get("live_url", ""),
            "media_link": x.get("media_link", ""),
            "thumb_url": x.get("thumb_url", ""),
            "image_count": x.get("image_count", 0),
            "social_post_count": x.get("social_post_count", 0),
            "social_post_refs": x.get("social_post_refs", []),
            "last_social_date": x.get("last_social_date", ""),
        }
        for x in filtered[:lim]
    ]
    return {
        "ok": True,
        "channel": eff_ch or "all",
        "total_in_catalog": len(all_items),
        "total_matched": len(filtered),
        "returned_count": len(items_out),
        "categories": dict(sorted(cat_counts.items(), key=lambda kv: kv[1], reverse=True)),
        "items": items_out,
    }


def get_ops_product_detail(product_ref: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    ref = str(product_ref or "").strip()
    if not ref:
        raise ValueError("Cần truyền Mã SP (vd: WD-3638, WP-1842, WD-N001), wc_id hoặc tên/link sản phẩm.")
    with get_db(db_path) as db:
        by_pid, by_url = _build_product_social_coverage_index(db)
        row = _resolve_ops_product_row(db, ref)
    if not row:
        raise KeyError(f"Không tìm thấy sản phẩm '{ref}' trong kho Sản phẩm Web (Derma / Pharma).")
    return _hydrate_ops_product_row(row, by_pid, by_url, slim=False)


def spawn_social_post_from_ops_product(
    product_ref: str,
    profile_id: str = "khai_hoan",
    platform_name: str = "fb",
    channel_id: str = "",
    title: str = "",
    caption: str = "",
    first_comment: str = "",
    thread_parts: list[str] | None = None,
    topic_tag: str = "",
    scheduled_date: str = "",
    scheduled_time: str = "09:30",
    max_images: int = 3,
    image_indices: list[int] | None = None,
    layout_preset: str = "",
    status: str = "review",
    owner_agent: str = "anti",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Create a Social post (Facebook / Threads / TikTok / IG) directly from an Operation Web Derma product:
    - Downloads HD product photos from khaihoanderma.com, converts WebP->JPEG & strips metadata onto Xeon.
    - Auto-targets Page 'Dược mỹ phẩm-Khải Hoàn Derma' when platform='fb' and channel_id is omitted.
    - Injects product permalink into Facebook `first_comment` (keeping main body 100% link-free for high reach).
    """
    import media as _media_mod

    prod = get_ops_product_detail(product_ref, db_path=db_path)
    plat = (platform_name or "fb").strip().lower()
    prof = get_profile(profile_id or "khai_hoan", db_path=db_path)
    eff_ch_id = (channel_id or "").strip()
    if not eff_ch_id:
        chs = [c for c in (prof.get("channels") or []) if c.get("platform") == plat and c.get("active") is not False]
        if plat == "fb":
            derma_ch = next((c for c in chs if "derma" in str(c.get("name") or "").lower()), None)
            eff_ch_id = str((derma_ch or (chs[0] if chs else {})).get("id") or "")
        elif chs:
            eff_ch_id = str(chs[0].get("id") or "")

    raw_imgs = [im for im in (prod.get("images") or []) if isinstance(im, dict) and im.get("src")]
    picked_imgs: list[dict[str, Any]] = []
    if image_indices:
        for idx in image_indices:
            if 0 <= int(idx) < len(raw_imgs):
                picked_imgs.append(raw_imgs[int(idx)])
    else:
        picked_imgs = raw_imgs[: max(0, min(int(max_images or 3), 6))]

    uploaded_media: list[dict[str, Any]] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; KhaiHoanContentHub/3.2)"}
    for idx, im_info in enumerate(picked_imgs):
        img_url = str(im_info.get("src") or "").strip()
        if not img_url:
            continue
        try:
            req_img = urllib.request.Request(img_url, headers=headers)
            with urllib.request.urlopen(req_img, timeout=18) as resp:
                img_bytes = resp.read()
            ext = Path(img_url.split("?", 1)[0]).suffix.lower() or ".webp"
            preset_tag = (layout_preset or ("3B" if len(picked_imgs) == 3 else ("2A" if len(picked_imgs) == 2 else "1V"))).upper()
            fname = f"derma_{prod.get('wc_id') or 'sp'}_{preset_tag}_{idx + 1}{ext}"
            saved_m = _media_mod.save_uploaded_bytes(fname, img_bytes)
            uploaded_media.append(saved_m)
        except Exception:
            continue

    prod_url = str(prod.get("live_url") or "").strip()
    price_txt = str(prod.get("sku_or_price") or "").strip()
    eff_title = (title or "").strip() or f"[Derma] {prod['name']}"
    eff_caption = (caption or "").strip()
    if not eff_caption:
        short_clean = (prod.get("short_desc") or prod.get("insight_hook") or "").strip()
        eff_caption = (
            f"{prod['name']}\n\n"
            f"{short_clean}\n\n"
            f"{'💊 Giá niêm yết tại Nhà thuốc: ' + price_txt + chr(10) if price_txt else ''}"
            "Nhắn tin hoặc xem bình luận đầu tiên để Dược sĩ Khải Hoàn Derma tư vấn đúng nền da nha!"
        ).strip()

    eff_fc = (first_comment or "").strip()
    if plat == "fb" and not eff_fc and prod_url:
        eff_fc = (
            f"👉 Xem thành phần chi tiết & đặt hàng chính hãng tại Web Khải Hoàn Derma"
            f"{' (' + price_txt + ')' if price_txt else ''}: {prod_url}"
        )

    eff_preset = (layout_preset or "").strip().upper()
    if not eff_preset and uploaded_media:
        eff_preset = "1V" if len(uploaded_media) == 1 else ("2A" if len(uploaded_media) == 2 else ("3B" if len(uploaded_media) == 3 else "4A"))

    pmeta: dict[str, Any] = {
        "web_product_id": prod["id"],
        "web_product_url": prod_url,
        "layout_preset": eff_preset,
    }
    if eff_fc:
        pmeta["first_comment"] = eff_fc
    if isinstance(thread_parts, list) and thread_parts:
        pmeta["thread_parts"] = [str(x) for x in thread_parts if str(x).strip()]
    elif plat == "threads" and prod_url and not thread_parts:
        pmeta["thread_parts"] = [
            f"Link tham khảo chi tiết bảng thành phần & giá niêm yết{' (' + price_txt + ')' if price_txt else ''} tại Khải Hoàn Derma:\n{prod_url}"
        ]
    if topic_tag:
        pmeta["topic_tag"] = topic_tag.strip().lstrip("#")

    eff_fmt = "carousel" if len(uploaded_media) > 1 else ("single_image" if len(uploaded_media) == 1 else "text_only")
    created_post = upsert_post(
        profile_id=prof["id"],
        platform_name=plat,
        channel_id=eff_ch_id,
        title=eff_title,
        caption=eff_caption,
        pillar="knowledge",
        post_format=eff_fmt,
        image_path=uploaded_media[0]["url"] if uploaded_media else "",
        media=uploaded_media,
        scheduled_date=scheduled_date or dt.date.today().isoformat(),
        scheduled_time=scheduled_time or "09:30",
        status=status if status in VALID_STATUSES else "review",
        owner_agent=owner_agent or "anti",
        next_actor="human",
        handoff_note=f"🛍️ Lấy từ kho Operation Web Derma: {prod['name']} ({price_txt or 'Chính hãng'})",
        platform_meta=pmeta,
        db_path=db_path,
    )
    return {
        "ok": True,
        "product": {
            "id": prod["id"],
            "wc_id": prod.get("wc_id"),
            "name": prod["name"],
            "sku_or_price": price_txt,
            "live_url": prod_url,
        },
        "attached_images_count": len(uploaded_media),
        "post": created_post,
    }


def delete_ops_product(product_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM ops_products WHERE id=?", (product_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy sản phẩm '{product_id}'")
    return {"deleted": product_id}


# ---------------------------------------------------------------------------
# IT & DevOps Hub: Tasks (SOP Runbook), Multi-Git Repos & Project Updates
# ---------------------------------------------------------------------------

def _resolve_dev_entity_id(conn: sqlite3.Connection, table: str, ref_or_id: str) -> str:
    clean = str(ref_or_id or "").strip().lstrip("#")
    if not clean:
        return ""
    row = conn.execute(
        f"SELECT id FROM {table} WHERE id=? OR UPPER(ref_code)=?",
        (clean, clean.upper()),
    ).fetchone()
    return str(row["id"]) if row else clean


def _infer_repo_project_group(name: str, full_name: str = "", description: str = "", fallback: str = "Chung") -> str:
    blob = f"{name} {full_name} {description}".lower()
    if any(k in blob for k in ("content-hub", "content_hub", "content-graph", "khaihoan-content")):
        return "Content Hub"
    if any(k in blob for k in ("pharmapos", "skincare-pos", "spapos", "khaihoanpos", "pos", "parking")):
        return "POS & Cửa Hàng"
    if any(k in blob for k in ("webkhaihoan", "wordpress", "woocommerce", "derma.com", "pharma.com")):
        return "Web Derma/Pharma"
    if any(k in blob for k in ("shopee", "return-watcher", "thuocsi", "keyword")):
        return "Shopee & E-com"
    if any(k in blob for k in ("facebook-ads", "meta-ads", "ads-campaign", "ads")):
        return "Ads & Marketing"
    if any(k in blob for k in ("zalo", "n8n", "automation", "omnilogin", "auto-hub")):
        return "Zalo & Automation"
    if any(k in blob for k in ("eagle", "gphotos", "vietdub", "capcut", "vox-ai", "vision")):
        return "AI & Media Studio"
    if any(k in blob for k in ("proxy", "3proxy", "rustdesk", "infra", "tunnel")):
        return "Hạ Tầng & Proxy"
    return fallback or "Chung"


def _hydrate_dev_task(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    raw_cl = d.pop("checklist_json", "[]") or "[]"
    try:
        d["checklist"] = json.loads(raw_cl) if isinstance(raw_cl, str) else []
    except Exception:
        d["checklist"] = []
    raw_rel = d.pop("related_repos_json", "[]") or "[]"
    try:
        d["related_repos"] = json.loads(raw_rel) if isinstance(raw_rel, str) else []
    except Exception:
        d["related_repos"] = []
    d.setdefault("ref_code", "")
    d.setdefault("repo_id", "")
    d.setdefault("branch_name", "")
    d.setdefault("env_commands", "")
    d.setdefault("target_env", "")
    d.setdefault("started_at", "")
    d.setdefault("completed_at", "")
    d.setdefault("result_summary", "")
    return d


def list_dev_tasks(
    status: str = "",
    module: str = "",
    task_type: str = "",
    repo_id: str = "",
    assignee_id: str = "",
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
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
    if assignee_id:
        clauses.append("assignee_id = ?")
        params.append(assignee_id)
    with get_db(db_path) as db:
        if repo_id:
            eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id)
            clauses.append("(repo_id = ? OR related_repos_json LIKE ?)")
            params.extend([eff_rid, f'%"{eff_rid}"%'])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = db.execute(
            f"""
            SELECT * FROM dev_tasks {where}
            ORDER BY
                CASE status WHEN 'in_progress' THEN 0 WHEN 'testing' THEN 1 WHEN 'backlog' THEN 2 ELSE 3 END,
                CASE priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                updated_at DESC
            """,
            params,
        ).fetchall()
    return [_hydrate_dev_task(r) for r in rows]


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
    repo_id: str = "",
    related_repos: list[str] | None = None,
    branch_name: str = "",
    target_env: str = "",
    checklist: list[dict[str, Any]] | None = None,
    env_commands: str = "",
    result_summary: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    t_title = title.strip() or "Task kỹ thuật mới"
    _assert_not_corrupted_utf8(t_title, description, test_notes, result_summary)
    if status not in VALID_DEV_STATUSES:
        raise ValueError(f"Trạng thái Dev '{status}' không hợp lệ.")
    if task_type not in VALID_DEV_TYPES:
        task_type = "feature"
    if priority not in VALID_DEV_PRIORITIES:
        priority = "medium"

    cl_json = json.dumps(checklist if isinstance(checklist, list) else [], ensure_ascii=False)
    now = _now()
    with get_db(db_path) as db:
        eff_tid = _resolve_dev_entity_id(db, "dev_tasks", task_id) if task_id else ""
        existing = db.execute("SELECT * FROM dev_tasks WHERE id=?", (eff_tid,)).fetchone() if eff_tid else None
        tid = existing["id"] if existing else (eff_tid or f"dev_{int(time.time() * 1000)}_{random.randint(100, 999)}")
        ref_code = (existing["ref_code"] if existing and existing["ref_code"] else "") or _next_seq_code(db, "dev_tasks", "IT", pad=3)

        eff_repo_id = _resolve_dev_entity_id(db, "dev_repos", repo_id) if repo_id else ""
        rel_ids = []
        if isinstance(related_repos, list):
            for rr in related_repos:
                resolved_rr = _resolve_dev_entity_id(db, "dev_repos", str(rr))
                if resolved_rr and resolved_rr != eff_repo_id and resolved_rr not in rel_ids:
                    rel_ids.append(resolved_rr)
        rel_json = json.dumps(rel_ids, ensure_ascii=False)

        eff_module = (module or "").strip()
        if (not eff_module or eff_module == "Content Hub") and eff_repo_id:
            rp_row = db.execute("SELECT project_group FROM dev_repos WHERE id=?", (eff_repo_id,)).fetchone()
            if rp_row and rp_row["project_group"] and not module.strip():
                eff_module = rp_row["project_group"]
        eff_module = eff_module or "Content Hub"

        started_at = existing["started_at"] if existing else ""
        completed_at = existing["completed_at"] if existing else ""
        if status in ("in_progress", "testing", "done") and not started_at:
            started_at = now
        if status == "done" and not completed_at:
            completed_at = now
        elif status != "done":
            completed_at = ""

        db.execute(
            """
            INSERT INTO dev_tasks(
                id, ref_code, title, module, task_type, priority, status, assignee_id, due_date,
                git_link, description, test_notes, created_by, repo_id, related_repos_json,
                branch_name, target_env, checklist_json, env_commands, result_summary,
                started_at, completed_at, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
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
                repo_id=excluded.repo_id,
                related_repos_json=excluded.related_repos_json,
                branch_name=excluded.branch_name,
                target_env=excluded.target_env,
                checklist_json=excluded.checklist_json,
                env_commands=excluded.env_commands,
                result_summary=excluded.result_summary,
                started_at=excluded.started_at,
                completed_at=excluded.completed_at,
                updated_at=excluded.updated_at
            """,
            (
                tid,
                ref_code,
                t_title,
                eff_module,
                task_type,
                priority,
                status,
                assignee_id,
                due_date,
                git_link.strip(),
                description,
                test_notes,
                created_by,
                eff_repo_id,
                rel_json,
                branch_name.strip(),
                target_env.strip(),
                cl_json,
                env_commands,
                result_summary,
                started_at,
                completed_at,
                now,
            ),
        )
        row = db.execute("SELECT * FROM dev_tasks WHERE id=?", (tid,)).fetchone()
    return _hydrate_dev_task(row)


def update_dev_task(task_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    allowed = {
        "title", "module", "task_type", "priority", "status", "assignee_id", "due_date",
        "git_link", "description", "test_notes", "repo_id", "branch_name", "env_commands",
        "target_env", "result_summary",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    _assert_not_corrupted_utf8(
        updates.get("title"),
        updates.get("description"),
        updates.get("test_notes"),
        updates.get("result_summary"),
    )
    now = _now()
    with get_db(db_path) as db:
        eff_tid = _resolve_dev_entity_id(db, "dev_tasks", task_id)
        existing = db.execute("SELECT * FROM dev_tasks WHERE id=?", (eff_tid,)).fetchone()
        if not existing:
            raise KeyError(f"Không tìm thấy dev task '{task_id}'")

        if "repo_id" in updates and updates["repo_id"]:
            updates["repo_id"] = _resolve_dev_entity_id(db, "dev_repos", str(updates["repo_id"]))
        if "related_repos" in fields and isinstance(fields["related_repos"], list):
            rel_ids = [_resolve_dev_entity_id(db, "dev_repos", str(x)) for x in fields["related_repos"] if str(x).strip()]
            updates["related_repos_json"] = json.dumps(rel_ids, ensure_ascii=False)
        if "checklist" in fields and isinstance(fields["checklist"], list):
            updates["checklist_json"] = json.dumps(fields["checklist"], ensure_ascii=False)
        elif "toggle_check_index" in fields:
            idx = int(fields["toggle_check_index"])
            try:
                cur_cl = json.loads(existing["checklist_json"] or "[]")
            except Exception:
                cur_cl = []
            if 0 <= idx < len(cur_cl) and isinstance(cur_cl[idx], dict):
                cur_cl[idx]["done"] = not bool(cur_cl[idx].get("done"))
                updates["checklist_json"] = json.dumps(cur_cl, ensure_ascii=False)
                if cur_cl[idx]["done"] and existing["status"] == "backlog" and "status" not in updates:
                    updates["status"] = "in_progress"

        if "status" in updates:
            st = updates["status"]
            if st not in VALID_DEV_STATUSES:
                raise ValueError(f"Trạng thái Dev '{st}' không hợp lệ.")
            if st in ("in_progress", "testing", "done") and not (existing["started_at"] or ""):
                updates["started_at"] = now
            if st == "done":
                updates["completed_at"] = now
            else:
                updates["completed_at"] = ""

        if not updates:
            raise ValueError("Không có trường nào hợp lệ để cập nhật.")
        updates["updated_at"] = now
        sets = ", ".join(f"{k}=?" for k in updates)
        db.execute(f"UPDATE dev_tasks SET {sets} WHERE id=?", [*updates.values(), eff_tid])
        row = db.execute("SELECT * FROM dev_tasks WHERE id=?", (eff_tid,)).fetchone()
    return _hydrate_dev_task(row)


def delete_dev_task(task_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        eff_tid = _resolve_dev_entity_id(db, "dev_tasks", task_id)
        cur = db.execute("DELETE FROM dev_tasks WHERE id=?", (eff_tid,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy dev task '{task_id}'")
    return {"deleted": eff_tid}


# ---------------------------------------------------------------------------
# Git Connections & Multi-Provider Scattered Repositories
# ---------------------------------------------------------------------------

def _hydrate_dev_repo(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["linked_repos"] = json.loads(d.pop("linked_repos_json", "[]") or "[]")
    except Exception:
        d["linked_repos"] = []
    d["is_private"] = bool(d.get("is_private", 0))
    d.setdefault("ref_code", "")
    d.setdefault("provider", "github")
    d.setdefault("account_label", "")
    d.setdefault("deploy_target", "")
    d.setdefault("server_path", "")
    d.setdefault("update_commands", "")
    d.setdefault("health_url", "")
    d.setdefault("health_status", "")
    d["health_latency_ms"] = int(d.get("health_latency_ms") or 0)
    d.setdefault("health_checked_at", "")
    d.setdefault("last_commit_sha", "")
    d.setdefault("last_commit_msg", "")
    d.setdefault("last_commit_author", "")
    d.setdefault("last_commit_at", "")
    d.setdefault("deployed_commit_sha", "")
    d.setdefault("last_deployed_at", "")
    d.setdefault("current_version", "")

    if not d["account_label"]:
        fn = str(d.get("full_name") or "")
        if "/" in fn:
            d["account_label"] = fn.split("/", 1)[0]
        elif d.get("html_url"):
            parsed_u = parse_git_remote_url(d["html_url"])
            d["account_label"] = parsed_u.get("owner") or parsed_u.get("host") or d["provider"]

    l_sha = str(d.get("last_commit_sha") or "").strip()[:7]
    dep_sha = str(d.get("deployed_commit_sha") or "").strip()[:7]
    if l_sha and dep_sha:
        d["needs_update"] = l_sha != dep_sha
    elif d.get("last_commit_at") and d.get("last_deployed_at"):
        d["needs_update"] = str(d["last_commit_at"]) > str(d["last_deployed_at"])
    elif l_sha and not dep_sha and (d.get("deploy_target") or d.get("deploy_url") or d.get("update_commands")):
        d["needs_update"] = True
    else:
        d["needs_update"] = False
    return d


def list_git_connections(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute(
            "SELECT id, label, provider, username_or_org, token, base_url, default_group, last_synced_at, repo_count, created_at FROM git_connections ORDER BY created_at DESC"
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        tok = d.pop("token", "") or ""
        d["has_token"] = bool(tok)
        d["token_preview"] = (tok[:6] + "..." + tok[-4:]) if len(tok) > 12 else ("***" if tok else "")
        d.setdefault("base_url", "")
        d.setdefault("default_group", "")
        out.append(d)
    return out


def upsert_git_connection(
    label: str,
    provider: str = "github",
    username_or_org: str = "",
    token: str = "",
    base_url: str = "",
    default_group: str = "",
    connection_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    prov = (provider or "github").strip().lower()
    if prov not in VALID_GIT_PROVIDERS:
        prov = "github"
    clean_label = (label or "").strip() or (username_or_org or prov.upper()).strip()
    cid = connection_id or f"git_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    with get_db(db_path) as db:
        if not connection_id and username_or_org.strip():
            ex = db.execute(
                "SELECT id FROM git_connections WHERE provider=? AND LOWER(username_or_org)=LOWER(?)",
                (prov, username_or_org.strip()),
            ).fetchone()
            if ex:
                cid = ex["id"]
        db.execute(
            """
            INSERT INTO git_connections(id, label, provider, username_or_org, token, base_url, default_group, last_synced_at, repo_count, created_at)
            VALUES(?,?,?,?,?,?,?,'',0,?)
            ON CONFLICT(id) DO UPDATE SET
                label=excluded.label,
                provider=excluded.provider,
                username_or_org=excluded.username_or_org,
                base_url=excluded.base_url,
                default_group=excluded.default_group,
                token=CASE WHEN excluded.token != '' THEN excluded.token ELSE git_connections.token END
            """,
            (cid, clean_label, prov, username_or_org.strip(), token.strip(), base_url.strip().rstrip("/"), default_group.strip(), _now()),
        )
    return next(c for c in list_git_connections(db_path) if c["id"] == cid)


def delete_git_connection(connection_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM git_connections WHERE id=?", (connection_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy nguồn Git '{connection_id}'")
    return {"deleted": connection_id}


def list_dev_repos(
    project_group: str = "",
    connection_id: str = "",
    needs_update_only: bool = False,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if project_group:
        clauses.append("project_group = ?")
        params.append(project_group)
    if connection_id:
        clauses.append("connection_id = ?")
        params.append(connection_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(
            f"SELECT * FROM dev_repos {where} ORDER BY project_group ASC, COALESCE(NULLIF(last_commit_at,''), pushed_at) DESC, name ASC",
            params,
        ).fetchall()
    items = [_hydrate_dev_repo(r) for r in rows]
    if needs_update_only:
        items = [x for x in items if x.get("needs_update")]
    return items


def upsert_dev_repo(
    name: str,
    full_name: str = "",
    project_group: str = "",
    html_url: str = "",
    clone_url: str = "",
    default_branch: str = "main",
    language: str = "",
    is_private: bool = False,
    description: str = "",
    deploy_url: str = "",
    deploy_target: str = "",
    server_path: str = "",
    update_commands: str = "",
    health_url: str = "",
    provider: str = "",
    account_label: str = "",
    current_version: str = "",
    deployed_commit_sha: str = "",
    last_deployed_at: str = "",
    linked_repos: list[str] | None = None,
    architecture_doc: str = "",
    connection_id: str = "",
    pushed_at: str = "",
    repo_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    parsed = parse_git_remote_url(html_url or clone_url)
    clean_name = (name or parsed.get("repo") or "").strip()
    if not clean_name:
        raise ValueError("Tên Repo không được để trống.")
    eff_full = (full_name or parsed.get("full_name") or clean_name).strip()
    eff_prov = (provider or parsed.get("provider") or "github").strip().lower()
    eff_acct = (account_label or parsed.get("owner") or "").strip()
    eff_html = (html_url or parsed.get("html_url") or "").strip()
    c_url = (clone_url or parsed.get("clone_url") or (f"{eff_html.rstrip('/')}.git" if eff_html.startswith("http") else "")).strip()
    eff_group = (project_group or "").strip() or _infer_repo_project_group(clean_name, eff_full, description, fallback="Chung")
    now = _now()

    with get_db(db_path) as db:
        eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id) if repo_id else ""
        existing = db.execute("SELECT * FROM dev_repos WHERE id=?", (eff_rid,)).fetchone() if eff_rid else None
        if not existing and eff_full and "/" in eff_full:
            existing = db.execute("SELECT * FROM dev_repos WHERE LOWER(full_name)=LOWER(?)", (eff_full,)).fetchone()
        if not existing and eff_html:
            existing = db.execute("SELECT * FROM dev_repos WHERE LOWER(html_url)=LOWER(?)", (eff_html.rstrip("/"),)).fetchone()

        rid = existing["id"] if existing else (eff_rid or f"repo_{int(time.time() * 1000)}_{random.randint(100, 999)}")
        ref_code = (existing["ref_code"] if existing and existing["ref_code"] else "") or _next_seq_code(db, "dev_repos", "RP", pad=2)

        if isinstance(linked_repos, list):
            resolved_links = []
            for lr in linked_repos:
                rl = _resolve_dev_entity_id(db, "dev_repos", str(lr))
                if rl and rl != rid and rl not in resolved_links:
                    resolved_links.append(rl)
            lr_json = json.dumps(resolved_links, ensure_ascii=False)
        else:
            lr_json = existing["linked_repos_json"] if existing else "[]"

        db.execute(
            """
            INSERT INTO dev_repos(
                id, ref_code, connection_id, provider, account_label, name, full_name, project_group,
                html_url, clone_url, default_branch, language, is_private, description,
                deploy_url, deploy_target, server_path, update_commands, health_url,
                current_version, deployed_commit_sha, last_deployed_at,
                linked_repos_json, architecture_doc, pushed_at, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                connection_id=CASE WHEN excluded.connection_id != '' THEN excluded.connection_id ELSE dev_repos.connection_id END,
                provider=CASE WHEN excluded.provider != '' THEN excluded.provider ELSE dev_repos.provider END,
                account_label=CASE WHEN excluded.account_label != '' THEN excluded.account_label ELSE dev_repos.account_label END,
                name=excluded.name,
                full_name=excluded.full_name,
                project_group=excluded.project_group,
                html_url=CASE WHEN excluded.html_url != '' THEN excluded.html_url ELSE dev_repos.html_url END,
                clone_url=CASE WHEN excluded.clone_url != '' THEN excluded.clone_url ELSE dev_repos.clone_url END,
                default_branch=excluded.default_branch,
                language=CASE WHEN excluded.language != '' THEN excluded.language ELSE dev_repos.language END,
                is_private=excluded.is_private,
                description=excluded.description,
                deploy_url=excluded.deploy_url,
                deploy_target=excluded.deploy_target,
                server_path=excluded.server_path,
                update_commands=excluded.update_commands,
                health_url=excluded.health_url,
                current_version=CASE WHEN excluded.current_version != '' THEN excluded.current_version ELSE dev_repos.current_version END,
                deployed_commit_sha=CASE WHEN excluded.deployed_commit_sha != '' THEN excluded.deployed_commit_sha ELSE dev_repos.deployed_commit_sha END,
                last_deployed_at=CASE WHEN excluded.last_deployed_at != '' THEN excluded.last_deployed_at ELSE dev_repos.last_deployed_at END,
                linked_repos_json=excluded.linked_repos_json,
                architecture_doc=excluded.architecture_doc,
                pushed_at=CASE WHEN excluded.pushed_at != '' THEN excluded.pushed_at ELSE dev_repos.pushed_at END,
                updated_at=excluded.updated_at
            """,
            (
                rid,
                ref_code,
                connection_id,
                eff_prov,
                eff_acct,
                clean_name,
                eff_full,
                eff_group,
                eff_html.rstrip("/") if eff_html else "",
                c_url,
                (default_branch or "main").strip(),
                language.strip(),
                1 if is_private else 0,
                description.strip(),
                deploy_url.strip(),
                deploy_target.strip(),
                server_path.strip(),
                update_commands.strip(),
                health_url.strip(),
                current_version.strip(),
                deployed_commit_sha.strip(),
                last_deployed_at.strip(),
                lr_json,
                architecture_doc,
                pushed_at,
                now,
            ),
        )
        row = db.execute("SELECT * FROM dev_repos WHERE id=?", (rid,)).fetchone()
    return _hydrate_dev_repo(row)


def delete_dev_repo(repo_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id)
        cur = db.execute("DELETE FROM dev_repos WHERE id=?", (eff_rid,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy Repo '{repo_id}'")
    return {"deleted": eff_rid}


def parse_git_remote_url(raw_url: str) -> dict[str, str]:
    u = str(raw_url or "").strip()
    if not u:
        return {}
    host = ""
    path = ""
    m_ssh = re.match(r"^git@([^:]+):(.+?)(?:\.git)?/?$", u)
    if m_ssh:
        host = m_ssh.group(1).lower()
        path = m_ssh.group(2).strip("/")
    elif "://" in u:
        pu = urllib.parse.urlparse(u)
        host = (pu.hostname or "").lower()
        path = re.sub(r"\.git$", "", (pu.path or "").strip("/"))
    elif re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", u):
        host = "github.com"
        path = re.sub(r"\.git$", "", u)
    if not host or not path:
        return {}
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return {"host": host, "repo": parts[0] if parts else ""}
    repo = parts[-1]
    owner = "/".join(parts[:-1])
    provider = "github" if "github" in host else ("gitlab" if "gitlab" in host else ("gitea" if "gitea" in host else "custom"))
    scheme_base = f"https://{host}"
    html_url = f"{scheme_base}/{owner}/{repo}"
    return {
        "provider": provider,
        "host": host,
        "base_url": scheme_base,
        "owner": owner,
        "repo": repo,
        "full_name": f"{owner}/{repo}",
        "html_url": html_url,
        "clone_url": f"{html_url}.git",
    }


def _http_json_get(url: str, headers: dict[str, str], timeout: float = 15.0) -> Any:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def sync_git_connection(connection_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        conn_row = db.execute("SELECT * FROM git_connections WHERE id=?", (connection_id,)).fetchone()
    if not conn_row:
        raise KeyError(f"Không tìm thấy nguồn Git '{connection_id}'")
    provider = (conn_row["provider"] or "github").strip().lower()
    token = (conn_row["token"] or "").strip()
    user_or_org = (conn_row["username_or_org"] or "").strip()
    base_url = (conn_row["base_url"] or "").strip().rstrip("/")
    default_group = (conn_row["default_group"] or "").strip()

    normalized_items: list[dict[str, Any]] = []
    if provider == "github":
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "KhaiHoan-ContentHub-DevOps"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        for page in range(1, 4):
            if token and not user_or_org:
                api_url = f"https://api.github.com/user/repos?per_page=100&page={page}&sort=updated&affiliation=owner,collaborator,organization_member"
            elif token and user_or_org:
                api_url = f"https://api.github.com/user/repos?per_page=100&page={page}&sort=updated&affiliation=owner,collaborator,organization_member"
            elif user_or_org:
                api_url = f"https://api.github.com/users/{urllib.parse.quote(user_or_org)}/repos?per_page=100&page={page}&sort=updated"
            else:
                raise ValueError("Cần nhập GitHub Token hoặc Username/Org để đồng bộ Repo.")
            try:
                batch = _http_json_get(api_url, headers, timeout=18.0)
            except urllib.error.HTTPError as he:
                if page == 1 and not token and he.code == 404 and user_or_org:
                    batch = _http_json_get(
                        f"https://api.github.com/orgs/{urllib.parse.quote(user_or_org)}/repos?per_page=100&page={page}&sort=updated",
                        headers,
                        timeout=18.0,
                    )
                else:
                    raise
            if not isinstance(batch, list) or not batch:
                break
            for it in batch:
                fn = str(it.get("full_name") or "")
                owner = ((it.get("owner") or {}).get("login") or (fn.split("/", 1)[0] if "/" in fn else user_or_org))
                if token and user_or_org and owner.lower() != user_or_org.lower():
                    continue
                normalized_items.append({
                    "ext_id": f"gh_{it.get('id') or fn.replace('/', '_')}",
                    "provider": "github",
                    "account_label": owner,
                    "name": it.get("name") or fn,
                    "full_name": fn or it.get("name") or "",
                    "html_url": it.get("html_url") or "",
                    "clone_url": it.get("clone_url") or "",
                    "default_branch": it.get("default_branch") or "main",
                    "language": it.get("language") or "",
                    "is_private": bool(it.get("private")),
                    "description": it.get("description") or "",
                    "homepage": it.get("homepage") or "",
                    "pushed_at": it.get("pushed_at") or "",
                })
            if len(batch) < 100:
                break
    elif provider == "gitlab":
        gl_base = base_url or "https://gitlab.com"
        headers = {"User-Agent": "KhaiHoan-ContentHub-DevOps"}
        if token:
            headers["PRIVATE-TOKEN"] = token
        if user_or_org and not token:
            api_url = f"{gl_base}/api/v4/users/{urllib.parse.quote(user_or_org)}/projects?per_page=100&order_by=last_activity_at"
        else:
            q_mem = "membership=true&" if token else ""
            q_search = f"search={urllib.parse.quote(user_or_org)}&" if user_or_org else ""
            api_url = f"{gl_base}/api/v4/projects?{q_mem}{q_search}per_page=100&order_by=last_activity_at"
        batch = _http_json_get(api_url, headers, timeout=18.0)
        for it in (batch if isinstance(batch, list) else []):
            fn = str(it.get("path_with_namespace") or it.get("name") or "")
            owner = (it.get("namespace") or {}).get("full_path") or (fn.split("/", 1)[0] if "/" in fn else user_or_org)
            normalized_items.append({
                "ext_id": f"gl_{it.get('id') or fn.replace('/', '_')}",
                "provider": "gitlab",
                "account_label": owner,
                "name": it.get("path") or it.get("name") or fn,
                "full_name": fn,
                "html_url": it.get("web_url") or "",
                "clone_url": it.get("http_url_to_repo") or "",
                "default_branch": it.get("default_branch") or "main",
                "language": "",
                "is_private": (it.get("visibility") != "public"),
                "description": it.get("description") or "",
                "homepage": "",
                "pushed_at": it.get("last_activity_at") or "",
            })
    elif provider == "gitea":
        if not base_url:
            raise ValueError("Nguồn Gitea cần nhập Base URL (vd: https://git.congty.vn).")
        headers = {"User-Agent": "KhaiHoan-ContentHub-DevOps"}
        if token:
            headers["Authorization"] = f"token {token}"
            api_url = f"{base_url}/api/v1/user/repos?limit=100"
        elif user_or_org:
            api_url = f"{base_url}/api/v1/users/{urllib.parse.quote(user_or_org)}/repos?limit=100"
        else:
            raise ValueError("Cần nhập Token hoặc Username cho Gitea.")
        batch = _http_json_get(api_url, headers, timeout=18.0)
        for it in (batch if isinstance(batch, list) else []):
            fn = str(it.get("full_name") or it.get("name") or "")
            owner = ((it.get("owner") or {}).get("login") or (fn.split("/", 1)[0] if "/" in fn else user_or_org))
            normalized_items.append({
                "ext_id": f"gt_{it.get('id') or fn.replace('/', '_')}",
                "provider": "gitea",
                "account_label": owner,
                "name": it.get("name") or fn,
                "full_name": fn,
                "html_url": it.get("html_url") or "",
                "clone_url": it.get("clone_url") or "",
                "default_branch": it.get("default_branch") or "main",
                "language": it.get("language") or "",
                "is_private": bool(it.get("private")),
                "description": it.get("description") or "",
                "homepage": it.get("website") or "",
                "pushed_at": it.get("updated_at") or "",
            })
    else:
        raise ValueError(f"Nguồn '{provider}' dùng chế độ thêm URL / Bulk Import.")

    synced = 0
    now = _now()
    synced_ids: list[str] = []
    with get_db(db_path) as db:
        for item in normalized_items:
            full_name = item["full_name"]
            if not full_name:
                continue
            existing = db.execute(
                "SELECT * FROM dev_repos WHERE id=? OR LOWER(full_name)=LOWER(?) OR (html_url != '' AND LOWER(html_url)=LOWER(?))",
                (item["ext_id"], full_name, item["html_url"].rstrip("/")),
            ).fetchone()
            rid = existing["id"] if existing else item["ext_id"]
            ref_code = (existing["ref_code"] if existing and existing["ref_code"] else "") or _next_seq_code(db, "dev_repos", "RP", pad=2)
            p_group = (
                existing["project_group"]
                if (existing and existing["project_group"] and existing["project_group"] not in ("Chung", "GitHub", conn_row["label"]))
                else (default_group or _infer_repo_project_group(item["name"], full_name, item["description"], fallback=conn_row["label"] or "Chung"))
            )
            deploy_u = (existing["deploy_url"] if existing and existing["deploy_url"] else "") or item["homepage"]
            db.execute(
                """
                INSERT INTO dev_repos(
                    id, ref_code, connection_id, provider, account_label, name, full_name, project_group,
                    html_url, clone_url, default_branch, language, is_private, description,
                    deploy_url, linked_repos_json, architecture_doc, pushed_at, updated_at
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    connection_id=excluded.connection_id,
                    provider=excluded.provider,
                    account_label=excluded.account_label,
                    name=excluded.name,
                    full_name=excluded.full_name,
                    project_group=excluded.project_group,
                    html_url=excluded.html_url,
                    clone_url=excluded.clone_url,
                    default_branch=excluded.default_branch,
                    language=CASE WHEN excluded.language != '' THEN excluded.language ELSE dev_repos.language END,
                    is_private=excluded.is_private,
                    description=CASE WHEN excluded.description != '' THEN excluded.description ELSE dev_repos.description END,
                    deploy_url=CASE WHEN dev_repos.deploy_url != '' THEN dev_repos.deploy_url ELSE excluded.deploy_url END,
                    pushed_at=CASE WHEN excluded.pushed_at != '' THEN excluded.pushed_at ELSE dev_repos.pushed_at END,
                    updated_at=excluded.updated_at
                """,
                (
                    rid,
                    ref_code,
                    connection_id,
                    item["provider"],
                    item["account_label"],
                    item["name"],
                    full_name,
                    p_group,
                    item["html_url"].rstrip("/"),
                    item["clone_url"],
                    item["default_branch"],
                    item["language"],
                    1 if item["is_private"] else 0,
                    item["description"],
                    deploy_u,
                    existing["linked_repos_json"] if existing else "[]",
                    existing["architecture_doc"] if existing else "",
                    item["pushed_at"],
                    now,
                ),
            )
            synced += 1
            synced_ids.append(rid)
        db.execute("UPDATE git_connections SET last_synced_at=?, repo_count=? WHERE id=?", (now, synced, connection_id))

    if synced_ids:
        try:
            refresh_dev_repos_git_commits(db_path=db_path)
        except Exception:
            pass
    return {"connection_id": connection_id, "synced": synced, "last_synced_at": now}


def _fetch_single_repo_latest_commit(repo_dict: dict[str, Any], token_by_conn: dict[str, tuple[str, str]], token_by_owner: dict[str, str]) -> dict[str, Any]:
    rid = repo_dict["id"]
    prov = (repo_dict.get("provider") or "github").lower()
    fn = (repo_dict.get("full_name") or "").strip()
    html_u = (repo_dict.get("html_url") or "").strip()
    parsed = parse_git_remote_url(html_u or repo_dict.get("clone_url") or fn)
    full_name = fn if "/" in fn else parsed.get("full_name", "")
    if not full_name or "/" not in full_name:
        return {"id": rid, "ok": False}

    conn_id = repo_dict.get("connection_id") or ""
    tok, base_u = token_by_conn.get(conn_id, ("", ""))
    owner_low = full_name.split("/", 1)[0].lower()
    if not tok and owner_low in token_by_owner:
        tok = token_by_owner[owner_low]
    branch = (repo_dict.get("default_branch") or "main").strip()

    try:
        if prov == "github" or "github.com" in (parsed.get("host") or ""):
            headers = {"Accept": "application/vnd.github+json", "User-Agent": "KhaiHoan-ContentHub-DevOps"}
            if tok:
                headers["Authorization"] = f"Bearer {tok}"
            url = f"https://api.github.com/repos/{full_name}/commits/{urllib.parse.quote(branch)}"
            data = _http_json_get(url, headers, timeout=8.0)
            sha = str(data.get("sha") or "")
            c_info = data.get("commit") or {}
            msg = str(c_info.get("message") or "").splitlines()[0][:180]
            author = str((c_info.get("author") or {}).get("name") or ((data.get("author") or {}).get("login") or ""))
            c_date = str((c_info.get("committer") or {}).get("date") or (c_info.get("author") or {}).get("date") or "")
            return {"id": rid, "ok": True, "sha": sha, "msg": msg, "author": author, "date": c_date}
        if prov == "gitlab":
            gl_base = base_u or parsed.get("base_url") or "https://gitlab.com"
            headers = {"User-Agent": "KhaiHoan-ContentHub-DevOps"}
            if tok:
                headers["PRIVATE-TOKEN"] = tok
            enc_proj = urllib.parse.quote(full_name, safe="")
            url = f"{gl_base}/api/v4/projects/{enc_proj}/repository/commits/{urllib.parse.quote(branch)}"
            data = _http_json_get(url, headers, timeout=8.0)
            return {
                "id": rid,
                "ok": True,
                "sha": str(data.get("id") or ""),
                "msg": str(data.get("title") or data.get("message") or "").splitlines()[0][:180],
                "author": str(data.get("author_name") or ""),
                "date": str(data.get("committed_date") or ""),
            }
    except Exception as exc:
        return {"id": rid, "ok": False, "error": str(exc)}
    return {"id": rid, "ok": False}


def refresh_dev_repos_git_commits(repo_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    import concurrent.futures

    with get_db(db_path) as db:
        conns = db.execute("SELECT id, username_or_org, token, base_url FROM git_connections").fetchall()
        token_by_conn = {r["id"]: ((r["token"] or "").strip(), (r["base_url"] or "").strip()) for r in conns}
        token_by_owner = {
            (r["username_or_org"] or "").strip().lower(): (r["token"] or "").strip()
            for r in conns
            if (r["username_or_org"] or "").strip() and (r["token"] or "").strip()
        }
        if repo_id:
            eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id)
            rows = db.execute("SELECT * FROM dev_repos WHERE id=?", (eff_rid,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM dev_repos").fetchall()

    targets = [dict(r) for r in rows]
    if not targets:
        return {"checked": 0, "updated": 0}

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
        futs = [pool.submit(_fetch_single_repo_latest_commit, t, token_by_conn, token_by_owner) for t in targets]
        for f in concurrent.futures.as_completed(futs):
            try:
                results.append(f.result())
            except Exception:
                pass

    updated = 0
    now = _now()
    with get_db(db_path) as db:
        for res in results:
            if not res.get("ok") or not res.get("sha"):
                continue
            db.execute(
                """
                UPDATE dev_repos
                SET last_commit_sha=?, last_commit_msg=?, last_commit_author=?,
                    last_commit_at=CASE WHEN ? != '' THEN ? ELSE last_commit_at END,
                    pushed_at=CASE WHEN ? != '' THEN ? ELSE pushed_at END,
                    updated_at=?
                WHERE id=?
                """,
                (
                    res["sha"],
                    res["msg"],
                    res["author"],
                    res["date"],
                    res["date"],
                    res["date"],
                    res["date"],
                    now,
                    res["id"],
                ),
            )
            updated += 1
    return {"checked": len(targets), "updated": updated, "checked_at": now}


def _probe_single_repo_health(repo_dict: dict[str, Any]) -> dict[str, Any]:
    rid = repo_dict["id"]
    target_url = (repo_dict.get("health_url") or "").strip()
    if not target_url:
        dep_u = (repo_dict.get("deploy_url") or "").strip()
        if dep_u.startswith("http://") or dep_u.startswith("https://"):
            target_url = dep_u
    if not target_url or not (target_url.startswith("http://") or target_url.startswith("https://")):
        return {"id": rid, "skipped": True}

    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(
            target_url,
            headers={"User-Agent": "KhaiHoan-IT-HealthProbe/1.0", "Accept": "*/*"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            ms = max(1, int((time.perf_counter() - t0) * 1000))
            st = "online" if 200 <= code < 400 else "degraded"
            return {"id": rid, "status": st, "latency_ms": ms, "code": code}
    except urllib.error.HTTPError as he:
        ms = max(1, int((time.perf_counter() - t0) * 1000))
        st = "degraded" if he.code in (401, 403, 405) else "offline"
        return {"id": rid, "status": st, "latency_ms": ms, "code": he.code}
    except Exception:
        ms = max(1, int((time.perf_counter() - t0) * 1000))
        return {"id": rid, "status": "offline", "latency_ms": ms, "code": 0}


def probe_dev_repos_health(repo_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    import concurrent.futures

    with get_db(db_path) as db:
        if repo_id:
            eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id)
            rows = db.execute("SELECT * FROM dev_repos WHERE id=?", (eff_rid,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM dev_repos").fetchall()

    targets = [dict(r) for r in rows]
    probe_targets = [t for t in targets if (t.get("health_url") or "").startswith("http") or (t.get("deploy_url") or "").startswith("http")]
    if not probe_targets:
        return {"probed": 0, "online": 0, "offline": 0}

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(probe_targets))) as pool:
        futs = [pool.submit(_probe_single_repo_health, t) for t in probe_targets]
        for f in concurrent.futures.as_completed(futs):
            try:
                r = f.result()
                if not r.get("skipped"):
                    results.append(r)
            except Exception:
                pass

    now = _now()
    online_cnt = 0
    offline_cnt = 0
    with get_db(db_path) as db:
        for res in results:
            if res["status"] == "online":
                online_cnt += 1
            elif res["status"] == "offline":
                offline_cnt += 1
            db.execute(
                "UPDATE dev_repos SET health_status=?, health_latency_ms=?, health_checked_at=? WHERE id=?",
                (res["status"], int(res.get("latency_ms") or 0), now, res["id"]),
            )
    return {"probed": len(results), "online": online_cnt, "offline": offline_cnt, "checked_at": now}


def bulk_import_git_urls(
    raw_urls_or_lines: str | list[str],
    project_group: str = "",
    deploy_target: str = "",
    sync_commits: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    if isinstance(raw_urls_or_lines, str):
        lines = [x.strip() for x in re.split(r"[\r\n,;]+", raw_urls_or_lines) if x.strip()]
    else:
        lines = [str(x).strip() for x in (raw_urls_or_lines or []) if str(x).strip()]
    imported: list[dict[str, Any]] = []
    skipped: list[str] = []
    for raw in lines:
        parsed = parse_git_remote_url(raw)
        if not parsed.get("repo"):
            skipped.append(raw)
            continue
        rp = upsert_dev_repo(
            name=parsed["repo"],
            full_name=parsed.get("full_name", parsed["repo"]),
            project_group=project_group,
            html_url=parsed.get("html_url", ""),
            clone_url=parsed.get("clone_url", ""),
            provider=parsed.get("provider", "github"),
            account_label=parsed.get("owner", ""),
            deploy_target=deploy_target,
            db_path=db_path,
        )
        imported.append(rp)
    commit_res = refresh_dev_repos_git_commits(db_path=db_path) if (sync_commits and imported) else {}
    return {"imported_count": len(imported), "skipped": skipped, "repos": imported, "commits": commit_res}


def seed_khaihoan_ecosystem_repos(sync_live: bool = True, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Idempotently register Khải Hoàn's scattered Git accounts & core project repositories with real server paths & update runbooks."""
    conn_main = upsert_git_connection(
        label="GitHub Khải Hoàn (khaihoansk86-debug)",
        provider="github",
        username_or_org="khaihoansk86-debug",
        db_path=db_path,
    )
    conn_dev = upsert_git_connection(
        label="GitHub Dev & AI (khanhle0294)",
        provider="github",
        username_or_org="khanhle0294",
        db_path=db_path,
    )

    curated = [
        {
            "name": "khaihoan-content-hub",
            "full_name": "khaihoansk86-debug/khaihoan-content-hub",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "Content Hub",
            "html_url": "https://github.com/khaihoansk86-debug/khaihoan-content-hub",
            "language": "Python / Vanilla JS",
            "deploy_url": "https://hub.khaihoanderma.com",
            "health_url": "https://hub.khaihoanderma.com/health",
            "deploy_target": "Xeon Docker (:8896 + Cloudflared + Sandbox :6080)",
            "server_path": r"C:\khaihoan-content-hub",
            "current_version": "v17.0",
            "description": "Trung tâm điều hành Content, IT, Operation, Shopee Hub & 64 MCP Tools (LAN 192.168.1.140:8896).",
            "update_commands": "ssh xeon \"cd C:\\khaihoan-content-hub && git pull origin main && docker compose restart content-hub\"",
            "architecture_doc": "Containers: khaihoan-content-hub (:8896), khaihoan-cloudflared (hub.khaihoanderma.com), khaihoan-chrome-sandbox (:6080).\nDB: /app/data/content_hub.sqlite (WAL). Mount live code hub.py, mcp_server.py, static/.",
        },
        {
            "name": "gphotos-eagle-ai",
            "full_name": "khaihoansk86-debug/gphotos-eagle-ai",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "AI & Media Studio",
            "html_url": "https://github.com/khaihoansk86-debug/gphotos-eagle-ai",
            "language": "Python",
            "deploy_url": "http://127.0.0.1:8898/mcp",
            "deploy_target": "Mac Mini / Workstation (:8898 + Eagle :41595)",
            "server_path": r"C:\Users\Admin\Documents\antigravity\amazing-curie\gphotos_eagle_ai",
            "description": "MCP Vision + Eagle DAM Classifier, Filmstrip Scrubbing & MacInverter cung cấp ảnh thật cho Content Hub.",
            "update_commands": "cd gphotos_eagle_ai && git pull origin main",
            "architecture_doc": "Kết nối trực tiếp Eagle Desktop API (:41595) và đồng bộ 2 làn (suggest/commit) lên Xeon Content Hub qua mac_inverter.py.",
        },
        {
            "name": "Khaihoanpharmapos",
            "full_name": "khaihoansk86-debug/Khaihoanpharmapos",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "POS & Cửa Hàng",
            "html_url": "https://github.com/khaihoansk86-debug/Khaihoanpharmapos",
            "language": "TypeScript",
            "deploy_target": "Xeon Supabase (:8000 / Postgres :5432)",
            "server_path": r"Xeon: C:\KhaiHoan\app_extracted · Dev: D:\KhaiHoanPOS\pos",
            "description": "Hệ thống POS Nhà thuốc Khải Hoàn (Bán hàng tại quầy, Tồn kho lô/date, Hóa đơn, Khách hàng).",
            "update_commands": "cd D:\\KhaiHoanPOS\\pos && git pull origin main && npm install && npm run build",
            "architecture_doc": "Backend Supabase self-hosted trên Xeon (supabase-db :5432, supabase-pooler :6543, supabase-envoy :8000). Liên thông Zalo Bot CSKH.",
        },
        {
            "name": "khaihoan-skincare-pos",
            "full_name": "khaihoansk86-debug/khaihoan-skincare-pos",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "POS & Cửa Hàng",
            "html_url": "https://github.com/khaihoansk86-debug/khaihoan-skincare-pos",
            "is_private": True,
            "language": "TypeScript",
            "deploy_target": "Xeon Supabase SpaPOS (:8010 / Postgres :5433)",
            "server_path": r"Xeon: C:\KhaiHoanSpaPOS · Dev: D:\KhaiHoanSpaPOS",
            "description": "POS & Hồ sơ liệu trình điều trị da Khải Hoàn Skincare & Spa Clinic.",
            "update_commands": "cd D:\\KhaiHoanSpaPOS && git pull origin main && npm install && npm run build",
            "architecture_doc": "Chạy cụm container spapos-* độc lập trên Xeon (spapos-db :5433, spapos-pooler :6544, spapos-envoy :8010).",
        },
        {
            "name": "Khai-hoan-smart-parking",
            "full_name": "khaihoansk86-debug/Khai-hoan-smart-parking",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "POS & Cửa Hàng",
            "html_url": "https://github.com/khaihoansk86-debug/Khai-hoan-smart-parking",
            "language": "Python / Web",
            "deploy_target": "Máy quầy cửa hàng Khải Hoàn",
            "server_path": r"Dev: D:\Khai-hoan-smart-parking",
            "description": "Ứng dụng quản lý bãi xe thông minh & nhận diện khách tại cửa hàng Khải Hoàn.",
            "update_commands": "cd D:\\Khai-hoan-smart-parking && git pull origin main",
        },
        {
            "name": "Khaihoan-zalo-bot",
            "full_name": "khaihoansk86-debug/Khaihoan-zalo-bot",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "Zalo & Automation",
            "html_url": "https://github.com/khaihoansk86-debug/Khaihoan-zalo-bot",
            "is_private": True,
            "language": "TypeScript / Node.js",
            "deploy_target": "Xeon Zalo Gateway (:3000) + n8n (:5678)",
            "server_path": r"Xeon: C:\Project Anti\zalo pos spa · Dev: D:\KhaiHoanPOS\zalo-bot",
            "description": "Zalo Gateway gửi tin nhắn CSKH, chiến dịch khuyến mãi chia đợt 30p/đợt chống spam & thông báo nội bộ từ Hub.",
            "update_commands": "cd D:\\KhaiHoanPOS\\zalo-bot && git pull origin main && pm2 restart zalo-bot",
            "architecture_doc": "Nhận webhook POST /api/send-message từ Content Hub (zalo_notify.py) và lưu tiến độ chiến dịch vào DB POS.",
        },
        {
            "name": "Facebook-ads-campaign",
            "full_name": "khaihoansk86-debug/Facebook-ads-campaign",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "Ads & Marketing",
            "html_url": "https://github.com/khaihoansk86-debug/Facebook-ads-campaign",
            "language": "Python / JS",
            "deploy_url": "https://hub.khaihoanderma.com/ext-tool/ads/",
            "health_url": "http://192.168.1.140:8897/",
            "deploy_target": "Xeon Ads Cockpit (:8897, nhúng qua Hub /ext-tool/ads)",
            "server_path": r"Xeon: C:\code facebook ads khaihoan · Dev: D:\code facebook ads khaihoan",
            "description": "Cockpit quản trị & vòng lặp tự học tối ưu Meta Ads v25.0 24/24 cho hệ thống Fanpage Khải Hoàn.",
            "update_commands": "ssh xeon \"Set-Location 'C:\\code facebook ads khaihoan'; git pull origin main\"",
            "architecture_doc": "Chạy trực tiếp trên Xeon :8897, nhúng vào tab Operation -> Ads Facebook của Content Hub và giám sát SLA Inbox.",
        },
        {
            "name": "webkhaihoanderma",
            "full_name": "khaihoansk86-debug/webkhaihoanderma",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "Web Derma/Pharma",
            "html_url": "https://github.com/khaihoansk86-debug/webkhaihoanderma",
            "language": "PHP / WordPress",
            "deploy_url": "https://khaihoanderma.com",
            "health_url": "https://khaihoanderma.com/wp-json/wc/store/v1/products?per_page=1",
            "deploy_target": "Production Web Hosting (WooCommerce)",
            "description": "Website thương mại điện tử Khải Hoàn Derma — đồng bộ sản phẩm WD-* realtime 5 phút về Hub.",
            "update_commands": "Kiểm tra WooCommerce Webhook -> https://hub.khaihoanderma.com/api/webhooks/woocommerce?channel=web_derma",
            "architecture_doc": "Đồng bộ 2 chiều danh mục sản phẩm WD-* (Derma) & WP-* (khaihoanpharma.com) vào bảng ops_products của Hub.",
        },
        {
            "name": "shopee-return-watcher",
            "full_name": "khaihoansk86-debug/shopee-return-watcher",
            "connection_id": conn_main["id"],
            "account_label": "khaihoansk86-debug",
            "project_group": "Shopee & E-com",
            "html_url": "https://github.com/khaihoansk86-debug/shopee-return-watcher",
            "language": "Python / JS",
            "deploy_target": "Máy vận hành Shopee -> Xeon Shopee Hub",
            "server_path": r"D:\shopee-return-watcher",
            "description": "Theo dõi & đối soát đơn hoàn huỷ Shopee (dermaskin86, btderma.86, daily_house) đẩy về Shopee Hub.",
            "update_commands": "cd D:\\shopee-return-watcher && git pull origin main",
            "architecture_doc": "Đẩy dữ liệu hoàn huỷ & tồn kho vào shopee_hub.py (/api/shopee/returns/bulk, /api/shopee/inventory/bulk).",
        },
        {
            "name": "insight-shopee",
            "full_name": "khanhle0294/insight-shopee",
            "connection_id": conn_dev["id"],
            "account_label": "khanhle0294",
            "project_group": "Shopee & E-com",
            "html_url": "https://github.com/khanhle0294/insight-shopee",
            "is_private": True,
            "language": "Python / TypeScript",
            "deploy_target": "Local / MCP Keyword Hunter",
            "server_path": r"D:\insight shopee",
            "description": "Hệ thống đào từ khóa, phân tích review đối thủ Shopee & Thuocsi (MCP keyword-hunter).",
            "update_commands": "cd \"D:\\insight shopee\" && git pull origin main",
            "architecture_doc": "Kết nối MCP keyword-hunter và cung cấp Listing Pack / Insight cho Shopee Hub.",
        },
        {
            "name": "content-graph-ai",
            "full_name": "khanhle0294/content-graph-ai",
            "connection_id": conn_dev["id"],
            "account_label": "khanhle0294",
            "project_group": "AI & Media Studio",
            "html_url": "https://github.com/khanhle0294/content-graph-ai",
            "is_private": True,
            "language": "Python / TypeScript",
            "deploy_target": "Máy Dev & AI (192.168.1.58)",
            "server_path": r"Dev: D:\content-graph-ai",
            "description": "Đồ thị nội dung & nghiên cứu chiến lược AI đa kênh.",
            "update_commands": "cd D:\\content-graph-ai && git pull origin main",
        },
        {
            "name": "DannyStudio-CapCut-Pipeline",
            "full_name": "local-workstation/DannyStudio-CapCut-Pipeline",
            "provider": "custom",
            "account_label": "Local Workstation",
            "project_group": "AI & Media Studio",
            "language": "Python / FFmpeg / F5-TTS",
            "deploy_target": "Máy Dev & AI (192.168.1.58)",
            "server_path": r"Dev: C:\Users\Admin\Documents\antigravity\amazing-curie",
            "description": "Studio tự động dựng project CapCut, lồng tiếng AI (voice_library), mix nhạc & xuất clip Reels/TikTok.",
            "update_commands": "start_studio_windows.bat",
        },
        {
            "name": "Antigravity-Auto-Hub",
            "full_name": "datdtpl-maker/Antigravity-Auto-Hub",
            "provider": "github",
            "account_label": "datdtpl-maker",
            "project_group": "Zalo & Automation",
            "html_url": "https://github.com/datdtpl-maker/Antigravity-Auto-Hub",
            "language": "Python / JS",
            "deploy_target": "Máy Dev & AI (192.168.1.58)",
            "server_path": r"Dev: D:\Antigravity-Auto-Hub",
            "description": "Bộ điều phối tự động hóa tác vụ Agent & trình duyệt đa luồng.",
            "update_commands": "cd D:\\Antigravity-Auto-Hub && git pull origin main",
        },
        {
            "name": "rustdesk-server-xeon",
            "full_name": "xeon-infra/rustdesk-server",
            "provider": "custom",
            "account_label": "Xeon Docker",
            "project_group": "Hạ Tầng & Proxy",
            "language": "Docker / Go",
            "deploy_target": "Server Xeon (:21114–21119)",
            "server_path": r"Xeon: C:\rustdesk-server",
            "description": "Máy chủ điều khiển từ xa nội bộ RustDesk (hbbs, hbbr, rustdesk-api) cho toàn bộ dàn máy Khải Hoàn.",
            "update_commands": "ssh xeon \"Set-Location 'C:\\rustdesk-server'; docker compose pull; docker compose up -d\"",
        },
    ]

    seeded_by_name: dict[str, str] = {}
    for item in curated:
        rp = upsert_dev_repo(**item, db_path=db_path)
        seeded_by_name[item["name"]] = rp["id"]

    # Wire cross-repo architecture links
    links_map = {
        "khaihoan-content-hub": ["gphotos-eagle-ai", "Facebook-ads-campaign", "webkhaihoanderma", "shopee-return-watcher", "Khaihoan-zalo-bot"],
        "Khaihoanpharmapos": ["Khaihoan-zalo-bot", "khaihoan-skincare-pos"],
        "shopee-return-watcher": ["insight-shopee", "khaihoan-content-hub"],
    }
    with get_db(db_path) as db:
        for src_name, targets in links_map.items():
            src_id = seeded_by_name.get(src_name)
            if not src_id:
                continue
            row = db.execute("SELECT linked_repos_json FROM dev_repos WHERE id=?", (src_id,)).fetchone()
            try:
                cur_links = json.loads((row["linked_repos_json"] if row else "[]") or "[]")
            except Exception:
                cur_links = []
            for t_name in targets:
                tid = seeded_by_name.get(t_name)
                if tid and tid not in cur_links:
                    cur_links.append(tid)
            db.execute("UPDATE dev_repos SET linked_repos_json=? WHERE id=?", (json.dumps(cur_links), src_id))

    sync_results = []
    if sync_live:
        for cid in (conn_main["id"], conn_dev["id"]):
            try:
                sync_results.append(sync_git_connection(cid, db_path=db_path))
            except Exception as exc:
                sync_results.append({"connection_id": cid, "error": str(exc)})
        try:
            refresh_dev_repos_git_commits(db_path=db_path)
        except Exception:
            pass
        try:
            probe_dev_repos_health(db_path=db_path)
        except Exception:
            pass

    return {
        "ok": True,
        "seeded_curated": len(curated),
        "sync_results": sync_results,
        "total_repos": len(list_dev_repos(db_path=db_path)),
    }


# ---------------------------------------------------------------------------
# Project Update & Release Pipeline ("Công việc Update cho các Dự án")
# ---------------------------------------------------------------------------

def _default_update_steps() -> list[dict[str, Any]]:
    return [
        {"text": "Kiểm tra git status / backup dữ liệu & biến môi trường (.env)", "done": False},
        {"text": "Kéo code mới (git pull) & chạy cài đặt / DB migration nếu có", "done": False},
        {"text": "Build / khởi động lại dịch vụ trên Server đích", "done": False},
        {"text": "Ping Health URL & kiểm tra luồng chính trên Live", "done": False},
    ]


def _hydrate_project_update(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["steps"] = json.loads(d.pop("steps_json", "[]") or "[]")
    except Exception:
        d["steps"] = []
    try:
        d["linked_task_ids"] = json.loads(d.pop("linked_task_ids_json", "[]") or "[]")
    except Exception:
        d["linked_task_ids"] = []
    return d


def list_project_updates(
    repo_id: str = "",
    project_group: str = "",
    status: str = "",
    limit: int = 200,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if project_group:
        clauses.append("project_group = ?")
        params.append(project_group)
    if status:
        clauses.append("status = ?")
        params.append(status)
    with get_db(db_path) as db:
        if repo_id:
            eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id)
            clauses.append("repo_id = ?")
            params.append(eff_rid)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = db.execute(
            f"""
            SELECT * FROM dev_project_updates {where}
            ORDER BY
                CASE status WHEN 'deploying' THEN 0 WHEN 'verifying' THEN 1 WHEN 'planned' THEN 2 WHEN 'rolled_back' THEN 3 ELSE 4 END,
                updated_at DESC
            LIMIT ?
            """,
            [*params, max(1, min(int(limit or 200), 500))],
        ).fetchall()
    return [_hydrate_project_update(r) for r in rows]


def _sync_repo_after_deployed_update(conn: sqlite3.Connection, upd_row: sqlite3.Row, close_linked_tasks: bool = True) -> None:
    rid = (upd_row["repo_id"] or "").strip()
    now = upd_row["deployed_at"] or _now()
    if rid:
        rp = conn.execute("SELECT last_commit_sha FROM dev_repos WHERE id=?", (rid,)).fetchone()
        eff_sha = (upd_row["commit_sha"] or "").strip() or ((rp["last_commit_sha"] if rp else "") or "")
        ver = (upd_row["version_tag"] or "").strip()
        conn.execute(
            """
            UPDATE dev_repos
            SET deployed_commit_sha=CASE WHEN ? != '' THEN ? ELSE deployed_commit_sha END,
                current_version=CASE WHEN ? != '' THEN ? ELSE current_version END,
                last_deployed_at=?,
                updated_at=?
            WHERE id=?
            """,
            (eff_sha, eff_sha, ver, ver, now, now, rid),
        )
    if close_linked_tasks:
        try:
            tids = json.loads(upd_row["linked_task_ids_json"] or "[]")
        except Exception:
            tids = []
        for tid in tids:
            eff_tid = _resolve_dev_entity_id(conn, "dev_tasks", str(tid))
            if eff_tid:
                conn.execute(
                    "UPDATE dev_tasks SET status='done', completed_at=CASE WHEN completed_at='' THEN ? ELSE completed_at END, updated_at=? WHERE id=?",
                    (now, now, eff_tid),
                )


def upsert_project_update(
    title: str,
    repo_id: str = "",
    project_group: str = "",
    version_tag: str = "",
    commit_sha: str = "",
    branch_name: str = "",
    environment: str = "production",
    update_type: str = "release",
    status: str = "planned",
    changelog: str = "",
    run_commands: str = "",
    rollback_plan: str = "",
    steps: list[dict[str, Any]] | None = None,
    verify_url: str = "",
    assignee_id: str = "",
    deployed_by: str = "",
    scheduled_at: str = "",
    linked_task_ids: list[str] | None = None,
    created_by: str = "",
    update_id: str = "",
    close_linked_tasks: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_title = (title or "").strip() or "Đợt cập nhật dự án"
    _assert_not_corrupted_utf8(clean_title, changelog, rollback_plan)
    if status not in VALID_UPDATE_STATUSES:
        status = "planned"
    if update_type not in VALID_UPDATE_TYPES:
        update_type = "release"
    now = _now()

    with get_db(db_path) as db:
        eff_uid = _resolve_dev_entity_id(db, "dev_project_updates", update_id) if update_id else ""
        existing = db.execute("SELECT * FROM dev_project_updates WHERE id=?", (eff_uid,)).fetchone() if eff_uid else None
        uid = existing["id"] if existing else (eff_uid or f"upd_{int(time.time() * 1000)}_{random.randint(100, 999)}")
        ref_code = (existing["ref_code"] if existing and existing["ref_code"] else "") or _next_seq_code(db, "dev_project_updates", "UP", pad=3)

        eff_rid = _resolve_dev_entity_id(db, "dev_repos", repo_id) if repo_id else (existing["repo_id"] if existing else "")
        rp = db.execute("SELECT * FROM dev_repos WHERE id=?", (eff_rid,)).fetchone() if eff_rid else None

        eff_group = (project_group or "").strip() or ((rp["project_group"] if rp else "") or (existing["project_group"] if existing else "Chung"))
        eff_branch = (branch_name or "").strip() or ((rp["default_branch"] if rp else "") or "main")
        eff_sha = (commit_sha or "").strip() or ((rp["last_commit_sha"] if rp else "") or "")
        eff_cmds = (run_commands or "").strip() or ((rp["update_commands"] if rp and not existing else "") or "")
        eff_verify = (verify_url or "").strip() or ((rp["health_url"] or rp["deploy_url"]) if rp and not existing else "")

        if isinstance(steps, list):
            steps_list = steps
        elif existing:
            try:
                steps_list = json.loads(existing["steps_json"] or "[]")
            except Exception:
                steps_list = _default_update_steps()
        else:
            steps_list = _default_update_steps()
            if status == "deployed":
                steps_list = [{"text": s["text"], "done": True} for s in steps_list]

        resolved_tasks: list[str] = []
        if isinstance(linked_task_ids, list):
            for tid in linked_task_ids:
                rt = _resolve_dev_entity_id(db, "dev_tasks", str(tid))
                if rt and rt not in resolved_tasks:
                    resolved_tasks.append(rt)
        elif existing:
            try:
                resolved_tasks = json.loads(existing["linked_task_ids_json"] or "[]")
            except Exception:
                resolved_tasks = []

        deployed_at = existing["deployed_at"] if existing else ""
        eff_deployed_by = deployed_by or (existing["deployed_by"] if existing else "")
        if status == "deployed" and not deployed_at:
            deployed_at = now
            eff_deployed_by = eff_deployed_by or assignee_id or created_by

        db.execute(
            """
            INSERT INTO dev_project_updates(
                id, ref_code, repo_id, project_group, version_tag, commit_sha, branch_name,
                environment, update_type, status, title, changelog, run_commands, rollback_plan,
                steps_json, verify_url, verify_status, assignee_id, deployed_by,
                scheduled_at, deployed_at, linked_task_ids_json, created_by, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                repo_id=excluded.repo_id,
                project_group=excluded.project_group,
                version_tag=excluded.version_tag,
                commit_sha=excluded.commit_sha,
                branch_name=excluded.branch_name,
                environment=excluded.environment,
                update_type=excluded.update_type,
                status=excluded.status,
                title=excluded.title,
                changelog=excluded.changelog,
                run_commands=excluded.run_commands,
                rollback_plan=excluded.rollback_plan,
                steps_json=excluded.steps_json,
                verify_url=excluded.verify_url,
                assignee_id=excluded.assignee_id,
                deployed_by=excluded.deployed_by,
                scheduled_at=excluded.scheduled_at,
                deployed_at=excluded.deployed_at,
                linked_task_ids_json=excluded.linked_task_ids_json,
                updated_at=excluded.updated_at
            """,
            (
                uid,
                ref_code,
                eff_rid,
                eff_group,
                version_tag.strip(),
                eff_sha,
                eff_branch,
                (environment or "production").strip(),
                update_type,
                status,
                clean_title,
                changelog,
                eff_cmds,
                rollback_plan,
                json.dumps(steps_list, ensure_ascii=False),
                eff_verify,
                existing["verify_status"] if existing else "",
                assignee_id,
                eff_deployed_by,
                scheduled_at,
                deployed_at,
                json.dumps(resolved_tasks, ensure_ascii=False),
                created_by,
                now,
            ),
        )
        row = db.execute("SELECT * FROM dev_project_updates WHERE id=?", (uid,)).fetchone()
        if status == "deployed":
            _sync_repo_after_deployed_update(db, row, close_linked_tasks=close_linked_tasks)
            row = db.execute("SELECT * FROM dev_project_updates WHERE id=?", (uid,)).fetchone()
    return _hydrate_project_update(row)


def update_project_update(update_id: str, fields: dict[str, Any], actor_name: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    allowed = {
        "title", "repo_id", "project_group", "version_tag", "commit_sha", "branch_name",
        "environment", "update_type", "status", "changelog", "run_commands", "rollback_plan",
        "verify_url", "verify_status", "assignee_id", "deployed_by", "scheduled_at",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    now = _now()
    with get_db(db_path) as db:
        eff_uid = _resolve_dev_entity_id(db, "dev_project_updates", update_id)
        existing = db.execute("SELECT * FROM dev_project_updates WHERE id=?", (eff_uid,)).fetchone()
        if not existing:
            raise KeyError(f"Không tìm thấy đợt update '{update_id}'")

        if "repo_id" in updates and updates["repo_id"]:
            updates["repo_id"] = _resolve_dev_entity_id(db, "dev_repos", str(updates["repo_id"]))
        if "steps" in fields and isinstance(fields["steps"], list):
            updates["steps_json"] = json.dumps(fields["steps"], ensure_ascii=False)
        elif "toggle_step_index" in fields:
            idx = int(fields["toggle_step_index"])
            try:
                cur_st = json.loads(existing["steps_json"] or "[]")
            except Exception:
                cur_st = []
            if 0 <= idx < len(cur_st) and isinstance(cur_st[idx], dict):
                cur_st[idx]["done"] = not bool(cur_st[idx].get("done"))
                updates["steps_json"] = json.dumps(cur_st, ensure_ascii=False)
                if cur_st[idx]["done"] and existing["status"] == "planned" and "status" not in updates:
                    updates["status"] = "deploying"

        if "linked_task_ids" in fields and isinstance(fields["linked_task_ids"], list):
            tids = [_resolve_dev_entity_id(db, "dev_tasks", str(x)) for x in fields["linked_task_ids"] if str(x).strip()]
            updates["linked_task_ids_json"] = json.dumps(tids, ensure_ascii=False)

        if "status" in updates:
            st = updates["status"]
            if st not in VALID_UPDATE_STATUSES:
                raise ValueError(f"Trạng thái Update '{st}' không hợp lệ.")
            if st == "deployed":
                updates["deployed_at"] = now
                if actor_name and not updates.get("deployed_by"):
                    updates["deployed_by"] = actor_name
                if "steps_json" not in updates and fields.get("complete_all_steps", True):
                    try:
                        cur_st = json.loads(existing["steps_json"] or "[]")
                        if cur_st:
                            updates["steps_json"] = json.dumps([{**s, "done": True} for s in cur_st], ensure_ascii=False)
                    except Exception:
                        pass

        if not updates:
            raise ValueError("Không có trường nào hợp lệ để cập nhật.")
        updates["updated_at"] = now
        sets = ", ".join(f"{k}=?" for k in updates)
        db.execute(f"UPDATE dev_project_updates SET {sets} WHERE id=?", [*updates.values(), eff_uid])
        row = db.execute("SELECT * FROM dev_project_updates WHERE id=?", (eff_uid,)).fetchone()
        if row["status"] == "deployed":
            _sync_repo_after_deployed_update(db, row, close_linked_tasks=bool(fields.get("close_linked_tasks", True)))
            row = db.execute("SELECT * FROM dev_project_updates WHERE id=?", (eff_uid,)).fetchone()

    # Optional live health verification ping when marking verifying/deployed
    if fields.get("ping_verify") and (row["repo_id"] or row["verify_url"]):
        if row["repo_id"]:
            probe_dev_repos_health(repo_id=row["repo_id"], db_path=db_path)
    return _hydrate_project_update(row)


def delete_project_update(update_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        eff_uid = _resolve_dev_entity_id(db, "dev_project_updates", update_id)
        cur = db.execute("DELETE FROM dev_project_updates WHERE id=?", (eff_uid,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy đợt update '{update_id}'")
    return {"deleted": eff_uid}


# ---------------------------------------------------------------------------
# Project Summaries, Database Topology & Live Server Telemetry
# ---------------------------------------------------------------------------

_CURATED_DEV_PROJECTS: list[dict[str, Any]] = [
    {
        "id": "proj_content_hub",
        "project_group": "Content Hub",
        "display_title": "Hệ thống Content Hub, Inbox Đa Page & MCP Gateway",
        "summary": "Trung tâm vận hành chung toàn hệ thống: Lập kế hoạch & tự đăng bài FB/Threads/IG/TikTok, hộp thư Messenger & Comment AI Dược sĩ, Operation, Shopee Hub, Tab IT và 65+ MCP Tools cho Anti/GPT.",
        "data_flow": "Eagle Media (:8898) + Web WooCommerce (WD-*/WP-*) -> Content Hub (:8896 / hub.khaihoanderma.com) -> Meta Graph API + Chrome Sandbox (:6080) + Zalo Notify.",
        "primary_server": "Server Xeon (192.168.1.140:8896)",
        "sort_order": 1,
    },
    {
        "id": "proj_pos_store",
        "project_group": "POS & Cửa Hàng",
        "display_title": "Hệ thống POS Nhà Thuốc, POS Spa Clinic & Smart Parking",
        "summary": "Quản lý bán hàng tại quầy, tồn kho lô/hạn dùng cho Nhà thuốc Khải Hoàn; quản lý hồ sơ khách hàng, phác đồ soi da & liệu trình cho Khải Hoàn Skincare & Spa Clinic cùng bãi xe thông minh.",
        "data_flow": "App POS Quầy -> 2 cụm Supabase PostgreSQL 17 độc lập trên Xeon (:8000/:5432 cho Pharma & :8010/:5433 cho Spa) -> Zalo Bot CSKH & Khuyến mãi.",
        "primary_server": "Server Xeon (192.168.1.140 :8000 / :8010)",
        "sort_order": 2,
    },
    {
        "id": "proj_web_ecom",
        "project_group": "Web Derma/Pharma",
        "display_title": "Website Thương Mại Điện Tử Khải Hoàn Derma & Pharma",
        "summary": "2 website WordPress/WooCommerce chính thức (khaihoanderma.com & khaihoanpharma.com) trưng bày bảng giá, thành phần chuẩn y khoa và nhận đơn online.",
        "data_flow": "WooCommerce REST API + Realtime Webhook (5 phút/lần) -> Bảng ops_products trên Xeon Content Hub (mã WD-* và WP-*) để AI tra cứu & đẻ bài MXH.",
        "primary_server": "Cloud Web Hosting (khaihoanderma.com / khaihoanpharma.com)",
        "sort_order": 3,
    },
    {
        "id": "proj_shopee",
        "project_group": "Shopee & E-com",
        "display_title": "Hệ thống Vận hành 3 Shop Shopee & Đào Từ khóa / Review",
        "summary": "Quản lý sản phẩm gốc đổ ra 3 shop (dermaskin86, btderma.86, daily_house), đối soát đơn hoàn huỷ/tồn kho và phân tích từ khóa/review đối thủ Shopee & Thuocsi.",
        "data_flow": "Shopee Return Watcher + Keyword Hunter MCP -> Xeon Shopee Hub (/api/shopee/*) -> Tool Từ khóa & Listing Pack.",
        "primary_server": "Server Xeon (:8896) + Máy Dev (192.168.1.58)",
        "sort_order": 4,
    },
    {
        "id": "proj_ads",
        "project_group": "Ads & Marketing",
        "display_title": "Meta Ads Cockpit v25.0 & Quản Trị Chiến Dịch",
        "summary": "Đọc số liệu realtime, tự học tối ưu camp Meta Ads 24/24 (gộp T1+T2, khóa geo=0), nhận bài Handoff từ Content và cảnh báo vi phạm SLA trả lời Inbox.",
        "data_flow": "Meta Marketing API v25.0 <-> Xeon Ads Cockpit (:8897) <-> Nhúng trực tiếp trên Content Hub (/ext-tool/ads/).",
        "primary_server": "Server Xeon (192.168.1.140:8897)",
        "sort_order": 5,
    },
    {
        "id": "proj_zalo_auto",
        "project_group": "Zalo & Automation",
        "display_title": "Zalo Gateway CSKH, n8n Workflows & Browser Automation",
        "summary": "Điều phối tin nhắn Zalo chăm sóc khách sau mua, gửi ưu đãi chia đợt 30 phút chống khóa tài khoản, bắn thông báo giao việc cho nhân sự và chạy workflow n8n.",
        "data_flow": "POS DB + Content Hub (zalo_notify.py) + n8n (:5678) -> Zalo Gateway -> Zalo Khách hàng & Nhân viên.",
        "primary_server": "Server Xeon (:5678) + Máy Vận Hành Zalo",
        "sort_order": 6,
    },
    {
        "id": "proj_ai_media",
        "project_group": "AI & Media Studio",
        "display_title": "Kho Ảnh Thật Eagle DAM, Vision AI & Dựng Video CapCut",
        "summary": "Tự động phân loại ảnh/clip thật phòng khám vào Eagle DAM, lọc ảnh 5 sao bằng Vision AI, tẩy sạch 100% metadata C2PA/EXIF và dựng nháp video CapCut/Vietdub.",
        "data_flow": "Google Photos -> Eagle Desktop (:41595) + Vision MCP (:8898) -> MacInverter 2 làn (suggest/commit) -> Xeon Content Hub.",
        "primary_server": "Mac Mini Media + Máy Dev (192.168.1.58)",
        "sort_order": 7,
    },
    {
        "id": "proj_infra",
        "project_group": "Hạ Tầng & Proxy",
        "display_title": "Hạ Tầng Mạng, Proxy, FlareSolverr & Điều Khiển Từ Xa RustDesk",
        "summary": "Cung cấp mạng điều khiển từ xa RustDesk riêng cho dàn máy nội bộ, FlareSolverr vượt tường lửa khi cào dữ liệu và cụm 3proxy riêng cho các profile trình duyệt.",
        "data_flow": "RustDesk Clients toàn hệ thống <-> Xeon RustDesk Server (:21114–21119); Workers <-> FlareSolverr (:8191) & 3proxy.",
        "primary_server": "Server Xeon (192.168.1.140)",
        "sort_order": 8,
    },
]

_CURATED_DEV_DATABASES: list[dict[str, Any]] = [
    {
        "id": "db_content_hub_sqlite",
        "ref_code": "DB-01",
        "name": "Content Hub, Operation & Shopee DB",
        "engine": "SQLite 3 (WAL Mode)",
        "machine_name": "Server Xeon (192.168.1.140)",
        "host_ip": "192.168.1.140",
        "port": 8896,
        "storage_path": r"C:\khaihoan-content-hub\data\content_hub.sqlite (/app/data/content_hub.sqlite)",
        "admin_url": "https://hub.khaihoanderma.com/health",
        "project_group": "Content Hub",
        "linked_repo_names": ["khaihoan-content-hub", "shopee-return-watcher"],
        "probe_kind": "sqlite_local",
        "probe_target": "self",
        "notes": "Cơ sở dữ liệu trung tâm của Hub: bài đăng đa kênh, inbox, sản phẩm web WD/WP, đơn hoàn Shopee, phân quyền nhân sự & toàn bộ dữ liệu Tab IT.",
    },
    {
        "id": "db_pharma_pos_pg",
        "ref_code": "DB-02",
        "name": "Nhà Thuốc Khải Hoàn Pharma POS DB",
        "engine": "Supabase PostgreSQL 17.6",
        "machine_name": "Server Xeon (192.168.1.140)",
        "host_ip": "192.168.1.140",
        "port": 5432,
        "storage_path": "Docker: supabase-db (:5432) · Pooler (:6543) · API Envoy (:8000)",
        "admin_url": "http://192.168.1.140:8080",
        "project_group": "POS & Cửa Hàng",
        "linked_repo_names": ["Khaihoanpharmapos", "Khaihoan-zalo-bot"],
        "probe_kind": "tcp",
        "probe_target": "5432",
        "notes": "Lưu trữ toàn bộ danh mục thuốc, lô/hạn dùng, hóa đơn bán lẻ, tồn kho và lịch sử mua hàng Nhà thuốc Khải Hoàn.",
    },
    {
        "id": "db_spa_pos_pg",
        "ref_code": "DB-03",
        "name": "Khải Hoàn Skincare & Spa Clinic POS DB",
        "engine": "Supabase PostgreSQL 17.6",
        "machine_name": "Server Xeon (192.168.1.140)",
        "host_ip": "192.168.1.140",
        "port": 5433,
        "storage_path": "Docker: spapos-db (:5433) · Pooler (:6544) · API Envoy (:8010)",
        "admin_url": "http://192.168.1.140:8080",
        "project_group": "POS & Cửa Hàng",
        "linked_repo_names": ["khaihoan-skincare-pos", "Khaihoan-zalo-bot"],
        "probe_kind": "tcp",
        "probe_target": "5433",
        "notes": "Cụm Supabase tách biệt hoàn toàn cho mảng Spa Clinic: hồ sơ da liễu, thẻ liệu trình, lịch hẹn, hoa hồng kỹ thuật viên.",
    },
    {
        "id": "db_n8n_pg",
        "ref_code": "DB-04",
        "name": "n8n Workflow & Automation DB",
        "engine": "PostgreSQL 17 Alpine",
        "machine_name": "Server Xeon (192.168.1.140)",
        "host_ip": "192.168.1.140",
        "port": 5678,
        "storage_path": "Docker: n8n-postgres (:5432 internal) · n8n Service (:5678)",
        "admin_url": "http://192.168.1.140:5678",
        "project_group": "Zalo & Automation",
        "linked_repo_names": ["Khaihoan-zalo-bot"],
        "probe_kind": "tcp",
        "probe_target": "5678",
        "notes": "Lưu kịch bản workflow tự động hóa, lịch sử webhook và credentials của hệ thống n8n trên Xeon.",
    },
    {
        "id": "db_ads_cockpit",
        "ref_code": "DB-05",
        "name": "Meta Ads Cockpit Analytics DB",
        "engine": "SQLite / Local Analytics",
        "machine_name": "Server Xeon (192.168.1.140)",
        "host_ip": "192.168.1.140",
        "port": 8897,
        "storage_path": r"Xeon: C:\code facebook ads khaihoan (:8897)",
        "admin_url": "https://hub.khaihoanderma.com/ext-tool/ads/",
        "project_group": "Ads & Marketing",
        "linked_repo_names": ["Facebook-ads-campaign"],
        "probe_kind": "tcp",
        "probe_target": "8897",
        "notes": "Lưu snapshot chỉ số Meta Ads theo giờ, lịch sử quyết định tối ưu ngân sách và log vòng lặp tự học 24/24.",
    },
    {
        "id": "db_web_derma_mysql",
        "ref_code": "DB-06",
        "name": "Web Khải Hoàn Derma WooCommerce DB",
        "engine": "MySQL / MariaDB (WordPress)",
        "machine_name": "Cloud Web Hosting (khaihoanderma.com)",
        "host_ip": "khaihoanderma.com",
        "port": 443,
        "storage_path": "Cloud Hosting MySQL · Đồng bộ bảng ops_products (WD-*)",
        "admin_url": "https://khaihoanderma.com/wp-admin",
        "project_group": "Web Derma/Pharma",
        "linked_repo_names": ["webkhaihoanderma", "khaihoan-content-hub"],
        "probe_kind": "http",
        "probe_target": "https://khaihoanderma.com/wp-json/wc/store/v1/products?per_page=1",
        "notes": "Database sản phẩm & đơn hàng dược mỹ phẩm khaihoanderma.com; tự bắn webhook về Xeon khi sửa giá/tồn kho.",
    },
    {
        "id": "db_web_pharma_mysql",
        "ref_code": "DB-07",
        "name": "Web Khải Hoàn Pharma WooCommerce DB",
        "engine": "MySQL / MariaDB (WordPress)",
        "machine_name": "Cloud Web Hosting (khaihoanpharma.com)",
        "host_ip": "khaihoanpharma.com",
        "port": 443,
        "storage_path": "Cloud Hosting MySQL · Đồng bộ bảng ops_products (WP-*)",
        "admin_url": "https://khaihoanpharma.com/wp-admin",
        "project_group": "Web Derma/Pharma",
        "linked_repo_names": ["khaihoan-content-hub"],
        "probe_kind": "http",
        "probe_target": "https://khaihoanpharma.com",
        "notes": "Database danh mục sản phẩm nhà thuốc khaihoanpharma.com (mã WP-*).",
    },
    {
        "id": "db_eagle_vision",
        "ref_code": "DB-08",
        "name": "Eagle DAM & Vision Media Index DB",
        "engine": "Eagle Library + SQLite",
        "machine_name": "Mac Mini / Máy Media (:41595 · :8898)",
        "host_ip": "mac_inverter",
        "port": 41595,
        "storage_path": "Eagle .library + local_agent/eagle_media_index.db",
        "admin_url": "",
        "project_group": "AI & Media Studio",
        "linked_repo_names": ["gphotos-eagle-ai", "khaihoan-content-hub"],
        "probe_kind": "agent",
        "probe_target": "mac_inverter",
        "notes": "Kho lưu trữ ảnh/video gốc phòng khám & chỉ mục AI Vision + lịch sử 30 ngày chống đăng trùng ảnh.",
    },
    {
        "id": "db_keyword_vault",
        "ref_code": "DB-09",
        "name": "Keyword Hunter & Thuocsi Gold Vault DB",
        "engine": "SQLite / Postgres Gold Vault",
        "machine_name": "Máy Trạm Dev & AI (192.168.1.58)",
        "host_ip": "192.168.1.58",
        "port": 0,
        "storage_path": r"Dev: D:\insight shopee (MCP keyword-hunter)",
        "admin_url": "",
        "project_group": "Shopee & E-com",
        "linked_repo_names": ["insight-shopee"],
        "probe_kind": "workstation",
        "probe_target": "192.168.1.58",
        "notes": "Kho từ khóa ngách, dữ liệu cào sản phẩm Thuocsi và phân tích đánh giá 1–5 sao đối thủ Shopee.",
    },
]

_CURATED_DEV_SERVERS: list[dict[str, Any]] = [
    {
        "id": "srv_xeon_main",
        "name": "Server Xeon Production (Trung Tâm 24/7)",
        "role_summary": "Máy chủ vật lý chủ lực chạy 33 Docker Containers: Content Hub (:8896), 2 cụm Supabase POS (:8000 & :8010), Ads Cockpit (:8897), Chrome Sandbox (:6080), n8n (:5678), Adminer (:8080) & RustDesk (:21114).",
        "host_ip": "192.168.1.140",
        "os_platform": "Windows Server + Docker Engine (WSL2 Linux)",
        "location_kind": "on_prem",
        "services": [
            {"name": "Content Hub & 65 MCP", "port": 8896, "probe_kind": "tcp", "target": "8896", "url": "https://hub.khaihoanderma.com", "project_group": "Content Hub"},
            {"name": "Meta Ads Cockpit", "port": 8897, "probe_kind": "tcp", "target": "8897", "url": "https://hub.khaihoanderma.com/ext-tool/ads/", "project_group": "Ads & Marketing"},
            {"name": "Chrome Sandbox noVNC", "port": 6080, "probe_kind": "tcp", "target": "6080", "url": "http://192.168.1.140:6080", "project_group": "Content Hub"},
            {"name": "Pharma POS API (Envoy)", "port": 8000, "probe_kind": "tcp", "target": "8000", "url": "http://192.168.1.140:8000", "project_group": "POS & Cửa Hàng"},
            {"name": "Pharma Postgres 17", "port": 5432, "probe_kind": "tcp", "target": "5432", "url": "", "project_group": "POS & Cửa Hàng"},
            {"name": "SpaPOS API (Envoy)", "port": 8010, "probe_kind": "tcp", "target": "8010", "url": "http://192.168.1.140:8010", "project_group": "POS & Cửa Hàng"},
            {"name": "SpaPOS Postgres 17", "port": 5433, "probe_kind": "tcp", "target": "5433", "url": "", "project_group": "POS & Cửa Hàng"},
            {"name": "n8n Automation", "port": 5678, "probe_kind": "tcp", "target": "5678", "url": "http://192.168.1.140:5678", "project_group": "Zalo & Automation"},
            {"name": "Adminer DB Manager", "port": 8080, "probe_kind": "tcp", "target": "8080", "url": "http://192.168.1.140:8080", "project_group": "POS & Cửa Hàng"},
            {"name": "FlareSolverr", "port": 8191, "probe_kind": "tcp", "target": "8191", "url": "", "project_group": "Hạ Tầng & Proxy"},
            {"name": "RustDesk Remote API", "port": 21114, "probe_kind": "tcp", "target": "21114", "url": "", "project_group": "Hạ Tầng & Proxy"},
        ],
        "notes": "SSH: ssh xeon (Admin@192.168.1.140) · Thư mục chính: C:\\khaihoan-content-hub, C:\\KhaiHoanSpaPOS, C:\\KhaiHoan, C:\\code facebook ads khaihoan.",
    },
    {
        "id": "srv_cloud_web",
        "name": "Cloud Web Hosting & Cloudflare Edge",
        "role_summary": "Hạ tầng Web thương mại điện tử (khaihoanderma.com, khaihoanpharma.com) và Cloudflare Zero Trust Tunnel bảo vệ cổng HTTPS public.",
        "host_ip": "khaihoanderma.com",
        "os_platform": "Linux Web Hosting + Cloudflare CDN/Tunnel",
        "location_kind": "cloud",
        "services": [
            {"name": "Hub HTTPS Tunnel", "port": 443, "probe_kind": "http", "target": "https://hub.khaihoanderma.com/health", "url": "https://hub.khaihoanderma.com", "project_group": "Content Hub"},
            {"name": "Web Khải Hoàn Derma", "port": 443, "probe_kind": "http", "target": "https://khaihoanderma.com", "url": "https://khaihoanderma.com", "project_group": "Web Derma/Pharma"},
            {"name": "Web Khải Hoàn Pharma", "port": 443, "probe_kind": "http", "target": "https://khaihoanpharma.com", "url": "https://khaihoanpharma.com", "project_group": "Web Derma/Pharma"},
        ],
        "notes": "Đồng bộ tự động WooCommerce mỗi 5 phút + realtime webhook về Xeon.",
    },
    {
        "id": "srv_dev_workstation",
        "name": "Máy Trạm Dev & AI Studio (Admin PC)",
        "role_summary": "Máy lập trình trung tâm chạy Antigravity Agent, CodeGraph, DannyStudio CapCut Render, Keyword Hunter MCP và toàn bộ bản clone Git ở ổ C:/D:.",
        "host_ip": "192.168.1.58",
        "os_platform": "Windows 11 Workstation",
        "location_kind": "workstation",
        "services": [],
        "notes": "Chứa mã nguồn phát triển: D:\\KhaiHoanPOS, D:\\KhaiHoanSpaPOS, D:\\insight shopee, D:\\code facebook ads khaihoan, amazing-curie.",
    },
    {
        "id": "srv_media_fleet",
        "name": "Mac Mini Media & Đội Máy Chrome Nhân Sự",
        "role_summary": "Máy lưu kho ảnh gốc Eagle DAM (:41595), AI Vision (:8898), cầu nối MacInverter và dàn máy nhân viên gắn Chrome SidePanel Extension.",
        "host_ip": "LAN / Cloudflare SSE",
        "os_platform": "macOS + Windows Chrome Fleet",
        "location_kind": "workstation",
        "services": [],
        "notes": "Giám sát trực tiếp qua heartbeat /api/local-agent/heartbeat và /api/devices/sync.",
    },
]

_INFRA_PROBE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _ensure_dev_infrastructure_seeded(db_path: Path = DB_PATH) -> None:
    with get_db(db_path) as db:
        repo_cnt = db.execute("SELECT COUNT(*) FROM dev_repos").fetchone()[0]
        proj_cnt = db.execute("SELECT COUNT(*) FROM dev_projects").fetchone()[0]
        db_cnt = db.execute("SELECT COUNT(*) FROM dev_databases").fetchone()[0]
        srv_cnt = db.execute("SELECT COUNT(*) FROM dev_servers").fetchone()[0]

    if repo_cnt == 0:
        try:
            seed_khaihoan_ecosystem_repos(sync_live=False, db_path=db_path)
        except Exception:
            pass

    now = _now()
    with get_db(db_path) as db:
        if proj_cnt < len(_CURATED_DEV_PROJECTS):
            for p in _CURATED_DEV_PROJECTS:
                db.execute(
                    """
                    INSERT INTO dev_projects(id, project_group, display_title, summary, data_flow, primary_server, owner_note, sort_order, updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(project_group) DO NOTHING
                    """,
                    (p["id"], p["project_group"], p["display_title"], p["summary"], p["data_flow"], p["primary_server"], "", p["sort_order"], now),
                )

        if db_cnt < len(_CURATED_DEV_DATABASES):
            repo_rows = db.execute("SELECT id, name FROM dev_repos").fetchall()
            by_rname = {str(r["name"]).lower(): str(r["id"]) for r in repo_rows}
            for item in _CURATED_DEV_DATABASES:
                l_ids = [by_rname[nm.lower()] for nm in item.get("linked_repo_names", []) if nm.lower() in by_rname]
                db.execute(
                    """
                    INSERT INTO dev_databases(
                        id, ref_code, name, engine, machine_name, host_ip, port, storage_path, admin_url,
                        project_group, linked_repos_json, probe_kind, probe_target, notes, updated_at
                    )
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (
                        item["id"],
                        item["ref_code"],
                        item["name"],
                        item["engine"],
                        item["machine_name"],
                        item["host_ip"],
                        int(item["port"] or 0),
                        item["storage_path"],
                        item["admin_url"],
                        item["project_group"],
                        json.dumps(l_ids, ensure_ascii=False),
                        item["probe_kind"],
                        item["probe_target"],
                        item["notes"],
                        now,
                    ),
                )

        if srv_cnt < len(_CURATED_DEV_SERVERS):
            for s in _CURATED_DEV_SERVERS:
                db.execute(
                    """
                    INSERT INTO dev_servers(
                        id, name, role_summary, host_ip, os_platform, location_kind,
                        services_json, status, telemetry_json, notes, updated_at
                    )
                    VALUES(?,?,?,?,?,?,?,'unknown','{}',?,?)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (
                        s["id"],
                        s["name"],
                        s["role_summary"],
                        s["host_ip"],
                        s["os_platform"],
                        s["location_kind"],
                        json.dumps(s.get("services") or [], ensure_ascii=False),
                        s["notes"],
                        now,
                    ),
                )


def _read_local_host_telemetry(db_path: Path = DB_PATH) -> dict[str, Any]:
    import shutil
    cpus = os.cpu_count() or 1
    load_1m = 0.0
    load_pct = 0.0
    if os.path.exists("/proc/loadavg"):
        try:
            parts = Path("/proc/loadavg").read_text(encoding="utf-8").split()
            load_1m = round(float(parts[0]), 2)
            load_pct = min(100.0, round((load_1m / max(1, cpus)) * 100.0, 1))
        except Exception:
            pass

    ram_total_gb = 0.0
    ram_used_gb = 0.0
    ram_pct = 0.0
    if os.path.exists("/proc/meminfo"):
        try:
            mem: dict[str, int] = {}
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    mem[k.strip()] = int(v.strip().split()[0])
            tot_kb = mem.get("MemTotal", 0)
            avail_kb = mem.get("MemAvailable", mem.get("MemFree", 0))
            if tot_kb > 0:
                ram_total_gb = round(tot_kb / 1048576.0, 2)
                ram_used_gb = round(max(0, tot_kb - avail_kb) / 1048576.0, 2)
                ram_pct = round((ram_used_gb / ram_total_gb) * 100.0, 1)
        except Exception:
            pass

    disk_total_gb = 0.0
    disk_used_gb = 0.0
    disk_pct = 0.0
    try:
        target_dir = db_path.parent if db_path.parent.exists() else BASE_DIR
        du = shutil.disk_usage(str(target_dir))
        disk_total_gb = round(du.total / 1e9, 1)
        disk_used_gb = round(du.used / 1e9, 1)
        disk_pct = round((du.used / max(1, du.total)) * 100.0, 1)
    except Exception:
        pass

    uptime_hours = 0.0
    if os.path.exists("/proc/uptime"):
        try:
            uptime_hours = round(float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0]) / 3600.0, 1)
        except Exception:
            pass

    return {
        "cpus": cpus,
        "load_1m": load_1m,
        "cpu_pct": load_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_pct": ram_pct,
        "disk_used_gb": disk_used_gb,
        "disk_total_gb": disk_total_gb,
        "disk_pct": disk_pct,
        "uptime_hours": uptime_hours,
        "uptime_days": round(uptime_hours / 24.0, 1) if uptime_hours else 0,
    }


def _tcp_probe_xeon_port(port: int, explicit_host: str = "") -> tuple[str, int]:
    import socket
    candidates = [explicit_host] if explicit_host else ["host.docker.internal", "192.168.1.140", "127.0.0.1"]
    for h in candidates:
        if not h:
            continue
        t0 = time.perf_counter()
        try:
            with socket.create_connection((h, int(port)), timeout=0.9):
                return ("online", max(1, int((time.perf_counter() - t0) * 1000)))
        except Exception:
            continue
    return ("offline", 0)


def _http_quick_probe(url: str, timeout: float = 2.8) -> tuple[str, int]:
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "KhaiHoan-InfraMonitor/1.0"}, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            ms = max(1, int((time.perf_counter() - t0) * 1000))
            return ("online" if 200 <= code < 400 else "degraded", ms)
    except urllib.error.HTTPError as he:
        ms = max(1, int((time.perf_counter() - t0) * 1000))
        return ("degraded" if he.code in (401, 403, 405) else "offline", ms)
    except Exception:
        return ("offline", 0)


def _inspect_sqlite_db_stats(db_path: Path) -> dict[str, Any]:
    size_bytes = 0
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.is_file():
            size_bytes += p.stat().st_size
    size_mb = round(size_bytes / (1024 * 1024), 2)
    tables_cnt = 0
    try:
        with get_db(db_path) as db:
            tables_cnt = db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
    except Exception:
        pass
    backup_dir = db_path.parent / "backups"
    if not backup_dir.is_dir():
        backup_dir = BASE_DIR / "backups"
    latest_bk = ""
    if backup_dir.is_dir():
        bks = sorted(backup_dir.glob("*.sqlite*"), key=lambda x: x.stat().st_mtime, reverse=True)
        if bks:
            latest_bk = f"{bks[0].name} ({dt.datetime.fromtimestamp(bks[0].stat().st_mtime).strftime('%d/%m %H:%M')})"
    return {"size_mb": size_mb, "tables_count": tables_cnt, "backup_note": latest_bk}


def probe_infrastructure_live(force: bool = False, include_external_http: bool = True, db_path: Path = DB_PATH) -> dict[str, Any]:
    import concurrent.futures

    cache_key = str(db_path.resolve())
    cached = _INFRA_PROBE_CACHE.get(cache_key)
    now_ts = time.time()
    if not force and cached and (now_ts - cached[0] < 25.0):
        return cached[1]

    _ensure_dev_infrastructure_seeded(db_path=db_path)
    now_iso = _now()
    host_tel = _read_local_host_telemetry(db_path=db_path)
    sqlite_stats = _inspect_sqlite_db_stats(db_path=db_path)

    with get_db(db_path) as db:
        db_rows = [dict(r) for r in db.execute("SELECT * FROM dev_databases ORDER BY ref_code ASC, name ASC").fetchall()]
        srv_rows = [dict(r) for r in db.execute("SELECT * FROM dev_servers ORDER BY CASE location_kind WHEN 'on_prem' THEN 0 WHEN 'cloud' THEN 1 ELSE 2 END, id ASC").fetchall()]
        agent_nodes = {r["node_id"]: dict(r) for r in db.execute("SELECT * FROM local_agent_nodes").fetchall()}

    devices = list_device_bindings(db_path=db_path)
    online_devs = [d for d in devices if d.get("is_online")]

    # Collect unique probes (tcp:<port> or http:<url>) to run in parallel once
    probe_jobs: dict[str, tuple[str, str]] = {}
    for d in db_rows:
        pk = (d.get("probe_kind") or "").lower()
        pt = (d.get("probe_target") or "").strip()
        if pk == "tcp" and pt:
            probe_jobs[f"tcp:{pt}"] = ("tcp", pt)
        elif pk == "http" and pt and include_external_http:
            probe_jobs[f"http:{pt}"] = ("http", pt)

    for s in srv_rows:
        try:
            svcs = json.loads(s.get("services_json") or "[]")
        except Exception:
            svcs = []
        for sv in svcs:
            pk = (sv.get("probe_kind") or "").lower()
            pt = str(sv.get("target") or sv.get("port") or "").strip()
            if pk == "tcp" and pt:
                probe_jobs[f"tcp:{pt}"] = ("tcp", pt)
            elif pk == "http" and pt and include_external_http:
                probe_jobs[f"http:{pt}"] = ("http", pt)

    probe_results: dict[str, tuple[str, int]] = {}
    if probe_jobs:
        def _run_one(k: str, kind: str, target: str) -> tuple[str, str, int]:
            if kind == "tcp":
                if ":" in target:
                    h_part, p_part = target.rsplit(":", 1)
                    st, ms = _tcp_probe_xeon_port(int(p_part), explicit_host=h_part)
                else:
                    st, ms = _tcp_probe_xeon_port(int(target))
                return (k, st, ms)
            st, ms = _http_quick_probe(target)
            return (k, st, ms)

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(14, len(probe_jobs))) as pool:
            futs = [pool.submit(_run_one, k, kind, target) for k, (kind, target) in probe_jobs.items()]
            for f in concurrent.futures.as_completed(futs):
                try:
                    k, st, ms = f.result()
                    probe_results[k] = (st, ms)
                except Exception:
                    pass

    hydrated_dbs: list[dict[str, Any]] = []
    with get_db(db_path) as db:
        for d in db_rows:
            pk = (d.get("probe_kind") or "").lower()
            pt = (d.get("probe_target") or "").strip()
            st = d.get("status") or "unknown"
            ms = int(d.get("latency_ms") or 0)
            sz = float(d.get("size_mb") or 0)
            t_cnt = int(d.get("tables_count") or 0)
            bk = d.get("backup_note") or ""

            if pk == "sqlite_local":
                st, ms = "online", 1
                sz = sqlite_stats["size_mb"]
                t_cnt = sqlite_stats["tables_count"]
                bk = sqlite_stats["backup_note"] or bk
            elif pk == "tcp" and f"tcp:{pt}" in probe_results:
                st, ms = probe_results[f"tcp:{pt}"]
            elif pk == "http" and f"http:{pt}" in probe_results:
                st, ms = probe_results[f"http:{pt}"]
            elif pk == "agent":
                ag = agent_nodes.get(pt or "mac_inverter")
                if ag and ag.get("last_seen_at"):
                    try:
                        age = (dt.datetime.now() - dt.datetime.fromisoformat(ag["last_seen_at"])).total_seconds()
                        st = "online" if age <= 120 else "standby"
                    except Exception:
                        st = "standby"
                else:
                    st = "standby"
            elif pk == "workstation":
                st = "standby"

            db.execute(
                "UPDATE dev_databases SET status=?, latency_ms=?, size_mb=?, tables_count=?, backup_note=?, checked_at=? WHERE id=?",
                (st, ms, sz, t_cnt, bk, now_iso, d["id"]),
            )
            try:
                linked_r = json.loads(d.pop("linked_repos_json", "[]") or "[]")
            except Exception:
                linked_r = []
            d.update({
                "linked_repos": linked_r,
                "status": st,
                "latency_ms": ms,
                "size_mb": sz,
                "tables_count": t_cnt,
                "backup_note": bk,
                "checked_at": now_iso,
            })
            hydrated_dbs.append(d)

        hydrated_servers: list[dict[str, Any]] = []
        for s in srv_rows:
            try:
                svcs = json.loads(s.pop("services_json", "[]") or "[]")
            except Exception:
                svcs = []
            svc_statuses = []
            on_cnt = 0
            off_cnt = 0
            for sv in svcs:
                pk = (sv.get("probe_kind") or "").lower()
                pt = str(sv.get("target") or sv.get("port") or "").strip()
                key = f"{pk}:{pt}"
                st, ms = probe_results.get(key, ("unknown", 0))
                if st == "online":
                    on_cnt += 1
                elif st == "offline":
                    off_cnt += 1
                svc_statuses.append({**sv, "status": st, "latency_ms": ms})

            tel: dict[str, Any] = {}
            if s["id"] == "srv_xeon_main":
                tel = {**host_tel, "services_online": on_cnt, "services_total": len(svc_statuses)}
                srv_st = "online" if (on_cnt > 0 and off_cnt == 0) else ("degraded" if on_cnt > 0 else "online")
            elif s["id"] == "srv_cloud_web":
                tel = {"services_online": on_cnt, "services_total": len(svc_statuses)}
                srv_st = "online" if (on_cnt == len(svc_statuses) and on_cnt > 0) else ("degraded" if on_cnt > 0 else "unknown")
            elif s["id"] == "srv_media_fleet":
                ag = agent_nodes.get("mac_inverter")
                ag_online = False
                if ag and ag.get("last_seen_at"):
                    try:
                        ag_online = (dt.datetime.now() - dt.datetime.fromisoformat(ag["last_seen_at"])).total_seconds() <= 120
                    except Exception:
                        pass
                tel = {
                    "chrome_profiles_online": len(online_devs),
                    "chrome_profiles_total": len(devices),
                    "eagle_agent_online": ag_online,
                    "eagle_agent_last_seen": (ag or {}).get("last_seen_at", ""),
                }
                srv_st = "online" if (len(online_devs) > 0 or ag_online) else "standby"
            else:
                tel = {"services_online": on_cnt, "services_total": len(svc_statuses)}
                srv_st = "online" if on_cnt > 0 else "standby"

            db.execute(
                "UPDATE dev_servers SET status=?, telemetry_json=?, checked_at=? WHERE id=?",
                (srv_st, json.dumps(tel, ensure_ascii=False), now_iso, s["id"]),
            )
            s.update({
                "services": svc_statuses,
                "telemetry": tel,
                "status": srv_st,
                "checked_at": now_iso,
            })
            hydrated_servers.append(s)

    payload = {"databases": hydrated_dbs, "servers": hydrated_servers, "checked_at": now_iso}
    _INFRA_PROBE_CACHE[cache_key] = (now_ts, payload)
    return payload


def list_dev_projects(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    _ensure_dev_infrastructure_seeded(db_path=db_path)
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM dev_projects ORDER BY sort_order ASC, project_group ASC").fetchall()
    return [dict(r) for r in rows]


def upsert_dev_project(
    project_group: str,
    display_title: str = "",
    summary: str = "",
    data_flow: str = "",
    primary_server: str = "",
    owner_note: str = "",
    sort_order: int = 50,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    pg = (project_group or "").strip()
    if not pg:
        raise ValueError("Tên nhóm Dự án không được để trống.")
    pid = "proj_" + re.sub(r"[^a-z0-9]+", "_", pg.lower()).strip("_")
    now = _now()
    with get_db(db_path) as db:
        ex = db.execute("SELECT id, sort_order FROM dev_projects WHERE project_group=?", (pg,)).fetchone()
        eff_id = ex["id"] if ex else pid
        eff_order = ex["sort_order"] if (ex and sort_order == 50) else int(sort_order or 50)
        db.execute(
            """
            INSERT INTO dev_projects(id, project_group, display_title, summary, data_flow, primary_server, owner_note, sort_order, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(project_group) DO UPDATE SET
                display_title=excluded.display_title,
                summary=excluded.summary,
                data_flow=excluded.data_flow,
                primary_server=excluded.primary_server,
                owner_note=excluded.owner_note,
                sort_order=excluded.sort_order,
                updated_at=excluded.updated_at
            """,
            (eff_id, pg, (display_title or pg).strip(), summary.strip(), data_flow.strip(), primary_server.strip(), owner_note.strip(), eff_order, now),
        )
        row = db.execute("SELECT * FROM dev_projects WHERE project_group=?", (pg,)).fetchone()
    return dict(row)


def upsert_dev_database(
    name: str,
    machine_name: str,
    engine: str = "PostgreSQL 17",
    host_ip: str = "",
    port: int = 0,
    storage_path: str = "",
    admin_url: str = "",
    project_group: str = "Chung",
    linked_repos: list[str] | None = None,
    probe_kind: str = "tcp",
    probe_target: str = "",
    backup_note: str = "",
    notes: str = "",
    db_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Tên Database không được để trống.")
    now = _now()
    with get_db(db_path) as db:
        eff_id = _resolve_dev_entity_id(db, "dev_databases", db_id) if db_id else ""
        ex = db.execute("SELECT * FROM dev_databases WHERE id=?", (eff_id,)).fetchone() if eff_id else None
        did = ex["id"] if ex else (eff_id or f"db_{int(time.time() * 1000)}_{random.randint(100, 999)}")
        ref_code = (ex["ref_code"] if ex and ex["ref_code"] else "") or _next_seq_code(db, "dev_databases", "DB", pad=2)
        rel_ids = []
        if isinstance(linked_repos, list):
            for r in linked_repos:
                rr = _resolve_dev_entity_id(db, "dev_repos", str(r))
                if rr and rr not in rel_ids:
                    rel_ids.append(rr)
        elif ex:
            try:
                rel_ids = json.loads(ex["linked_repos_json"] or "[]")
            except Exception:
                rel_ids = []
        eff_target = (probe_target or "").strip()
        if not eff_target and probe_kind == "tcp" and int(port or 0) > 0:
            eff_target = f"{host_ip.strip()}:{int(port)}" if (host_ip.strip() and host_ip.strip() != "192.168.1.140") else str(int(port))
        db.execute(
            """
            INSERT INTO dev_databases(
                id, ref_code, name, engine, machine_name, host_ip, port, storage_path, admin_url,
                project_group, linked_repos_json, probe_kind, probe_target, backup_note, notes, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                engine=excluded.engine,
                machine_name=excluded.machine_name,
                host_ip=excluded.host_ip,
                port=excluded.port,
                storage_path=excluded.storage_path,
                admin_url=excluded.admin_url,
                project_group=excluded.project_group,
                linked_repos_json=excluded.linked_repos_json,
                probe_kind=excluded.probe_kind,
                probe_target=excluded.probe_target,
                backup_note=excluded.backup_note,
                notes=excluded.notes,
                updated_at=excluded.updated_at
            """,
            (
                did,
                ref_code,
                clean_name,
                (engine or "PostgreSQL").strip(),
                (machine_name or "Server Xeon (192.168.1.140)").strip(),
                host_ip.strip(),
                int(port or 0),
                storage_path.strip(),
                admin_url.strip(),
                (project_group or "Chung").strip(),
                json.dumps(rel_ids, ensure_ascii=False),
                (probe_kind or "tcp").strip(),
                eff_target,
                backup_note.strip(),
                notes.strip(),
                now,
            ),
        )
    _INFRA_PROBE_CACHE.pop(str(db_path.resolve()), None)
    infra = probe_infrastructure_live(force=True, include_external_http=False, db_path=db_path)
    return next((x for x in infra["databases"] if x["id"] == did), {"id": did, "name": clean_name})


def delete_dev_database(db_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        eff_id = _resolve_dev_entity_id(db, "dev_databases", db_id)
        cur = db.execute("DELETE FROM dev_databases WHERE id=?", (eff_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy Database '{db_id}'")
    _INFRA_PROBE_CACHE.pop(str(db_path.resolve()), None)
    return {"deleted": eff_id}


def get_dev_it_overview(force_probe: bool = False, fast_state: bool = False, db_path: Path = DB_PATH) -> dict[str, Any]:
    _ensure_dev_infrastructure_seeded(db_path=db_path)
    conns = list_git_connections(db_path=db_path)
    repos = list_dev_repos(db_path=db_path)
    tasks = list_dev_tasks(db_path=db_path)
    updates = list_project_updates(limit=150, db_path=db_path)
    raw_projects = list_dev_projects(db_path=db_path)
    infra = probe_infrastructure_live(force=force_probe, include_external_http=(not fast_state), db_path=db_path)
    databases = infra["databases"]
    servers = infra["servers"]

    open_tasks = [t for t in tasks if t["status"] != "done"]
    urgent_tasks = [t for t in open_tasks if t["priority"] == "high" or t["task_type"] in ("bug", "hotfix")]
    needing_update = [r for r in repos if r.get("needs_update")]
    pending_updates = [u for u in updates if u["status"] in ("planned", "deploying", "verifying")]
    online_repos = [r for r in repos if r.get("health_status") == "online"]
    offline_repos = [r for r in repos if r.get("health_status") == "offline"]
    online_dbs = [d for d in databases if d.get("status") == "online"]

    # Build enriched Project Portfolio Summaries with accompanying Repos & Databases
    proj_by_group = {p["project_group"]: dict(p) for p in raw_projects}
    all_groups_ordered = [p["project_group"] for p in raw_projects]
    for g_extra in sorted({(r.get("project_group") or "Chung") for r in repos} | {(d.get("project_group") or "Chung") for d in databases}):
        if g_extra not in proj_by_group:
            proj_by_group[g_extra] = {
                "id": "proj_" + re.sub(r"[^a-z0-9]+", "_", g_extra.lower()).strip("_"),
                "project_group": g_extra,
                "display_title": f"Dự án {g_extra}",
                "summary": f"Nhóm các repository và dịch vụ thuộc phân hệ {g_extra}.",
                "data_flow": "",
                "primary_server": "",
                "owner_note": "",
                "sort_order": 99,
            }
            all_groups_ordered.append(g_extra)

    projects_portfolio: list[dict[str, Any]] = []
    for pg in all_groups_ordered:
        p_obj = proj_by_group[pg]
        p_repos = [r for r in repos if (r.get("project_group") or "Chung") == pg]
        p_dbs = [d for d in databases if (d.get("project_group") or "Chung") == pg]
        p_tasks_open = [t for t in open_tasks if (t.get("module") or "") == pg or t.get("repo_id") in {r["id"] for r in p_repos}]
        p_upds = [u for u in updates if (u.get("project_group") or "") == pg or u.get("repo_id") in {r["id"] for r in p_repos}]
        projects_portfolio.append({
            **p_obj,
            "repos_count": len(p_repos),
            "databases_count": len(p_dbs),
            "open_tasks_count": len(p_tasks_open),
            "needs_update_count": sum(1 for r in p_repos if r.get("needs_update")),
            "last_updated_at": max([r.get("last_commit_at") or r.get("pushed_at") or "" for r in p_repos] + [u.get("updated_at") or "" for u in p_upds] + [""]),
            "repo_ids": [r["id"] for r in p_repos],
            "database_ids": [d["id"] for d in p_dbs],
        })

    groups_set = [p["project_group"] for p in projects_portfolio]
    account_sources = sorted({f"{r.get('provider','github')}:{r.get('account_label') or 'local'}" for r in repos if r.get("account_label") or r.get("provider")})

    return {
        "projects": projects_portfolio,
        "databases": databases,
        "servers": servers,
        "connections": conns,
        "repos": repos,
        "tasks": tasks,
        "updates": updates,
        "summary": {
            "projects_total": len(projects_portfolio),
            "databases_total": len(databases),
            "databases_online": len(online_dbs),
            "servers_total": len(servers),
            "servers_online": sum(1 for s in servers if s.get("status") == "online"),
            "connections_count": len(conns),
            "account_sources_count": len(account_sources),
            "repos_total": len(repos),
            "repos_needing_update": len(needing_update),
            "repos_online": len(online_repos),
            "repos_offline": len(offline_repos),
            "tasks_total": len(tasks),
            "tasks_open": len(open_tasks),
            "tasks_in_progress": sum(1 for t in open_tasks if t["status"] == "in_progress"),
            "tasks_testing": sum(1 for t in open_tasks if t["status"] == "testing"),
            "tasks_urgent": len(urgent_tasks),
            "updates_pending": len(pending_updates),
            "updates_deployed": sum(1 for u in updates if u["status"] == "deployed"),
            "project_groups": groups_set,
            "infra_checked_at": infra["checked_at"],
        },
    }


# ---------------------------------------------------------------------------
# Chrome Extension Remote Command Bus (AI Eyes, Ears & Hands via MCP)
# ---------------------------------------------------------------------------

def _hydrate_ext_cmd(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
    except Exception:
        d["payload"] = {}
    try:
        d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
    except Exception:
        d["result"] = {}
    return d


_EXT_COMMAND_WAKEUP_HOOK: Any = None


def set_ext_command_wakeup_hook(fn: Any) -> None:
    """Register an SSE/realtime wakeup callback invoked immediately whenever an Extension command is queued."""
    global _EXT_COMMAND_WAKEUP_HOOK
    _EXT_COMMAND_WAKEUP_HOOK = fn


def enqueue_ext_command(
    action: str,
    payload: dict[str, Any] | None = None,
    device_id: str = "",
    profile_id: str = "",
    created_by: str = "agent",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    cid = f"cmd_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    now = _now()
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ext_commands(id, device_id, profile_id, action, payload_json, status, result_json, error, created_by, created_at, updated_at)
            VALUES(?,?,?,?,?,'pending','{}','',?,?,?)
            """,
            (cid, device_id.strip(), profile_id.strip(), action.strip(), json.dumps(payload or {}, ensure_ascii=False), created_by, now, now),
        )
        row = db.execute("SELECT * FROM ext_commands WHERE id=?", (cid,)).fetchone()
    hydrated = _hydrate_ext_cmd(row)
    if _EXT_COMMAND_WAKEUP_HOOK is not None:
        try:
            _EXT_COMMAND_WAKEUP_HOOK(hydrated)
        except Exception:
            pass
    return hydrated


def claim_next_ext_command(device_id: str = "", profile_id: str = "", max_age_seconds: int = 180, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    now = _now()
    did = device_id.strip()
    pid = profile_id.strip()
    cutoff = (dt.datetime.now() - dt.timedelta(seconds=max(30, max_age_seconds))).isoformat(timespec="seconds")
    with get_db(db_path) as db:
        if did and (not pid or pid == did):
            b_row = db.execute("SELECT profile_id FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
            if b_row and b_row["profile_id"]:
                pid = b_row["profile_id"]
        db.execute(
            "UPDATE ext_commands SET status='timeout', error='Command expired before extension polled', updated_at=? WHERE status='pending' AND created_at < ?",
            (now, cutoff),
        )
        row = db.execute(
            """
            SELECT * FROM ext_commands
            WHERE status = 'pending'
              AND (
                (device_id != '' AND device_id = ?)
                OR (device_id = '' AND profile_id != '' AND profile_id = ?)
                OR (device_id = '' AND profile_id = '')
              )
            ORDER BY created_at ASC LIMIT 1
            """,
            (did, pid),
        ).fetchone()
        if not row:
            return None
        db.execute("UPDATE ext_commands SET status='running', updated_at=? WHERE id=?", (now, row["id"]))
        updated = db.execute("SELECT * FROM ext_commands WHERE id=?", (row["id"],)).fetchone()
    return _hydrate_ext_cmd(updated)


def expire_ext_command_if_pending(cmd_id: str, reason: str = "Timed out waiting for Chrome Extension", db_path: Path = DB_PATH) -> None:
    changed = False
    with get_db(db_path) as db:
        cur = db.execute(
            "UPDATE ext_commands SET status='timeout', error=?, updated_at=? WHERE id=? AND status IN ('pending', 'running')",
            (str(reason), _now(), cmd_id),
        )
        changed = cur.rowcount > 0
    if changed:
        try:
            finalize_ext_command_side_effects(cmd_id, db_path=db_path)
        except Exception:
            pass


def complete_ext_command(cmd_id: str, status: str = "done", result: dict[str, Any] | None = None, error: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    st = "done" if status == "done" else "error"
    with get_db(db_path) as db:
        cur = db.execute(
            "UPDATE ext_commands SET status=?, result_json=?, error=?, updated_at=? WHERE id=?",
            (st, json.dumps(result or {}, ensure_ascii=False), str(error or ""), _now(), cmd_id),
        )
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy command '{cmd_id}'")
        row = db.execute("SELECT * FROM ext_commands WHERE id=?", (cmd_id,)).fetchone()
    hydrated = _hydrate_ext_cmd(row)
    try:
        side_fx = finalize_ext_command_side_effects(cmd_id, db_path=db_path)
        if side_fx:
            hydrated["side_effects"] = side_fx
    except Exception:
        pass
    return hydrated


def get_ext_command(cmd_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM ext_commands WHERE id=?", (cmd_id,)).fetchone()
    return _hydrate_ext_cmd(row) if row else None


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
    if scope not in ("personal", "shop", "ops_ads"):
        raise ValueError("scope phải là 'personal', 'shop' hoặc 'ops_ads'")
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
# Device / Chrome Profile Bindings & Live Heartbeat + Telemetry Tracking
# ---------------------------------------------------------------------------

_TELEMETRY_PLATFORM_ALIASES = {
    "fb": "fb",
    "facebook": "fb",
    "fb_pages": "fb",
    "meta": "fb",
    "ig": "ig",
    "instagram": "ig",
    "threads": "threads",
    "thread": "threads",
    "tiktok": "tiktok",
    "tt": "tiktok",
    "web": "web",
}


def _norm_telemetry_platform(key: str) -> str:
    return _TELEMETRY_PLATFORM_ALIASES.get(str(key or "").strip().lower(), "")


def _parse_metric_number(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(round(val)))
    s = str(val).strip().upper().replace(",", "").replace(" ", "")
    if not s:
        return 0
    mult = 1.0
    if s.endswith("K"):
        mult = 1_000.0
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1_000_000.0
        s = s[:-1]
    elif s.endswith("B"):
        mult = 1_000_000_000.0
        s = s[:-1]
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return 0
    try:
        return max(0, int(round(float(m.group(0)) * mult)))
    except Exception:
        return 0


def _summarize_device_telemetry(notifications: Any, metrics: Any) -> dict[str, Any]:
    notifs_raw = notifications if isinstance(notifications, dict) else {}
    metrics_raw = metrics if isinstance(metrics, dict) else {}

    unread_by_platform: dict[str, dict[str, int]] = {
        p: {"notifications": 0, "messages": 0, "total": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }

    def _add_unread(plat: str, n_cnt: int, m_cnt: int) -> None:
        if plat not in unread_by_platform:
            return
        unread_by_platform[plat]["notifications"] += max(0, n_cnt)
        unread_by_platform[plat]["messages"] += max(0, m_cnt)
        unread_by_platform[plat]["total"] = unread_by_platform[plat]["notifications"] + unread_by_platform[plat]["messages"]

    def _extract_notif_node(plat: str, node: Any) -> None:
        if isinstance(node, (int, float, str)):
            _add_unread(plat, _parse_metric_number(node), 0)
            return
        if isinstance(node, list):
            for item in node:
                if isinstance(item, dict):
                    _extract_notif_node(plat, item)
                else:
                    _add_unread(plat, 1, 0)
            return
        if not isinstance(node, dict):
            return
        n_val = _parse_metric_number(
            node.get("unread_notifications")
            if node.get("unread_notifications") is not None
            else (
                node.get("notifications")
                if not isinstance(node.get("notifications"), (dict, list)) and node.get("notifications") is not None
                else (node.get("notif_count") if node.get("notif_count") is not None else node.get("alerts"))
            )
        )
        m_val = _parse_metric_number(
            node.get("unread_messages")
            if node.get("unread_messages") is not None
            else (
                node.get("messages")
                if not isinstance(node.get("messages"), (dict, list)) and node.get("messages") is not None
                else (node.get("inbox") if node.get("inbox") is not None else (node.get("dms") if node.get("dms") is not None else node.get("msg_count")))
            )
        )
        if n_val == 0 and m_val == 0 and isinstance(node.get("pages"), list):
            for pg in node["pages"]:
                if isinstance(pg, dict):
                    _extract_notif_node(plat, pg)
            return
        if n_val == 0 and m_val == 0:
            fallback = _parse_metric_number(
                node.get("unread") if node.get("unread") is not None else (node.get("total") if node.get("total") is not None else node.get("count"))
            )
            n_val = fallback
        _add_unread(plat, n_val, m_val)

    notif_sources = [notifs_raw]
    for nested_key in ("platforms", "by_platform"):
        if isinstance(notifs_raw.get(nested_key), dict):
            notif_sources.append(notifs_raw[nested_key])
    for src in notif_sources:
        for k, v in src.items():
            plat = _norm_telemetry_platform(k)
            if plat:
                _extract_notif_node(plat, v)
    if isinstance(notifs_raw.get("pages"), list):
        for pg in notifs_raw["pages"]:
            if isinstance(pg, dict):
                plat = _norm_telemetry_platform(pg.get("platform") or "fb") or "fb"
                _extract_notif_node(plat, pg)

    total_n = sum(v["notifications"] for v in unread_by_platform.values())
    total_m = sum(v["messages"] for v in unread_by_platform.values())
    if total_n == 0 and total_m == 0:
        total_n = _parse_metric_number(notifs_raw.get("unread_notifications") or notifs_raw.get("notifications") or notifs_raw.get("unread") or 0)
        total_m = _parse_metric_number(notifs_raw.get("unread_messages") or notifs_raw.get("messages") or notifs_raw.get("inbox") or 0)

    metrics_by_platform: dict[str, dict[str, int]] = {
        p: {"followers": 0, "views": 0, "likes": 0, "pages_count": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }

    def _extract_metric_node(plat: str, node: Any) -> None:
        if plat not in metrics_by_platform or not isinstance(node, dict):
            return
        fol = _parse_metric_number(node.get("followers") if node.get("followers") is not None else node.get("fans"))
        vws = _parse_metric_number(node.get("views") if node.get("views") is not None else (node.get("reach") if node.get("reach") is not None else node.get("impressions")))
        lks = _parse_metric_number(node.get("likes") if node.get("likes") is not None else node.get("hearts"))
        pgs = node.get("pages") if isinstance(node.get("pages"), list) else []
        pg_cnt = _parse_metric_number(node.get("pages_count")) or len(pgs)
        if pgs and fol == 0 and vws == 0 and lks == 0:
            for pg in pgs:
                if isinstance(pg, dict):
                    fol += _parse_metric_number(pg.get("followers") if pg.get("followers") is not None else pg.get("fans"))
                    vws += _parse_metric_number(pg.get("views") if pg.get("views") is not None else pg.get("reach"))
                    lks += _parse_metric_number(pg.get("likes") if pg.get("likes") is not None else pg.get("hearts"))
        metrics_by_platform[plat]["followers"] += fol
        metrics_by_platform[plat]["views"] += vws
        metrics_by_platform[plat]["likes"] += lks
        metrics_by_platform[plat]["pages_count"] += pg_cnt

    metric_sources = [metrics_raw]
    for nested_key in ("platforms", "by_platform"):
        if isinstance(metrics_raw.get(nested_key), dict):
            metric_sources.append(metrics_raw[nested_key])
    for src in metric_sources:
        for k, v in src.items():
            plat = _norm_telemetry_platform(k)
            if plat:
                _extract_metric_node(plat, v)
    if isinstance(metrics_raw.get("pages"), list):
        for pg in metrics_raw["pages"]:
            if isinstance(pg, dict):
                plat = _norm_telemetry_platform(pg.get("platform") or "fb") or "fb"
                _extract_metric_node(plat, pg)
                metrics_by_platform[plat]["pages_count"] += 1

    total_followers = sum(v["followers"] for v in metrics_by_platform.values())
    total_views = sum(v["views"] for v in metrics_by_platform.values())
    total_likes = sum(v["likes"] for v in metrics_by_platform.values())
    total_pages = sum(v["pages_count"] for v in metrics_by_platform.values())
    if total_followers == 0 and total_views == 0 and total_likes == 0:
        total_followers = _parse_metric_number(metrics_raw.get("followers"))
        total_views = _parse_metric_number(metrics_raw.get("views") or metrics_raw.get("reach"))
        total_likes = _parse_metric_number(metrics_raw.get("likes"))

    return {
        "total_unread_notifications": total_n,
        "total_unread_messages": total_m,
        "total_unread": total_n + total_m,
        "unread_by_platform": {k: v for k, v in unread_by_platform.items() if v["total"] > 0},
        "total_followers": total_followers,
        "total_views": total_views,
        "total_likes": total_likes,
        "total_pages": total_pages,
        "metrics_by_platform": {k: v for k, v in metrics_by_platform.items() if (v["followers"] or v["views"] or v["likes"] or v["pages_count"])},
    }


def _hydrate_device(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["accounts"] = json.loads(d.pop("accounts_json", "{}") or "{}")
    except Exception:
        d["accounts"] = {}
    try:
        d["notifications"] = json.loads(d.pop("notifications_json", "{}") or "{}")
    except Exception:
        d["notifications"] = {}
    try:
        d["metrics"] = json.loads(d.pop("metrics_json", "{}") or "{}")
    except Exception:
        d["metrics"] = {}
    try:
        ch_list = json.loads(d.pop("channels_json", "[]") or "[]")
        d["channels"] = ch_list if isinstance(ch_list, list) else []
    except Exception:
        d["channels"] = []
    try:
        d["machine_info"] = json.loads(d.pop("machine_info_json", "{}") or "{}")
    except Exception:
        d["machine_info"] = {}
    d["machine_name"] = (d.get("machine_name") or "").strip() or (d["machine_info"].get("computer_name") or "").strip() or (d.get("machine_label") or "").split("·")[0].strip() or "Máy chưa đặt tên"
    d["chrome_profile_dir"] = (d.get("chrome_profile_dir") or "").strip()
    d["chrome_profile_name"] = (d.get("chrome_profile_name") or "").strip()
    d["telemetry_updated_at"] = d.get("telemetry_updated_at") or ""
    d["telemetry_summary"] = _summarize_device_telemetry(d["notifications"], d["metrics"])
    online = False
    try:
        seen = dt.datetime.fromisoformat(d["last_seen_at"])
        online = (dt.datetime.now() - seen).total_seconds() < 95
    except Exception:
        pass
    d["is_online"] = online
    explicit_role = str(d.get("device_role") or d["machine_info"].get("device_role") or "").strip().lower()
    if explicit_role in ("primary", "standby"):
        d["device_role"] = explicit_role
    elif str(d.get("device_id") or "").lower().startswith("xeon_") or "xeon" in str(d.get("machine_label") or "").lower():
        d["device_role"] = "standby"
    else:
        d["device_role"] = "primary"
    return d


def _rank_devices_active_standby(devs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Order devices by Active-Standby preference:
      1. Online Primary (Content Mac / workstation)
      2. Online Standby (24/7 Xeon Background Chrome)
      3. Offline Primary
      4. Offline Standby
    """
    return sorted(
        devs or [],
        key=lambda d: (
            0 if d.get("is_online") else 1,
            1 if d.get("device_role") == "standby" else 0,
            str(d.get("last_seen_at") or ""),
        ),
        reverse=False,
    )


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
    notifications: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    machine_name: str = "",
    machine_info: dict[str, Any] | None = None,
    chrome_profile_dir: str = "",
    chrome_profile_name: str = "",
    device_role: str = "",
    discovered_channels: list[dict[str, Any]] | None = None,
    machine_profiles: list[dict[str, Any]] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    did = device_id.strip()
    if not did:
        raise ValueError("device_id không được rỗng")
    now = _now()
    channels_changed = False
    with get_db(db_path) as db:
        existing = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
        prev_auth_state = (existing["auth_state"] if existing and "auth_state" in existing.keys() else "ok") or "ok"
        known_shops = {r["id"] for r in db.execute("SELECT id FROM profiles").fetchall()}
        prev_accs = json.loads(existing["accounts_json"]) if existing and existing["accounts_json"] else {}
        merged_accs = {**prev_accs, **{k: v for k, v in (accounts or {}).items() if v}}
        final_action = last_action.strip() or (existing["last_action"] if existing else "")
        clean_incoming_pid = profile_id if profile_id in known_shops else ""
        prev_pid = existing["profile_id"] if (existing and existing["profile_id"] in known_shops) else ""
        final_profile = clean_incoming_pid or prev_pid
        final_label = machine_label.strip() or (existing["machine_label"] if existing else did)

        prev_notifs = {}
        prev_metrics = {}
        prev_tel_at = ""
        if existing:
            try:
                prev_notifs = json.loads(existing["notifications_json"] or "{}") if "notifications_json" in existing.keys() else {}
            except Exception:
                prev_notifs = {}
            try:
                prev_metrics = json.loads(existing["metrics_json"] or "{}") if "metrics_json" in existing.keys() else {}
            except Exception:
                prev_metrics = {}
            prev_tel_at = (existing["telemetry_updated_at"] or "") if "telemetry_updated_at" in existing.keys() else ""

        tel_changed = False
        if notifications is not None and isinstance(notifications, dict):
            merged_notifs = {**prev_notifs, **notifications} if notifications else {}
            tel_changed = True
        else:
            merged_notifs = prev_notifs

        if metrics is not None and isinstance(metrics, dict):
            merged_metrics = {**prev_metrics, **metrics} if metrics else {}
            tel_changed = True
        else:
            merged_metrics = prev_metrics

        final_tel_at = now if tel_changed else prev_tel_at
        final_machine = (machine_name or "").strip() or ((existing["machine_name"] or "") if existing and "machine_name" in existing.keys() else "")
        prev_minfo = {}
        if existing and "machine_info_json" in existing.keys():
            try:
                prev_minfo = json.loads(existing["machine_info_json"] or "{}")
            except Exception:
                prev_minfo = {}
        final_minfo = {**prev_minfo, **(machine_info or {})} if isinstance(machine_info, dict) and machine_info else prev_minfo
        final_cdir = (chrome_profile_dir or "").strip() or ((existing["chrome_profile_dir"] or "") if existing and "chrome_profile_dir" in existing.keys() else "")
        final_cname = (chrome_profile_name or "").strip() or ((existing["chrome_profile_name"] or "") if existing and "chrome_profile_name" in existing.keys() else "")
        req_role = str(device_role or final_minfo.get("device_role") or "").strip().lower()
        prev_role = str((existing["device_role"] if existing and "device_role" in existing.keys() else "") or "").strip().lower()
        if req_role in ("primary", "standby"):
            final_role = req_role
        elif prev_role in ("primary", "standby"):
            final_role = prev_role
        elif did.lower().startswith("xeon_") or "xeon" in final_label.lower():
            final_role = "standby"
        else:
            final_role = "primary"
        final_minfo["device_role"] = final_role
        prev_channels = []
        if existing and "channels_json" in existing.keys():
            try:
                prev_channels = json.loads(existing["channels_json"] or "[]")
            except Exception:
                prev_channels = []
        final_channels = discovered_channels if isinstance(discovered_channels, list) and len(discovered_channels) > 0 else prev_channels

        db.execute(
            """
            INSERT INTO profile_bindings(device_id, profile_id, user_id, staff_name, machine_label, machine_name, machine_info_json, chrome_profile_dir, chrome_profile_name, device_role, channels_json, accounts_json, active_platform, active_url, auth_state, last_action, notifications_json, metrics_json, telemetry_updated_at, last_seen_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(device_id) DO UPDATE SET
                profile_id=excluded.profile_id,
                user_id=excluded.user_id,
                staff_name=excluded.staff_name,
                machine_label=excluded.machine_label,
                machine_name=excluded.machine_name,
                machine_info_json=excluded.machine_info_json,
                chrome_profile_dir=excluded.chrome_profile_dir,
                chrome_profile_name=excluded.chrome_profile_name,
                device_role=excluded.device_role,
                channels_json=excluded.channels_json,
                accounts_json=excluded.accounts_json,
                active_platform=excluded.active_platform,
                active_url=excluded.active_url,
                auth_state=excluded.auth_state,
                last_action=excluded.last_action,
                notifications_json=excluded.notifications_json,
                metrics_json=excluded.metrics_json,
                telemetry_updated_at=excluded.telemetry_updated_at,
                last_seen_at=excluded.last_seen_at,
                updated_at=excluded.updated_at
            """,
            (
                did,
                final_profile,
                user_id,
                staff_name,
                final_label,
                final_machine,
                json.dumps(final_minfo, ensure_ascii=False),
                final_cdir,
                final_cname,
                final_role,
                json.dumps(final_channels, ensure_ascii=False),
                json.dumps(merged_accs, ensure_ascii=False),
                active_platform,
                active_url[:400],
                auth_state if auth_state in ("ok", "login_required", "checkpoint") else "ok",
                final_action,
                json.dumps(merged_notifs, ensure_ascii=False),
                json.dumps(merged_metrics, ensure_ascii=False),
                final_tel_at,
                now,
                now,
            ),
        )
        new_threads_cmts = 0
        if tel_changed and merged_metrics:
            try:
                _auto_ingest_device_channel_metrics(db, final_profile, did, merged_metrics, final_channels, merged_accs)
            except Exception:
                pass
        if tel_changed and merged_notifs:
            try:
                new_threads_cmts = _auto_ingest_device_threads_comments(db, final_profile, did, merged_notifs, merged_accs)
            except Exception:
                new_threads_cmts = 0
        # Auto-register all other Chrome Profiles discovered on the same machine (as Offline until opened)
        # so Admin immediately sees the full Machine -> Profiles roster across 20+ machines.
        if isinstance(machine_profiles, list):
            for mp in machine_profiles:
                if not isinstance(mp, dict):
                    continue
                mp_did = str(mp.get("stable_device_id") or "").strip()
                if not mp_did or mp_did == did:
                    continue
                mp_machine = str(mp.get("machine_name") or final_machine or "").strip()
                mp_cdir = str(mp.get("chrome_profile_dir") or "").strip()
                mp_cname = str(mp.get("chrome_profile_name") or mp_cdir).strip()
                mp_label = str(mp.get("machine_label") or f"{mp_machine} · {mp_cname}").strip()
                mp_channels = mp.get("channels") if isinstance(mp.get("channels"), list) else []
                mp_ch_json = json.dumps(mp_channels, ensure_ascii=False)
                exists = db.execute("SELECT device_id FROM profile_bindings WHERE device_id=?", (mp_did,)).fetchone()
                if not exists:
                    db.execute(
                        """
                        INSERT INTO profile_bindings(device_id, profile_id, user_id, staff_name, machine_label, machine_name, machine_info_json, chrome_profile_dir, chrome_profile_name, channels_json, accounts_json, active_platform, active_url, auth_state, last_action, notifications_json, metrics_json, telemetry_updated_at, last_seen_at, updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            mp_did,
                            "",
                            user_id,
                            staff_name,
                            mp_label,
                            mp_machine,
                            json.dumps(final_minfo, ensure_ascii=False),
                            mp_cdir,
                            mp_cname,
                            mp_ch_json,
                            "{}",
                            "",
                            "",
                            "ok",
                            f"Quét tự động từ máy ({len(mp_channels)} kênh)",
                            "{}",
                            "{}",
                            "",
                            "2000-01-01T00:00:00",
                            now,
                        ),
                    )
                else:
                    if mp_channels:
                        db.execute(
                            "UPDATE profile_bindings SET machine_name=?, machine_info_json=?, chrome_profile_dir=?, chrome_profile_name=?, machine_label=?, channels_json=?, updated_at=? WHERE device_id=?",
                            (mp_machine, json.dumps(final_minfo, ensure_ascii=False), mp_cdir, mp_cname, mp_label, mp_ch_json, now, mp_did),
                        )
                    else:
                        db.execute(
                            "UPDATE profile_bindings SET machine_name=?, machine_info_json=?, chrome_profile_dir=?, chrome_profile_name=?, machine_label=? WHERE device_id=?",
                            (mp_machine, json.dumps(final_minfo, ensure_ascii=False), mp_cdir, mp_cname, mp_label, mp_did),
                        )

        # Auto-ingest batch of Chrome Profiles & discovered channels into Central Asset Pool so AI routes them across Projects!
        fleet_batch_entries = []
        if final_channels:
            fleet_batch_entries.append({
                "stable_device_id": did,
                "chrome_profile_dir": final_cdir,
                "chrome_profile_name": final_cname,
                "machine_name": final_machine,
                "channels": final_channels,
            })
        if isinstance(machine_profiles, list):
            for mp in machine_profiles:
                if isinstance(mp, dict) and isinstance(mp.get("channels"), list) and mp["channels"]:
                    fleet_batch_entries.append(mp)
        if fleet_batch_entries:
            try:
                routed_cnt = _ingest_fleet_batch_on_conn(db, fleet_batch_entries)
                if routed_cnt > 0:
                    channels_changed = True
            except Exception:
                pass

        clean_auth_val = auth_state if auth_state in ("ok", "login_required", "checkpoint") else "ok"
        if clean_auth_val == "checkpoint":
            pause_msg = f"CHECKPOINT trên thiết bị {did} ({final_label})"
            db.execute(
                "UPDATE account_quotas SET paused_reason=?, updated_at=? WHERE device_id=? OR (profile_id=? AND profile_id != '' AND device_id='')",
                (pause_msg, now, did, final_profile),
            )
            _insert_hub_notification_on_conn(
                db,
                category="checkpoint",
                severity="critical",
                title=f"🚨 CHECKPOINT — Đã tự ngắt hàng đợi ({final_label})",
                body=f"Thiết bị {did} báo trạng thái checkpoint trên {(active_platform or 'MXH').upper()}. Hệ thống đã tự ngắt hàng đợi đăng/reply trên kênh này để bảo vệ tài khoản.",
                profile_id=final_profile,
                link_url=active_url[:300],
                meta={"device_id": did, "auth_state": "checkpoint", "platform": active_platform, "subtab": "mod_threads"},
                dedupe_key=f"chk:{did}",
                cooldown_sec=600 if prev_auth_state == "checkpoint" else 0,
            )
        elif clean_auth_val == "login_required" and prev_auth_state != "login_required":
            _insert_hub_notification_on_conn(
                db,
                category="checkpoint",
                severity="warn",
                title=f"⚠️ Cần đăng nhập lại ({final_label})",
                body=f"Profile Chrome {did} báo chưa đăng nhập {(active_platform or 'MXH').upper()}.",
                profile_id=final_profile,
                meta={"device_id": did, "auth_state": "login_required", "platform": active_platform},
                dedupe_key=f"login:{did}",
                cooldown_sec=900,
            )
        elif clean_auth_val == "ok" and prev_auth_state in ("checkpoint", "login_required"):
            db.execute(
                "UPDATE account_quotas SET paused_reason='', updated_at=? WHERE (device_id=? OR (profile_id=? AND profile_id != '')) AND paused_reason LIKE 'CHECKPOINT%'",
                (now, did, final_profile),
            )

        row = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
    res = _hydrate_device(row)
    res["channels_updated"] = channels_changed
    res["new_threads_comments"] = new_threads_cmts
    return res


def list_device_bindings(profile_id: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        if profile_id:
            rows = db.execute("SELECT * FROM profile_bindings WHERE profile_id=? ORDER BY last_seen_at DESC", (profile_id,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM profile_bindings ORDER BY last_seen_at DESC").fetchall()
    return [_hydrate_device(r) for r in rows]


def update_device_binding(device_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Update a Chrome device binding (shop assignment, machine name, or cleaned channels) without overwriting staff/accounts."""
    allowed = {"profile_id", "machine_name", "machine_label", "chrome_profile_dir", "chrome_profile_name"}
    updates: dict[str, Any] = {k: str(v or "").strip() for k, v in fields.items() if k in allowed}
    if "channels" in fields and isinstance(fields["channels"], list):
        updates["channels_json"] = json.dumps(fields["channels"], ensure_ascii=False)
    if not updates:
        raise ValueError("Không có trường nào hợp lệ để cập nhật.")
    updates["updated_at"] = _now()
    sets = ", ".join(f"{k}=?" for k in updates)
    with get_db(db_path) as db:
        cur = db.execute(f"UPDATE profile_bindings SET {sets} WHERE device_id=?", [*updates.values(), device_id.strip()])
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy thiết bị '{device_id}'")
        row = db.execute("SELECT * FROM profile_bindings WHERE device_id=?", (device_id.strip(),)).fetchone()
    return _hydrate_device(row)


def delete_device_binding(device_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM profile_bindings WHERE device_id=?", (device_id,))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy thiết bị '{device_id}'")
    return {"deleted": device_id}


def get_remote_selectors(db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT value_json, updated_at FROM remote_kv_config WHERE key='platform_selectors'").fetchone()
    if row:
        try:
            data = json.loads(row["value_json"] or "{}")
            data["updated_at"] = row["updated_at"]
            return data
        except Exception:
            pass
    return {"version": "default", "updated_at": ""}


def save_remote_selectors(selectors: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    now = _now()
    payload = dict(selectors or {})
    payload.setdefault("version", now)
    with get_db(db_path) as db:
        db.execute(
            "INSERT INTO remote_kv_config(key, value_json, updated_at) VALUES('platform_selectors', ?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (json.dumps(payload, ensure_ascii=False), now),
        )
    return {**payload, "updated_at": now}


def record_dom_drift_alert(
    platform: str, action: str, missing_key: str = "", url: str = "", staff_name: str = "", snapshot: dict[str, Any] | None = None, db_path: Path = DB_PATH
) -> dict[str, Any]:
    now = _now()
    with get_db(db_path) as db:
        cur = db.execute(
            "INSERT INTO dom_drift_alerts(platform, action, missing_key, url, staff_name, snapshot_json, status, created_at) VALUES(?,?,?,?,?,?,'open',?)",
            (platform, action, missing_key, url[:400], staff_name, json.dumps(snapshot or {}, ensure_ascii=False), now),
        )
        aid = cur.lastrowid
        _insert_hub_notification_on_conn(
            db,
            category="dom_drift",
            severity="warn",
            title=f"⚠️ Cảnh báo DOM_DRIFT ({(platform or 'MXH').upper()} · {action})",
            body=f"Không tìm thấy selector '{missing_key or 'unknown'}' tại {(url or platform)[:120]}",
            link_url=url[:300],
            meta={"alert_id": aid, "platform": platform, "action": action, "missing_key": missing_key},
            dedupe_key=f"drift:{platform}:{action}:{missing_key}",
            cooldown_sec=300,
        )
    return {"id": aid, "platform": platform, "action": action, "missing_key": missing_key, "created_at": now}


def list_dom_drift_alerts(limit: int = 30, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM dom_drift_alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["snapshot"] = json.loads(d.pop("snapshot_json", "{}") or "{}")
        except Exception:
            d["snapshot"] = {}
        out.append(d)
    return out


def get_telemetry_report(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """Aggregated AI-First telemetry report across Chrome Profiles: online/offline, auth, unread notifications/messages & channel metrics."""
    pid_filter = (profile_id or "").strip()
    all_profiles = list_profiles(db_path=db_path)
    if pid_filter:
        all_profiles = [p for p in all_profiles if p["id"] == pid_filter]
    devices = list_device_bindings(profile_id=pid_filter, db_path=db_path)

    total_unread_n = 0
    total_unread_m = 0
    unread_by_platform: dict[str, dict[str, int]] = {
        p: {"notifications": 0, "messages": 0, "total": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }
    metrics_by_platform: dict[str, dict[str, int]] = {
        p: {"followers": 0, "views": 0, "likes": 0, "pages_count": 0}
        for p in ("fb", "ig", "threads", "tiktok", "web")
    }

    for d in devices:
        ts = d.get("telemetry_summary") or {}
        total_unread_n += int(ts.get("total_unread_notifications", 0) or 0)
        total_unread_m += int(ts.get("total_unread_messages", 0) or 0)
        for plat, u in (ts.get("unread_by_platform") or {}).items():
            if plat in unread_by_platform:
                unread_by_platform[plat]["notifications"] += int(u.get("notifications", 0) or 0)
                unread_by_platform[plat]["messages"] += int(u.get("messages", 0) or 0)
                unread_by_platform[plat]["total"] = unread_by_platform[plat]["notifications"] + unread_by_platform[plat]["messages"]
        for plat, m in (ts.get("metrics_by_platform") or {}).items():
            if plat in metrics_by_platform:
                metrics_by_platform[plat]["followers"] += int(m.get("followers", 0) or 0)
                metrics_by_platform[plat]["views"] += int(m.get("views", 0) or 0)
                metrics_by_platform[plat]["likes"] += int(m.get("likes", 0) or 0)
                metrics_by_platform[plat]["pages_count"] += int(m.get("pages_count", 0) or 0)

    def _pack_dev(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "device_id": d["device_id"],
            "profile_id": d.get("profile_id", ""),
            "machine_label": d.get("machine_label", ""),
            "staff_name": d.get("staff_name", ""),
            "is_online": bool(d.get("is_online")),
            "auth_state": d.get("auth_state", "ok"),
            "active_platform": d.get("active_platform", ""),
            "active_url": d.get("active_url", ""),
            "accounts": d.get("accounts") or {},
            "last_action": d.get("last_action", ""),
            "last_seen_at": d.get("last_seen_at", ""),
            "telemetry_updated_at": d.get("telemetry_updated_at", ""),
            "notifications": d.get("notifications") or {},
            "metrics": d.get("metrics") or {},
            "telemetry_summary": d.get("telemetry_summary") or {},
        }

    profile_reports = []
    bound_dev_ids = set()
    for p in all_profiles:
        p_devs = [d for d in devices if d.get("profile_id") == p["id"]]
        for d in p_devs:
            bound_dev_ids.add(d["device_id"])
        p_online = sum(1 for d in p_devs if d.get("is_online"))
        p_offline = len(p_devs) - p_online
        p_auth = "ok"
        if any(d.get("auth_state") == "checkpoint" for d in p_devs):
            p_auth = "checkpoint"
        elif any(d.get("auth_state") == "login_required" for d in p_devs):
            p_auth = "login_required"
        elif not p_devs:
            p_auth = "no_device"

        p_unread_n = sum(int((d.get("telemetry_summary") or {}).get("total_unread_notifications", 0) or 0) for d in p_devs)
        p_unread_m = sum(int((d.get("telemetry_summary") or {}).get("total_unread_messages", 0) or 0) for d in p_devs)
        p_unread_plat: dict[str, dict[str, int]] = {}
        p_metrics_plat: dict[str, dict[str, int]] = {}
        latest_tel_at = ""
        for d in p_devs:
            ts = d.get("telemetry_summary") or {}
            if (d.get("telemetry_updated_at") or "") > latest_tel_at:
                latest_tel_at = d.get("telemetry_updated_at") or ""
            for plat, u in (ts.get("unread_by_platform") or {}).items():
                cur = p_unread_plat.setdefault(plat, {"notifications": 0, "messages": 0, "total": 0})
                cur["notifications"] += int(u.get("notifications", 0) or 0)
                cur["messages"] += int(u.get("messages", 0) or 0)
                cur["total"] = cur["notifications"] + cur["messages"]
            for plat, m in (ts.get("metrics_by_platform") or {}).items():
                cur = p_metrics_plat.setdefault(plat, {"followers": 0, "views": 0, "likes": 0, "pages_count": 0})
                cur["followers"] += int(m.get("followers", 0) or 0)
                cur["views"] += int(m.get("views", 0) or 0)
                cur["likes"] += int(m.get("likes", 0) or 0)
                cur["pages_count"] += int(m.get("pages_count", 0) or 0)

        profile_reports.append({
            "profile_id": p["id"],
            "profile_name": p["name"],
            "chrome_profile_dir": p.get("chrome_profile_dir", ""),
            "channels_count": len([c for c in (p.get("channels") or []) if c.get("active", True)]),
            "online_count": p_online,
            "offline_count": p_offline,
            "status": "online" if p_online > 0 else "offline",
            "auth_state": p_auth,
            "unread_notifications": p_unread_n,
            "unread_messages": p_unread_m,
            "total_unread": p_unread_n + p_unread_m,
            "unread_by_platform": p_unread_plat,
            "metrics_by_platform": p_metrics_plat,
            "telemetry_updated_at": latest_tel_at,
            "devices": [_pack_dev(d) for d in p_devs],
        })

    unbound_devices = [_pack_dev(d) for d in devices if d["device_id"] not in bound_dev_ids]

    return {
        "generated_at": _now(),
        "filter_profile_id": pid_filter,
        "summary": {
            "total_profiles": len(profile_reports),
            "online_profiles": sum(1 for pr in profile_reports if pr["online_count"] > 0),
            "offline_profiles": sum(1 for pr in profile_reports if pr["online_count"] == 0),
            "total_devices": len(devices),
            "online_devices": sum(1 for d in devices if d.get("is_online")),
            "offline_devices": sum(1 for d in devices if not d.get("is_online")),
            "auth_warnings": sum(1 for d in devices if d.get("auth_state") in ("login_required", "checkpoint")),
            "total_unread_notifications": total_unread_n,
            "total_unread_messages": total_unread_m,
            "total_unread": total_unread_n + total_unread_m,
            "unread_by_platform": unread_by_platform,
            "channel_metrics_by_platform": metrics_by_platform,
        },
        "profiles": profile_reports,
        "unbound_devices": unbound_devices,
    }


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


def _split_skill_sections(prompt_guide: str) -> tuple[str, str]:
    """Split a skill's prompt_guide into ([CORE] content, [DAILY_LEARNINGS] content)."""
    import re

    raw = (prompt_guide or "").strip()
    if not raw:
        return "", ""
    m = re.search(r"\[DAILY_LEARNINGS\]", raw, flags=re.IGNORECASE)
    if m:
        before = raw[: m.start()].strip()
        after = raw[m.end() :].strip()
    else:
        before = raw
        after = ""
    before = re.sub(r"^\s*\[CORE\]\s*", "", before, flags=re.IGNORECASE).strip()
    return before, after


def _compose_skill_sections(core_part: str, daily_part: str, force_tags: bool = False) -> str:
    c = (core_part or "").strip()
    d = (daily_part or "").strip()
    if d or force_tags:
        return f"[CORE]\n{c}\n\n[DAILY_LEARNINGS]\n{d}".strip()
    return c


def _serialize_skill_snapshot(row_or_dict: sqlite3.Row | dict[str, Any] | None) -> str:
    if not row_or_dict:
        return ""
    d = dict(row_or_dict)
    rules_val = d.get("rules")
    if rules_val is None:
        try:
            rules_val = json.loads(d.get("rules_json") or "{}")
        except Exception:
            rules_val = {}
    snap = {
        "id": str(d.get("id") or ""),
        "platform": str(d.get("platform") or ""),
        "name": str(d.get("name") or ""),
        "description": str(d.get("description") or ""),
        "template": str(d.get("template") or ""),
        "rules": rules_val if isinstance(rules_val, dict) else {},
        "prompt_guide": str(d.get("prompt_guide") or ""),
    }
    return json.dumps(snap, ensure_ascii=False, indent=2)


def _hydrate_skill_row(row: sqlite3.Row | dict[str, Any], latest_version_id: str = "", versions_count: int = 0) -> dict[str, Any]:
    d = dict(row)
    if "rules_json" in d:
        try:
            d["rules"] = json.loads(d.pop("rules_json", "{}") or "{}")
        except Exception:
            d["rules"] = {}
    core_sec, daily_sec = _split_skill_sections(d.get("prompt_guide") or "")
    d["core_guide"] = core_sec
    d["daily_learnings"] = daily_sec
    if latest_version_id:
        d["latest_version_id"] = latest_version_id
    d["versions_count"] = versions_count
    return d


def list_platform_skills(platform_name: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        if platform_name:
            rows = db.execute("SELECT * FROM platform_skills WHERE platform=? ORDER BY name", (platform_name,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM platform_skills ORDER BY platform, name").fetchall()
        ver_stats: dict[str, tuple[str, int]] = {}
        try:
            vrows = db.execute(
                "SELECT id, skill_id FROM skill_versions ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
            for vr in vrows:
                sk_id = vr["skill_id"]
                if sk_id not in ver_stats:
                    ver_stats[sk_id] = (vr["id"], 1)
                else:
                    ver_stats[sk_id] = (ver_stats[sk_id][0], ver_stats[sk_id][1] + 1)
        except sqlite3.OperationalError:
            pass
    out = []
    for r in rows:
        vid, vcnt = ver_stats.get(r["id"], ("", 0))
        out.append(_hydrate_skill_row(r, latest_version_id=vid, versions_count=vcnt))
    return out


def upsert_platform_skill(
    platform_name: str = "",
    name: str = "",
    description: str = "",
    template: str = "",
    rules: dict[str, Any] | None = None,
    prompt_guide: str = "",
    skill_id: str = "",
    daily_learnings: str | None = None,
    append_daily: bool = False,
    overwrite_core: bool = False,
    change_note: str = "",
    updated_by: str = "human",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Create or update a platform writing Skill with automatic `skill_versions` snapshotting
    and `[CORE]` vs `[DAILY_LEARNINGS]` section protection:
    - When updating an existing skill with `overwrite_core=False` (default for AI/MCP), `[CORE]`,
      `template`, `rules`, `name`, and `description` are strictly protected from accidental AI overwrite,
      while `[DAILY_LEARNINGS]` is updated/appended cleanly.
    - Every modification automatically snapshots `(content_before, content_after)` into `skill_versions`.
    """
    now = _now()
    with get_db(db_path) as db:
        sid = (skill_id or "").strip()
        prev_row = db.execute("SELECT * FROM platform_skills WHERE id=?", (sid,)).fetchone() if sid else None
        if not prev_row and not sid and platform_name and name:
            # Check if caller passed exact (platform, name) of an existing skill without skill_id
            prev_row = db.execute(
                "SELECT * FROM platform_skills WHERE platform=? AND LOWER(name)=LOWER(?)",
                (platform_name.strip().lower(), name.strip()),
            ).fetchone()
            if prev_row:
                sid = prev_row["id"]

        eff_plat = (platform_name or (prev_row["platform"] if prev_row else "")).strip().lower()
        if eff_plat not in PLATFORMS:
            raise ValueError(f"Nền tảng '{eff_plat}' không hợp lệ.")
        if not sid:
            sid = f"skill_{eff_plat}_{int(time.time()*1000)}_{random.randint(10,99)}"

        content_before = _serialize_skill_snapshot(prev_row)
        if prev_row:
            prev_core, prev_daily = _split_skill_sections(prev_row["prompt_guide"] or "")
            if not overwrite_core:
                # Strictly lock [CORE], name, description, template, rules against accidental AI overwrite
                final_core = prev_core
                final_name = prev_row["name"]
                final_desc = prev_row["description"]
                final_tmpl = prev_row["template"]
                final_rules_json = prev_row["rules_json"] or "{}"

                if daily_learnings is not None:
                    dl_clean = daily_learnings.strip()
                    final_daily = f"{prev_daily}\n{dl_clean}".strip() if (append_daily and prev_daily and dl_clean) else dl_clean
                elif prompt_guide and prompt_guide.strip():
                    _, in_daily = _split_skill_sections(prompt_guide)
                    if "[daily_learnings]" in prompt_guide.lower():
                        final_daily = f"{prev_daily}\n{in_daily}".strip() if (append_daily and prev_daily and in_daily) else in_daily
                    else:
                        # Plain prompt_guide passed without overwrite_core -> route into [DAILY_LEARNINGS] so [CORE] stays safe
                        pg_clean = prompt_guide.strip()
                        if pg_clean == prev_core:
                            final_daily = prev_daily
                        else:
                            final_daily = f"{prev_daily}\n{pg_clean}".strip() if (append_daily and prev_daily) else pg_clean
                else:
                    final_daily = prev_daily
                final_guide = _compose_skill_sections(final_core, final_daily, force_tags=bool(final_daily))
                auto_note = change_note.strip() or "Cập nhật [DAILY_LEARNINGS] (giữ nguyên [CORE])"
            else:
                if prompt_guide and prompt_guide.strip():
                    in_core, in_daily = _split_skill_sections(prompt_guide)
                else:
                    in_core, in_daily = prev_core, prev_daily
                if daily_learnings is not None:
                    dl_clean = daily_learnings.strip()
                    in_daily = f"{in_daily}\n{dl_clean}".strip() if (append_daily and in_daily and dl_clean) else dl_clean
                final_guide = _compose_skill_sections(
                    in_core,
                    in_daily,
                    force_tags=bool(in_daily or "[core]" in (prompt_guide or "").lower()),
                )
                final_name = name.strip() or prev_row["name"]
                final_desc = description.strip() if description != "" else prev_row["description"]
                final_tmpl = template if template != "" else prev_row["template"]
                final_rules_json = json.dumps(rules, ensure_ascii=False) if rules is not None else (prev_row["rules_json"] or "{}")
                auto_note = change_note.strip() or "Cập nhật toàn bộ Skill ([CORE] + cấu hình)"
        else:
            in_core, in_daily = _split_skill_sections(prompt_guide)
            if daily_learnings is not None and daily_learnings.strip():
                in_daily = f"{in_daily}\n{daily_learnings.strip()}".strip() if in_daily else daily_learnings.strip()
            final_guide = _compose_skill_sections(
                in_core,
                in_daily,
                force_tags=bool(in_daily or "[core]" in (prompt_guide or "").lower()),
            )
            final_name = name.strip() or "Skill mới"
            final_desc = description.strip()
            final_tmpl = template
            final_rules_json = json.dumps(rules or {}, ensure_ascii=False)
            auto_note = change_note.strip() or "Tạo mới Skill nền tảng"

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
            (sid, eff_plat, final_name, final_desc, final_tmpl, final_rules_json, final_guide, now),
        )
        row = db.execute("SELECT * FROM platform_skills WHERE id=?", (sid,)).fetchone()
        content_after = _serialize_skill_snapshot(row)

        created_vid = ""
        if content_before != content_after:
            created_vid = f"skv_{int(time.time()*1000)}_{random.randint(100,999)}"
            db.execute(
                """
                INSERT INTO skill_versions(id, skill_id, platform, content_before, content_after, change_note, updated_by, created_at)
                VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    created_vid,
                    sid,
                    eff_plat,
                    content_before,
                    content_after,
                    auto_note,
                    (updated_by or "human").strip() or "human",
                    now,
                ),
            )
        vcnt_row = db.execute("SELECT COUNT(*) FROM skill_versions WHERE skill_id=?", (sid,)).fetchone()
        vcnt = int(vcnt_row[0]) if vcnt_row else 0
        if not created_vid:
            last_v = db.execute(
                "SELECT id FROM skill_versions WHERE skill_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (sid,),
            ).fetchone()
            created_vid = last_v["id"] if last_v else ""
    out = _hydrate_skill_row(row, latest_version_id=created_vid, versions_count=vcnt)
    out["version_id"] = created_vid
    return out


def list_skill_versions(skill_id: str = "", limit: int = 30, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    lim = min(max(int(limit or 30), 1), 200)
    with get_db(db_path) as db:
        if skill_id and skill_id.strip():
            rows = db.execute(
                "SELECT * FROM skill_versions WHERE skill_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (skill_id.strip(), lim),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM skill_versions ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (lim,),
            ).fetchall()
    return [dict(r) for r in rows]


def rollback_platform_skill(
    skill_id: str,
    version_id: str = "",
    updated_by: str = "mcp_agent",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Restore a platform skill from a `skill_versions` snapshot (`content_before`, or `content_after` if initial creation)."""
    sid = (skill_id or "").strip()
    if not sid:
        raise ValueError("Thiếu skill_id cần khôi phục.")
    vid = (version_id or "").strip()
    now = _now()
    with get_db(db_path) as db:
        cur_row = db.execute("SELECT * FROM platform_skills WHERE id=?", (sid,)).fetchone()
        if not cur_row:
            raise KeyError(f"Không tìm thấy skill '{sid}'.")
        if vid:
            vrow = db.execute("SELECT * FROM skill_versions WHERE id=? AND skill_id=?", (vid, sid)).fetchone()
        else:
            vrow = db.execute(
                "SELECT * FROM skill_versions WHERE skill_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (sid,),
            ).fetchone()
        if not vrow:
            raise KeyError(f"Không tìm thấy phiên bản '{vid or 'gần nhất'}' của skill '{sid}'.")

        raw_target = (vrow["content_before"] or "").strip() or (vrow["content_after"] or "").strip()
        if not raw_target:
            raise ValueError(f"Snapshot '{vrow['id']}' không có dữ liệu để khôi phục.")
        snap = json.loads(raw_target)
        content_before = _serialize_skill_snapshot(cur_row)

        restored_plat = str(snap.get("platform") or cur_row["platform"]).strip().lower()
        restored_name = str(snap.get("name") or cur_row["name"]).strip()
        restored_desc = str(snap.get("description") or "")
        restored_tmpl = str(snap.get("template") or "")
        restored_rules_json = json.dumps(snap.get("rules") if isinstance(snap.get("rules"), dict) else {}, ensure_ascii=False)
        restored_guide = str(snap.get("prompt_guide") or "")

        db.execute(
            """
            UPDATE platform_skills
            SET platform=?, name=?, description=?, template=?, rules_json=?, prompt_guide=?, updated_at=?
            WHERE id=?
            """,
            (restored_plat, restored_name, restored_desc, restored_tmpl, restored_rules_json, restored_guide, now, sid),
        )
        updated_row = db.execute("SELECT * FROM platform_skills WHERE id=?", (sid,)).fetchone()
        content_after = _serialize_skill_snapshot(updated_row)

        rb_vid = f"skv_{int(time.time()*1000)}_{random.randint(100,999)}"
        db.execute(
            """
            INSERT INTO skill_versions(id, skill_id, platform, content_before, content_after, change_note, updated_by, created_at)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                rb_vid,
                sid,
                restored_plat,
                content_before,
                content_after,
                f"Rollback khôi phục từ phiên bản {vrow['id']}",
                (updated_by or "mcp_agent").strip(),
                now,
            ),
        )
        vcnt = int(db.execute("SELECT COUNT(*) FROM skill_versions WHERE skill_id=?", (sid,)).fetchone()[0])
    hydrated = _hydrate_skill_row(updated_row, latest_version_id=rb_vid, versions_count=vcnt)
    return {
        "ok": True,
        "skill_id": sid,
        "rolled_back_from_version_id": vrow["id"],
        "new_version_id": rb_vid,
        "skill": hydrated,
    }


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
    import re as _re

    created = []
    for idx, it in enumerate(items):
        plat = str(it.get("platform") or "fb").strip().lower()
        pmeta = dict(it.get("platform_meta")) if isinstance(it.get("platform_meta"), dict) else {}
        cap = str(it.get("caption") or "").strip()
        fc = str(it.get("first_comment") or pmeta.get("first_comment") or "").strip()
        photo_brief = str(it.get("photo_brief") or pmeta.get("photo_brief") or "").strip()

        if plat == "fb" and cap and it.get("auto_strip_links", True):
            urls_found = _re.findall(r"https?://\S+", cap)
            if urls_found:
                cleaned_cap = cap
                for u in urls_found:
                    cleaned_cap = cleaned_cap.replace(u, "")
                cap = _re.sub(r"\n{3,}", "\n\n", cleaned_cap).strip()
                if not fc:
                    fc = f"👉 Xem chi tiết / Đặt lịch tại đây: {urls_found[0]}"
                elif urls_found[0] not in fc:
                    fc = f"{fc}\n{urls_found[0]}".strip()

        if fc:
            pmeta["first_comment"] = fc
        if photo_brief:
            pmeta["photo_brief"] = photo_brief

        handoff_note = str(it.get("handoff_note") or "").strip()
        if not handoff_note and photo_brief:
            handoff_note = f"📸 Đề xuất ảnh/clip: {photo_brief}"

        has_media = bool(it.get("media") or it.get("image_path") or it.get("eagle_id"))
        fmt = str(it.get("post_format") or "single_image").strip()
        next_actor = str(it.get("next_actor") or "").strip()
        eff_status = str(it.get("status") or "draft").strip()
        if plat == "fb" and not has_media and fmt != "text_only" and not next_actor and eff_status in ("draft", "review"):
            next_actor = "anti"

        stime = str(it.get("scheduled_time") or "").strip()
        if not stime:
            base_min = 8 * 60 + 30 + (idx * 7) % 180
            stime = f"{base_min // 60:02d}:{base_min % 60:02d}"

        res = upsert_post(
            profile_id=it["profile_id"],
            platform_name=plat,
            channel_id=it.get("channel_id", ""),
            title=it.get("title", ""),
            caption=cap,
            pillar=it.get("pillar", "knowledge"),
            post_format=fmt,
            image_path=it.get("image_path", ""),
            media=it.get("media"),
            scheduled_date=it.get("scheduled_date", ""),
            scheduled_time=stime,
            status=eff_status,
            owner_agent=it.get("owner_agent", default_owner),
            assignee_id=it.get("assignee_id", default_assignee),
            notes=it.get("notes", ""),
            next_actor=next_actor,
            handoff_note=handoff_note,
            angle_note=it.get("angle_note", ""),
            cluster_id=it.get("cluster_id", ""),
            cluster_topic=it.get("cluster_topic", ""),
            platform_meta=pmeta,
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
    cluster_siblings: list[dict[str, Any]] = []
    latest_metrics: dict[str, Any] | None = None
    with get_db(db_path) as conn:
        if post.get("cluster_id"):
            sib_rows = conn.execute(
                "SELECT id, platform, channel_id, title, angle_note, status FROM posts WHERE cluster_id=? AND id<>? AND deleted_at='' ORDER BY id ASC",
                (post["cluster_id"], post["id"]),
            ).fetchall()
            cluster_siblings = [dict(r) for r in sib_rows]
        if post.get("channel_id"):
            m_row = conn.execute(
                "SELECT snapshot_date, followers, views, likes, posts_count, engagement, device_id FROM channel_metrics_daily WHERE profile_id=? AND channel_id=? ORDER BY snapshot_date DESC LIMIT 1",
                (post["profile_id"], post["channel_id"]),
            ).fetchone()
            if m_row:
                latest_metrics = dict(m_row)
    return {
        "post": post,
        "profile": {
            "id": prof["id"],
            "name": prof["name"],
            "brand_voice_baseline": prof.get("brand_voice", ""),
            "channel_persona": (ch_info or {}).get("persona", ""),
            "eagle_tag": prof.get("eagle_tag", ""),
            "channel": ch_info,
            "channel_latest_metrics": latest_metrics,
        },
        "cluster_siblings": cluster_siblings,
        "comments_history": comments,
        "revisions_history": post.get("revisions", []),
        "platform_skills": plat_skills,
        "knowledge_categories": list_knowledge_categories(db_path=db_path),
        "knowledge_vault": knowledge,
        "current_audit": audit,
        "creative_priority_rule": (
            "THỨ TỰ ƯU TIÊN KHI SỬA BÀI (KHÔNG GÒ BÓ SÁNG TẠO): "
            "(1) Yêu cầu mới nhất trong chat của Sếp + `post.angle_note` + `comments_history` là CAO NHẤT — tự do đổi Tone/Công thức/Angle theo ý Sếp và tránh lặp lỗi ở `revisions_history`; "
            "(2) Nếu kênh có `channel_persona` hoặc bài nằm trong chùm `cluster_siblings`, BẮT BUỘC viết đúng vai diễn riêng của kênh và KHÔNG lặp cấu trúc câu với các bài anh em trong chùm; "
            "(3) Với Threads dùng `platform_meta.thread_parts` cho chuỗi Tầng 2-3; với Facebook bỏ link vào `platform_meta.first_comment`; với TikTok tách `platform_meta.video_script` khỏi `caption`; "
            "(4) Giữ lan can kỹ thuật nền tảng (`platform_skills.rules` & từ cấm E-E-A-T trong `knowledge_vault`)."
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
            "2. Mọi sản phẩm tạo ra đều đẩy thẳng lên bàn (`posts`), ghi rõ `owner_agent` ('gemini', 'gpt' hoặc 'anti') và điền `handoff_note` tóm tắt ngắn điều vừa làm.\n"
            "3. Quy ước `next_actor` (đang tới lượt ai):\n"
            "   - `gemini`: chờ Gemini lên kế hoạch / viết bài / thẩm định nội dung.\n"
            "   - `gpt`: chờ ChatGPT viết / lên kế hoạch / chỉnh ảnh.\n"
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
    platform_meta: dict[str, Any] | None = None,
    cluster_id: str = "",
    cluster_topic: str = "",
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
    if platform_meta is not None:
        fields["platform_meta"] = platform_meta
    if cluster_id:
        fields["cluster_id"] = cluster_id
    if cluster_topic:
        fields["cluster_topic"] = cluster_topic
    return update_post(post_id, fields, db_path=db_path)


# ---------------------------------------------------------------------------
# Multi-Platform Scaling: Channel -> Chrome Routing, Topic Clusters & Daily Metrics
# ---------------------------------------------------------------------------

def _match_channel_to_device(ch: dict[str, Any] | None, devices: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not ch or not devices:
        return None
    # 1. Explicit device_id on channel
    explicit_did = str(ch.get("device_id") or "").strip()
    if explicit_did:
        online_hit = next((d for d in devices if d["device_id"] == explicit_did and d.get("is_online")), None)
        if online_hit:
            return online_hit
        any_hit = next((d for d in devices if d["device_id"] == explicit_did), None)
        if any_hit and any_hit.get("is_online"):
            return any_hit

    # 2. Explicit chrome_profile_dir on channel
    cdir = str(ch.get("chrome_profile_dir") or "").strip()
    if cdir:
        cdir_hit = next((d for d in devices if d.get("is_online") and d.get("chrome_profile_dir") == cdir), None)
        if cdir_hit:
            return cdir_hit

    # 3. Auto-match by handle / URL / name in device's discovered channels or accounts
    plat = str(ch.get("platform") or "").lower()
    ch_name = str(ch.get("name") or "").strip().lower()
    ch_url = str(ch.get("url") or "").strip().lower().rstrip("/")
    ch_handle = ch_name.lstrip("@")
    if "@" in ch_url:
        ch_handle = ch_url.split("@", 1)[1].split("/")[0].split("?")[0].lower()

    for d in [x for x in devices if x.get("is_online")]:
        for dch in (d.get("channels") or []):
            if str(dch.get("platform") or "").lower() != plat:
                continue
            dn = str(dch.get("name") or "").strip().lower()
            du = str(dch.get("url") or "").strip().lower().rstrip("/")
            if (ch_url and du and ch_url == du) or (ch_handle and (dn.lstrip("@") == ch_handle or f"@{ch_handle}" in du)) or (ch_name and dn == ch_name):
                return d
        d_acc = str((d.get("accounts") or {}).get(plat) or "").strip().lower()
        if d_acc and (d_acc.lstrip("@") == ch_handle or d_acc == ch_name):
            return d
    return None


def resolve_target_device_for_post(post: dict[str, Any], explicit_device_id: str = "", db_path: Path = DB_PATH) -> str:
    if explicit_device_id and explicit_device_id.strip():
        return explicit_device_id.strip()
    prof = get_profile(post["profile_id"], db_path=db_path)
    ch = next((c for c in (prof.get("channels") or []) if c.get("id") == post.get("channel_id")), None)
    all_devs = list_device_bindings(db_path=db_path)
    prof_devs = [d for d in all_devs if d.get("profile_id") == post["profile_id"]]

    matched = _match_channel_to_device(ch, prof_devs) or _match_channel_to_device(ch, all_devs)
    if matched:
        return matched["device_id"]

    online_prof = [d for d in prof_devs if d.get("is_online")]
    if online_prof:
        return online_prof[0]["device_id"]
    online_any = [d for d in all_devs if d.get("is_online")]
    if online_any:
        return online_any[0]["device_id"]
    raise ValueError("Hiện không có Chrome Profile nào đang Online để nhận bài. Hãy mở Chrome có gắn Extension trước.")


def batch_push_posts_to_chrome(
    profile_id: str = "",
    date_str: str = "",
    cluster_id: str = "",
    post_ids: list[str] | None = None,
    actor_name: str = "Content",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Route all approved posts for a shift/date/cluster simultaneously to each channel's exact Chrome Profile."""
    if post_ids:
        candidates = [get_post(pid, db_path=db_path) for pid in post_ids if str(pid).strip()]
    else:
        candidates = list_posts(date_str=date_str, profile_id=profile_id, status="approved", db_path=db_path)
        if cluster_id:
            candidates = [p for p in candidates if p.get("cluster_id") == cluster_id.strip()]
    if not candidates:
        return {"ok": True, "queued_count": 0, "queued": [], "skipped": []}

    queued = []
    skipped = []
    for p in candidates:
        try:
            dev_id = resolve_target_device_for_post(p, db_path=db_path)
            cmd = enqueue_ext_command(
                action="inject_post",
                payload={"post_id": p["id"]},
                device_id=dev_id,
                profile_id=p["profile_id"],
                created_by=actor_name,
                db_path=db_path,
            )
            update_post(p["id"], {"status": "filled"}, db_path=db_path)
            queued.append({"post_id": p["id"], "ref_code": p.get("ref_code", ""), "platform": p["platform"], "channel_id": p.get("channel_id", ""), "device_id": dev_id, "command_id": cmd["id"]})
        except Exception as exc:
            skipped.append({"post_id": p["id"], "ref_code": p.get("ref_code", ""), "error": str(exc)})
    return {"ok": True, "queued_count": len(queued), "queued": queued, "skipped": skipped}


def _next_cluster_id(conn: sqlite3.Connection, profile_id: str) -> str:
    prefix = _ensure_profile_prefix(conn, profile_id)
    rows = conn.execute("SELECT DISTINCT cluster_id FROM posts WHERE profile_id=? AND COALESCE(cluster_id, '') != ''", (profile_id,)).fetchall()
    max_num = 0
    tag = f"{prefix}-C"
    for r in rows:
        cid = (r["cluster_id"] or "").strip().upper()
        if cid.startswith(tag) and cid[len(tag):].isdigit():
            max_num = max(max_num, int(cid[len(tag):]))
    return f"{prefix}-C{max_num + 1:02d}"


def spawn_topic_cluster(
    profile_id: str,
    cluster_topic: str = "",
    variants: list[dict[str, Any]] | None = None,
    scheduled_date: str = "",
    pillar: str = "knowledge",
    shared_media: list[dict[str, Any]] | None = None,
    eagle_id: str = "",
    status: str = "draft",
    owner_agent: str = "anti",
    next_actor: str = "anti",
    assignee_id: str = "",
    platforms: list[str] | None = None,
    channel_ids: list[str] | None = None,
    topic: str = "",
    cluster_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """One-seed multi-channel spawner: either accepts explicit AI variants or auto-expands across all active Pages with per-channel Persona & native structures."""
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    seed_topic = (cluster_topic or topic or "").strip()
    if not seed_topic:
        raise ValueError("Chủ đề hạt giống (topic / cluster_topic) không được rỗng.")
    active_chs = [c for c in (prof.get("channels") or []) if c.get("active", True)]
    if platforms:
        plat_set = {str(p).lower() for p in platforms}
        active_chs = [c for c in active_chs if c.get("platform") in plat_set]
    if channel_ids:
        cid_set = {str(cid) for cid in channel_ids}
        active_chs = [c for c in active_chs if c.get("id") in cid_set]

    resolved_variants: list[dict[str, Any]] = []
    if isinstance(variants, list) and variants:
        resolved_variants = list(variants)
    else:
        target_chs = active_chs if active_chs else [{"id": "", "platform": "fb", "name": prof["name"], "persona": ""}]
        for ch in target_chs:
            pl = str(ch.get("platform") or "fb").lower()
            persona = str(ch.get("persona") or "").strip()
            angle_parts = [f"Chùm chủ đề: {seed_topic}"]
            if persona:
                angle_parts.append(f"Vai diễn kênh ({ch.get('name', pl)}): {persona}")
            else:
                angle_parts.append(f"Biến thể riêng cho kênh {ch.get('name', pl)} (không trùng câu chữ kênh khác)")
            default_meta: dict[str, Any] = {}
            if pl == "threads":
                default_meta = {"thread_parts": ["", ""]}
            elif pl == "fb":
                default_meta = {"first_comment": ""}
            elif pl == "tiktok":
                default_meta = {"video_script": ""}
            elif pl == "ig":
                default_meta = {"slide_notes": [""]}
            resolved_variants.append({
                "platform": pl,
                "channel_id": ch.get("id", ""),
                "title": f"[{ch.get('name') or pl.upper()}] {seed_topic}",
                "caption": "",
                "angle_note": " · ".join(angle_parts),
                "platform_meta": default_meta,
            })

    with get_db(db_path) as db:
        cid = cluster_id.strip().upper() if cluster_id and cluster_id.strip() else _next_cluster_id(db, pid)
    sdate = scheduled_date or dt.date.today().isoformat()
    created = []
    for idx, v in enumerate(resolved_variants):
        plat = str(v.get("platform") or "fb").lower()
        ch_id = str(v.get("channel_id") or "").strip()
        if not ch_id and v.get("channel_name"):
            needle = str(v["channel_name"]).strip().lower().lstrip("@")
            hit = next((c for c in (prof.get("channels") or []) if c.get("platform") == plat and needle in str(c.get("name") or "").lower()), None)
            if hit:
                ch_id = hit["id"]
        v_media = v.get("media") if isinstance(v.get("media"), list) else (shared_media or [])
        pmeta = _normalize_platform_meta(v.get("platform_meta") if isinstance(v.get("platform_meta"), dict) else {
            "thread_parts": v.get("thread_parts") if isinstance(v.get("thread_parts"), list) else [],
            "first_comment": v.get("first_comment", ""),
            "video_script": v.get("video_script", ""),
            "slide_notes": v.get("slide_notes") if isinstance(v.get("slide_notes"), list) else [],
        })
        mins = 8 * 60 + 30 + (idx * 25) % (12 * 60)
        default_time = f"{mins // 60:02d}:{mins % 60:02d}"
        post = upsert_post(
            profile_id=pid,
            platform_name=plat,
            channel_id=ch_id,
            title=str(v.get("title") or seed_topic),
            caption=str(v.get("caption") or ""),
            pillar=str(v.get("pillar") or pillar),
            post_format=str(v.get("post_format") or ("video_reels" if any(m.get("type") == "video" for m in v_media) else ("carousel" if len(v_media) > 1 else ("single_image" if v_media else ("video_reels" if plat == "tiktok" else "text_only"))))),
            eagle_id=str(v.get("eagle_id") or eagle_id),
            media=v_media,
            scheduled_date=str(v.get("scheduled_date") or sdate),
            scheduled_time=str(v.get("scheduled_time") or default_time),
            status=str(v.get("status") or status),
            owner_agent=owner_agent,
            assignee_id=assignee_id,
            next_actor=str(v.get("next_actor") or next_actor),
            handoff_note=str(v.get("handoff_note") or f"Chùm #{cid}: {seed_topic}"),
            angle_note=str(v.get("angle_note") or ""),
            cluster_id=cid,
            cluster_topic=seed_topic,
            platform_meta=pmeta,
            db_path=db_path,
        )
        created.append(post)
    post_agent_message(
        sender=owner_agent or "human",
        recipient="anti",
        topic="spawn_cluster",
        content=f"🧬 Chùm chủ đề #{cid} ({len(created)} bài) cho '{prof['name']}': {seed_topic}",
        db_path=db_path,
    )
    return {"ok": True, "profile_id": pid, "cluster_id": cid, "cluster_topic": seed_topic, "created_count": len(created), "posts": created}


def _match_metric_entry_to_channel(plat: str, raw_name: str, raw_url: str, channels: list[dict[str, Any]]) -> tuple[str, str]:
    plat_chs = [c for c in channels if c.get("platform") == plat and c.get("active", True)]
    clean_name = (raw_name or "").strip()
    clean_url = (raw_url or "").strip().lower().rstrip("/")
    handle = clean_name.lower().lstrip("@")
    if "@" in clean_url:
        handle = clean_url.split("@", 1)[1].split("/")[0].split("?")[0].lower()

    for c in plat_chs:
        cn = str(c.get("name") or "").strip()
        cu = str(c.get("url") or "").strip().lower().rstrip("/")
        if (clean_url and cu and clean_url == cu) or (handle and (cn.lower().lstrip("@") == handle or f"@{handle}" in cu)) or (clean_name and cn.lower() == clean_name.lower()):
            return c["id"], cn
    if len(plat_chs) == 1:
        return plat_chs[0]["id"], plat_chs[0].get("name") or clean_name
    fallback_id = f"auto_{plat}_{re.sub(r'[^a-z0-9]+', '_', (handle or clean_name or plat).lower()).strip('_')[:32]}" if 're' in globals() else f"auto_{plat}_{plat}"
    import re as _re
    fallback_id = f"auto_{plat}_{_re.sub(r'[^a-z0-9]+', '_', (handle or clean_name or plat).lower()).strip('_')[:32]}"
    return fallback_id, clean_name or PLATFORMS.get(plat, {}).get("label", plat.upper())


def _upsert_daily_metric_row(
    conn: sqlite3.Connection,
    snapshot_date: str,
    profile_id: str,
    channel_id: str,
    channel_name: str,
    platform_name: str,
    device_id: str,
    followers: int,
    views: int,
    likes: int,
    posts_count: int = 0,
    engagement: int = 0,
    extra: dict[str, Any] | None = None,
) -> None:
    ex = extra or {}
    has_extra_signal = any(
        int(ex.get(k) or 0) > 0
        for k in (
            "video_views", "video_time_ms", "page_visits", "engagements",
            "post_clicks", "inbox_threads", "new_conversations",
            "follows", "unfollows", "organic_views", "paid_views",
        )
    ) or bool(ex.get("live_posts"))
    if followers <= 0 and views <= 0 and likes <= 0 and posts_count <= 0 and engagement <= 0 and not has_extra_signal:
        return
    now = _now()
    prev = conn.execute(
        "SELECT followers, views, likes, posts_count, engagement, extra_json FROM channel_metrics_daily WHERE snapshot_date=? AND profile_id=? AND channel_id=?",
        (snapshot_date, profile_id, channel_id),
    ).fetchone()
    is_authoritative_api = (device_id == "graph_api" or ex.get("source") == "graph_api")
    f_val = followers if followers > 0 else (int(prev["followers"]) if prev else 0)
    v_val = views if (is_authoritative_api or views > 0) else (int(prev["views"]) if prev else 0)
    l_val = likes if likes > 0 else (int(prev["likes"]) if prev else 0)
    p_val = posts_count if posts_count > 0 else (int(prev["posts_count"]) if prev else 0)
    e_val = engagement if (is_authoritative_api or engagement > 0) else (int(prev["engagement"]) if prev else 0)
    merged_extra = ex
    if prev and prev["extra_json"]:
        try:
            prev_ex = json.loads(prev["extra_json"] or "{}")
            if isinstance(prev_ex, dict):
                # Preserve live_posts on today's row if an incremental update didn't pass it
                if not ex.get("live_posts") and prev_ex.get("live_posts"):
                    merged_extra = {**prev_ex, **ex, "live_posts": prev_ex["live_posts"]}
                else:
                    merged_extra = {**prev_ex, **ex}
        except Exception:
            merged_extra = ex
    conn.execute(
        """
        INSERT INTO channel_metrics_daily(snapshot_date, profile_id, channel_id, channel_name, platform, device_id, followers, views, likes, posts_count, engagement, extra_json, updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(snapshot_date, profile_id, channel_id) DO UPDATE SET
            channel_name=excluded.channel_name,
            platform=excluded.platform,
            device_id=CASE WHEN excluded.device_id != '' THEN excluded.device_id ELSE channel_metrics_daily.device_id END,
            followers=excluded.followers,
            views=excluded.views,
            likes=excluded.likes,
            posts_count=excluded.posts_count,
            engagement=excluded.engagement,
            extra_json=excluded.extra_json,
            updated_at=excluded.updated_at
        """,
        (snapshot_date, profile_id, channel_id, channel_name, platform_name, device_id, f_val, v_val, l_val, p_val, e_val, json.dumps(merged_extra, ensure_ascii=False), now),
    )


_GARBAGE_SCRAPED_CHANNEL_NAMES = {
    "bang dieu khien danh cho doanh nghiep",
    "meta business suite",
    "business suite",
    "quan ly trang",
    "trang cua ban",
    "tat ca",
    "trang chu",
    "home",
    "for you",
    "danh cho ban",
    "following",
    "dang theo doi",
    "activity",
    "hoat dong",
    "notifications",
    "thong bao",
    "messages",
    "tin nhan",
    "explore",
    "kham pha",
    "search",
    "tim kiem",
    "login",
    "dang nhap",
}


def _is_valid_scraped_profile_source(pl_code: str, raw_name: str, raw_url: str) -> bool:
    """Reject home-feed / FYP / activity / generic UI DOM scrapes that pollute channel metrics with random strangers' counts."""
    nm_norm = _norm_ascii_text(raw_name or "").strip()
    if nm_norm in _GARBAGE_SCRAPED_CHANNEL_NAMES:
        return False
    u = (raw_url or "").split("?")[0].split("#")[0].rstrip("/").lower()
    if pl_code in ("threads", "tiktok"):
        # Must either come from an explicit /@handle profile URL or carry an explicit @handle account_name
        has_at_url = "/@" in u
        has_handle_name = bool((raw_name or "").strip().startswith("@") and len((raw_name or "").strip()) >= 3)
        if not has_at_url and not has_handle_name:
            return False
        if any(u.endswith(bad) for bad in ("/activity", "/foryou", "/following", "/explore", "/search", "/messages", "/upload")):
            return False
    elif pl_code == "ig":
        if any(x in u for x in ("/accounts/", "/explore", "/reels", "/direct", "/stories")) or u.endswith("instagram.com"):
            return False
    elif pl_code == "fb":
        if not nm_norm or any(x in u for x in ("business.facebook.com", "/pages/", "/notifications", "/messages", "/bookmarks", "/watch", "/reel")):
            if not nm_norm or nm_norm in _GARBAGE_SCRAPED_CHANNEL_NAMES:
                return False
    return True


def _auto_ingest_device_channel_metrics(
    conn: sqlite3.Connection,
    profile_id: str,
    device_id: str,
    metrics: dict[str, Any],
    device_channels: list[dict[str, Any]] | None = None,
    device_accounts: dict[str, str] | None = None,
) -> None:
    today_str = dt.date.today().isoformat()
    # Preload tokenized FB channel IDs so DOM scrapes never overwrite official Meta Graph API channels
    tokenized_fb_cids: set[str] = set()
    for pr in conn.execute("SELECT channels_json FROM profiles").fetchall():
        try:
            for c in json.loads(pr["channels_json"] or "[]"):
                if c.get("platform") == "fb" and c.get("access_token") and (c.get("page_id") or c.get("asset_id")):
                    tokenized_fb_cids.add(str(c.get("id") or ""))
        except Exception:
            pass

    def _record_one(pl_code: str, raw_name: str, raw_url: str, flw: int, vws: int, lks: int, pcnt: int = 0, eng: int = 0) -> None:
        if flw <= 0 and vws <= 0 and lks <= 0 and pcnt <= 0 and eng <= 0:
            return
        if not _is_valid_scraped_profile_source(pl_code, raw_name, raw_url):
            return
        resolved_pid, resolved_cid, resolved_cname = resolve_incoming_asset_project(
            conn,
            platform_name=pl_code,
            raw_name=raw_name,
            raw_url=raw_url,
            device_id=device_id,
            fallback_profile_id=profile_id,
        )
        if not resolved_pid or not resolved_cid:
            return
        if resolved_cid.startswith("auto_") and _norm_ascii_text(resolved_cname) in _GARBAGE_SCRAPED_CHANNEL_NAMES:
            return
        if pl_code == "fb" and resolved_cid in tokenized_fb_cids:
            return
        _upsert_daily_metric_row(
            conn, today_str, resolved_pid, resolved_cid, resolved_cname,
            pl_code, device_id, flw, vws, lks, pcnt, eng,
            extra={"source": "chrome_dom"},
        )

    # 1. Explicit per-channel metrics list if extension sent metrics["channel_metrics"]
    ch_list = metrics.get("channel_metrics") if isinstance(metrics.get("channel_metrics"), list) else []
    for cm in ch_list:
        if not isinstance(cm, dict):
            continue
        pl = _norm_telemetry_platform(cm.get("platform") or "")
        if not pl:
            continue
        if isinstance(cm.get("pages"), list) and cm["pages"]:
            for pg in cm["pages"]:
                if isinstance(pg, dict):
                    _record_one(pl, str(pg.get("name") or ""), str(pg.get("url") or ""), int(pg.get("followers") or 0), int(pg.get("views") or 0), int(pg.get("likes") or 0))
        cm_name = str(cm.get("name") or cm.get("account_name") or "").strip()
        cm_flw, cm_vws, cm_lks = int(cm.get("followers") or 0), int(cm.get("views") or 0), int(cm.get("likes") or 0)
        if cm_name or not cm.get("pages"):
            _record_one(pl, cm_name, str(cm.get("url") or ""), cm_flw, cm_vws, cm_lks, int(cm.get("posts_count") or 0), int(cm.get("engagement") or 0))

    # 2. Platform-keyed metrics from extension drivers (fb, threads, tiktok, ig)
    for k, m in metrics.items():
        pl = _norm_telemetry_platform(k)
        if not pl or not isinstance(m, dict):
            continue
        if isinstance(m.get("pages"), list) and m["pages"]:
            for pg in m["pages"]:
                if isinstance(pg, dict):
                    _record_one(pl, str(pg.get("name") or ""), str(pg.get("url") or ""), int(pg.get("followers") or 0), int(pg.get("views") or 0), int(pg.get("likes") or 0))
                # Do NOT blindly pass device_accounts[pl] when URL is a home feed — only trust explicit scraped account_name!
        acc_name = str(m.get("account_name") or "").strip()
        acc_url = str(m.get("url") or "").strip()
        _record_one(pl, acc_name, acc_url, int(m.get("followers") or 0), int(m.get("views") or 0), int(m.get("likes") or 0))


def record_channel_metrics_snapshot(
    profile_id: str,
    items: list[dict[str, Any]],
    snapshot_date: str = "",
    device_id: str = "",
    source: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    sdate = (snapshot_date or "").strip() or dt.date.today().isoformat()
    prof_channels = prof.get("channels") or []
    recorded = 0
    with get_db(db_path) as db:
        for it in (items or []):
            if not isinstance(it, dict):
                continue
            cid = str(it.get("channel_id") or "").strip()
            cname = str(it.get("channel_name") or it.get("name") or "").strip()
            matched = next((c for c in prof_channels if c.get("id") == cid), None) if cid else None
            pl = str(it.get("platform") or (matched.get("platform") if matched else "fb")).lower()
            if pl not in PLATFORMS:
                continue
            if cid:
                if matched and not cname:
                    cname = matched.get("name", "")
            else:
                cid, cname = _match_metric_entry_to_channel(pl, cname, str(it.get("url") or ""), prof_channels)
            _upsert_daily_metric_row(
                db, sdate, pid, cid, cname or cid, pl, str(it.get("device_id") or device_id),
                int(it.get("followers") or 0), int(it.get("views") or 0), int(it.get("likes") or 0),
                int(it.get("posts_count") or 0), int(it.get("engagement") or 0),
                extra={"source": source} if source else None,
            )
            recorded += 1
    return {"ok": True, "profile_id": pid, "snapshot_date": sdate, "recorded_count": recorded}


def get_channel_metrics_dashboard(profile_id: str = "", days: int = 14, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Daily Channel Performance & Growth Dashboard for Content team and Anti AI daily review."""
    days = max(3, min(int(days or 14), 90))
    today = dt.date.today()
    today_str = today.isoformat()
    start_str = (today - dt.timedelta(days=days)).isoformat()
    d7_str = (today - dt.timedelta(days=7)).isoformat()

    profiles = list_profiles(db_path=db_path)
    if profile_id and profile_id.strip():
        resolved_pid = get_profile(profile_id, db_path=db_path)["id"]
        profiles = [p for p in profiles if p["id"] == resolved_pid]

    devices = list_device_bindings(db_path=db_path)
    with get_db(db_path) as db:
        if len(profiles) == 1:
            m_rows = db.execute(
                "SELECT * FROM channel_metrics_daily WHERE profile_id=? AND snapshot_date >= ? ORDER BY snapshot_date ASC",
                (profiles[0]["id"], start_str),
            ).fetchall()
            p_rows = db.execute(
                "SELECT profile_id, channel_id, platform, status, scheduled_date FROM posts WHERE profile_id=? AND COALESCE(deleted_at, '') = '' AND scheduled_date >= ?",
                (profiles[0]["id"], d7_str),
            ).fetchall()
        else:
            m_rows = db.execute(
                "SELECT * FROM channel_metrics_daily WHERE snapshot_date >= ? ORDER BY snapshot_date ASC",
                (start_str,),
            ).fetchall()
            p_rows = db.execute(
                "SELECT profile_id, channel_id, platform, status, scheduled_date FROM posts WHERE COALESCE(deleted_at, '') = '' AND scheduled_date >= ?",
                (d7_str,),
            ).fetchall()

    by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in m_rows:
        d = dict(r)
        by_key.setdefault((d["profile_id"], d["channel_id"]), []).append(d)

    channel_cards = []
    tot_followers = 0
    tot_views = 0
    tot_likes = 0
    tot_delta_flw_7d = 0
    tot_delta_views_7d = 0

    for pr in profiles:
        pid = pr["id"]
        chs = [c for c in (pr.get("channels") or []) if c.get("active", True)]
        prof_devs = [d for d in devices if d.get("profile_id") == pid]
        seen_cids = set()
        for ch in chs:
            cid = ch["id"]
            seen_cids.add(cid)
            series = by_key.get((pid, cid), [])
            latest = series[-1] if series else None
            prev_1d = series[-2] if len(series) >= 2 else None
            base_7d = next((s for s in series if s["snapshot_date"] >= d7_str), series[0] if series else None)

            flw = int(latest["followers"]) if latest else 0
            vws = int(latest["views"]) if latest else 0
            lks = int(latest["likes"]) if latest else 0
            d1_flw = (flw - int(prev_1d["followers"])) if (latest and prev_1d) else 0
            d1_vws = (vws - int(prev_1d["views"])) if (latest and prev_1d) else 0
            d7_flw = (flw - int(base_7d["followers"])) if (latest and base_7d and base_7d is not latest) else d1_flw
            d7_vws = (vws - int(base_7d["views"])) if (latest and base_7d and base_7d is not latest) else d1_vws

            same_plat_cnt = sum(1 for x in chs if x.get("platform") == ch.get("platform"))
            ch_posts_7d = [
                p for p in p_rows
                if p["profile_id"] == pid and p["scheduled_date"] <= today_str and (
                    p["channel_id"] == cid or (same_plat_cnt == 1 and not p["channel_id"] and p["platform"] == ch["platform"])
                )
            ]
            posted_7d = sum(1 for p in ch_posts_7d if p["status"] == "posted")
            planned_7d = len(ch_posts_7d)

            matched_dev = _match_channel_to_device(ch, prof_devs) or _match_channel_to_device(ch, devices)
            if not latest:
                health = "no_data"
            elif d7_flw > 0 or d7_vws > 0:
                health = "growing"
            elif posted_7d == 0 and planned_7d == 0:
                health = "under_posting"
            else:
                health = "steady"

            tot_followers += flw
            tot_views += vws
            tot_likes += lks
            tot_delta_flw_7d += d7_flw
            tot_delta_views_7d += d7_vws

            sum_views_7d = sum(int(s["views"]) for s in series if s["snapshot_date"] >= d7_str)
            hist_items = []
            sum_vv_7d = 0
            sum_vtime_7d = 0
            sum_visits_7d = 0
            sum_eng_7d = 0
            sum_clicks_7d = 0
            sum_inbox_7d = 0
            sum_fol_7d = 0
            sum_unfol_7d = 0
            sum_org_views_7d = 0
            sum_paid_views_7d = 0
            sum_nonfol_views_7d = 0
            sum_new_conv_7d = 0
            sum_vid_30s_7d = 0
            live_posts: list[dict[str, Any]] = []
            latest_source = ""
            for s in series[-days:]:
                try:
                    ex = json.loads(s["extra_json"] or "{}") if "extra_json" in s.keys() else {}
                except Exception:
                    ex = {}
                if ex.get("source"):
                    latest_source = str(ex.get("source"))
                if isinstance(ex.get("live_posts"), list) and ex["live_posts"]:
                    live_posts = ex["live_posts"]
                s_views = int(s["views"])
                vv = int(ex.get("video_views") or 0)
                vv_org = int(ex.get("video_views_organic") or 0)
                vv_paid = int(ex.get("video_views_paid") or 0)
                v30s = int(ex.get("video_complete_30s") or 0)
                vtime = int(ex.get("video_time_ms") or 0)
                visits = int(ex.get("page_visits") or 0)
                eng = int(s["engagement"] or ex.get("engagements") or 0) if "engagement" in s.keys() else int(ex.get("engagements") or 0)
                clks = int(ex.get("post_clicks") or 0)
                lnk_clks = int(ex.get("link_clicks") or 0)
                oth_clks = int(ex.get("other_clicks") or 0)
                inb = int(ex.get("inbox_threads") or 0)
                new_cv = int(ex.get("new_conversations") or 0)
                fol = int(ex.get("follows") or 0)
                unfol = int(ex.get("unfollows") or 0)
                has_ads_bd = ("organic_views" in ex or "paid_views" in ex)
                org_v = int(ex.get("organic_views") or 0) if has_ads_bd else s_views
                paid_v = int(ex.get("paid_views") or 0) if has_ads_bd else 0
                if has_ads_bd and (org_v + paid_v) == 0 and s_views > 0:
                    org_v = s_views
                nonfol_v = int(ex.get("non_follower_views") or 0)
                fol_v = int(ex.get("follower_views") or 0)
                if s["snapshot_date"] >= d7_str:
                    sum_vv_7d += vv
                    sum_vtime_7d += vtime
                    sum_visits_7d += visits
                    sum_eng_7d += eng
                    sum_clicks_7d += clks
                    sum_inbox_7d += inb
                    sum_new_conv_7d += new_cv
                    sum_fol_7d += fol
                    sum_unfol_7d += unfol
                    sum_org_views_7d += org_v
                    sum_paid_views_7d += paid_v
                    sum_nonfol_views_7d += nonfol_v
                    sum_vid_30s_7d += v30s
                hist_items.append({
                    "date": s["snapshot_date"],
                    "followers": int(s["followers"]),
                    "views": s_views,
                    "organic_views": org_v,
                    "paid_views": paid_v,
                    "non_follower_views": nonfol_v,
                    "follower_views": fol_v,
                    "likes": int(s["likes"]),
                    "video_views": vv,
                    "video_views_organic": vv_org,
                    "video_views_paid": vv_paid,
                    "video_complete_30s": v30s,
                    "video_time_ms": vtime,
                    "page_visits": visits,
                    "engagements": eng,
                    "post_clicks": clks,
                    "link_clicks": lnk_clks,
                    "other_clicks": oth_clks,
                    "inbox_threads": inb,
                    "new_conversations": new_cv,
                    "follows": fol,
                    "unfollows": unfol,
                })

            has_api_token = bool(ch.get("has_token") and ch.get("page_id"))
            data_source = "graph_api" if (has_api_token or latest_source == "graph_api") else (latest_source or ("chrome_dom" if latest else "no_data"))
            channel_cards.append({
                "profile_id": pid,
                "profile_name": pr["name"],
                "channel_id": cid,
                "channel_name": ch.get("name", ""),
                "platform": ch.get("platform", "fb"),
                "url": ch.get("url", ""),
                "persona": ch.get("persona", ""),
                "has_api_token": has_api_token,
                "token_health": ch.get("token_health", ""),
                "data_source": data_source,
                "device_id": ch.get("device_id", "") or (matched_dev["device_id"] if matched_dev else (latest["device_id"] if latest else "")),
                "configured_device_id": ch.get("device_id", ""),
                "matched_device_id": matched_dev["device_id"] if matched_dev else (latest["device_id"] if latest else ""),
                "matched_chrome_label": f"{matched_dev.get('machine_name') or ''} · {matched_dev.get('chrome_profile_name') or matched_dev.get('chrome_profile_dir') or ''}".strip(" ·") if matched_dev else "",
                "is_chrome_online": bool(matched_dev and matched_dev.get("is_online")),
                "has_metrics": bool(latest),
                "followers": flw,
                "views": sum_views_7d if (ch.get("platform") == "fb" and sum_views_7d > 0) else vws,
                "likes": lks,
                "sum_views_7d": sum_views_7d,
                "sum_organic_views_7d": sum_org_views_7d,
                "sum_paid_views_7d": sum_paid_views_7d,
                "sum_non_follower_views_7d": sum_nonfol_views_7d,
                "sum_video_views_7d": sum_vv_7d,
                "sum_video_complete_30s_7d": sum_vid_30s_7d,
                "sum_video_time_ms_7d": sum_vtime_7d,
                "sum_page_visits_7d": sum_visits_7d,
                "sum_engagements_7d": sum_eng_7d,
                "sum_post_clicks_7d": sum_clicks_7d,
                "sum_inbox_7d": sum_inbox_7d,
                "sum_new_conversations_7d": sum_new_conv_7d,
                "sum_follows_7d": sum_fol_7d,
                "sum_unfollows_7d": sum_unfol_7d,
                "live_posts": live_posts,
                "delta_1d_followers": d1_flw,
                "delta_1d_views": d1_vws,
                "delta_7d_followers": d7_flw,
                "delta_7d_views": d7_vws,
                "delta_1d": {"followers": d1_flw, "views": d1_vws},
                "delta_7d": {"followers": d7_flw, "views": d7_vws},
                "posts_7d": posted_7d if posted_7d > 0 else planned_7d,
                "posted_7d": posted_7d,
                "planned_7d": planned_7d,
                "health": health,
                "latest_date": latest["snapshot_date"] if latest else "",
                "last_snapshot_date": latest["snapshot_date"] if latest else "",
                "updated_at": latest["updated_at"] if latest else "",
                "history": hist_items,
            })

    return {
        "generated_at": _now(),
        "days": days,
        "summary": {
            "channels_total": len(channel_cards),
            "channels_with_data": sum(1 for c in channel_cards if c["last_snapshot_date"]),
            "channels_growing": sum(1 for c in channel_cards if c["health"] == "growing"),
            "channels_under_posting": sum(1 for c in channel_cards if c["health"] == "under_posting"),
            "total_followers": tot_followers,
            "total_views": tot_views,
            "total_likes": tot_likes,
            "delta_7d_followers": tot_delta_flw_7d,
            "delta_7d_views": tot_delta_views_7d,
        },
        "channels": channel_cards,
    }


# ---------------------------------------------------------------------------
# 3-Module Platform Specialization Engine:
#   1. Facebook Multi-Fanpage Graph API (System User Token) + First Comment + Hybrid Fallback
#   2. Threads Live Comment Radar + Auto-Pilot / Co-Pilot AI Reply Supervision
#   3. TikTok / Eagle Video -> 1-Click Cross-Post to Facebook Reels
# ---------------------------------------------------------------------------

def _get_raw_profile_channels(profile_id: str, db_path: Path = DB_PATH) -> tuple[str, str, list[dict[str, Any]]]:
    with get_db(db_path) as db:
        resolved = _resolve_profile_id(db, profile_id)
        row = db.execute("SELECT id, name, accounts_json, urls_json, channels_json FROM profiles WHERE id=?", (resolved,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy dự án '{profile_id}'")
    try:
        chs = json.loads(row["channels_json"] or "[]")
        if not isinstance(chs, list):
            chs = []
    except Exception:
        chs = []
    if not chs:
        try:
            accounts = json.loads(row["accounts_json"] or "{}")
            urls = json.loads(row["urls_json"] or "{}")
        except Exception:
            accounts, urls = {}, {}
        for plat, acc_name in (accounts or {}).items():
            if plat in PLATFORMS and str(acc_name).strip():
                chs.append({
                    "id": f"ch_{plat}_main",
                    "platform": plat,
                    "name": str(acc_name).strip(),
                    "url": urls.get(plat) or PLATFORMS[plat]["composer_url"],
                    "active": True,
                })
    return row["id"], row["name"], chs


def exchange_fb_long_lived_user_token(
    user_token: str,
    app_id: str,
    app_secret: str,
) -> dict[str, Any]:
    """
    Exchange a short-lived Meta User Access Token (1-2h) into a 60-day Long-Lived User Token.
    When `/v21.0/me/accounts` is called with a Long-Lived User Token, Meta issues NEVER-EXPIRING
    child Page Access Tokens (`expires_at = 0`) for every managed Fanpage.
    """
    clean_tok = (user_token or "").strip()
    clean_aid = (app_id or "").strip()
    clean_sec = (app_secret or "").strip()
    if not clean_tok or not clean_aid or not clean_sec:
        raise ValueError("Cần đủ User Access Token, App ID và App Secret để đổi sang Long-Lived Token.")
    resp = _graph_api_request(
        "https://graph.facebook.com/v21.0/oauth/access_token",
        method="GET",
        form_fields={
            "grant_type": "fb_exchange_token",
            "client_id": clean_aid,
            "client_secret": clean_sec,
            "fb_exchange_token": clean_tok,
        },
    )
    new_tok = str(resp.get("access_token") or "").strip()
    if not new_tok:
        raise RuntimeError("Meta Graph API không trả về Long-Lived Access Token mới.")
    expires_in = int(resp.get("expires_in") or 0)
    exp_iso = (
        (dt.datetime.now() + dt.timedelta(seconds=expires_in)).isoformat(timespec="seconds")
        if expires_in > 0
        else "never"
    )
    return {
        "access_token": new_tok,
        "expires_in": expires_in,
        "expires_at": exp_iso,
        "token_kind": "user_long_lived",
    }


def _resolve_fb_page_from_user_or_page_token(
    raw_token: str,
    target_page_id: str = "",
    target_channel_name: str = "",
    app_id: str = "",
    app_secret: str = "",
) -> dict[str, str]:
    """
    Accept either a Facebook User Access Token OR a direct Page Access Token:
    - Optional `app_id` + `app_secret` first exchanges User Token -> Long-Lived User Token -> Never-Expiring Page Token.
    - Queries `/v21.0/me/accounts` to extract the exact child `Page Access Token` + numeric `page_id` matching
      `target_page_id` or `target_channel_name`.
    - Falls back to `/v21.0/me` if `raw_token` is already a single Fanpage's Page Access Token.
    """
    tok = (raw_token or "").strip()
    if not tok:
        return {}
    token_kind = "page_or_user_token"
    if (app_id or "").strip() and (app_secret or "").strip():
        ex = exchange_fb_long_lived_user_token(tok, app_id, app_secret)
        tok = ex["access_token"]
        token_kind = "page_never_expire"

    want_pid = (target_page_id or "").strip()
    want_norm = _norm_ascii_text(target_channel_name or "")

    try:
        resp = _graph_api_request(
            "https://graph.facebook.com/v21.0/me/accounts",
            method="GET",
            form_fields={"fields": "id,name,access_token,link", "limit": "100", "access_token": tok},
        )
        pages = resp.get("data") if isinstance(resp.get("data"), list) else []
    except Exception:
        pages = []

    if pages:
        chosen = None
        if want_pid:
            chosen = next((p for p in pages if str(p.get("id") or "").strip() == want_pid), None)
        if not chosen and want_norm:
            chosen = next((p for p in pages if _norm_ascii_text(str(p.get("name") or "")) == want_norm), None)
        if not chosen and want_norm:
            chosen = next(
                (
                    p for p in pages
                    if want_norm in _norm_ascii_text(str(p.get("name") or ""))
                    or _norm_ascii_text(str(p.get("name") or "")) in want_norm
                ),
                None,
            )
        if not chosen and len(pages) == 1:
            chosen = pages[0]
        if chosen:
            return {
                "page_id": str(chosen.get("id") or want_pid).strip(),
                "page_name": str(chosen.get("name") or "").strip(),
                "access_token": str(chosen.get("access_token") or tok).strip(),
                "token_kind": token_kind if token_kind == "page_never_expire" else "page_from_user_token",
            }

    # Check if raw_token is already a direct Page Access Token
    try:
        me = _graph_api_request(
            "https://graph.facebook.com/v21.0/me",
            method="GET",
            form_fields={"fields": "id,name,category", "access_token": tok},
        )
        if me.get("id") and (me.get("category") or not pages):
            # Only overwrite page_id from /me if it's actually a Page (has category) or matches want_pid
            me_id = str(me["id"]).strip()
            if me.get("category") or (want_pid and me_id == want_pid) or not want_pid:
                return {
                    "page_id": me_id if (me.get("category") or not want_pid) else want_pid,
                    "page_name": str(me.get("name") or "").strip(),
                    "access_token": tok,
                    "token_kind": "page_token",
                }
    except Exception:
        pass

    return {"page_id": want_pid, "access_token": tok, "token_kind": token_kind}


def set_channel_credentials(
    profile_id: str,
    channel_id: str,
    page_id: str | None = None,
    access_token: str | None = None,
    clear_token: bool = False,
    reply_mode: str | None = None,
    persona: str | None = None,
    device_id: str | None = None,
    app_id: str = "",
    app_secret: str = "",
    resolve_user_token: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Update per-channel Meta User/Page Token / Threads Token, Page ID, Reply Mode (autopilot|copilot), or Persona without exposing raw tokens."""
    pid, _, chs = _get_raw_profile_channels(profile_id, db_path=db_path)
    found = False
    for ch in chs:
        if str(ch.get("id") or "") == str(channel_id).strip():
            found = True
            eff_pid = str(page_id).strip() if page_id is not None else str(ch.get("page_id") or ch.get("asset_id") or "").strip()
            if clear_token:
                ch["access_token"] = ""
                ch["token_kind"] = ""
                ch["token_health"] = ""
                ch["token_error"] = ""
                if page_id is not None:
                    ch["page_id"] = eff_pid
                    if eff_pid:
                        ch["asset_id"] = eff_pid
            elif access_token is not None and str(access_token).strip():
                raw_tok = str(access_token).strip()
                if ch.get("platform") == "fb" and (resolve_user_token or bool(app_id and app_secret) or not eff_pid):
                    resolved = _resolve_fb_page_from_user_or_page_token(
                        raw_tok,
                        target_page_id=eff_pid,
                        target_channel_name=str(ch.get("name") or ""),
                        app_id=app_id,
                        app_secret=app_secret,
                    )
                    if resolved.get("access_token"):
                        raw_tok = resolved["access_token"]
                    if resolved.get("page_id"):
                        eff_pid = resolved["page_id"]
                    if resolved.get("token_kind"):
                        ch["token_kind"] = resolved["token_kind"]
                ch["access_token"] = raw_tok
                ch["token_health"] = "ok"
                ch["token_error"] = ""
                if eff_pid or page_id is not None:
                    ch["page_id"] = eff_pid
                    if eff_pid:
                        ch["asset_id"] = eff_pid
            elif page_id is not None:
                ch["page_id"] = eff_pid
                if eff_pid:
                    ch["asset_id"] = eff_pid
            if reply_mode is not None:
                rm = str(reply_mode).strip().lower()
                if rm in ("autopilot", "copilot"):
                    ch["reply_mode"] = rm
            if persona is not None:
                ch["persona"] = str(persona).strip()
            if device_id is not None:
                ch["device_id"] = str(device_id).strip()
            break
    if not found:
        raise KeyError(f"Không tìm thấy kênh '{channel_id}' trong dự án '{pid}'.")
    with get_db(db_path) as db:
        db.execute(
            "UPDATE profiles SET channels_json=?, updated_at=? WHERE id=?",
            (json.dumps(chs, ensure_ascii=False), _now(), pid),
        )
    return get_profile(pid, db_path=db_path)


def is_meta_token_auth_error(err_str: str) -> bool:
    low = (err_str or "").lower()
    return any(k in low for k in (
        "error validating access token",
        "session has expired",
        "invalid oauth access token",
        "error validating application",
        "(#190)",
        "code\": 190",
        "code\":190",
        "subcode\": 463",
        "subcode\": 458",
        "permissions error",
    ))


def mark_channel_token_health(
    profile_id: str,
    channel_id: str,
    token_health: str,
    token_error: str = "",
    db_path: Path = DB_PATH,
) -> None:
    if not profile_id or not channel_id:
        return
    try:
        pid, _, chs = _get_raw_profile_channels(profile_id, db_path=db_path)
    except Exception:
        return
    changed = False
    for ch in chs:
        if str(ch.get("id") or "") == str(channel_id).strip():
            if ch.get("token_health") != token_health or ch.get("token_error") != (token_error or "")[:200]:
                ch["token_health"] = token_health
                ch["token_error"] = (token_error or "")[:200]
                changed = True
            break
    if changed:
        with get_db(db_path) as db:
            db.execute(
                "UPDATE profiles SET channels_json=?, updated_at=? WHERE id=?",
                (json.dumps(chs, ensure_ascii=False), _now(), pid),
            )


def inspect_facebook_tokens_health(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Inspect all Facebook Fanpage tokens via Meta Graph API /debug_token + /{page_id},
    recording expiry timestamp, remaining days, never-expiring status, and firing early alerts (<7 days).
    """
    profs = [get_profile(profile_id, db_path=db_path)] if (profile_id or "").strip() else list_profiles(db_path=db_path)
    checked: list[dict[str, Any]] = []
    now_ts = int(time.time())
    now_iso = _now()

    for pr in profs:
        pid = pr["id"]
        _, _, chs = _get_raw_profile_channels(pid, db_path=db_path)
        changed = False
        for ch in chs:
            if ch.get("platform") != "fb" or ch.get("active") is False:
                continue
            tok = str(ch.get("access_token") or "").strip()
            page_id = _extract_fb_page_id_from_channel(ch)
            if not tok or not page_id:
                checked.append({
                    "profile_id": pid,
                    "channel_id": ch.get("id", ""),
                    "channel_name": ch.get("name", ""),
                    "page_id": page_id,
                    "has_token": False,
                    "token_health": "missing",
                    "days_left": None,
                })
                continue

            health = "ok"
            t_kind = str(ch.get("token_kind") or "")
            exp_iso = ""
            days_left: int | None = None
            err_txt = ""
            try:
                dbg = _graph_api_request(
                    "https://graph.facebook.com/v25.0/debug_token",
                    method="GET",
                    form_fields={"input_token": tok, "access_token": tok},
                    timeout=18,
                )
                d_obj = dbg.get("data") if isinstance(dbg.get("data"), dict) else {}
                is_valid = bool(d_obj.get("is_valid", True))
                exp_ts = int(d_obj.get("expires_at") or 0)
                if not is_valid:
                    health = "expired"
                    err_txt = str((d_obj.get("error") or {}).get("message") or "Token không còn hiệu lực")[:180]
                    days_left = 0
                elif exp_ts == 0:
                    t_kind = "page_never_expire"
                    days_left = 9999
                    exp_iso = "never"
                else:
                    days_left = max(0, int((exp_ts - now_ts) // 86400))
                    exp_iso = dt.datetime.fromtimestamp(exp_ts).isoformat(timespec="seconds")
                    t_kind = "expiring"
                    if exp_ts <= now_ts:
                        health = "expired"
                        err_txt = "Token đã hết hạn"
                    elif days_left <= 7:
                        health = "expiring_soon"
            except Exception as exc:
                err_s = str(exc)
                if is_meta_token_auth_error(err_s):
                    health = "expired"
                    err_txt = err_s[:180]
                    days_left = 0
                else:
                    try:
                        _graph_api_request(
                            f"https://graph.facebook.com/v25.0/{page_id}",
                            method="GET",
                            form_fields={"fields": "id,name", "access_token": tok},
                            timeout=15,
                        )
                        health = "ok"
                    except Exception as exc2:
                        if is_meta_token_auth_error(str(exc2)):
                            health = "expired"
                            err_txt = str(exc2)[:180]
                            days_left = 0

            ch["token_health"] = health
            ch["token_error"] = err_txt
            if t_kind:
                ch["token_kind"] = t_kind
            if exp_iso:
                ch["token_expires_at"] = exp_iso
            if days_left is not None:
                ch["token_days_left"] = days_left
            ch["token_checked_at"] = now_iso
            changed = True

            if health in ("expired", "expiring_soon"):
                create_hub_notification(
                    category="token_health",
                    severity="critical" if health == "expired" else "warn",
                    title=(
                        f"🔑 Token Fanpage '{ch.get('name')}' đã HẾT HẠN!"
                        if health == "expired"
                        else f"⚠️ Token Fanpage '{ch.get('name')}' sắp hết hạn (còn {days_left} ngày)"
                    ),
                    body=err_txt or "Hãy vào Fanpage Facebook -> Nạp System User / Long-Lived Page Token để không đứt lịch đăng tự động.",
                    profile_id=pid,
                    dedupe_key=f"tok_health:{pid}:{ch.get('id')}:{health}",
                    cooldown_sec=21600,
                    db_path=db_path,
                )

            checked.append({
                "profile_id": pid,
                "channel_id": ch.get("id", ""),
                "channel_name": ch.get("name", ""),
                "page_id": page_id,
                "has_token": True,
                "token_health": health,
                "token_kind": t_kind,
                "token_expires_at": exp_iso,
                "days_left": days_left,
                "error": err_txt,
            })

        if changed:
            with get_db(db_path) as db:
                db.execute(
                    "UPDATE profiles SET channels_json=?, updated_at=? WHERE id=?",
                    (json.dumps(chs, ensure_ascii=False), now_iso, pid),
                )

    return {
        "ok": True,
        "checked_at": now_iso,
        "total": len(checked),
        "valid": sum(1 for x in checked if x["token_health"] == "ok"),
        "expiring_soon": sum(1 for x in checked if x["token_health"] == "expiring_soon"),
        "expired": sum(1 for x in checked if x["token_health"] == "expired"),
        "missing": sum(1 for x in checked if x["token_health"] == "missing"),
        "channels": checked,
    }


def _graph_api_request(
    url: str,
    method: str = "GET",
    form_fields: dict[str, Any] | None = None,
    file_tuple: tuple[str, str, bytes, str] | None = None,
    extra_files: list[tuple[str, str, bytes, str]] | None = None,
    timeout: int = 35,
) -> dict[str, Any]:
    """Stdlib HTTP helper for Meta Facebook Graph API & Threads API (supports form-urlencoded and single/multi-file multipart/form-data)."""
    import urllib.error
    import urllib.parse

    all_files: list[tuple[str, str, bytes, str]] = []
    if file_tuple is not None:
        all_files.append(file_tuple)
    if extra_files:
        all_files.extend(extra_files)

    if method.upper() == "GET":
        if form_fields:
            qs = urllib.parse.urlencode({k: str(v) for k, v in form_fields.items() if v is not None})
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{qs}"
        req = urllib.request.Request(url, method="GET")
    elif all_files:
        boundary = f"----ContentHubBoundary{int(time.time()*1000)}"
        parts: list[bytes] = []
        for k, v in (form_fields or {}).items():
            if v is None:
                continue
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        for field_name, filename, file_bytes, mime_type in all_files:
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\nContent-Type: {mime_type}\r\n\r\n".encode("utf-8")
                + file_bytes
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method=method.upper(),
        )
    else:
        encoded = urllib.parse.urlencode({k: str(v) for k, v in (form_fields or {}).items() if v is not None}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=encoded,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method=method.upper(),
        )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(err_body)
            msg = err_json.get("error", {}).get("message") or err_body
        except Exception:
            msg = err_body
        raise RuntimeError(f"Meta Graph API HTTP {e.code}: {msg}") from e


def _resolve_local_media_bytes_for_api(m: dict[str, Any]) -> tuple[str, bytes, str] | None:
    """
    Resolve uploaded image/video bytes on Xeon Server (from Mac/Windows disk upload `/api/media/...`,
    relative upload path, Eagle synced media, or local disk path) for direct Meta Graph API upload.
    """
    import mimetypes
    import re
    import media as _media_mod

    def _finalize_file(fpath: Path) -> tuple[str, bytes, str]:
        raw_bytes = fpath.read_bytes()
        fname = fpath.name
        fname, raw_bytes, _ = _media_mod._try_convert_heic_bytes_to_jpeg(fname, raw_bytes)
        ext = Path(fname).suffix.lower()
        if ext in {".heic", ".heif"}:
            raise ValueError(
                f"Ảnh '{fname}' đang ở định dạng iPhone .HEIC gốc chưa chuyển sang .JPG/.PNG — Meta Facebook Graph API chỉ nhận JPG, PNG, GIF, WEBP."
            )
        mime = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        return fname, raw_bytes, mime

    # 1. Check explicit `rel_path` or `/api/media/...` URL first (100% OS & Docker container portable!)
    candidates_rel: list[str] = []
    if m.get("rel_path"):
        candidates_rel.append(str(m["rel_path"]).strip().lstrip("/"))
    for key in ("url", "path", "thumb_url"):
        val = str(m.get(key) or "").strip()
        if not val:
            continue
        if "/api/media/" in val:
            rel = val.split("/api/media/", 1)[1].split("?", 1)[0].strip("/")
            if rel:
                candidates_rel.append(rel)
        else:
            # Rescue migrated host path ending in `uploads/YYYY-MM/filename.ext`
            um = re.search(r"uploads[/\\](\d{4}-\d{2}[/\\][^/\\]+)$", val)
            if um:
                candidates_rel.append(um.group(1).replace("\\", "/"))

    for rel in candidates_rel:
        fpath = _media_mod.resolve_uploaded_file(rel)
        if fpath and fpath.is_file():
            return _finalize_file(fpath)

    # 2. Direct local filesystem path if running on same host
    raw_path = str(m.get("path") or "").strip()
    if raw_path and not raw_path.startswith(("/api/", "http://", "https://", "eagle://")):
        fp = Path(raw_path)
        if fp.is_file():
            return _finalize_file(fp)

    # 3. Local Eagle library fallback (if Eagle runs on same host)
    if m.get("eagle_id"):
        try:
            lib = eagle_library_path()
            it_info = eagle_request(f"/api/item/info?id={m['eagle_id']}")
            if it_info:
                fp = resolve_eagle_file(lib, it_info)
                if fp and fp.is_file():
                    return _finalize_file(fp)
        except Exception:
            pass
    return None


def _extract_fb_page_id_from_channel(ch: dict[str, Any]) -> str:
    pid = str(ch.get("page_id") or ch.get("asset_id") or "").strip()
    if pid:
        return pid
    url = str(ch.get("url") or "").strip()
    import re
    m = re.search(r"[?&](?:asset_id|id)=(\d{6,})", url)
    if m:
        return m.group(1)
    segs = [s for s in url.split("?")[0].rstrip("/").split("/") if s and "facebook.com" not in s.lower() and not s.startswith("http")]
    if len(segs) == 1 and segs[0].isdigit() and len(segs[0]) >= 6:
        return segs[0]
    return ""


def _publish_facebook_reel_3phase(
    page_id: str,
    token: str,
    caption: str,
    resolved_vid: tuple[str, bytes, str] | None = None,
    external_url: str = "",
    sched_unix: int | None = None,
) -> dict[str, Any]:
    """
    Official Meta Graph API v25.0 3-Phase Native Reels Publisher:
      1) upload_phase=start -> obtain video_id + rupload URL
      2) Binary stream (or hosted file_url) to rupload.facebook.com
      3) upload_phase=finish -> publish or schedule as Native Facebook Reel (eligible for Non-follower Reels feed!)
    """
    import urllib.error

    init_res = _graph_api_request(
        f"https://graph.facebook.com/v25.0/{page_id}/video_reels",
        method="POST",
        form_fields={"upload_phase": "start", "access_token": token},
        timeout=35,
    )
    video_id = str(init_res.get("video_id") or "").strip()
    upload_url = str(init_res.get("upload_url") or f"https://rupload.facebook.com/video-upload/v25.0/{video_id}").strip()
    if not video_id:
        raise RuntimeError(f"Meta Reels start không trả về video_id: {init_res}")

    if resolved_vid:
        _, fbytes, _ = resolved_vid
        up_req = urllib.request.Request(
            upload_url,
            data=fbytes,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(len(fbytes)),
                "Content-Type": "application/octet-stream",
            },
            method="POST",
        )
    elif external_url:
        up_req = urllib.request.Request(
            upload_url,
            data=b"",
            headers={
                "Authorization": f"OAuth {token}",
                "file_url": external_url,
            },
            method="POST",
        )
    else:
        raise ValueError("Không có dữ liệu video (local bytes hoặc URL) để tải lên Reels API.")

    try:
        with urllib.request.urlopen(up_req, timeout=300) as resp:
            raw_up = resp.read().decode("utf-8", errors="replace")
            up_out = json.loads(raw_up) if raw_up else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Meta Reels rupload HTTP {e.code}: {err_body[:240]}") from e

    finish_fields: dict[str, Any] = {
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": "SCHEDULED" if sched_unix else "PUBLISHED",
        "description": caption,
        "access_token": token,
    }
    if sched_unix:
        finish_fields["scheduled_publish_time"] = str(sched_unix)

    fin_res = _graph_api_request(
        f"https://graph.facebook.com/v25.0/{page_id}/video_reels",
        method="POST",
        form_fields=finish_fields,
        timeout=90,
    )
    post_id_out = str(fin_res.get("post_id") or video_id)
    return {
        "video_id": video_id,
        "post_id": post_id_out,
        "upload_response": up_out,
        "finish_response": fin_res,
    }


def stage_post_eagle_media_to_server(post_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Ensure any Eagle-referenced media on `post_id` is permanently copied into Server Xeon `/app/data/uploads` (`/api/media/...`):
      - If Eagle is reachable locally on this host, copies & converts immediately.
      - If Eagle runs on a remote Mac/Windows workstation with Chrome Extension online, enqueues `stage_eagle_media`
        so the workstation uploads the raw MP4/JPG to Xeon right away — enabling 24/7 headless Reels publishing even when Mac sleeps!
    """
    import media as _media_mod

    post = get_post(post_id, db_path=db_path)
    media_items = list(post.get("media") if isinstance(post.get("media"), list) else [])
    if not media_items and post.get("eagle_id"):
        media_items = [{"eagle_id": post["eagle_id"], "type": "video" if post.get("post_format") == "video_reels" else "image"}]
    if not media_items:
        return {"ok": True, "staged_local": 0, "queued_remote": 0, "already_on_server": 0}

    staged_local = 0
    already_srv = 0
    remote_needed: list[dict[str, Any]] = []
    updated_media: list[dict[str, Any]] = []

    for m in media_items:
        m_copy = dict(m) if isinstance(m, dict) else {}
        cur_url = str(m_copy.get("url") or "").strip()
        if "/api/media/" in cur_url or m_copy.get("rel_path"):
            already_srv += 1
            updated_media.append(m_copy)
            continue
        resolved = _resolve_local_media_bytes_for_api(m_copy)
        if resolved:
            fname, fbytes, _ = resolved
            saved = _media_mod.save_uploaded_bytes(fname, fbytes)
            m_copy["url"] = saved["url"]
            m_copy["rel_path"] = saved.get("rel_path", "")
            m_copy["filename"] = saved.get("filename", fname)
            m_copy["type"] = saved.get("type", m_copy.get("type", "image"))
            staged_local += 1
            updated_media.append(m_copy)
            continue
        if m_copy.get("eagle_id"):
            remote_needed.append({
                "eagle_id": str(m_copy["eagle_id"]),
                "type": str(m_copy.get("type") or "image"),
                "filename": str(m_copy.get("filename") or ""),
            })
        updated_media.append(m_copy)

    if staged_local > 0:
        update_post(post["id"], {"media": updated_media}, db_path=db_path)

    queued_cmd_id = ""
    if remote_needed:
        with get_db(db_path) as db:
            existing_cmd = db.execute(
                "SELECT id, payload_json FROM ext_commands WHERE action='stage_eagle_media' AND status IN ('pending','running') ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
            already_queued = any(
                (json.loads(r["payload_json"] or "{}").get("post_id") == post["id"])
                for r in existing_cmd
            )
        if not already_queued:
            dev_id = resolve_target_device_for_post(post, db_path=db_path)
            if not dev_id:
                online_devs = [d for d in list_device_bindings(db_path=db_path) if d.get("is_online")]
                if online_devs:
                    dev_id = online_devs[0]["device_id"]
            if dev_id:
                cmd = enqueue_ext_command(
                    action="stage_eagle_media",
                    payload={"post_id": post["id"], "items": remote_needed},
                    device_id=dev_id,
                    profile_id=post["profile_id"],
                    created_by="xeon_media_stager",
                    db_path=db_path,
                )
                queued_cmd_id = cmd["id"]

    return {
        "ok": True,
        "post_id": post["id"],
        "staged_local": staged_local,
        "already_on_server": already_srv,
        "remote_eagle_pending": len(remote_needed),
        "queued_command_id": queued_cmd_id,
    }


def publish_facebook_via_graph_api(
    post_id: str,
    schedule_on_meta: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Publish or schedule a Facebook Page post/Reel directly via Meta Graph API v25.0:
      - Video -> Native Facebook Reels 3-phase API (`/video_reels`) for Non-follower feed discovery (with graceful `/videos` fallback)
      - Single photo / Multi-photo album (`attached_media`) / Text post
      - Automatically posts `platform_meta.first_comment` immediately OR queues it in `pending_first_comment` for scheduled posts & transcoding Reels!
    """
    try:
        stage_post_eagle_media_to_server(post_id, db_path=db_path)
    except Exception:
        pass
    post = get_post(post_id, db_path=db_path)
    if post["platform"] != "fb":
        raise ValueError("Chỉ hỗ trợ Meta Facebook Page cho chức năng đăng bằng Graph API.")
    pid, _, raw_chs = _get_raw_profile_channels(post["profile_id"], db_path=db_path)
    ch = next((c for c in raw_chs if c.get("id") == post.get("channel_id")), None)
    if not ch:
        ch = next((c for c in raw_chs if c.get("platform") == "fb" and c.get("access_token")), None)
    if not ch:
        raise ValueError("Không tìm thấy kênh Facebook của bài viết này.")

    token = str(ch.get("access_token") or "").strip()
    page_id = _extract_fb_page_id_from_channel(ch)
    if not token or not page_id:
        raise ValueError(f"Kênh '{ch.get('name', 'FB')}' chưa cấu hình Page ID + System User Access Token.")

    caption = (post.get("caption") or "").strip()
    pmeta = dict(post.get("platform_meta") or {})
    first_comment = str(pmeta.get("first_comment") or "").strip()
    media_items = post.get("media") if isinstance(post.get("media"), list) else []

    sched_unix: int | None = None
    if schedule_on_meta and post.get("scheduled_date"):
        try:
            t_str = (post.get("scheduled_time") or "09:00").strip()[:5]
            dt_target = dt.datetime.fromisoformat(f"{post['scheduled_date']}T{t_str}:00")
            unix_val = int(dt_target.timestamp())
            if unix_val > int(time.time()) + 600:
                sched_unix = unix_val
        except Exception:
            sched_unix = None

    base_api = f"https://graph.facebook.com/v25.0/{page_id}"
    video_items = [
        m for m in media_items
        if str(m.get("type") or "").lower() == "video"
        or str(m.get("ext") or m.get("filename") or m.get("url") or "").lower().endswith((".mp4", ".mov", ".m4v", ".webm"))
    ]
    image_items = [m for m in media_items if m not in video_items]

    fb_post_id = ""
    published_kind = "text"
    reel_fallback_note = ""

    if video_items:
        resolved_vid = _resolve_local_media_bytes_for_api(video_items[0])
        ext_vid_url = str(video_items[0].get("external_url") or "").strip()
        if not resolved_vid and not ext_vid_url:
            raw_u = str(video_items[0].get("url") or "").strip()
            if raw_u.startswith(("http://", "https://")) and "127.0.0.1" not in raw_u and "localhost" not in raw_u:
                ext_vid_url = raw_u
        if not resolved_vid and not ext_vid_url:
            raise ValueError("Video gốc đang nằm trên Eagle máy trạm từ xa chưa đồng bộ lên Xeon — hãy mở Chrome máy Content để tự đồng bộ hoặc đổ bài qua Extension.")

        prefer_reels = not bool(pmeta.get("as_feed_video"))
        video_title = str(pmeta.get("video_title") or post.get("title") or "").strip()
        resolved_thumb: tuple[str, bytes, str] | None = None
        if pmeta.get("thumb_url") or video_items[0].get("thumb_url"):
            resolved_thumb = _resolve_local_media_bytes_for_api({"url": pmeta.get("thumb_url") or video_items[0].get("thumb_url")})
        elif image_items:
            resolved_thumb = _resolve_local_media_bytes_for_api(image_items[0])

        if prefer_reels:
            try:
                reel_out = _publish_facebook_reel_3phase(
                    page_id=page_id,
                    token=token,
                    caption=caption,
                    resolved_vid=resolved_vid,
                    external_url=ext_vid_url,
                    sched_unix=sched_unix,
                )
                fb_post_id = str(reel_out.get("post_id") or reel_out.get("video_id") or "")
                reel_vid_id = str(reel_out.get("video_id") or "")
                pmeta["fb_reel_video_id"] = reel_vid_id
                published_kind = "reel"
                if resolved_thumb and reel_vid_id:
                    try:
                        tf_name, tf_bytes, tf_mime = resolved_thumb
                        _graph_api_request(
                            f"https://graph.facebook.com/v25.0/{reel_vid_id}/thumbnails",
                            method="POST",
                            form_fields={"is_preferred": "true", "access_token": token},
                            file_tuple=("source", tf_name, tf_bytes, tf_mime),
                            timeout=45,
                        )
                    except Exception:
                        pass
            except Exception as reel_exc:
                if is_meta_token_auth_error(str(reel_exc)):
                    raise
                reel_fallback_note = str(reel_exc)[:180]

        if not fb_post_id:
            fields: dict[str, Any] = {"description": caption, "access_token": token}
            if video_title:
                fields["title"] = video_title[:250]
            if sched_unix:
                fields["published"] = "false"
                fields["scheduled_publish_time"] = str(sched_unix)
            extra_f: list[tuple[str, str, bytes, str]] = []
            if resolved_thumb:
                tf_name, tf_bytes, tf_mime = resolved_thumb
                extra_f.append(("thumb", tf_name, tf_bytes, tf_mime))
            if resolved_vid:
                fname, fbytes, fmime = resolved_vid
                res = _graph_api_request(
                    f"{base_api}/videos",
                    method="POST",
                    form_fields=fields,
                    file_tuple=("source", fname, fbytes, fmime),
                    extra_files=extra_f or None,
                    timeout=300,
                )
            else:
                fields["file_url"] = ext_vid_url
                res = _graph_api_request(
                    f"{base_api}/videos",
                    method="POST",
                    form_fields=fields,
                    extra_files=extra_f or None,
                    timeout=150,
                )
            fb_post_id = str(res.get("post_id") or res.get("id") or "")
            published_kind = "feed_video_fallback" if reel_fallback_note else "feed_video"
    elif len(image_items) == 1:
        resolved_img = _resolve_local_media_bytes_for_api(image_items[0])
        fields = {"caption": caption, "access_token": token}
        if sched_unix:
            fields["published"] = "false"
            fields["scheduled_publish_time"] = str(sched_unix)
        if resolved_img:
            fname, fbytes, fmime = resolved_img
            res = _graph_api_request(f"{base_api}/photos", method="POST", form_fields=fields, file_tuple=("source", fname, fbytes, fmime))
        elif image_items[0].get("external_url") or str(image_items[0].get("url", "")).startswith("http"):
            fields["url"] = image_items[0].get("external_url") or image_items[0]["url"]
            res = _graph_api_request(f"{base_api}/photos", method="POST", form_fields=fields)
        else:
            raise ValueError("Không đọc được file ảnh để tải lên Graph API.")
        fb_post_id = str(res.get("post_id") or res.get("id") or "")
        published_kind = "photo"
    elif len(image_items) > 1:
        media_fbids = []
        for img in image_items[:10]:
            resolved_img = _resolve_local_media_bytes_for_api(img)
            if resolved_img:
                fname, fbytes, fmime = resolved_img
                up = _graph_api_request(f"{base_api}/photos", method="POST", form_fields={"published": "false", "access_token": token}, file_tuple=("source", fname, fbytes, fmime))
            elif img.get("external_url") or str(img.get("url", "")).startswith("http"):
                up = _graph_api_request(f"{base_api}/photos", method="POST", form_fields={"published": "false", "url": img.get("external_url") or img["url"], "access_token": token})
            else:
                continue
            if up.get("id"):
                media_fbids.append(str(up["id"]))
        feed_fields: dict[str, Any] = {"message": caption, "access_token": token}
        for idx, fbid in enumerate(media_fbids):
            feed_fields[f"attached_media[{idx}]"] = json.dumps({"media_fbid": fbid})
        if sched_unix:
            feed_fields["published"] = "false"
            feed_fields["scheduled_publish_time"] = str(sched_unix)
        res = _graph_api_request(f"{base_api}/feed", method="POST", form_fields=feed_fields)
        fb_post_id = str(res.get("id") or "")
        published_kind = "album"
    else:
        if not caption:
            raise ValueError("Bài Facebook chưa có nội dung caption hoặc ảnh/video.")
        feed_fields = {"message": caption, "access_token": token}
        if sched_unix:
            feed_fields["published"] = "false"
            feed_fields["scheduled_publish_time"] = str(sched_unix)
        res = _graph_api_request(f"{base_api}/feed", method="POST", form_fields=feed_fields)
        fb_post_id = str(res.get("id") or "")
        published_kind = "text"

    first_cmt_posted = False
    first_cmt_queued = False
    first_cmt_error = ""
    if first_comment and fb_post_id:
        if not sched_unix:
            try:
                _graph_api_request(
                    f"https://graph.facebook.com/v25.0/{fb_post_id}/comments",
                    method="POST",
                    form_fields={"message": first_comment, "access_token": token},
                )
                first_cmt_posted = True
                pmeta.pop("pending_first_comment", None)
                pmeta.pop("first_comment_due_ts", None)
            except Exception as ce:
                first_cmt_error = str(ce)[:180]
                # Newly uploaded Reels often need ~15-30s transcoding on Meta before comments unlock -> queue automatic retry!
                pmeta["pending_first_comment"] = first_comment
                pmeta["first_comment_due_ts"] = int(time.time()) + 25
                pmeta["first_comment_attempts"] = 0
                first_cmt_queued = True
        else:
            # Scheduled on Meta -> queue First Comment to fire automatically right after scheduled_publish_time!
            pmeta["pending_first_comment"] = first_comment
            pmeta["first_comment_due_ts"] = int(sched_unix) + 30
            pmeta["first_comment_attempts"] = 0
            first_cmt_queued = True

    post_url = (
        f"https://www.facebook.com/reel/{pmeta.get('fb_reel_video_id') or fb_post_id}"
        if published_kind == "reel" and (pmeta.get("fb_reel_video_id") or fb_post_id)
        else (f"https://www.facebook.com/{fb_post_id}" if fb_post_id else post.get("post_url", ""))
    )
    pmeta["fb_graph_post_id"] = fb_post_id
    pmeta["fb_published_kind"] = published_kind
    pmeta["first_comment_posted"] = first_cmt_posted
    if reel_fallback_note:
        pmeta["reel_fallback_note"] = reel_fallback_note
    new_status = "filled" if sched_unix else "posted"
    kind_lbl = "Native Reels" if published_kind == "reel" else ("Album ảnh" if published_kind == "album" else "Graph API")
    fc_lbl = " + Đã bắn First Comment" if first_cmt_posted else (" + Đã hẹn tự bắn First Comment" if first_cmt_queued else "")
    updated = update_post(
        post["id"],
        {
            "status": new_status,
            "post_url": post_url,
            "platform_meta": pmeta,
            "handoff_note": (
                f"Đã hẹn giờ {kind_lbl} lên Meta ({post.get('scheduled_date')} {post.get('scheduled_time')}){fc_lbl}"
                if sched_unix
                else f"Đã đăng ngầm {kind_lbl}{fc_lbl}"
            ),
        },
        db_path=db_path,
    )
    return {
        "ok": True,
        "engine": "graph_api",
        "published_kind": published_kind,
        "scheduled_on_meta": bool(sched_unix),
        "fb_post_id": fb_post_id,
        "post_url": post_url,
        "first_comment_posted": first_cmt_posted,
        "first_comment_queued": first_cmt_queued,
        "first_comment_error": first_cmt_error,
        "post": updated,
    }


def process_due_facebook_first_comments(db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Background delivery worker for deferred/scheduled Facebook First Comments
    (handles both Meta-scheduled posts after `scheduled_publish_time` and newly transcoded Native Reels).
    """
    now_ts = int(time.time())
    with get_db(db_path) as db:
        rows = db.execute(
            """
            SELECT id, profile_id, channel_id, status, platform_meta_json
            FROM posts
            WHERE platform = 'fb'
              AND COALESCE(deleted_at, '') = ''
              AND status IN ('filled', 'posted')
              AND platform_meta_json LIKE '%pending_first_comment%'
            LIMIT 30
            """
        ).fetchall()

    delivered = 0
    retried = 0
    for r in rows:
        try:
            pmeta = json.loads(r["platform_meta_json"] or "{}")
        except Exception:
            continue
        pending_fc = str(pmeta.get("pending_first_comment") or "").strip()
        fb_pid = str(pmeta.get("fb_graph_post_id") or pmeta.get("fb_reel_video_id") or "").strip()
        due_ts = int(pmeta.get("first_comment_due_ts") or 0)
        attempts = int(pmeta.get("first_comment_attempts") or 0)
        if not pending_fc or not fb_pid or now_ts < due_ts:
            continue

        _, _, raw_chs = _get_raw_profile_channels(r["profile_id"], db_path=db_path)
        ch = next((c for c in raw_chs if c.get("id") == r["channel_id"]), None) or next(
            (c for c in raw_chs if c.get("platform") == "fb" and c.get("access_token")), None
        )
        tok = str((ch or {}).get("access_token") or "").strip()
        if not tok:
            continue

        try:
            _graph_api_request(
                f"https://graph.facebook.com/v25.0/{fb_pid}/comments",
                method="POST",
                form_fields={"message": pending_fc, "access_token": tok},
            )
            pmeta.pop("pending_first_comment", None)
            pmeta.pop("first_comment_due_ts", None)
            pmeta.pop("first_comment_attempts", None)
            pmeta["first_comment_posted"] = True
            pmeta["first_comment_posted_at"] = _now()
            patch: dict[str, Any] = {"platform_meta": pmeta}
            if r["status"] == "filled":
                patch["status"] = "posted"
            update_post(r["id"], patch, db_path=db_path)
            delivered += 1
        except Exception as exc:
            attempts += 1
            if attempts >= 6:
                pmeta.pop("pending_first_comment", None)
                pmeta["first_comment_error"] = str(exc)[:180]
            else:
                pmeta["first_comment_attempts"] = attempts
                pmeta["first_comment_due_ts"] = now_ts + (60 * attempts)
                pmeta["first_comment_error"] = str(exc)[:180]
            update_post(r["id"], {"platform_meta": pmeta}, db_path=db_path)
            retried += 1

    return {"ok": True, "delivered": delivered, "retried": retried}


def smart_publish_facebook_post(
    post_id: str,
    schedule_on_meta: bool = False,
    force_mode: str = "",
    actor_name: str = "human",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Dual-Engine Facebook Publisher:
    - Uses Meta System User Token (Graph API) + auto First Comment when configured on the channel (and force_mode != 'extension').
    - Seamlessly falls back to Chrome Extension script routing when no Token is attached (or when local Eagle video requires client browser).
    """
    post = get_post(post_id, db_path=db_path)
    _, _, raw_chs = _get_raw_profile_channels(post["profile_id"], db_path=db_path)
    ch = next((c for c in raw_chs if c.get("id") == post.get("channel_id")), None)
    has_api = bool(ch and str(ch.get("access_token") or "").strip() and _extract_fb_page_id_from_channel(ch))

    if force_mode != "extension" and has_api:
        try:
            return publish_facebook_via_graph_api(post["id"], schedule_on_meta=schedule_on_meta, db_path=db_path)
        except ValueError as ve:
            # If video is Eagle-local on remote Content machine, allow clean fallback to Chrome Extension if online
            if "Eagle máy trạm" not in str(ve) or force_mode == "graph_api":
                raise
    dev_id = resolve_target_device_for_post(post, db_path=db_path)
    if not dev_id:
        if force_mode == "graph_api" or not has_api:
            raise ValueError(
                f"Page '{(ch or {}).get('name') or 'Facebook'}' chưa gắn System User Token VÀ hiện không có Chrome Profile nào đang mở Extension online."
            )
    action = "schedule_post" if schedule_on_meta else "inject_post"
    cmd = enqueue_ext_command(
        action=action,
        payload={
            "post_id": post["id"],
            "channel_id": post.get("channel_id", ""),
            "channel_name": (ch or {}).get("name", ""),
            "schedule_date": post.get("scheduled_date", "") if schedule_on_meta else "",
            "schedule_time": post.get("scheduled_time", "") if schedule_on_meta else "",
        },
        device_id=dev_id,
        profile_id=post["profile_id"],
        created_by=actor_name,
        db_path=db_path,
    )
    updated = update_post(post["id"], {"status": "filled"}, db_path=db_path)
    return {
        "ok": True,
        "engine": "chrome_extension",
        "device_id": dev_id,
        "command_id": cmd["id"],
        "scheduled_on_meta": bool(schedule_on_meta),
        "post": updated,
        "note": f"Đã đẩy bài sang Chrome Profile ({dev_id}) để {'hẹn giờ' if schedule_on_meta else 'đổ bài + copy sẵn First Comment'}.",
    }


def audit_fb_post_quality(
    caption: str,
    first_comment: str = "",
    media: list[Any] | None = None,
    has_token: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Audit Facebook caption + First Comment + media readiness against anti-reach-throttling & E-E-A-T rules."""
    import re

    base = audit_post_content(caption, "fb", db_path=db_path)
    text = (caption or "").strip()
    fc_clean = (first_comment or "").strip()
    warnings = list(base.get("warnings") or [])

    urls_in_body = re.findall(r"https?://\S+|www\.\S+", text, flags=re.IGNORECASE)
    suggested_caption = text
    suggested_first_comment = fc_clean
    if urls_in_body:
        warnings.append(
            f"Phát hiện {len(urls_in_body)} Link trong nội dung chính — Meta thường bóp reach bài gắn link, nên dời xuống First Comment."
        )
        cleaned = text
        for u in urls_in_body:
            cleaned = cleaned.replace(u, "")
        suggested_caption = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        if not suggested_first_comment:
            suggested_first_comment = f"👉 Xem chi tiết / Đặt lịch tại đây: {urls_in_body[0]}"

    media_list = media if isinstance(media, list) else []
    video_items = [
        m for m in media_list
        if str((m or {}).get("ext") or "").lower().lstrip(".") in ("mp4", "mov", "m4v", "webm")
        or str((m or {}).get("type") or "").lower() == "video"
        or str((m or {}).get("kind") or "").lower() == "video"
        or str((m or {}).get("media_type") or "").lower().startswith("video")
    ]
    media_kind = "text_only"
    if video_items:
        media_kind = "video"
    elif len(media_list) > 1:
        media_kind = "album"
    elif len(media_list) == 1:
        media_kind = "single_image"

    eagle_only = any(
        isinstance(m, dict)
        and (m.get("eagle_id") or str(m.get("url") or "").startswith("eagle://"))
        and "/api/media/" not in str(m.get("url") or "")
        for m in media_list
    )
    if has_token and eagle_only:
        warnings.append("Media đang là link Eagle nội bộ máy trạm — để Server Xeon tự đăng API ngầm 24/7, hãy tải file lên từ máy hoặc dùng Chrome Extension.")

    hook_125 = text[:125]
    hook_truncated = len(text) > 125 or (len(text.splitlines()[0].strip()) > 125 if text.splitlines() else False)
    score = max(10, 100 - len(warnings) * 18)
    return {
        **base,
        "warnings": warnings,
        "passed": len(warnings) == 0,
        "has_link_in_body": bool(urls_in_body),
        "urls_in_body": urls_in_body,
        "has_first_comment": bool(fc_clean),
        "first_comment_chars": len(fc_clean),
        "hook_125_preview": hook_125,
        "hook_truncated": hook_truncated,
        "media_kind": media_kind,
        "media_count": len(media_list),
        "graph_api_ready": bool(has_token and not eagle_only),
        "suggested_caption": suggested_caption,
        "suggested_first_comment": suggested_first_comment,
        "score": score,
    }


def create_daily_fb_slots(
    profile_id: str,
    channel_id: str = "",
    date_str: str = "",
    slots: list[str] | None = None,
    owner_agent: str = "Content",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """1-click scaffold of Daily Facebook slots for 1 Fanpage or every active Fanpage of a project."""
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    fb_chs = [c for c in (prof.get("channels") or []) if c.get("platform") == "fb" and c.get("active", True)]
    if not fb_chs:
        fb_chs = [{"id": "", "name": prof["name"], "platform": "fb", "persona": ""}]
    if channel_id and channel_id != "all":
        target_ch = next((c for c in fb_chs if c.get("id") == channel_id), None)
        target_chs = [target_ch] if target_ch else [{"id": channel_id, "name": "Fanpage", "platform": "fb", "persona": ""}]
    else:
        target_chs = fb_chs

    sdate = (date_str or "").strip() or dt.date.today().isoformat()
    default_slots = ["08:30", "12:30", "20:00"] if len(target_chs) == 1 else ["08:30", "20:00"]
    slot_times = [str(s).strip()[:5] for s in slots if str(s).strip()] if isinstance(slots, list) and slots else default_slots
    slot_templates = [
        ("Case Study / Chuyện khách hàng", "before_after", "image_single"),
        ("Kiến thức / Listicle giữ Reach", "knowledge", "image_single"),
        ("Ưu đãi / Kéo Inbox tối", "promo", "image_single"),
    ]

    existing = [p for p in list_posts(date_str=sdate, profile_id=pid, db_path=db_path) if p["platform"] == "fb"]
    created: list[dict[str, Any]] = []
    for ch in target_chs:
        cid = str(ch.get("id") or "")
        cname = str(ch.get("name") or prof["name"])
        short_name = cname.split(" - ")[-1].split("–")[-1].strip()[:26] or cname[:26]
        persona = str(ch.get("persona") or "").strip()
        ex_times = {
            (p.get("scheduled_time") or "")[:5]
            for p in existing
            if p.get("channel_id") == cid or (len(target_chs) == 1 and not cid and not p.get("channel_id"))
        }
        for idx, t5 in enumerate(slot_times):
            if t5 in ex_times:
                continue
            tpl_title, tpl_pillar, tpl_fmt = slot_templates[idx % len(slot_templates)]
            p = upsert_post(
                profile_id=pid,
                platform_name="fb",
                channel_id=cid,
                title=f"[{short_name} · {t5}] {tpl_title}",
                caption="",
                pillar=tpl_pillar,
                post_format=tpl_fmt,
                scheduled_date=sdate,
                scheduled_time=t5,
                status="draft",
                owner_agent=owner_agent,
                angle_note=f"Vai diễn Fanpage: {persona}" if persona else "",
                platform_meta={"first_comment": ""},
                db_path=db_path,
            )
            created.append(p)
    return {
        "ok": True,
        "profile_id": pid,
        "channel_id": channel_id or "all",
        "date": sdate,
        "target_pages": len(target_chs),
        "created_count": len(created),
        "posts": created,
    }


def _stagger_schedule_slot(base_date: str, base_time: str, offset_hours: int) -> tuple[str, str]:
    """Shift scheduled_date/scheduled_time by `offset_hours`, pushing late-night slots (22:30..07:29) to 08:30 next day."""
    try:
        d = dt.date.fromisoformat(base_date)
    except Exception:
        d = dt.date.today()
    try:
        parts = [int(x) for x in (base_time or "09:00").split(":")[:2]]
        t = dt.time(max(0, min(23, parts[0])), max(0, min(59, parts[1])))
    except Exception:
        t = dt.time(9, 0)
    shifted = dt.datetime.combine(d, t) + dt.timedelta(hours=max(0, int(offset_hours)))
    if shifted.hour >= 23 or (shifted.hour == 22 and shifted.minute >= 30):
        shifted = dt.datetime.combine(shifted.date() + dt.timedelta(days=1), dt.time(8, 30))
    elif shifted.hour < 7 or (shifted.hour == 7 and shifted.minute < 30):
        shifted = dt.datetime.combine(shifted.date(), dt.time(8, 30))
    return shifted.date().isoformat(), shifted.strftime("%H:%M")


def clone_fb_post_to_pages(
    post_id: str,
    target_channel_ids: list[str] | None = None,
    adapt_persona: bool = True,
    scheduled_date: str = "",
    scheduled_time: str = "",
    vary_media: bool = True,
    stagger_hours: int = 4,
    variant_captions: dict[str, dict[str, Any]] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Clone an existing Facebook post across sibling Fanpages in the same project:
    - Generates anti-duplicate Creative Variants (Pillow/ffmpeg) when `vary_media=True`.
    - Staggers schedule by `stagger_hours` between pages to avoid coordinated-spam signals.
    - Applies per-channel spun copy from `variant_captions` if supplied; otherwise marks `next_actor='anti'`
      when `adapt_persona=True` so Anti/Gemini rewrites Hook & angle before approval.
    """
    src = get_post(post_id, db_path=db_path)
    if src.get("platform") != "fb":
        raise ValueError(f"Bài #{src.get('ref_code') or src['id']} thuộc nền tảng {src.get('platform')}, không phải Facebook.")
    prof = get_profile(src["profile_id"], db_path=db_path)
    fb_chs = [c for c in (prof.get("channels") or []) if c.get("platform") == "fb" and c.get("active", True)]
    src_cid = str(src.get("channel_id") or "")
    if target_channel_ids:
        wanted = {str(x).strip() for x in target_channel_ids if str(x).strip() and str(x).strip() != src_cid}
        targets = [c for c in fb_chs if c.get("id") in wanted]
    else:
        targets = [c for c in fb_chs if c.get("id") != src_cid]
    if not targets:
        return {"ok": True, "source_post_id": src["id"], "cluster_id": src.get("cluster_id") or "", "created_count": 0, "posts": []}

    cid = src.get("cluster_id") or ""
    if not cid:
        with get_db(db_path) as db:
            cid = _next_cluster_id(db, prof["id"])
        update_post(src["id"], {"cluster_id": cid, "cluster_topic": src.get("title") or "Chiến dịch FB Đa Fanpage"}, db_path=db_path)

    existing_sibs = [
        p for p in list_posts(profile_id=prof["id"], db_path=db_path)
        if p["platform"] == "fb" and p.get("cluster_id") == cid and p["id"] != src["id"]
    ]
    existing_cids = {str(p.get("channel_id") or "") for p in existing_sibs}

    try:
        import media as media_mod
    except Exception:
        media_mod = None

    src_pm = dict(src.get("platform_meta") or {})
    base_date = (scheduled_date or "").strip() or src.get("scheduled_date") or dt.date.today().isoformat()
    base_time = (scheduled_time or "").strip() or src.get("scheduled_time") or "09:00"
    v_map = variant_captions if isinstance(variant_captions, dict) else {}
    created: list[dict[str, Any]] = []
    for idx, ch in enumerate(targets, start=1):
        ch_id = str(ch.get("id") or "")
        if ch_id in existing_cids:
            continue
        short_name = str(ch.get("name") or "Fanpage").split(" - ")[-1].split("–")[-1].strip()[:26] or "Fanpage"
        persona = str(ch.get("persona") or "").strip()
        vc = v_map.get(ch_id) if isinstance(v_map.get(ch_id), dict) else {}
        has_spun_copy = bool(str(vc.get("caption") or "").strip())

        if stagger_hours and int(stagger_hours) > 0:
            sdate, stime = _stagger_schedule_slot(base_date, base_time, idx * int(stagger_hours))
        else:
            sdate, stime = base_date, base_time

        src_media = src.get("media") or []
        if vary_media and media_mod and src_media:
            badge_txt = str(vc.get("badge_text") or "").strip()
            cloned_media = [
                media_mod.create_creative_variant(m, variant_index=idx, badge_text=badge_txt)
                for m in src_media if isinstance(m, dict)
            ]
        else:
            cloned_media = list(src_media)

        cloned_img_path = (cloned_media[0].get("url") if cloned_media and isinstance(cloned_media[0], dict) else "") or src.get("image_path", "")
        angle = f"Biến thể từ #{src.get('ref_code') or src['id']}"
        if persona:
            angle += f" · Vai diễn: {persona}"

        raw_title = str(vc.get("title") or src.get("title") or "Bài Facebook").strip()
        if raw_title.startswith("["):
            raw_title = raw_title.split("]", 1)[-1].strip() or raw_title

        eff_caption = str(vc.get("caption") or src.get("caption") or "")
        eff_fc = str(vc.get("first_comment") or src_pm.get("first_comment") or "")
        if has_spun_copy:
            eff_status = "review"
            next_actor = ""
            handoff_note = ""
        elif adapt_persona:
            eff_status = "draft"
            next_actor = "anti"
            handoff_note = f"Spin lại Hook 125 ký tự & góc nhìn theo vai diễn ({persona or short_name}) từ bài gốc #{src.get('ref_code') or src['id']}"
        else:
            eff_status = "review" if eff_caption.strip() else "draft"
            next_actor = ""
            handoff_note = ""

        cloned = upsert_post(
            profile_id=prof["id"],
            platform_name="fb",
            channel_id=ch_id,
            title=f"[{short_name}] {raw_title}",
            caption=eff_caption,
            pillar=src.get("pillar", "knowledge"),
            post_format=src.get("post_format", "image_single"),
            eagle_id=src.get("eagle_id", ""),
            image_path=cloned_img_path,
            media=cloned_media,
            scheduled_date=sdate,
            scheduled_time=stime,
            status=eff_status,
            owner_agent=src.get("owner_agent", "human"),
            assignee_id=src.get("assignee_id", ""),
            next_actor=next_actor,
            handoff_note=handoff_note,
            angle_note=angle,
            cluster_id=cid,
            cluster_topic=src.get("cluster_topic") or src.get("title") or "",
            platform_meta={
                "first_comment": eff_fc,
                "source_post_id": src["id"],
                "source_ref_code": src.get("ref_code") or "",
                "creative_varied": bool(vary_media and cloned_media),
            },
            db_path=db_path,
        )
        created.append(cloned)
    return {"ok": True, "source_post_id": src["id"], "cluster_id": cid, "created_count": len(created), "posts": created}


def get_fb_production_queue(
    profile_id: str = "",
    date_str: str = "",
    limit: int = 25,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    100-Page FB Batch Queue Scanner (Gemini Web -> Anti Mac -> Content Hub):
    - Lists active Fanpages missing scheduled FB content on `date_str` with Persona + staggered times.
    - Lists FB drafts waiting for Anti Mac to match & upload real Eagle photos (`media_todo_for_anti`).
    - Exposes recent hooks (`anti_duplicate_hooks`) so Gemini Web never writes identical copy across Fanpages.
    """
    sdate = (date_str or "").strip() or dt.date.today().isoformat()
    profs = [get_profile(profile_id, db_path=db_path)] if profile_id else list_profiles(db_path=db_path)
    all_fb_posts = [p for p in list_posts(profile_id=profile_id, db_path=db_path) if p["platform"] == "fb"]
    day_fb_posts = [p for p in all_fb_posts if p.get("scheduled_date") == sdate]

    missing_pages: list[dict[str, Any]] = []
    idx_slot = 0
    for pr in profs:
        fb_chs = [c for c in (pr.get("channels") or []) if c.get("platform") == "fb" and c.get("active", True)]
        pr_day = [p for p in day_fb_posts if p["profile_id"] == pr["id"]]
        for ch in fb_chs:
            cid = str(ch.get("id") or "")
            covered = any(
                p.get("channel_id") == cid or (len(fb_chs) == 1 and not p.get("channel_id"))
                for p in pr_day
            )
            if covered:
                continue
            mins = 8 * 60 + 30 + (idx_slot * 7) % 180
            missing_pages.append({
                "profile_id": pr["id"],
                "profile_name": pr["name"],
                "eagle_tag": pr.get("eagle_tag", ""),
                "brand_voice": (pr.get("brand_voice") or "")[:240],
                "channel_id": cid,
                "channel_name": ch.get("name", ""),
                "persona": ch.get("persona", ""),
                "has_token": bool(ch.get("has_token") and ch.get("page_id")),
                "suggested_date": sdate,
                "suggested_time": f"{mins // 60:02d}:{mins % 60:02d}",
            })
            idx_slot += 1

    prof_map = {pr["id"]: pr for pr in profs}
    ch_name_map = {
        str(c.get("id") or ""): c.get("name", "")
        for pr in profs
        for c in (pr.get("channels") or [])
    }

    media_todo: list[dict[str, Any]] = []
    for p in all_fb_posts:
        has_media = bool(p.get("media") or p.get("image_path") or p.get("eagle_id"))
        if has_media or p.get("post_format") == "text_only" or p.get("status") == "posted":
            continue
        if p.get("next_actor") == "anti" or p.get("status") == "draft":
            pmeta = p.get("platform_meta") if isinstance(p.get("platform_meta"), dict) else {}
            pr_obj = prof_map.get(p["profile_id"], {})
            media_todo.append({
                "id": p["id"],
                "ref_code": f"#{p['ref_code']}" if p.get("ref_code") else p["id"],
                "profile_id": p["profile_id"],
                "eagle_tag": pr_obj.get("eagle_tag", ""),
                "channel_id": p.get("channel_id", ""),
                "channel_name": ch_name_map.get(p.get("channel_id", ""), "Fanpage"),
                "title": p.get("title", ""),
                "caption_preview": (p.get("caption") or "").replace("\n", " ")[:150],
                "photo_brief": str(pmeta.get("photo_brief") or p.get("handoff_note") or "").strip(),
                "scheduled_date": p.get("scheduled_date", ""),
                "scheduled_time": p.get("scheduled_time", ""),
                "status": p.get("status", "draft"),
                "next_actor": p.get("next_actor", ""),
            })

    recent_fb = sorted([p for p in all_fb_posts if (p.get("caption") or "").strip()], key=lambda x: x.get("updated_at", ""), reverse=True)[:25]
    anti_dup_hooks = [
        {
            "ref_code": f"#{p['ref_code']}" if p.get("ref_code") else p["id"],
            "channel_name": ch_name_map.get(p.get("channel_id", ""), "FB"),
            "hook_preview": (p.get("caption") or "").strip().splitlines()[0][:100],
        }
        for p in recent_fb
    ]
    fb_skills = [
        {"id": s["id"], "name": s["name"], "rules": s.get("rules"), "prompt_guide": s.get("prompt_guide", "")}
        for s in list_platform_skills(platform_name="fb", db_path=db_path)
    ]
    lim = max(1, min(int(limit or 25), 50))
    return {
        "date": sdate,
        "missing_pages_total": len(missing_pages),
        "missing_pages": missing_pages[:lim],
        "media_todo_total": len(media_todo),
        "media_todo_for_anti": media_todo[:lim],
        "anti_duplicate_hooks": anti_dup_hooks,
        "fb_skills": fb_skills,
    }


def _meta_insight_day_key(v_row: dict[str, Any]) -> str:
    """Convert Meta Graph API period=day start_time/end_time into the exact calendar date (YYYY-MM-DD)."""
    st = str(v_row.get("start_time") or "")[:10]
    if len(st) == 10:
        return st
    et = str(v_row.get("end_time") or "")[:10]
    if len(et) == 10:
        try:
            return (dt.date.fromisoformat(et) - dt.timedelta(days=1)).isoformat()
        except Exception:
            return et
    return ""


def sync_facebook_insights_via_graph_api(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Pull authoritative Content & Conversion metrics via Meta Graph API v25.0:
      - Exact day alignment (no end_time +1d shift, includes today via until=tomorrow)
      - Zero SQLite write-lock during HTTP calls
      - Separates Organic Content vs Paid Ads views & Non-follower Discovery vs Follower views
      - Video retention (3s views, Organic/Paid 3s, 30s complete views, watch time, per-post Hook 3s, Avg Watch Time, Reels Replays)
      - Clicks breakdown (Link clicks vs Read-more / Photo clicks) & Paginated Inbox + New Conversations
    """
    target_pids = [profile_id.strip()] if (profile_id or "").strip() else [p["id"] for p in list_profiles(db_path=db_path)]
    synced: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    today = dt.date.today()
    today_str = today.isoformat()
    until_str = (today + dt.timedelta(days=1)).isoformat()
    since_str = (today - dt.timedelta(days=56)).isoformat()
    d7_cutoff = (today - dt.timedelta(days=7)).isoformat()
    now_iso = _now()

    # Phase 1: Fast DB read (<5ms) — do NOT hold SQLite lock across Graph API HTTP calls!
    work_items: list[tuple[str, dict[str, Any], list[dict[str, Any]]]] = []
    with get_db(db_path) as db:
        for tpid in target_pids:
            try:
                pid, _, raw_chs = _get_raw_profile_channels(tpid, db_path=db_path)
            except Exception:
                continue
            p_rows = [
                dict(r)
                for r in db.execute(
                    "SELECT id, ref_code, post_url, platform_meta_json FROM posts WHERE profile_id=? AND platform='fb' AND status='posted' AND COALESCE(deleted_at,'')=''",
                    (pid,),
                ).fetchall()
            ]
            for ch in raw_chs:
                if ch.get("platform") != "fb" or not ch.get("active", True):
                    continue
                tok = str(ch.get("access_token") or "").strip()
                page_id = _extract_fb_page_id_from_channel(ch)
                if not tok or not page_id:
                    continue
                work_items.append((pid, {**ch, "_tok": tok, "_page_id": page_id}, p_rows))

    # Phase 2: Fetch all Meta Graph API v25.0 data outside any DB transaction
    pending_db_writes: list[dict[str, Any]] = []
    for pid, ch, p_rows in work_items:
        tok = ch["_tok"]
        page_id = ch["_page_id"]
        try:
            info = _graph_api_request(
                f"https://graph.facebook.com/v25.0/{page_id}",
                method="GET",
                form_fields={"fields": "id,name,followers_count,fan_count", "access_token": tok},
            )
            flw = int(info.get("followers_count") or 0)
            lks = int(info.get("fan_count") or 0)
            daily_map: dict[str, dict[str, int]] = {}

            for m_name, key_name in (
                ("page_media_view", "views"),
                ("page_video_views", "video_views"),
                ("page_video_views_organic", "video_views_organic"),
                ("page_video_views_paid", "video_views_paid"),
                ("page_video_complete_views_30s", "video_complete_30s"),
                ("page_video_view_time", "video_time_ms"),
                ("page_views_total", "page_visits"),
                ("page_post_engagements", "engagements"),
                ("page_daily_follows_unique", "follows"),
                ("page_daily_unfollows_unique", "unfollows"),
                ("page_messages_new_conversations_unique", "new_conversations"),
            ):
                try:
                    ins = _graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/insights",
                        method="GET",
                        form_fields={
                            "metric": m_name,
                            "period": "day",
                            "since": since_str,
                            "until": until_str,
                            "access_token": tok,
                        },
                    )
                    for m_item in (ins.get("data") or []):
                        for v_row in (m_item.get("values") or []):
                            d_key = _meta_insight_day_key(v_row)
                            if len(d_key) == 10 and since_str <= d_key <= today_str and isinstance(v_row.get("value"), (int, float)):
                                bucket = daily_map.setdefault(d_key, {})
                                bucket[key_name] = int(v_row.get("value") or 0)
                except Exception:
                    pass

            # Breakdown 1: Organic Content Views vs Paid Ads Views (page_media_view?breakdown=is_from_ads)
            try:
                ins_ads = _graph_api_request(
                    f"https://graph.facebook.com/v25.0/{page_id}/insights",
                    method="GET",
                    form_fields={
                        "metric": "page_media_view",
                        "period": "day",
                        "breakdown": "is_from_ads",
                        "since": since_str,
                        "until": until_str,
                        "access_token": tok,
                    },
                )
                for m_item in (ins_ads.get("data") or []):
                    for v_row in (m_item.get("values") or []):
                        d_key = _meta_insight_day_key(v_row)
                        if len(d_key) == 10 and since_str <= d_key <= today_str and isinstance(v_row.get("value"), (int, float)):
                            bucket = daily_map.setdefault(d_key, {})
                            flag = str(v_row.get("is_from_ads") or "")
                            if flag == "1":
                                bucket["paid_views"] = int(v_row.get("value") or 0)
                            elif flag == "0":
                                bucket["organic_views"] = int(v_row.get("value") or 0)
            except Exception:
                pass

            # Breakdown 2: Non-Follower Discovery (Ăn đề xuất người lạ) vs Existing Follower Views
            try:
                ins_fol = _graph_api_request(
                    f"https://graph.facebook.com/v25.0/{page_id}/insights",
                    method="GET",
                    form_fields={
                        "metric": "page_media_view",
                        "period": "day",
                        "breakdown": "is_from_followers",
                        "since": since_str,
                        "until": until_str,
                        "access_token": tok,
                    },
                )
                for m_item in (ins_fol.get("data") or []):
                    for v_row in (m_item.get("values") or []):
                        d_key = _meta_insight_day_key(v_row)
                        if len(d_key) == 10 and since_str <= d_key <= today_str and isinstance(v_row.get("value"), (int, float)):
                            bucket = daily_map.setdefault(d_key, {})
                            flag = str(v_row.get("is_from_followers") or "")
                            if flag == "0":
                                bucket["non_follower_views"] = int(v_row.get("value") or 0)
                            elif flag == "1":
                                bucket["follower_views"] = int(v_row.get("value") or 0)
            except Exception:
                pass

            # Paginated Inbox conversations active by day (up to 25 pages = 2,500 threads)
            try:
                conv_url = f"https://graph.facebook.com/v25.0/{page_id}/conversations"
                conv_params: dict[str, Any] | None = {
                    "fields": "id,updated_time",
                    "limit": "100",
                    "access_token": tok,
                }
                for _pg in range(25):
                    convs = _graph_api_request(conv_url, method="GET", form_fields=conv_params)
                    conv_params = None
                    rows_c = convs.get("data") or []
                    if not rows_c:
                        break
                    reached_older = False
                    for cv in rows_c:
                        cd = str(cv.get("updated_time") or "")[:10]
                        if len(cd) == 10:
                            if cd >= since_str:
                                b = daily_map.setdefault(cd, {})
                                b["inbox_threads"] = b.get("inbox_threads", 0) + 1
                            else:
                                reached_older = True
                    if reached_older:
                        break
                    next_url = str((convs.get("paging") or {}).get("next") or "").strip()
                    if not next_url:
                        break
                    conv_url = next_url
            except Exception:
                pass

            for _dk, _b in daily_map.items():
                nc = int(_b.get("new_conversations") or 0)
                if nc > int(_b.get("inbox_threads") or 0):
                    _b["inbox_threads"] = nc
                tot_v = int(_b.get("views") or 0)
                if tot_v > 0 and ("organic_views" not in _b and "paid_views" not in _b):
                    _b["organic_views"] = tot_v
                    _b["paid_views"] = 0

            # Per-post & per-Reel deep Content Scorecard metrics
            post_meta_updates: list[tuple[str, str]] = []
            live_posts_by_id: dict[str, dict[str, Any]] = {}

            def _match_and_stage_hub_post(fb_obj_id: str, permalink: str, views_v: int, clicks_v: int, likes_v: int, cmts_v: int, shrs_v: int, vid3s_v: int = 0, avg_ms_v: int = 0, replays_v: int = 0) -> tuple[str, str]:
                for pr in p_rows:
                    try:
                        pm = json.loads(pr["platform_meta_json"] or "{}")
                    except Exception:
                        pm = {}
                    p_url_db = str(pr.get("post_url") or "")
                    if pm.get("fb_graph_post_id") == fb_obj_id or (fb_obj_id and fb_obj_id in p_url_db) or (permalink and p_url_db and permalink.rstrip("/") == p_url_db.rstrip("/")):
                        pm["metrics_views"] = max(views_v, int(pm.get("metrics_views") or 0))
                        pm["metrics_clicks"] = max(clicks_v, int(pm.get("metrics_clicks") or 0))
                        pm["metrics_likes"] = likes_v
                        pm["metrics_replies"] = cmts_v
                        pm["metrics_reposts"] = shrs_v
                        if vid3s_v > 0:
                            pm["metrics_video_3s"] = vid3s_v
                        if avg_ms_v > 0:
                            pm["metrics_avg_watch_ms"] = avg_ms_v
                        if replays_v > 0:
                            pm["metrics_replays"] = replays_v
                        pm["metrics_updated_at"] = now_iso
                        new_json = json.dumps(pm, ensure_ascii=False)
                        pr["platform_meta_json"] = new_json
                        post_meta_updates.append((new_json, pr["id"]))
                        return pr["id"], pr.get("ref_code") or ""
                return "", ""

            # A. Video Reels (with length, avg watch time & replay count)
            try:
                try:
                    reels = _graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/video_reels",
                        method="GET",
                        form_fields={
                            "fields": "id,description,created_time,permalink_url,views,length,likes.summary(total_count),comments.summary(total_count),video_insights.metric(fb_reels_total_plays,fb_reels_replay_count,post_video_avg_time_watched)",
                            "limit": "40",
                            "access_token": tok,
                        },
                    )
                except Exception:
                    reels = _graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/video_reels",
                        method="GET",
                        form_fields={
                            "fields": "id,description,created_time,permalink_url,views,length,likes.summary(total_count),comments.summary(total_count)",
                            "limit": "40",
                            "access_token": tok,
                        },
                    )
                for rl in (reels.get("data") or []):
                    rid = str(rl.get("id") or "")
                    if not rid:
                        continue
                    r_ins = {
                        str(x.get("name") or ""): ((x.get("values") or [{}])[0].get("value"))
                        for x in ((rl.get("video_insights") or {}).get("data") or [])
                    }
                    r_plays = int(r_ins.get("fb_reels_total_plays") or rl.get("views") or 0)
                    r_replays = int(r_ins.get("fb_reels_replay_count") or 0)
                    r_avg_ms = int(r_ins.get("post_video_avg_time_watched") or 0)
                    r_len_sec = round(float(rl.get("length") or 0), 1)
                    r_likes = int(((rl.get("likes") or {}).get("summary") or {}).get("total_count") or 0)
                    r_cmts = int(((rl.get("comments") or {}).get("summary") or {}).get("total_count") or 0)
                    r_url = str(rl.get("permalink_url") or "")
                    if r_url and not r_url.startswith("http"):
                        r_url = f"https://www.facebook.com{r_url}"
                    desc = re.sub(r"\s+", " ", str(rl.get("description") or "")).strip()
                    m_hid, m_ref = _match_and_stage_hub_post(rid, r_url, r_plays, 0, r_likes, r_cmts, 0, r_plays, r_avg_ms, r_replays)
                    live_posts_by_id[rid] = {
                        "fb_post_id": rid,
                        "hub_post_id": m_hid,
                        "ref_code": m_ref,
                        "format": "video_reels",
                        "is_video": True,
                        "created_date": str(rl.get("created_time") or "")[:10],
                        "title": desc[:130] or "Facebook Reel",
                        "permalink_url": r_url,
                        "views": r_plays,
                        "video_3s": int(rl.get("views") or r_plays),
                        "avg_watch_ms": r_avg_ms,
                        "replays": r_replays,
                        "length_sec": r_len_sec,
                        "clicks": 0,
                        "link_clicks": 0,
                        "other_clicks": 0,
                        "likes": r_likes,
                        "comments": r_cmts,
                        "shares": 0,
                    }
            except Exception:
                pass

            # B. Published Posts (Photos, Carousels, Text, Videos & cross-posted Reels)
            try:
                try:
                    feed = _graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/published_posts",
                        method="GET",
                        form_fields={
                            "fields": "id,message,status_type,created_time,permalink_url,shares,reactions.summary(total_count),comments.summary(total_count),insights.metric(post_media_view,post_clicks,post_clicks_by_type,post_video_views,post_video_avg_time_watched)",
                            "limit": "50",
                            "access_token": tok,
                        },
                    )
                except Exception:
                    feed = _graph_api_request(
                        f"https://graph.facebook.com/v25.0/{page_id}/published_posts",
                        method="GET",
                        form_fields={
                            "fields": "id,message,status_type,created_time,permalink_url,shares,reactions.summary(total_count),comments.summary(total_count),insights.metric(post_media_view,post_clicks)",
                            "limit": "50",
                            "access_token": tok,
                        },
                    )
                for fp in (feed.get("data") or []):
                    fb_pid = str(fp.get("id") or "")
                    if not fb_pid:
                        continue
                    reacts = int(((fp.get("reactions") or {}).get("summary") or {}).get("total_count") or 0)
                    cmts = int(((fp.get("comments") or {}).get("summary") or {}).get("total_count") or 0)
                    shrs = int((fp.get("shares") or {}).get("count") or 0)
                    raw_ins_map: dict[str, Any] = {}
                    for x in ((fp.get("insights") or {}).get("data") or []):
                        raw_ins_map[str(x.get("name") or "")] = ((x.get("values") or [{}])[0].get("value"))
                    p_views = int(raw_ins_map.get("post_media_view") or 0)
                    p_clicks = int(raw_ins_map.get("post_clicks") or 0)
                    p_vid3s = int(raw_ins_map.get("post_video_views") or 0)
                    p_avg_ms = int(raw_ins_map.get("post_video_avg_time_watched") or 0)
                    cbt = raw_ins_map.get("post_clicks_by_type") if isinstance(raw_ins_map.get("post_clicks_by_type"), dict) else {}
                    lnk_clk = int(cbt.get("link clicks") or 0)
                    oth_clk = int(cbt.get("other clicks") or 0) + int(cbt.get("photo view") or 0)

                    c_date = str(fp.get("created_time") or "")[:10]
                    if len(c_date) == 10 and c_date >= since_str and (p_clicks > 0 or lnk_clk > 0 or oth_clk > 0):
                        b = daily_map.setdefault(c_date, {})
                        b["post_clicks"] = b.get("post_clicks", 0) + p_clicks
                        b["link_clicks"] = b.get("link_clicks", 0) + lnk_clk
                        b["other_clicks"] = b.get("other_clicks", 0) + oth_clk

                    msg = re.sub(r"\s+", " ", str(fp.get("message") or "")).strip()
                    p_url = str(fp.get("permalink_url") or "")
                    st_type = str(fp.get("status_type") or "")
                    is_reel_url = "/reel/" in p_url
                    is_vid = bool(is_reel_url or st_type == "added_video" or p_vid3s > 0)
                    m_hid, m_ref = _match_and_stage_hub_post(fb_pid, p_url, p_views, p_clicks, reacts, cmts, shrs, p_vid3s, p_avg_ms, 0)

                    # Merge with existing Reel entry if permalink matches so we keep both Reels replays/length AND Post clicks/shares!
                    existing_reel = next((v for v in live_posts_by_id.values() if p_url and v.get("permalink_url") == p_url), None)
                    if existing_reel:
                        existing_reel["views"] = max(existing_reel["views"], p_views)
                        if p_vid3s > 0:
                            existing_reel["video_3s"] = p_vid3s
                        if p_avg_ms > 0 and not existing_reel.get("avg_watch_ms"):
                            existing_reel["avg_watch_ms"] = p_avg_ms
                        existing_reel["clicks"] = max(existing_reel.get("clicks", 0), p_clicks)
                        existing_reel["link_clicks"] = max(existing_reel.get("link_clicks", 0), lnk_clk)
                        existing_reel["other_clicks"] = max(existing_reel.get("other_clicks", 0), oth_clk)
                        existing_reel["likes"] = max(existing_reel.get("likes", 0), reacts)
                        existing_reel["comments"] = max(existing_reel.get("comments", 0), cmts)
                        existing_reel["shares"] = max(existing_reel.get("shares", 0), shrs)
                        if m_hid and not existing_reel.get("hub_post_id"):
                            existing_reel["hub_post_id"] = m_hid
                            existing_reel["ref_code"] = m_ref
                    else:
                        live_posts_by_id[fb_pid] = {
                            "fb_post_id": fb_pid,
                            "hub_post_id": m_hid,
                            "ref_code": m_ref,
                            "format": "video_reels" if is_reel_url else ("video" if is_vid else "post"),
                            "is_video": is_vid,
                            "created_date": c_date,
                            "title": msg[:130] or ("Facebook Reel" if is_reel_url else "Bài đăng Fanpage"),
                            "permalink_url": p_url,
                            "views": p_views,
                            "video_3s": p_vid3s,
                            "avg_watch_ms": p_avg_ms,
                            "replays": 0,
                            "length_sec": 0,
                            "clicks": p_clicks,
                            "link_clicks": lnk_clk,
                            "other_clicks": oth_clk,
                            "likes": reacts,
                            "comments": cmts,
                            "shares": shrs,
                        }
            except Exception:
                pass

            seen_urls: set[str] = set()
            live_posts_clean: list[dict[str, Any]] = []
            for item in sorted(
                live_posts_by_id.values(),
                key=lambda x: (x["views"] + x["likes"] * 5 + x["comments"] * 12 + x["clicks"] * 4 + x.get("shares", 0) * 10, x["created_date"]),
                reverse=True,
            ):
                u_key = item.get("permalink_url") or item["fb_post_id"]
                if u_key in seen_urls:
                    continue
                seen_urls.add(u_key)
                live_posts_clean.append(item)
                if len(live_posts_clean) >= 40:
                    break

            ch_name = ch.get("name") or info.get("name") or page_id
            pending_db_writes.append({
                "pid": pid,
                "cid": ch["id"],
                "ch_name": ch_name,
                "flw": flw,
                "lks": lks,
                "daily_map": daily_map,
                "post_meta_updates": post_meta_updates,
                "live_posts_clean": live_posts_clean,
            })
            sum_v_7d = sum(v.get("views", 0) for dk, v in daily_map.items() if dk >= d7_cutoff)
            sum_org_7d = sum(v.get("organic_views", 0) for dk, v in daily_map.items() if dk >= d7_cutoff)
            synced.append({
                "channel_id": ch["id"],
                "name": ch.get("name", ""),
                "followers": flw,
                "views": sum_v_7d,
                "organic_views_7d": sum_org_7d,
                "likes": lks,
                "posts_updated": len(post_meta_updates),
                "live_posts_count": len(live_posts_clean),
            })
        except Exception as exc:
            errors.append({"channel_id": ch["id"], "name": ch.get("name", ""), "error": str(exc)})

    # Phase 3: Single fast SQLite batch commit (<50ms)
    if pending_db_writes:
        with get_db(db_path) as db:
            for w in pending_db_writes:
                for new_json, post_id in w["post_meta_updates"]:
                    try:
                        pm_u = json.loads(new_json)
                    except Exception:
                        pm_u = {}
                    db.execute(
                        """
                        UPDATE posts
                        SET platform_meta_json=?,
                            metrics_views=MAX(COALESCE(metrics_views, 0), ?),
                            metrics_likes=?,
                            metrics_replies=?,
                            metrics_reposts=?,
                            metrics_updated_at=?
                        WHERE id=?
                        """,
                        (
                            new_json,
                            int(pm_u.get("metrics_views") or 0),
                            int(pm_u.get("metrics_likes") or 0),
                            int(pm_u.get("metrics_replies") or 0),
                            int(pm_u.get("metrics_reposts") or 0),
                            now_iso,
                            post_id,
                        ),
                    )
                dmap = w["daily_map"]
                # Ensure today_str always exists so current followers/likes & live_posts are written
                dmap.setdefault(today_str, {})
                for d_key, vals in sorted(dmap.items()):
                    is_today = (d_key == today_str)
                    _upsert_daily_metric_row(
                        db, d_key, w["pid"], w["cid"], w["ch_name"],
                        "fb", "graph_api",
                        w["flw"] if is_today else 0,
                        vals.get("views", 0),
                        w["lks"] if is_today else 0,
                        engagement=vals.get("engagements", 0),
                        extra={
                            "source": "graph_api",
                            "organic_views": vals.get("organic_views", 0),
                            "paid_views": vals.get("paid_views", 0),
                            "non_follower_views": vals.get("non_follower_views", 0),
                            "follower_views": vals.get("follower_views", 0),
                            "video_views": vals.get("video_views", 0),
                            "video_views_organic": vals.get("video_views_organic", 0),
                            "video_views_paid": vals.get("video_views_paid", 0),
                            "video_complete_30s": vals.get("video_complete_30s", 0),
                            "video_time_ms": vals.get("video_time_ms", 0),
                            "page_visits": vals.get("page_visits", 0),
                            "engagements": vals.get("engagements", 0),
                            "post_clicks": vals.get("post_clicks", 0),
                            "link_clicks": vals.get("link_clicks", 0),
                            "other_clicks": vals.get("other_clicks", 0),
                            "inbox_threads": vals.get("inbox_threads", 0),
                            "new_conversations": vals.get("new_conversations", 0),
                            "follows": vals.get("follows", 0),
                            "unfollows": vals.get("unfollows", 0),
                            **({"posts_updated": len(w["post_meta_updates"]), "live_posts": w["live_posts_clean"]} if is_today else {}),
                        },
                    )
    reconciled = {"imported": 0, "updated": 0, "ads_winners": 0}
    try:
        reconciled = reconcile_facebook_published_posts_to_hub(profile_id=profile_id, import_external=True, db_path=db_path)
    except Exception:
        pass
    return {
        "ok": True,
        "profile_id": profile_id or "all",
        "synced_count": len(synced),
        "synced": synced,
        "reconciled": reconciled,
        "errors": errors,
    }


def reconcile_facebook_published_posts_to_hub(
    profile_id: str = "",
    import_external: bool = True,
    lookback_days: int = 45,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Two-way reconciliation between Meta Fanpage `live_posts` (Reels + Feed Posts) and Content Hub's `posts` table:
      1) Updates live `metrics_views`, `metrics_likes`, `metrics_replies`, `metrics_reposts`, `perf_mult`, and `ads_recommended`
         directly onto Hub post cards so Calendar & FB Table show real views!
      2) Imports external Reels/Posts published directly via Meta Business Suite / mobile phone into Hub Calendar (`status='posted'`),
         flagging Organic Winners (>=2.2x Page average & >=250 views) with `ads_recommended=True` for 1-click Ads promotion!
    """
    profs = [get_profile(profile_id, db_path=db_path)] if (profile_id or "").strip() else list_profiles(db_path=db_path)
    cutoff_date = (dt.date.today() - dt.timedelta(days=max(7, int(lookback_days or 45)))).isoformat()
    now_iso = _now()
    imported_cnt = 0
    updated_cnt = 0
    winners_cnt = 0

    with get_db(db_path) as db:
        for pr in profs:
            pid = pr["id"]
            fb_chs = [c for c in (pr.get("channels") or []) if c.get("platform") == "fb" and c.get("active") is not False]
            if not fb_chs:
                continue

            existing_rows = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM posts WHERE profile_id=? AND platform='fb' AND COALESCE(deleted_at, '')=''",
                    (pid,),
                ).fetchall()
            ]

            for ch in fb_chs:
                cid = ch["id"]
                snap_row = db.execute(
                    """
                    SELECT extra_json FROM channel_metrics_daily
                    WHERE profile_id=? AND channel_id=? AND extra_json LIKE '%"live_posts"%'
                    ORDER BY snapshot_date DESC LIMIT 1
                    """,
                    (pid, cid),
                ).fetchone()
                if not snap_row:
                    continue
                try:
                    extra = json.loads(snap_row["extra_json"] or "{}")
                except Exception:
                    extra = {}
                live_posts = extra.get("live_posts") if isinstance(extra.get("live_posts"), list) else []
                if not live_posts:
                    continue

                nonzero_views = [int(lp.get("views") or 0) for lp in live_posts if int(lp.get("views") or 0) > 0]
                avg_page_views = (sum(nonzero_views) / len(nonzero_views)) if nonzero_views else 0.0

                for lp in live_posts:
                    fb_id = str(lp.get("fb_post_id") or "").strip()
                    p_url = str(lp.get("permalink_url") or "").strip()
                    c_date = str(lp.get("created_date") or "")[:10] or dt.date.today().isoformat()
                    raw_title = str(lp.get("title") or "").strip()
                    views_v = int(lp.get("views") or 0)
                    likes_v = int(lp.get("likes") or 0)
                    cmts_v = int(lp.get("comments") or 0)
                    shrs_v = int(lp.get("shares") or 0)
                    clicks_v = int(lp.get("clicks") or 0)
                    vid3s_v = int(lp.get("video_3s") or 0)
                    avg_ms_v = int(lp.get("avg_watch_ms") or 0)
                    replays_v = int(lp.get("replays") or 0)
                    is_vid = bool(lp.get("is_video") or lp.get("format") in ("video_reels", "video") or "/reel/" in p_url)

                    mult = round(views_v / avg_page_views, 2) if avg_page_views >= 30 and views_v > 0 else 1.0
                    is_ads_winner = bool(views_v >= 250 and mult >= 2.2)
                    if is_ads_winner:
                        winners_cnt += 1

                    # Match existing Hub post by fb_graph_post_id, permalink_url, hub_post_id, or (channel + date + caption prefix)
                    norm_prefix = re.sub(r"\s+", " ", raw_title.lower())[:38]
                    matched_row = None
                    for er in existing_rows:
                        try:
                            epm = json.loads(er.get("platform_meta_json") or "{}")
                        except Exception:
                            epm = {}
                        er_url = str(er.get("post_url") or "").strip().rstrip("/")
                        if (
                            (lp.get("hub_post_id") and er["id"] == lp["hub_post_id"])
                            or (fb_id and (epm.get("fb_graph_post_id") == fb_id or epm.get("fb_reel_video_id") == fb_id or fb_id in er_url))
                            or (p_url and er_url and p_url.rstrip("/") == er_url)
                        ):
                            matched_row = er
                            break
                        if not matched_row and er.get("channel_id") == cid and er.get("scheduled_date") == c_date and norm_prefix and len(norm_prefix) >= 12:
                            er_txt = re.sub(r"\s+", " ", f"{er.get('title','')} {er.get('caption','')}".lower()).strip()
                            if norm_prefix in er_txt:
                                matched_row = er
                                break

                    if matched_row:
                        try:
                            pm = json.loads(matched_row.get("platform_meta_json") or "{}")
                        except Exception:
                            pm = {}
                        if fb_id and not pm.get("fb_graph_post_id"):
                            pm["fb_graph_post_id"] = fb_id
                        pm["metrics_views"] = max(views_v, int(pm.get("metrics_views") or 0))
                        pm["metrics_clicks"] = max(clicks_v, int(pm.get("metrics_clicks") or 0))
                        pm["metrics_likes"] = likes_v
                        pm["metrics_replies"] = cmts_v
                        pm["metrics_reposts"] = shrs_v
                        if vid3s_v > 0:
                            pm["metrics_video_3s"] = vid3s_v
                        if avg_ms_v > 0:
                            pm["metrics_avg_watch_ms"] = avg_ms_v
                        if replays_v > 0:
                            pm["metrics_replays"] = replays_v
                        pm["perf_mult"] = mult
                        pm["ads_recommended"] = is_ads_winner
                        pm["metrics_updated_at"] = now_iso
                        new_pm_json = json.dumps(pm, ensure_ascii=False)
                        new_url = matched_row.get("post_url") or p_url or (f"https://www.facebook.com/{fb_id}" if fb_id else "")
                        db.execute(
                            """
                            UPDATE posts
                            SET post_url=?,
                                status=CASE WHEN status IN ('approved','filled') THEN 'posted' ELSE status END,
                                platform_meta_json=?,
                                metrics_views=MAX(COALESCE(metrics_views, 0), ?),
                                metrics_likes=?,
                                metrics_replies=?,
                                metrics_reposts=?,
                                metrics_updated_at=?
                            WHERE id=?
                            """,
                            (new_url, new_pm_json, views_v, likes_v, cmts_v, shrs_v, now_iso, matched_row["id"]),
                        )
                        matched_row["platform_meta_json"] = new_pm_json
                        matched_row["post_url"] = new_url
                        updated_cnt += 1
                    elif import_external and c_date >= cutoff_date and (fb_id or p_url):
                        new_id = f"post_fb_{hashlib.sha1((fb_id or p_url).encode('utf-8')).hexdigest()[:12]}"
                        if any(er["id"] == new_id for er in existing_rows):
                            continue
                        pm_new = {
                            "imported_from_meta": True,
                            "fb_graph_post_id": fb_id,
                            "fb_published_kind": "reel" if is_vid else "post",
                            "metrics_views": views_v,
                            "metrics_clicks": clicks_v,
                            "metrics_likes": likes_v,
                            "metrics_replies": cmts_v,
                            "metrics_reposts": shrs_v,
                            "metrics_video_3s": vid3s_v,
                            "metrics_avg_watch_ms": avg_ms_v,
                            "metrics_replays": replays_v,
                            "perf_mult": mult,
                            "ads_recommended": is_ads_winner,
                            "metrics_updated_at": now_iso,
                        }
                        title_clean = raw_title[:110] or ("Facebook Reels" if is_vid else "Bài đăng Fanpage")
                        eff_url = p_url or (f"https://www.facebook.com/{fb_id}" if fb_id else "")
                        db.execute(
                            """
                            INSERT INTO posts(
                                id, profile_id, channel_id, platform, title, caption, pillar, post_format,
                                scheduled_date, scheduled_time, status, owner_agent, next_actor, post_url,
                                platform_meta_json, metrics_views, metrics_likes, metrics_replies, metrics_reposts,
                                metrics_updated_at, updated_at
                            )
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            """,
                            (
                                new_id, pid, cid, "fb", title_clean, raw_title,
                                _infer_post_pillar_from_text(raw_title) if "_infer_post_pillar_from_text" in globals() else "knowledge",
                                "video_reels" if is_vid else "single_image",
                                c_date, "12:00", "posted", "meta_sync", "done", eff_url,
                                json.dumps(pm_new, ensure_ascii=False),
                                views_v, likes_v, cmts_v, shrs_v, now_iso, now_iso,
                            ),
                        )
                        existing_rows.append({"id": new_id, "channel_id": cid, "scheduled_date": c_date, "post_url": eff_url, "platform_meta_json": json.dumps(pm_new, ensure_ascii=False), "title": title_clean, "caption": raw_title})
                        imported_cnt += 1

        if imported_cnt > 0:
            _backfill_ref_codes(db)

    return {
        "ok": True,
        "imported": imported_cnt,
        "updated": updated_cnt,
        "ads_winners": winners_cnt,
    }


def promote_fb_post_to_ads_handoff(
    post_id: str,
    budget_hint: str = "200.000đ/ngày",
    objective_hint: str = "",
    actor: str = "human",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    1-Click Organic Winner -> Ads Handoff:
      1) Marks the post `ops_handoff='ads'`, `ops_status='pending'` for `Operation -> Bài chạy Ads & Seeding`.
      2) Injects/updates a structured campaign task row directly in `Operation -> Ads Facebook -> Bảng giao việc` (`ads_fb_board`)
         with exact Fanpage, Post ID / Permalink, Organic Views, Multiplier, and Goal (Messaging / Engagement).
    """
    post = get_post(post_id, db_path=db_path)
    prof = get_profile(post["profile_id"], db_path=db_path)
    ch = next((c for c in (prof.get("channels") or []) if c.get("id") == post.get("channel_id")), None)
    ch_name = (ch or {}).get("name") or prof.get("name") or "Fanpage"
    pmeta = dict(post.get("platform_meta") or {})
    views = max(int(post.get("metrics_views") or 0), int(pmeta.get("metrics_views") or 0))
    replays = int(pmeta.get("metrics_replays") or 0)
    clicks = int(pmeta.get("metrics_clicks") or 0)
    mult = float(pmeta.get("perf_mult") or 1.0)
    fb_pid = str(pmeta.get("fb_graph_post_id") or pmeta.get("fb_reel_video_id") or "").strip()
    obj = (objective_hint or ("Tin nhắn (Messaging) + Tương tác Reels" if post.get("post_format") == "video_reels" else "Tin nhắn (Messaging)")).strip()

    perf_tag = f"{views:,} xem ({mult:.1f}x TB Page)" if views > 0 else "Bài chọn chạy Ads"
    if replays > 0:
        perf_tag += f" · {replays:,} replay"
    if clicks > 0:
        perf_tag += f" · {clicks:,} click"
    ops_note = f"🔥 Đẩy vít Ads từ Content Hub ({perf_tag}) | Mục tiêu: {obj} | Ngân sách đề xuất: {budget_hint}"
    if fb_pid:
        ops_note += f" | Post ID: {fb_pid}"

    pmeta["ads_promoted_at"] = _now()
    pmeta["ads_promoted_by"] = actor
    updated_post = update_post(
        post["id"],
        {
            "ops_handoff": "ads",
            "ops_status": "pending",
            "ops_notes": ops_note,
            "platform_meta": pmeta,
        },
        db_path=db_path,
    )

    create_hub_notification(
        category="ads_handoff",
        severity="priority",
        title=f"🚀 Đã đẩy bài {post.get('ref_code') or ''} sang Bài chạy Ads & Seeding",
        body=f"[{ch_name}] {perf_tag} — {budget_hint}",
        profile_id=post["profile_id"],
        link_url=post.get("post_url") or "",
        meta={"post_id": post["id"], "fb_post_id": fb_pid},
        db_path=db_path,
    )
    return {"ok": True, "post": updated_post}


def check_facebook_inbox_sla_via_graph_api(
    profile_id: str = "",
    sla_minutes: int = 10,
    lookback_hours: int = 24,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Monitor Facebook Fanpage Messenger Inbox SLA via Graph API v25.0:
      - Checks active conversations updated in the last `lookback_hours` (default 24h)
      - Detects threads where the LAST message was sent by the customer (`from.id != page_id`)
        and has been waiting unanswered for >= `sla_minutes` (default 10 minutes).
      - Persists live snapshot in `settings('fb_inbox_sla_snapshot')` and fires critical SLA notifications
        (with 30-min cooldown per conversation so Zalo/Telegram & Hub bell alert shift staff without spamming).
    """
    profs = [get_profile(profile_id, db_path=db_path)] if (profile_id or "").strip() else list_profiles(db_path=db_path)
    now_utc = dt.datetime.now(dt.timezone.utc)
    sla_min = max(3, int(sla_minutes or 10))
    max_age_min = max(60, int(lookback_hours or 24) * 60)
    breached: list[dict[str, Any]] = []
    checked_pages = 0
    errors: list[dict[str, str]] = []

    for pr in profs:
        pid = pr["id"]
        _, _, raw_chs = _get_raw_profile_channels(pid, db_path=db_path)
        for ch in raw_chs:
            if ch.get("platform") != "fb" or ch.get("active") is False or ch.get("token_health") == "expired":
                continue
            tok = str(ch.get("access_token") or "").strip()
            page_id = _extract_fb_page_id_from_channel(ch)
            if not tok or not page_id:
                continue
            checked_pages += 1
            try:
                resp = _graph_api_request(
                    f"https://graph.facebook.com/v25.0/{page_id}/conversations",
                    method="GET",
                    form_fields={
                        "fields": "id,updated_time,unread_count,link,participants,messages.limit(2){from,message,created_time}",
                        "limit": "25",
                        "access_token": tok,
                    },
                    timeout=22,
                )
                for conv in (resp.get("data") if isinstance(resp.get("data"), list) else []):
                    upd_raw = str(conv.get("updated_time") or "").strip()
                    if not upd_raw:
                        continue
                    try:
                        upd_dt = dt.datetime.fromisoformat(upd_raw.replace("+0000", "+00:00").replace("Z", "+00:00"))
                    except Exception:
                        continue
                    age_min = int((now_utc - upd_dt).total_seconds() // 60)
                    if age_min < sla_min or age_min > max_age_min:
                        continue

                    msgs = ((conv.get("messages") or {}).get("data")) if isinstance(conv.get("messages"), dict) else []
                    unread_cnt = int(conv.get("unread_count") or 0)
                    last_from_customer = False
                    cust_name = "Khách hàng Messenger"
                    last_msg_txt = ""

                    if msgs and isinstance(msgs[0], dict):
                        m0 = msgs[0]
                        f0 = m0.get("from") if isinstance(m0.get("from"), dict) else {}
                        fid = str(f0.get("id") or "").strip()
                        if fid and fid != page_id:
                            last_from_customer = True
                            cust_name = str(f0.get("name") or cust_name).strip()
                            last_msg_txt = str(m0.get("message") or "").strip()
                    elif unread_cnt > 0:
                        last_from_customer = True
                        parts = ((conv.get("participants") or {}).get("data")) if isinstance(conv.get("participants"), dict) else []
                        for pt in (parts or []):
                            if isinstance(pt, dict) and str(pt.get("id") or "") != page_id:
                                cust_name = str(pt.get("name") or cust_name).strip()
                                break

                    if not last_from_customer:
                        continue

                    conv_link = str(conv.get("link") or "").strip()
                    inbox_url = (
                        f"https://www.facebook.com{conv_link}"
                        if conv_link.startswith("/")
                        else (conv_link or f"https://business.facebook.com/latest/inbox/all?asset_id={page_id}")
                    )
                    item = {
                        "conversation_id": str(conv.get("id") or ""),
                        "profile_id": pid,
                        "channel_id": ch["id"],
                        "channel_name": ch.get("name") or page_id,
                        "page_id": page_id,
                        "customer_name": cust_name,
                        "last_message": last_msg_txt[:160] or "(Khách gửi ảnh/nhãn dán hoặc tin nhắn chưa mở)",
                        "wait_minutes": age_min,
                        "unread_count": unread_cnt,
                        "inbox_url": inbox_url,
                        "updated_time": upd_raw,
                    }
                    breached.append(item)
            except Exception as exc:
                err_s = str(exc)[:180]
                if is_meta_token_auth_error(err_s):
                    mark_channel_token_health(pid, str(ch.get("id") or ""), "expired", err_s, db_path=db_path)
                errors.append({"channel": ch.get("name") or page_id, "error": err_s})

    breached.sort(key=lambda x: x["wait_minutes"], reverse=True)
    snapshot = {
        "ok": True,
        "checked_at": _now(),
        "sla_minutes": sla_min,
        "pages_checked": checked_pages,
        "breached_count": len(breached),
        "waiting_threads": breached[:25],
        "errors": errors,
    }
    with get_db(db_path) as db:
        db.execute(
            "INSERT INTO settings(key, value) VALUES('fb_inbox_sla_snapshot', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(snapshot, ensure_ascii=False),),
        )

    for b_it in breached[:5]:
        create_hub_notification(
            category="inbox_sla",
            severity="critical",
            title=f"🚨 Trễ SLA Inbox ({b_it['wait_minutes']} phút): {b_it['customer_name']}",
            body=f"[{b_it['channel_name']}] {b_it['last_message'][:140]}",
            profile_id=b_it["profile_id"],
            link_url=b_it["inbox_url"],
            meta=b_it,
            dedupe_key=f"fb_sla:{b_it['conversation_id']}",
            cooldown_sec=1800,
            db_path=db_path,
        )

    return snapshot


def get_cached_facebook_inbox_sla(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT value FROM settings WHERE key='fb_inbox_sla_snapshot'").fetchone()
    if not row or not row["value"]:
        return {"ok": True, "checked_at": "", "sla_minutes": 10, "breached_count": 0, "waiting_threads": []}
    try:
        snap = json.loads(row["value"])
    except Exception:
        return {"ok": True, "checked_at": "", "sla_minutes": 10, "breached_count": 0, "waiting_threads": []}
    if profile_id and profile_id.strip() and profile_id != "all":
        filtered = [t for t in (snap.get("waiting_threads") or []) if t.get("profile_id") == profile_id]
        return {**snap, "breached_count": len(filtered), "waiting_threads": filtered}
    return snap


# ---------------------------------------------------------------------------
# Module 2: Threads Live Comment Radar & AI Auto-Reply / Co-Pilot Supervision
# ---------------------------------------------------------------------------

MEDICAL_OR_SALES_KEYWORDS = (
    "giá", "bao nhiêu", "bn tiền", "chi phí", "đặt lịch", "địa chỉ", "ở đâu",
    "kích ứng", "đỏ rát", "bỏng", "sưng", "mưng mủ", "mụn mủ", "nhiễm trùng",
    "kháng sinh", "thuốc", "bầu", "mang thai", "cho con bú", "corticoid", "kem trộn",
    "bong tróc nặng", "tăng sắc tố", "thâm sạm", "sẹo rỗ", "laser", "peel nồng độ",
)


_OWN_STORE_PHONES = {"0964787144", "84964787144"}


def detect_customer_phone_in_comment(comment_text: str) -> str:
    """Detect Vietnamese mobile phone numbers left by customers in comments (ignoring the clinic's own hotline)."""
    raw = str(comment_text or "")
    if not raw:
        return ""
    for m in re.finditer(r"(?:\+?84|0)[\s\.\-]*[35789](?:[\s\.\-]*\d){8}\b", raw):
        digits = re.sub(r"\D", "", m.group(0))
        if digits.startswith("84") and len(digits) == 11:
            norm = "0" + digits[2:]
        else:
            norm = digits
        if len(norm) == 10 and norm not in _OWN_STORE_PHONES and digits not in _OWN_STORE_PHONES:
            return norm
    return ""


def classify_comment_risk(comment_text: str) -> str:
    lower = (comment_text or "").lower()
    if detect_customer_phone_in_comment(comment_text) or any(kw in lower for kw in MEDICAL_OR_SALES_KEYWORDS):
        return "medical_sales"
    return "low"


def _build_starter_ai_reply(comment_text: str, channel_name: str, persona: str, risk_level: str) -> str:
    txt = (comment_text or "").strip()
    if risk_level == "medical_sales":
        return (
            "Dạ tình trạng/câu hỏi này cần xem kỹ nền da hiện tại để tư vấn chuẩn y khoa nhất ạ. "
            "Chị nhắn nhẹ qua tin nhắn hoặc mô tả rõ hơn nền da đang dùng gì để Dược sĩ Khải Hoàn xem kỹ cho mình nha!"
        )
    if "?" in txt or any(w in txt.lower() for w in ("sao", "không ạ", "ko ạ", "được không", "loại nào", "tư vấn")):
        return "Dạ được nha bạn ơi, quan trọng nhất là mình đi từ tần suất thưa 2-3 buổi/tuần và dưỡng ẩm phục hồi đủ trước. Nền da hiện tại của bạn thiên dầu hay khô để mình gợi ý kỹ hơn nè?"
    return "Cảm ơn bạn đã đồng cảm nha! Chăm da cứ đúng cơ chế khoa học với kiên nhẫn là nền da khỏe bền lên rõ luôn ạ."


def _ingest_comments_on_conn(
    conn: sqlite3.Connection,
    profile_id: str,
    items: list[dict[str, Any]],
    device_id: str = "",
    platform_default: str = "threads",
) -> list[dict[str, Any]]:
    import hashlib
    import re

    prow = conn.execute("SELECT id, name, channels_json FROM profiles WHERE id=?", (profile_id,)).fetchone()
    if not prow:
        return []
    try:
        prof_channels = json.loads(prow["channels_json"] or "[]")
    except Exception:
        prof_channels = []

    now = _now()
    newly_created: list[dict[str, Any]] = []
    for raw in (items or []):
        if not isinstance(raw, dict):
            continue
        pl = str(raw.get("platform") or platform_default or "threads").strip().lower()
        if pl not in PLATFORMS:
            pl = "threads"
        text = str(raw.get("comment_text") or raw.get("text") or "").strip()
        if not text or len(text) < 2:
            continue
        # Filter out pure like/follow activity notifications & Suggested-for-you Follow bio cards
        if re.search(r"\b(liked your|followed you|started following|đã thích bài|đã bắt đầu theo dõi)\b", text, flags=re.IGNORECASE) and not raw.get("comment_text"):
            continue
        if is_follow_bio_garbage(text):
            continue
        raw_turl = str(raw.get("thread_url") or raw.get("url") or "").strip()
        if raw.get("source") == "passive_tab" and raw_turl:
            m_owner = re.search(r"threads\.(?:com|net)/@([a-zA-Z0-9._]+)/post/", raw_turl, flags=re.IGNORECASE)
            if m_owner:
                url_owner = m_owner.group(1).lower()
                own_handles = {
                    _extract_handle_from_name_or_url("threads", str(c.get("name") or ""), str(c.get("url") or "")).lstrip("@").lower()
                    for c in prof_channels
                    if c.get("platform") == "threads" and c.get("active") is not False
                }
                own_handles.discard("")
                if own_handles and url_owner not in own_handles:
                    continue
        author = str(raw.get("author_handle") or raw.get("author") or "").strip()
        if not author and " " in text:
            m_au = re.match(r"^(@?[a-zA-Z0-9._]{3,30})\s+(?:replied|commented|mentioned|đã trả lời|đã bình luận|đã nhắc)[:\s]+(.+)$", text, flags=re.IGNORECASE)
            if m_au:
                author = "@" + m_au.group(1).lstrip("@")
                text = m_au.group(2).strip()
        if author and not author.startswith("@") and pl in ("threads", "tiktok", "ig"):
            if re.match(r"^[a-zA-Z0-9._]+$", author):
                author = "@" + author

        ch_id = str(raw.get("channel_id") or "").strip()
        ch_name = str(raw.get("channel_name") or raw.get("account_name") or "").strip()
        matched_ch = None
        if ch_id:
            matched_ch = next((c for c in prof_channels if c.get("id") == ch_id), None)
        if not matched_ch:
            cid_guess, cname_guess = _match_metric_entry_to_channel(pl, ch_name, str(raw.get("thread_url") or raw.get("url") or ""), prof_channels)
            matched_ch = next((c for c in prof_channels if c.get("id") == cid_guess), None)
            ch_id = matched_ch["id"] if matched_ch else (ch_id or cid_guess)
            ch_name = (matched_ch.get("name") if matched_ch else "") or ch_name or cname_guess

        ext_id = str(raw.get("external_comment_id") or "").strip()
        dedupe_basis = ext_id if ext_id else f"{ch_id}|{author.lower()}|{re.sub(r'\\s+', ' ', text.lower())[:140]}"
        d_hash = hashlib.sha1(dedupe_basis.encode("utf-8")).hexdigest()[:24]

        exists = conn.execute(
            "SELECT id FROM social_comments_inbox WHERE profile_id=? AND platform=? AND dedupe_hash=?",
            (profile_id, pl, d_hash),
        ).fetchone()
        if exists:
            continue

        risk = classify_comment_risk(text)
        ch_mode = str((matched_ch or {}).get("reply_mode") or "copilot").lower()
        effective_mode = "copilot" if risk == "medical_sales" else (ch_mode if ch_mode in ("autopilot", "copilot") else "copilot")
        persona = str((matched_ch or {}).get("persona") or "")
        ai_draft = str(raw.get("ai_draft_reply") or "").strip() or _build_starter_ai_reply(text, ch_name, persona, risk)
        cid_row = f"tcmt_{int(time.time()*1000)}_{random.randint(100,999)}"
        thread_url = str(raw.get("thread_url") or raw.get("url") or "").strip()
        target_dev = device_id or str((matched_ch or {}).get("device_id") or "").strip()

        status = "ai_drafted"
        final_rep = ""
        rep_by = ""
        rep_at = ""
        if effective_mode == "autopilot" and risk == "low" and ai_draft:
            # Auto-Pilot: queue reply immediately to bound Chrome Profile (or mark replied for Content observation)
            final_rep = ai_draft
            rep_by = "anti_auto"
            rep_at = now
            status = "replied"
            if target_dev:
                cmd_id = f"cmd_{int(time.time()*1000)}_{random.randint(100,999)}"
                conn.execute(
                    """
                    INSERT INTO ext_commands(id, device_id, profile_id, action, payload_json, status, created_by, created_at, updated_at)
                    VALUES(?,?,?,?,?,'pending','anti_autopilot',?,?)
                    """,
                    (
                        cmd_id,
                        target_dev,
                        profile_id,
                        "reply_comment",
                        json.dumps({"url": thread_url, "match_text": text[:60], "reply_text": final_rep, "auto_submit": True, "comment_id": cid_row}, ensure_ascii=False),
                        now,
                        now,
                    ),
                )

        prio_hits = list(detect_buying_intent_keywords(text))
        det_phone = str(raw.get("detected_phone") or "").strip() or detect_customer_phone_in_comment(text)
        has_phone = 1 if det_phone else 0
        is_hidden_fb = 1 if raw.get("is_hidden_on_fb") else 0
        post_kind = str(raw.get("post_kind") or "").strip()
        if det_phone and "SĐT KHÁCH" not in prio_hits:
            prio_hits.insert(0, "SĐT KHÁCH")
        is_prio = 1 if (prio_hits or risk == "medical_sales" or has_phone) else 0
        prio_kw_str = ", ".join(prio_hits)

        if raw.get("already_replied_on_fb"):
            status = "replied"
            rep_by = "page_admin"
            rep_at = now

        author_disp = author or ("Khách Fanpage" if pl == "fb" else "@khach_threads")
        conn.execute(
            """
            INSERT INTO social_comments_inbox(
                id, dedupe_hash, profile_id, channel_id, channel_name, platform, post_id, thread_url,
                external_comment_id, author_handle, comment_text, risk_level, reply_mode,
                ai_draft_reply, final_reply, status, replied_by, device_id, created_at, replied_at, updated_at,
                is_priority, priority_keywords, is_hidden_on_fb, has_phone, detected_phone, post_kind
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                cid_row, d_hash, profile_id, ch_id, ch_name, pl, str(raw.get("post_id") or ""), thread_url,
                ext_id, author_disp, text, risk, effective_mode,
                ai_draft, final_rep, status, rep_by, target_dev, now, rep_at, now,
                is_prio, prio_kw_str, is_hidden_fb, has_phone, det_phone, post_kind,
            ),
        )
        if status != "replied":
            _insert_hub_notification_on_conn(
                conn,
                category="comment_phone_shield" if has_phone else ("comment_priority" if is_prio else "comment_new"),
                severity="critical" if has_phone else ("priority" if is_prio else "info"),
                title=(
                    f"🛡️ Đã TỰ ẨN SĐT khách ({det_phone}) chống cướp đơn — {author_disp}"
                    if (has_phone and is_hidden_fb)
                    else (
                        f"📞 Khách để lại SĐT ({det_phone}) — {author_disp}"
                        if has_phone
                        else (
                            f"🔥 Comment hỏi {', '.join(prio_hits[:2]).upper() or 'TƯ VẤN'} từ {author_disp}"
                            if is_prio
                            else f"💬 Comment mới ({pl.upper()}) từ {author_disp}"
                        )
                    )
                ),
                body=f"[{ch_name or pl.upper()}] {text[:180]}",
                profile_id=profile_id,
                link_url=thread_url,
                meta={
                    "subtab": "mod_fb" if pl == "fb" else "mod_threads",
                    "comment_id": cid_row,
                    "platform": pl,
                    "channel_name": ch_name,
                    "author_handle": author_disp,
                    "is_priority": bool(is_prio),
                    "has_phone": bool(has_phone),
                    "detected_phone": det_phone,
                    "is_hidden_on_fb": bool(is_hidden_fb),
                    "priority_keywords": prio_hits,
                },
            )
        row = conn.execute("SELECT * FROM social_comments_inbox WHERE id=?", (cid_row,)).fetchone()
        newly_created.append(dict(row))

    if newly_created:
        pending_cnt = sum(1 for c in newly_created if c["status"] in ("new", "ai_drafted"))
        auto_cnt = sum(1 for c in newly_created if c["status"] == "replied")
        conn.execute(
            "INSERT INTO agent_messages(sender, recipient, topic, post_id, content, is_read, created_at) VALUES(?,?,?,?,?,0,?)",
            (
                "threads_radar",
                "anti",
                "threads_comments",
                "",
                f"🔔 [{prow['name']}] Có {len(newly_created)} comment Threads mới ({pending_cnt} chờ duyệt/trả lời, {auto_cnt} Auto-Pilot đã phản hồi). Gọi hub_list_threads_comments để kiểm tra & nâng cấp câu trả lời chuyên môn.",
                now,
            ),
        )
    return newly_created


def _auto_ingest_device_threads_comments(
    conn: sqlite3.Connection,
    profile_id: str,
    device_id: str,
    notifications: dict[str, Any],
    device_accounts: dict[str, str] | None = None,
) -> int:
    th_block = notifications.get("threads") if isinstance(notifications.get("threads"), dict) else {}
    raw_items: list[dict[str, Any]] = []
    acc_name = str(th_block.get("account_name") or (device_accounts or {}).get("threads") or "").strip()
    base_url = str(th_block.get("url") or "").strip()
    for it in (th_block.get("replies") or th_block.get("items") or []):
        if isinstance(it, dict):
            raw_items.append({"platform": "threads", "account_name": it.get("account_name") or acc_name, "url": it.get("thread_url") or it.get("url") or base_url, **it})
    if isinstance(notifications.get("social_comments"), list):
        raw_items.extend([x for x in notifications["social_comments"] if isinstance(x, dict)])
    if not raw_items:
        return 0
    buckets: dict[str, list[dict[str, Any]]] = {}
    for item in raw_items:
        pl = str(item.get("platform") or "threads").strip().lower()
        r_pid, r_cid, r_cname = resolve_incoming_asset_project(
            conn,
            platform_name=pl,
            raw_name=str(item.get("channel_name") or item.get("account_name") or acc_name or ""),
            raw_url=str(item.get("thread_url") or item.get("url") or base_url or ""),
            device_id=str(item.get("device_id") or device_id or ""),
            fallback_profile_id=profile_id,
        )
        if not r_pid:
            continue
        enriched = dict(item)
        if r_cid and not enriched.get("channel_id"):
            enriched["channel_id"] = r_cid
        if r_cname and not enriched.get("channel_name"):
            enriched["channel_name"] = r_cname
        buckets.setdefault(r_pid, []).append(enriched)
    total_created = 0
    for b_pid, b_items in buckets.items():
        total_created += len(_ingest_comments_on_conn(conn, b_pid, b_items, device_id=device_id, platform_default="threads"))
    return total_created


def ingest_social_comments(
    profile_id: str,
    items: list[dict[str, Any]],
    device_id: str = "",
    platform_default: str = "threads",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    explicit_pid = ""
    if profile_id and profile_id.strip() and profile_id.strip().lower() != "auto":
        explicit_pid = get_profile(profile_id, db_path=db_path)["id"]
    created_all: list[dict[str, Any]] = []
    routed_by_profile: dict[str, int] = {}
    skipped_unrouted = 0
    with get_db(db_path) as db:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for raw in (items or []):
            if not isinstance(raw, dict):
                continue
            pl = str(raw.get("platform") or platform_default or "threads").strip().lower()
            raw_acc = str(raw.get("channel_name") or raw.get("account_name") or "").strip()
            raw_url = str(raw.get("thread_url") or raw.get("url") or "").strip()
            item_dev = str(raw.get("device_id") or device_id or "").strip()
            # Server-side multi-project split: if item carries an account_name/url/device belonging to a specific project, route to THAT project!
            r_pid, r_cid, r_cname = resolve_incoming_asset_project(
                db,
                platform_name=pl,
                raw_name=raw_acc,
                raw_url=raw_url,
                device_id=item_dev,
                fallback_profile_id=explicit_pid,
            )
            if not r_pid:
                skipped_unrouted += 1
                continue
            enriched = dict(raw)
            if r_cid and not enriched.get("channel_id"):
                enriched["channel_id"] = r_cid
            if r_cname and not enriched.get("channel_name"):
                enriched["channel_name"] = r_cname
            buckets.setdefault(r_pid, []).append(enriched)
        for b_pid, b_items in buckets.items():
            c_list = _ingest_comments_on_conn(db, b_pid, b_items, device_id=device_id, platform_default=platform_default)
            created_all.extend(c_list)
            routed_by_profile[b_pid] = len(c_list)
    return {
        "ok": True,
        "profile_id": explicit_pid or (next(iter(routed_by_profile.keys()), "")),
        "routed_by_profile": routed_by_profile,
        "skipped_unrouted": skipped_unrouted,
        "new_count": len(created_all),
        "created": created_all,
    }


def list_social_comments(
    profile_id: str = "",
    platform_name: str = "threads",
    status: str = "",
    limit: int = 80,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses, params = [], []
    if profile_id and profile_id.strip():
        resolved = get_profile(profile_id, db_path=db_path)["id"]
        clauses.append("profile_id = ?")
        params.append(resolved)
    if platform_name:
        clauses.append("platform = ?")
        params.append(platform_name.strip().lower())
    if status:
        if status == "pending":
            clauses.append("status IN ('new', 'ai_drafted')")
        else:
            clauses.append("status = ?")
            params.append(status.strip().lower())
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_db(db_path) as db:
        rows = db.execute(
            f"SELECT * FROM social_comments_inbox {where} ORDER BY CASE WHEN status IN ('new','ai_drafted') THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
            [*params, max(1, min(int(limit or 80), 250))],
        ).fetchall()
    return [dict(r) for r in rows]


def get_threads_inbox_summary(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    clauses = ["platform = 'threads'"]
    params: list[Any] = []
    if profile_id and profile_id.strip():
        resolved = get_profile(profile_id, db_path=db_path)["id"]
        clauses.append("profile_id = ?")
        params.append(resolved)
    where = "WHERE " + " AND ".join(clauses)
    with get_db(db_path) as db:
        rows = db.execute(
            f"SELECT profile_id, status, risk_level, replied_by FROM social_comments_inbox {where}",
            params,
        ).fetchall()
    by_profile: dict[str, dict[str, int]] = {}
    total_pending = 0
    total_auto_replied = 0
    total_medical_pending = 0
    for r in rows:
        pid = r["profile_id"]
        bucket = by_profile.setdefault(pid, {"pending": 0, "auto_replied": 0, "human_replied": 0, "medical_pending": 0, "total": 0})
        bucket["total"] += 1
        if r["status"] in ("new", "ai_drafted"):
            bucket["pending"] += 1
            total_pending += 1
            if r["risk_level"] == "medical_sales":
                bucket["medical_pending"] += 1
                total_medical_pending += 1
        elif r["status"] == "replied":
            if r["replied_by"] == "anti_auto":
                bucket["auto_replied"] += 1
                total_auto_replied += 1
            else:
                bucket["human_replied"] += 1
    return {
        "pending_total": total_pending,
        "medical_pending_total": total_medical_pending,
        "auto_replied_total": total_auto_replied,
        "by_profile": by_profile,
    }


def generate_ai_comment_reply(comment_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Use real LLM (DeepSeek / Gemini / OpenAI) to draft a tailored, clinical & empathetic Fanpage/Threads reply
    matching the specific Fanpage's Persona and Project Brand Voice.
    """
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (comment_id.strip(),)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy comment '{comment_id}'.")
        cmt = dict(row)

    prof = get_profile(cmt["profile_id"], db_path=db_path)
    ch = next((c for c in (prof.get("channels") or []) if c.get("id") == cmt.get("channel_id")), None)
    persona = str((ch or {}).get("persona") or "").strip()
    b_voice = str(prof.get("brand_voice") or "").strip()
    has_phone = bool(cmt.get("has_phone"))

    sys_prompt = (
        "Bạn là Dược sĩ / Chuyên viên tư vấn da liễu trực Fanpage thực chiến tại Việt Nam.\n"
        f"- Dự án: {prof.get('name', '')}\n"
        f"- Brand Voice gốc: {b_voice or 'Chuyên môn chuẩn y khoa, tận tâm, lịch sự, minh bạch.'}\n"
        f"- Vai diễn riêng của kênh [{cmt.get('channel_name') or 'Fanpage'}]: {persona or 'Dược sĩ tư vấn 1:1 gần gũi, đúng trọng tâm chuyên môn.'}\n"
        "QUY TẮC TRẢ LỜI COMMENT:\n"
        "1. Ngắn gọn 1–3 câu tự nhiên như người thật gõ, xưng hô ấm áp (Dạ Dược sĩ Khải Hoàn chào anh/chị hoặc bạn), tuyệt đối không máy móc rập khuôn.\n"
        "2. Trả lời đúng trọng tâm thắc mắc của khách (không cam kết khỏi 100%, không báo giá cứng trên comment công khai nếu cần soi tình trạng da, mời khách check tin nhắn Messenger để Dược sĩ xem kỹ tình trạng da 1:1).\n"
        + ("3. Khách vừa để lại SỐ ĐIỆN THOẠI (hệ thống đã tự ẩn comment để bảo mật SĐT cho khách): hãy báo khách yên tâm hệ thống đã ẩn bình luận bảo mật SĐT và Dược sĩ đang liên hệ/nhắn qua Zalo & Messenger ngay.\n" if has_phone else "")
        + "4. Chỉ trả về đúng nội dung câu trả lời, không thêm ngoặc kép hay lời giải thích."
    )
    user_prompt = (
        f"Khách hàng [{cmt.get('author_handle', 'Khách')}] bình luận trên {cmt.get('channel_name', 'Fanpage')}:\n"
        f"'{cmt.get('comment_text', '')}'\n"
        "Hãy viết câu trả lời chuẩn nhất:"
    )
    reply_txt, model_tag = call_hub_llm(
        system_prompt=sys_prompt,
        user_prompt=user_prompt,
        temperature=0.35,
        max_tokens=320,
        json_mode=False,
        db_path=db_path,
    )
    clean_rep = reply_txt.strip().strip('"').strip("“”")
    now = _now()
    with get_db(db_path) as db:
        db.execute(
            "UPDATE social_comments_inbox SET ai_draft_reply=?, status=CASE WHEN status='replied' THEN 'replied' ELSE 'ai_drafted' END, updated_at=? WHERE id=?",
            (clean_rep, now, cmt["id"]),
        )
        updated = dict(db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (cmt["id"],)).fetchone())
    return {"ok": True, "model_used": model_tag, "reply_text": clean_rep, "comment": updated}


def sync_facebook_comments_via_graph_api(
    profile_id: str = "",
    posts_per_page: int = 25,
    max_pages: int = 20,
    auto_hide_phones: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Pull recent customer comments from BOTH Native Facebook Reels (`/{page_id}/video_reels`)
    AND Feed Posts (`/{page_id}/published_posts`) on Server Xeon (0 Chrome needed!):
      - Auto-hides customer phone-number comments on Meta (`is_hidden=true`) to prevent competitor lead-poaching!
      - Detects whether the Page admin already replied on Meta Business Suite (`already_replied_on_fb`)
      - Pre-drafts real AI pharmacist replies (`deepseek-chat`) for new unanswered priority/question comments.
    """
    profs = [get_profile(profile_id, db_path=db_path)] if (profile_id or "").strip() else list_profiles(db_path=db_path)
    targets: list[tuple[str, dict[str, Any], str, str]] = []
    for pr in profs:
        pid = pr["id"]
        _, _, raw_chs = _get_raw_profile_channels(pid, db_path=db_path)
        for ch in raw_chs:
            if ch.get("platform") != "fb" or ch.get("active") is False:
                continue
            if ch.get("token_health") == "expired":
                continue
            tok = str(ch.get("access_token") or "").strip()
            page_id = _extract_fb_page_id_from_channel(ch)
            if tok and page_id:
                targets.append((pid, ch, tok, page_id))

    if not (profile_id or "").strip() and len(targets) > max_pages > 0:
        with get_db(db_path) as db:
            row = db.execute("SELECT value FROM settings WHERE key='fb_cmt_sync_cursor'").fetchone()
            cursor = int(row["value"]) if row and str(row["value"]).isdigit() else 0
            cursor = cursor % len(targets)
            rotated = targets[cursor:] + targets[:cursor]
            targets = rotated[:max_pages]
            next_cursor = (cursor + max_pages) % (len(rotated))
            db.execute(
                "INSERT INTO settings(key, value) VALUES('fb_cmt_sync_cursor', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(next_cursor),),
            )

    total_fetched = 0
    total_new = 0
    auto_hidden_phones = 0
    pages_synced = 0
    errors: list[dict[str, str]] = []
    limit_n = max(1, min(int(posts_per_page or 25), 40))
    by_proj_items: dict[str, list[dict[str, Any]]] = {}
    seen_ext_cids: set[str] = set()

    for pid, ch, tok, page_id in targets:
        pages_synced += 1
        ch_name_clean = (ch.get("name") or "").strip().lower()

        def _collect_from_edge(edge_name: str, post_kind_lbl: str) -> None:
            nonlocal total_fetched, auto_hidden_phones
            try:
                resp = _graph_api_request(
                    f"https://graph.facebook.com/v25.0/{page_id}/{edge_name}",
                    method="GET",
                    form_fields={
                        "fields": "id,permalink_url,comments.limit(20){id,from,message,created_time,is_hidden,comments.limit(4){from}}",
                        "limit": str(limit_n),
                        "access_token": tok,
                    },
                )
            except Exception:
                resp = _graph_api_request(
                    f"https://graph.facebook.com/v25.0/{page_id}/{edge_name}",
                    method="GET",
                    form_fields={
                        "fields": "id,permalink_url,comments.limit(20){id,from,message,created_time}",
                        "limit": str(limit_n),
                        "access_token": tok,
                    },
                )
            for p_obj in (resp.get("data") if isinstance(resp.get("data"), list) else []):
                raw_plink = str(p_obj.get("permalink_url") or "").strip()
                plink = (
                    f"https://www.facebook.com{raw_plink}"
                    if raw_plink.startswith("/")
                    else (raw_plink or f"https://www.facebook.com/{p_obj.get('id', '')}")
                )
                cmts_data = (p_obj.get("comments") or {}).get("data") if isinstance(p_obj.get("comments"), dict) else []
                for c_obj in (cmts_data or []):
                    if not isinstance(c_obj, dict):
                        continue
                    ext_cid = str(c_obj.get("id") or "").strip()
                    if ext_cid and ext_cid in seen_ext_cids:
                        continue
                    msg = str(c_obj.get("message") or "").strip()
                    if len(msg) < 2:
                        continue
                    from_obj = c_obj.get("from") if isinstance(c_obj.get("from"), dict) else {}
                    from_id = str(from_obj.get("id") or "").strip()
                    from_name = str(from_obj.get("name") or "Khách Fanpage").strip()
                    if (from_id and from_id == page_id) or (ch_name_clean and from_name.lower() == ch_name_clean):
                        continue
                    if ext_cid:
                        seen_ext_cids.add(ext_cid)

                    # Check if Page Admin already replied in sub-thread
                    sub_cmts = ((c_obj.get("comments") or {}).get("data")) if isinstance(c_obj.get("comments"), dict) else []
                    already_rep = any(
                        isinstance(sc, dict)
                        and (
                            str((sc.get("from") or {}).get("id") or "") == page_id
                            or (ch_name_clean and str((sc.get("from") or {}).get("name") or "").strip().lower() == ch_name_clean)
                        )
                        for sc in (sub_cmts or [])
                    )

                    det_phone = detect_customer_phone_in_comment(msg)
                    is_hidden = bool(c_obj.get("is_hidden"))
                    if det_phone and auto_hide_phones and ext_cid and not is_hidden:
                        try:
                            _graph_api_request(
                                f"https://graph.facebook.com/v25.0/{ext_cid}",
                                method="POST",
                                form_fields={"is_hidden": "true", "access_token": tok},
                            )
                            is_hidden = True
                            auto_hidden_phones += 1
                        except Exception:
                            pass

                    total_fetched += 1
                    by_proj_items.setdefault(pid, []).append({
                        "platform": "fb",
                        "channel_id": ch["id"],
                        "channel_name": ch.get("name") or page_id,
                        "thread_url": plink,
                        "external_comment_id": ext_cid,
                        "author_handle": from_name,
                        "comment_text": msg,
                        "detected_phone": det_phone,
                        "is_hidden_on_fb": is_hidden,
                        "already_replied_on_fb": already_rep,
                        "post_kind": post_kind_lbl,
                    })

        try:
            # 1. Scan Native Reels comments first (where 90% of Khai Hoan traffic & buying questions live!)
            try:
                _collect_from_edge("video_reels", "reel")
            except Exception:
                pass
            # 2. Scan Published Feed / Photo / Ads posts
            _collect_from_edge("published_posts", "post")
        except Exception as exc:
            err_msg = str(exc)[:180]
            if is_meta_token_auth_error(err_msg):
                mark_channel_token_health(pid, str(ch.get("id") or ""), "expired", err_msg, db_path=db_path)
            errors.append({"channel": ch.get("name") or page_id, "error": err_msg})

    newly_inserted_all: list[dict[str, Any]] = []
    for pid, items_for_proj in by_proj_items.items():
        if items_for_proj:
            with get_db(db_path) as db:
                created = _ingest_comments_on_conn(db, pid, items_for_proj, platform_default="fb")
                total_new += len(created)
                newly_inserted_all.extend(created)

    # Pre-draft real AI pharmacist replies for up to 5 new unanswered priority/question FB comments
    ai_drafted_cnt = 0
    if newly_inserted_all and get_gemini_ai_config(db_path=db_path).get("has_key"):
        candidates = [
            c for c in newly_inserted_all
            if c.get("status") != "replied" and (c.get("is_priority") or "?" in str(c.get("comment_text") or "") or len(str(c.get("comment_text") or "")) >= 14)
        ]
        for c_item in candidates[:5]:
            try:
                generate_ai_comment_reply(c_item["id"], db_path=db_path)
                ai_drafted_cnt += 1
            except Exception:
                break

    return {
        "ok": True,
        "pages_synced": pages_synced,
        "comments_fetched": total_fetched,
        "new_comments": total_new,
        "auto_hidden_phones": auto_hidden_phones,
        "ai_drafted": ai_drafted_cnt,
        "errors": errors,
    }


def draft_or_send_comment_reply(
    comment_id: str,
    reply_text: str = "",
    action: str = "send",
    actor: str = "human",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Manage a Facebook / Threads comment:
    - action='ai_draft': Real LLM (`deepseek-chat` / `gemini`) drafts a Persona-matched pharmacist reply.
    - action='hide' / 'unhide': Hides or unhides the comment on Facebook Graph API (`is_hidden=true/false`).
    - action='draft': Saves manual/Anti draft into `ai_draft_reply`.
    - action='send': Sends reply via Facebook/Threads Graph API (0 Chrome needed!) or Chrome Extension fallback.
    - action='ignore': Marks comment ignored so it clears the pending queue.
    """
    now = _now()
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (comment_id.strip(),)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy comment '{comment_id}'.")
        cmt = dict(row)

    act = (action or "send").strip().lower()
    if act == "ignore":
        with get_db(db_path) as db:
            db.execute("UPDATE social_comments_inbox SET status='ignored', updated_at=? WHERE id=?", (now, cmt["id"]))
            updated = dict(db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (cmt["id"],)).fetchone())
        return {"ok": True, "action": "ignored", "comment": updated}

    if act == "ai_draft":
        out = generate_ai_comment_reply(cmt["id"], db_path=db_path)
        return {"ok": True, "action": "ai_drafted", "model_used": out.get("model_used"), "comment": out["comment"]}

    if act in ("hide", "unhide"):
        if cmt["platform"] != "fb" or not cmt.get("external_comment_id"):
            raise ValueError("Chỉ hỗ trợ ẩn/hiện trực tiếp trên Facebook với comment có external_comment_id.")
        _, _, raw_chs = _get_raw_profile_channels(cmt["profile_id"], db_path=db_path)
        ch = next((c for c in raw_chs if c.get("id") == cmt.get("channel_id")), None) or next(
            (c for c in raw_chs if c.get("platform") == "fb" and c.get("access_token")), None
        )
        tok = str((ch or {}).get("access_token") or "").strip()
        if not tok:
            raise ValueError("Fanpage chưa gắn Token API để ẩn/hiện comment.")
        hide_flag = (act == "hide")
        _graph_api_request(
            f"https://graph.facebook.com/v25.0/{cmt['external_comment_id']}",
            method="POST",
            form_fields={"is_hidden": "true" if hide_flag else "false", "access_token": tok},
        )
        with get_db(db_path) as db:
            db.execute(
                "UPDATE social_comments_inbox SET is_hidden_on_fb=?, updated_at=? WHERE id=?",
                (1 if hide_flag else 0, now, cmt["id"]),
            )
            updated = dict(db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (cmt["id"],)).fetchone())
        return {"ok": True, "action": act, "is_hidden_on_fb": hide_flag, "comment": updated}

    clean_reply = (reply_text or cmt.get("ai_draft_reply") or "").strip()
    if not clean_reply:
        raise ValueError("Nội dung câu trả lời không được để trống.")

    if act == "draft":
        with get_db(db_path) as db:
            db.execute(
                "UPDATE social_comments_inbox SET ai_draft_reply=?, status=CASE WHEN status='replied' THEN 'replied' ELSE 'ai_drafted' END, updated_at=? WHERE id=?",
                (clean_reply, now, cmt["id"]),
            )
            updated = dict(db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (cmt["id"],)).fetchone())
        return {"ok": True, "action": "drafted", "comment": updated}

    # action == 'send'
    _, _, raw_chs = _get_raw_profile_channels(cmt["profile_id"], db_path=db_path)
    ch = next((c for c in raw_chs if c.get("id") == cmt.get("channel_id")), None)
    tok = str((ch or {}).get("access_token") or "").strip()
    delivery = "recorded"
    ext_cmd_id = ""

    if cmt["platform"] == "fb" and tok and cmt.get("external_comment_id"):
        _graph_api_request(
            f"https://graph.facebook.com/v21.0/{cmt['external_comment_id']}/comments",
            method="POST",
            form_fields={"message": clean_reply, "access_token": tok},
        )
        delivery = "fb_graph_api"
    elif cmt["platform"] == "threads" and tok and cmt.get("external_comment_id"):
        th_uid = str((ch or {}).get("page_id") or "me").strip() or "me"
        container = _graph_api_request(
            f"https://graph.threads.net/v1.0/{th_uid}/threads",
            method="POST",
            form_fields={"media_type": "TEXT", "text": clean_reply, "reply_to_id": cmt["external_comment_id"], "access_token": tok},
        )
        if container.get("id"):
            _graph_api_request(
                f"https://graph.threads.net/v1.0/{th_uid}/threads_publish",
                method="POST",
                form_fields={"creation_id": container["id"], "access_token": tok},
            )
            delivery = "threads_api"
    else:
        devices = list_device_bindings(db_path=db_path)
        prof_devs = [d for d in devices if d.get("profile_id") == cmt["profile_id"]]
        online_prof = _rank_devices_active_standby([d for d in prof_devs if d.get("is_online")])
        online_all = _rank_devices_active_standby([d for d in devices if d.get("is_online")])
        matched_dev = _match_channel_to_device(ch, online_prof) or _match_channel_to_device(ch, online_all)
        target_dev_id = (matched_dev["device_id"] if matched_dev else "") or cmt.get("device_id", "")
        if target_dev_id:
            cmd = enqueue_ext_command(
                action="reply_comment",
                payload={
                    "url": cmt.get("thread_url", ""),
                    "match_text": cmt["comment_text"][:60],
                    "reply_text": clean_reply,
                    "auto_submit": True,
                    "comment_id": cmt["id"],
                },
                device_id=target_dev_id,
                profile_id=cmt["profile_id"],
                created_by=actor,
                db_path=db_path,
            )
            delivery = "chrome_extension"
            ext_cmd_id = cmd["id"]

    replied_by_val = "anti_auto" if actor in ("anti", "anti_auto", "mcp_agent") else "human_approved"
    with get_db(db_path) as db:
        db.execute(
            "UPDATE social_comments_inbox SET ai_draft_reply=?, final_reply=?, status='replied', replied_by=?, replied_at=?, updated_at=? WHERE id=?",
            (clean_reply, clean_reply, replied_by_val, now, now, cmt["id"]),
        )
        updated = dict(db.execute("SELECT * FROM social_comments_inbox WHERE id=?", (cmt["id"],)).fetchone())
    return {"ok": True, "action": "replied", "delivery": delivery, "command_id": ext_cmd_id, "comment": updated}


# ---------------------------------------------------------------------------
# Module 3: TikTok / Eagle Video -> 1-Click Cross-Post to Facebook Reels
# ---------------------------------------------------------------------------

def cross_post_video_to_fb_reels(
    post_id: str,
    target_channel_ids: list[str] | None = None,
    first_comment: str = "",
    scheduled_date: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Clone a TikTok / Short Video post (preserving lightweight Eagle Local Video link) into native Facebook Reels across selected Fanpages."""
    import re

    src = get_post(post_id, db_path=db_path)
    prof = get_profile(src["profile_id"], db_path=db_path)
    fb_chs = [c for c in (prof.get("channels") or []) if c.get("platform") == "fb" and c.get("active", True)]
    if target_channel_ids:
        wanted = {str(x).strip() for x in target_channel_ids if str(x).strip()}
        fb_chs = [c for c in fb_chs if c.get("id") in wanted]
    if not fb_chs:
        fb_chs = [{"id": "", "name": prof["name"], "platform": "fb", "persona": ""}]

    raw_cap = (src.get("caption") or "").strip()
    # Strip TikTok-specific hashtags (#tiktok..., #xuhuong, #fyp) and extract any URLs out of caption into First Comment
    clean_cap = re.sub(r"#(?:tiktok\w*|xuhuong|fyp|foryou\w*)\b", "", raw_cap, flags=re.IGNORECASE).strip()
    urls_in_cap = re.findall(r"https?://\S+", clean_cap)
    for u in urls_in_cap:
        clean_cap = clean_cap.replace(u, "").strip()
    auto_fc = (first_comment or "").strip() or (src.get("platform_meta") or {}).get("first_comment", "")
    if not auto_fc and urls_in_cap:
        auto_fc = f"👉 Xem chi tiết / Đặt lịch tại đây ạ: {urls_in_cap[0]}"

    cid = src.get("cluster_id") or ""
    if not cid:
        with get_db(db_path) as db:
            cid = _next_cluster_id(db, prof["id"])
        update_post(src["id"], {"cluster_id": cid, "cluster_topic": src.get("title") or "Video Đa Kênh"}, db_path=db_path)

    sdate = scheduled_date or src.get("scheduled_date") or dt.date.today().isoformat()
    created = []
    for idx, ch in enumerate(fb_chs):
        pmeta = {
            "first_comment": auto_fc,
            "video_script": (src.get("platform_meta") or {}).get("video_script", ""),
        }
        reel_post = upsert_post(
            profile_id=prof["id"],
            platform_name="fb",
            channel_id=ch.get("id", ""),
            title=f"[FB Reels · {ch.get('name', 'FB')}] {src.get('title') or 'Video'}",
            caption=clean_cap,
            pillar=src.get("pillar", "knowledge"),
            post_format="video_reels",
            eagle_id=src.get("eagle_id", ""),
            image_path=src.get("image_path", ""),
            media=src.get("media") or [],
            scheduled_date=sdate,
            scheduled_time=src.get("scheduled_time", "19:30"),
            status="review" if clean_cap else "draft",
            owner_agent=src.get("owner_agent", "human"),
            assignee_id=src.get("assignee_id", ""),
            angle_note=f"Bắn chéo FB Reels từ #{src.get('ref_code') or src['id']}" + (f" · Vai diễn: {ch['persona']}" if ch.get("persona") else ""),
            cluster_id=cid,
            cluster_topic=src.get("cluster_topic") or src.get("title") or "",
            platform_meta=pmeta,
            db_path=db_path,
        )
        created.append(reel_post)
    return {"ok": True, "source_post_id": src["id"], "cluster_id": cid, "created_count": len(created), "posts": created}


def get_fb_production_queue(
    profile_id: str = "",
    date_str: str = "",
    limit: int = 25,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    100-Page FB Batch Queue Scanner (Gemini Web -> Anti Mac -> Content Hub):
    - Lists active Fanpages missing scheduled FB content on `date_str` with Persona + staggered times.
    - Lists FB drafts waiting for Anti Mac to match & upload real Eagle photos (`media_todo_for_anti`).
    - Exposes recent hooks (`anti_duplicate_hooks`) so Gemini Web never writes identical copy across Fanpages.
    """
    sdate = (date_str or "").strip() or dt.date.today().isoformat()
    profs = [get_profile(profile_id, db_path=db_path)] if profile_id else list_profiles(db_path=db_path)
    all_fb_posts = [p for p in list_posts(profile_id=profile_id, db_path=db_path) if p["platform"] == "fb"]
    day_fb_posts = [p for p in all_fb_posts if p.get("scheduled_date") == sdate]

    missing_pages: list[dict[str, Any]] = []
    idx_slot = 0
    for pr in profs:
        fb_chs = [c for c in (pr.get("channels") or []) if c.get("platform") == "fb" and c.get("active", True)]
        pr_day = [p for p in day_fb_posts if p["profile_id"] == pr["id"]]
        for ch in fb_chs:
            cid = str(ch.get("id") or "")
            covered = any(
                p.get("channel_id") == cid or (len(fb_chs) == 1 and not p.get("channel_id"))
                for p in pr_day
            )
            if covered:
                continue
            mins = 8 * 60 + 30 + (idx_slot * 7) % 180
            missing_pages.append({
                "profile_id": pr["id"],
                "profile_name": pr["name"],
                "eagle_tag": pr.get("eagle_tag", ""),
                "brand_voice": (pr.get("brand_voice") or "")[:240],
                "channel_id": cid,
                "channel_name": ch.get("name", ""),
                "persona": ch.get("persona", ""),
                "has_token": bool(ch.get("has_token") and ch.get("page_id")),
                "suggested_date": sdate,
                "suggested_time": f"{mins // 60:02d}:{mins % 60:02d}",
            })
            idx_slot += 1

    prof_map = {pr["id"]: pr for pr in profs}
    ch_name_map = {
        str(c.get("id") or ""): c.get("name", "")
        for pr in profs
        for c in (pr.get("channels") or [])
    }

    media_todo: list[dict[str, Any]] = []
    for p in all_fb_posts:
        has_media = bool(p.get("media") or p.get("image_path") or p.get("eagle_id"))
        if has_media or p.get("post_format") == "text_only" or p.get("status") == "posted":
            continue
        if p.get("next_actor") == "anti" or p.get("status") == "draft":
            pmeta = p.get("platform_meta") if isinstance(p.get("platform_meta"), dict) else {}
            pr_obj = prof_map.get(p["profile_id"], {})
            media_todo.append({
                "id": p["id"],
                "ref_code": f"#{p['ref_code']}" if p.get("ref_code") else p["id"],
                "profile_id": p["profile_id"],
                "eagle_tag": pr_obj.get("eagle_tag", ""),
                "channel_id": p.get("channel_id", ""),
                "channel_name": ch_name_map.get(p.get("channel_id", ""), "Fanpage"),
                "title": p.get("title", ""),
                "caption_preview": (p.get("caption") or "").replace("\n", " ")[:150],
                "photo_brief": str(pmeta.get("photo_brief") or p.get("handoff_note") or "").strip(),
                "scheduled_date": p.get("scheduled_date", ""),
                "scheduled_time": p.get("scheduled_time", ""),
                "status": p.get("status", "draft"),
                "next_actor": p.get("next_actor", ""),
            })

    recent_fb = sorted([p for p in all_fb_posts if (p.get("caption") or "").strip()], key=lambda x: x.get("updated_at", ""), reverse=True)[:25]
    anti_dup_hooks = [
        {
            "ref_code": f"#{p['ref_code']}" if p.get("ref_code") else p["id"],
            "channel_name": ch_name_map.get(p.get("channel_id", ""), "FB"),
            "hook_preview": (p.get("caption") or "").strip().splitlines()[0][:100],
        }
        for p in recent_fb
    ]
    fb_skills = [
        {"id": s["id"], "name": s["name"], "rules": s.get("rules"), "prompt_guide": s.get("prompt_guide", "")}
        for s in list_platform_skills(platform_name="fb", db_path=db_path)
    ]
    lim = max(1, min(int(limit or 25), 50))
    return {
        "date": sdate,
        "missing_pages_total": len(missing_pages),
        "missing_pages": missing_pages[:lim],
        "media_todo_total": len(media_todo),
        "media_todo_for_anti": media_todo[:lim],
        "anti_duplicate_hooks": anti_dup_hooks,
        "fb_skills": fb_skills,
    }


# ---------------------------------------------------------------------------
# v8.0 Multi-Project AI-First + Manual-Override Asset Pool & BM Master Token Splitter
# ---------------------------------------------------------------------------

GENERIC_BRAND_STOPWORDS = {
    "nha", "thuoc", "spa", "clinic", "skincare", "beauty", "shop", "store",
    "tiem", "page", "fanpage", "official", "chinh", "hang", "viet", "nam",
    "vn", "vietnam", "tiktok", "threads", "facebook", "fb", "ig", "cham",
    "soc", "da", "chuan", "khoa", "duoc", "my", "pham", "centro", "center",
}


def _norm_ascii_text(txt: str) -> str:
    import re
    import unicodedata

    raw = (txt or "").replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", raw)
    stripped = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", stripped.lower()).strip()


def _extract_handle_from_name_or_url(plat: str, raw_name: str, raw_url: str) -> str:
    import re

    u = (raw_url or "").strip()
    if "@" in u:
        h = u.split("@", 1)[1].split("/")[0].split("?")[0].strip().lower()
        if h:
            return "@" + h
    n = (raw_name or "").strip()
    if n.startswith("@") and len(n) > 1:
        return "@" + n[1:].split()[0].lower()
    if plat in ("threads", "tiktok", "ig") and re.match(r"^[a-zA-Z0-9._]{2,40}$", n):
        return "@" + n.lower()
    return ""


def _build_asset_key(plat: str, external_id: str = "", name: str = "", url: str = "") -> str:
    import re

    p = (plat or "fb").strip().lower()
    ext = (external_id or "").strip()
    if p == "fb" and ext and ext.isdigit():
        return f"fb:id:{ext}"
    handle = _extract_handle_from_name_or_url(p, name, url)
    if handle:
        return f"{p}:{handle.lower()}"
    clean_u = (url or "").split("?")[0].split("#")[0].rstrip("/").lower()
    if clean_u and not clean_u.endswith(("facebook.com", "threads.com", "threads.net", "tiktok.com", "instagram.com", "/latest/composer", "/upload")):
        slug = re.sub(r"^https?://(?:www\.|m\.)?", "", clean_u)
        return f"{p}:url:{slug[:90]}"
    norm_n = re.sub(r"\s+", "_", _norm_ascii_text(name or ext or p))[:64]
    return f"{p}:name:{norm_n or 'unknown'}"


def _extract_project_distinctive_tokens(prof_row: dict[str, Any], all_prof_rows: list[dict[str, Any]]) -> tuple[list[str], str, list[str]]:
    """Return (explicit_phrases, compact_brand_stem, distinctive_tokens) for a Project."""
    raw_kw = str(prof_row.get("routing_keywords") or "").strip()
    explicit_phrases = [_norm_ascii_text(x) for x in raw_kw.split(",") if _norm_ascii_text(x)]
    name_norm = _norm_ascii_text(prof_row.get("name") or "")
    id_norm = _norm_ascii_text(prof_row.get("id") or "")
    tag_norm = _norm_ascii_text(prof_row.get("eagle_tag") or "")

    # Identify words that uniquely distinguish this project from sibling projects
    my_words = [w for w in f"{name_norm} {id_norm} {tag_norm}".split() if len(w) >= 2]
    other_words: set[str] = set()
    for op in all_prof_rows:
        if op["id"] == prof_row["id"]:
            continue
        other_words.update(_norm_ascii_text(f"{op.get('name','')} {op.get('id','')} {op.get('eagle_tag','')}").split())

    distinctive = []
    for w in my_words:
        if w in distinctive or w in GENERIC_BRAND_STOPWORDS:
            continue
        if w not in other_words or len(all_prof_rows) == 1:
            distinctive.append(w)

    # Compact stem e.g. "khaihoan" from first 2 non-generic words of project name or id
    core_words = [w for w in name_norm.split() if w not in GENERIC_BRAND_STOPWORDS][:2] or id_norm.split()[:2]
    compact_stem = "".join(core_words) if len("".join(core_words)) >= 4 else ""
    return explicit_phrases, compact_stem, distinctive


def score_asset_for_project(
    asset: dict[str, Any],
    prof_row: dict[str, Any],
    all_prof_rows: list[dict[str, Any]],
    bound_device_profile_map: dict[str, str] | None = None,
) -> tuple[int, str]:
    """AI Heuristic + Semantic Brand-Stem Matcher returning (confidence 0..100, human reason)."""
    plat = str(asset.get("platform") or "").lower()
    aname_raw = str(asset.get("name") or "")
    aurl_raw = str(asset.get("url") or "").lower().rstrip("/")
    aext = str(asset.get("external_id") or "").strip()
    acomp_label = _norm_ascii_text(f"{asset.get('chrome_profile_name','')} {asset.get('machine_name','')}")

    hay_spaced = _norm_ascii_text(f"{aname_raw} {aext} {aurl_raw}")
    hay_compact = hay_spaced.replace(" ", "")
    handle = _extract_handle_from_name_or_url(plat, aname_raw, aurl_raw).lstrip("@")

    # 1. Exact existing channel match inside this project (Page ID, URL, or @handle)
    try:
        p_chs = json.loads(prof_row.get("channels_json") or "[]")
    except Exception:
        p_chs = []
    for ch in p_chs:
        if ch.get("platform") != plat:
            continue
        ch_pid = str(ch.get("page_id") or ch.get("asset_id") or "").strip()
        ch_url = str(ch.get("url") or "").lower().rstrip("/")
        ch_handle = _extract_handle_from_name_or_url(plat, str(ch.get("name") or ""), ch_url).lstrip("@")
        if (aext and ch_pid and aext == ch_pid) or (handle and ch_handle and handle == ch_handle):
            return 98, f"🤖 AI khớp kênh đã có trong dự án '{prof_row['name']}'"
        if aurl_raw and ch_url and aurl_raw == ch_url and not ch_url.endswith(("facebook.com", "threads.com", "tiktok.com")):
            return 97, f"🤖 AI khớp URL kênh trong dự án '{prof_row['name']}'"
        if aname_raw and _norm_ascii_text(ch.get("name") or "") == _norm_ascii_text(aname_raw):
            return 96, f"🤖 AI khớp tên kênh '{aname_raw}' trong dự án '{prof_row['name']}'"

    explicit_phrases, compact_stem, distinctive = _extract_project_distinctive_tokens(prof_row, all_prof_rows)
    score = 0
    matched_clues: list[str] = []

    # 2. Explicit routing_keywords match (highest semantic priority!)
    for ph in explicit_phrases:
        ph_comp = ph.replace(" ", "")
        if (len(ph) >= 3 and f" {ph} " in f" {hay_spaced} ") or (len(ph_comp) >= 4 and ph_comp in hay_compact):
            score = max(score, 90)
            matched_clues.append(f"từ khóa '{ph}'")

    # 3. Compact brand stem match (e.g. 'khaihoan' inside '@nhathuockhaihoan.skincare' or 'Dược mỹ phẩm Khải Hoàn Derma')
    if compact_stem and compact_stem in hay_compact:
        score = max(score, 88)
        matched_clues.append(f"gốc thương hiệu '{compact_stem}'")

    # 4. Distinctive token overlap
    hit_tokens = [w for w in distinctive if len(w) >= 3 and (f" {w} " in f" {hay_spaced} " or (len(w) >= 5 and w in hay_compact))]
    if hit_tokens:
        tok_score = min(84, 48 + 20 * len(hit_tokens))
        if tok_score > score:
            score = tok_score
        matched_clues.append("tên '" + " ".join(hit_tokens[:3]) + "'")

    # 5. Chrome Profile name / bound device affinity
    dev_id = str(asset.get("device_id") or "").strip()
    if dev_id and bound_device_profile_map and bound_device_profile_map.get(dev_id) == prof_row["id"]:
        # Only boost if there's only 1 project OR no conflicting brand name; modest boost when multi-project
        boost = 62 if len(all_prof_rows) == 1 else 28
        if score + boost > score:
            score = min(92, score + boost)
            matched_clues.append(f"Chrome Profile đang gắn '{prof_row['name']}'")
    elif compact_stem and compact_stem in acomp_label.replace(" ", ""):
        score = min(90, score + 30)
        matched_clues.append("tên Chrome Profile")

    if score <= 0:
        return 0, ""
    return score, f"🤖 AI tự định tuyến theo {', '.join(dict.fromkeys(matched_clues))} ({score}%)"


def _sync_routed_asset_into_profiles(conn: sqlite3.Connection, asset_row: dict[str, Any], prev_profile_id: str = "") -> str:
    """Materialize an assigned asset (+ its child Page Token / Chrome device_id) into the target project's channels_json and remove from old project if moved."""
    target_pid = str(asset_row.get("assigned_profile_id") or "").strip()
    plat = str(asset_row.get("platform") or "fb").lower()
    ext_id = str(asset_row.get("external_id") or "").strip()
    aname = str(asset_row.get("name") or "").strip()
    aurl = str(asset_row.get("url") or "").strip() or PLATFORMS.get(plat, {}).get("composer_url", "")
    atok = str(asset_row.get("access_token") or "").strip()
    adev = str(asset_row.get("device_id") or "").strip()
    acdir = str(asset_row.get("chrome_profile_dir") or "").strip()
    ahandle = _extract_handle_from_name_or_url(plat, aname, aurl).lstrip("@")
    now = _now()

    def _same_channel(c: dict[str, Any]) -> bool:
        if c.get("platform") != plat:
            return False
        if asset_row.get("channel_id") and c.get("id") == asset_row["channel_id"]:
            return True
        c_pid = str(c.get("page_id") or c.get("asset_id") or "").strip()
        if ext_id and ext_id.isdigit() and c_pid == ext_id:
            return True
        c_url = str(c.get("url") or "").lower().rstrip("/")
        if aurl and c_url and aurl.lower().rstrip("/") == c_url and not c_url.endswith(("facebook.com", "threads.com", "tiktok.com")):
            return True
        c_handle = _extract_handle_from_name_or_url(plat, str(c.get("name") or ""), c_url).lstrip("@")
        if ahandle and c_handle and ahandle == c_handle:
            return True
        if aname and _norm_ascii_text(c.get("name") or "") == _norm_ascii_text(aname):
            return True
        return False

    # 1. Remove from previous or other profiles if moved/unassigned
    all_profs = conn.execute("SELECT id, channels_json FROM profiles").fetchall()
    for pr in all_profs:
        if pr["id"] == target_pid:
            continue
        if prev_profile_id and pr["id"] != prev_profile_id:
            continue
        try:
            chs = json.loads(pr["channels_json"] or "[]")
        except Exception:
            chs = []
        filtered = [c for c in chs if not _same_channel(c)]
        if len(filtered) != len(chs):
            conn.execute("UPDATE profiles SET channels_json=?, updated_at=? WHERE id=?", (json.dumps(filtered, ensure_ascii=False), now, pr["id"]))

    if not target_pid:
        return ""

    t_row = conn.execute("SELECT id, channels_json, accounts_json FROM profiles WHERE id=?", (target_pid,)).fetchone()
    if not t_row:
        return ""
    try:
        t_chs = json.loads(t_row["channels_json"] or "[]")
    except Exception:
        t_chs = []
    try:
        t_accs = json.loads(t_row["accounts_json"] or "{}")
    except Exception:
        t_accs = {}

    import re
    matched_idx = next((i for i, c in enumerate(t_chs) if _same_channel(c)), -1)
    if matched_idx >= 0:
        cur_c = dict(t_chs[matched_idx])
        cid = str(cur_c.get("id") or f"ch_{plat}_{int(time.time()*1000)}")
        cur_c["id"] = cid
        cur_c["name"] = aname or cur_c.get("name") or plat.upper()
        if aurl:
            cur_c["url"] = aurl
        if ext_id and ext_id.isdigit():
            cur_c["page_id"] = ext_id
            cur_c["asset_id"] = ext_id
        if atok:
            cur_c["access_token"] = atok
        if adev and not cur_c.get("device_id"):
            cur_c["device_id"] = adev
        if acdir and not cur_c.get("chrome_profile_dir"):
            cur_c["chrome_profile_dir"] = acdir
        cur_c["active"] = True
        t_chs[matched_idx] = cur_c
    else:
        slug = re.sub(r"[^a-z0-9]+", "_", _norm_ascii_text(ext_id or ahandle or aname or plat)).strip("_")[:32]
        cid = f"ch_{plat}_{slug or int(time.time()*1000)}"
        if any(c.get("id") == cid for c in t_chs):
            cid = f"{cid}_{random.randint(10,99)}"
        t_chs.append({
            "id": cid,
            "platform": plat,
            "name": aname or plat.upper(),
            "url": aurl,
            "active": True,
            "persona": "",
            "device_id": adev,
            "chrome_profile_dir": acdir,
            "asset_id": ext_id if ext_id.isdigit() else "",
            "page_id": ext_id if ext_id.isdigit() else "",
            "access_token": atok,
            "reply_mode": "copilot",
        })
    t_accs[plat] = aname or t_accs.get(plat, "")
    conn.execute(
        "UPDATE profiles SET channels_json=?, accounts_json=?, updated_at=? WHERE id=?",
        (json.dumps(t_chs, ensure_ascii=False), json.dumps(t_accs, ensure_ascii=False), now, target_pid),
    )
    conn.execute("UPDATE social_assets_pool SET channel_id=?, updated_at=? WHERE asset_key=?", (cid, now, asset_row["asset_key"]))
    return cid


def _seed_existing_profile_channels_into_pool(conn: sqlite3.Connection) -> None:
    """Ensure channels already inside profiles.channels_json are registered in social_assets_pool."""
    prows = conn.execute("SELECT id, name, channels_json FROM profiles").fetchall()
    now = _now()
    for pr in prows:
        try:
            chs = json.loads(pr["channels_json"] or "[]")
        except Exception:
            chs = []
        for ch in chs:
            if not isinstance(ch, dict) or ch.get("active") is False:
                continue
            pl = str(ch.get("platform") or "").lower()
            if pl not in PLATFORMS:
                continue
            ext_id = str(ch.get("page_id") or ch.get("asset_id") or _extract_handle_from_name_or_url(pl, ch.get("name", ""), ch.get("url", ""))).strip()
            akey = _build_asset_key(pl, ext_id, ch.get("name", ""), ch.get("url", ""))
            exists = conn.execute("SELECT asset_key FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
            if not exists:
                conn.execute(
                    """
                    INSERT INTO social_assets_pool(
                        asset_key, platform, external_id, name, url, source, access_token,
                        device_id, chrome_profile_dir, assigned_profile_id, channel_id,
                        routing_mode, routing_confidence, routing_reason, updated_at
                    )
                    VALUES(?,?,?,?,?,'profile_seed',?,?,?,?,?,'ai',98,?,?)
                    """,
                    (
                        akey, pl, ext_id, str(ch.get("name") or ""), str(ch.get("url") or ""),
                        str(ch.get("access_token") or ""), str(ch.get("device_id") or ""),
                        str(ch.get("chrome_profile_dir") or ""), pr["id"], str(ch.get("id") or ""),
                        f"🤖 Kênh đang hoạt động trong dự án '{pr['name']}'", now,
                    ),
                )


def auto_route_social_assets(conn: sqlite3.Connection, only_unassigned: bool = False) -> dict[str, Any]:
    """
    AI-First Multi-Project Asset Router:
    - Evaluates all discovered FB Pages (from BM Master Token) and Threads/TikTok/IG accounts (from Chrome Multi-Profile Sweep).
    - NEVER overwrites rows where `routing_mode == 'manual'` (Admin manual lock for special edge cases).
    - Automatically routes high-confidence matches into their target Project and syncs child Page Tokens / Chrome device_ids!
    """
    _seed_existing_profile_channels_into_pool(conn)
    prof_rows = [dict(r) for r in conn.execute("SELECT id, name, eagle_tag, channels_json, routing_keywords FROM profiles ORDER BY id").fetchall()]
    if not prof_rows:
        return {"routed_count": 0, "unassigned_count": 0, "manual_locked_count": 0}
    dev_map = {
        r["device_id"]: r["profile_id"]
        for r in conn.execute("SELECT device_id, profile_id FROM profile_bindings WHERE COALESCE(profile_id, '') != ''").fetchall()
    }
    assets = [dict(r) for r in conn.execute("SELECT * FROM social_assets_pool ORDER BY platform, name").fetchall()]
    now = _now()
    routed_cnt = 0
    manual_cnt = 0
    unassigned_cnt = 0

    for a in assets:
        if a.get("routing_mode") == "manual":
            manual_cnt += 1
            if a.get("assigned_profile_id"):
                _sync_routed_asset_into_profiles(conn, a)
            continue
        if only_unassigned and a.get("assigned_profile_id"):
            continue

        scored: list[tuple[int, str, dict[str, Any]]] = []
        for pr in prof_rows:
            sc, reason = score_asset_for_project(a, pr, prof_rows, dev_map)
            scored.append((sc, reason, pr))
        scored.sort(key=lambda x: x[0], reverse=True)

        best_sc, best_reason, best_pr = scored[0]
        second_sc = scored[1][0] if len(scored) > 1 else 0
        prev_pid = str(a.get("assigned_profile_id") or "")

        # Threshold logic: strict margin when 2–3 projects exist so ambiguous pages never leak into the wrong project!
        min_conf = 52 if len(prof_rows) == 1 else 58
        min_margin = 0 if len(prof_rows) == 1 else 14
        if best_sc >= min_conf and (best_sc - second_sc) >= min_margin:
            new_pid = best_pr["id"]
            conn.execute(
                """
                UPDATE social_assets_pool
                SET assigned_profile_id=?, routing_mode='ai', routing_confidence=?, routing_reason=?, updated_at=?
                WHERE asset_key=?
                """,
                (new_pid, best_sc, best_reason, now, a["asset_key"]),
            )
            updated_a = dict(conn.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (a["asset_key"],)).fetchone())
            _sync_routed_asset_into_profiles(conn, updated_a, prev_profile_id=prev_pid if prev_pid != new_pid else "")
            routed_cnt += 1
        else:
            ambig_note = (
                f"🟡 Tên kênh gần ngang nhau giữa '{best_pr['name']}' ({best_sc}%) & '{scored[1][2]['name']}' ({second_sc}%) — chờ AI/Admin chốt"
                if (len(scored) > 1 and best_sc >= 40)
                else "🟡 Chưa khớp từ khóa dự án nào — gọi Anti phân loại hoặc gán tay 1 lần"
            )
            conn.execute(
                """
                UPDATE social_assets_pool
                SET assigned_profile_id=?, routing_confidence=?, routing_reason=?, updated_at=?
                WHERE asset_key=?
                """,
                (prev_pid, best_sc, ambig_note if not prev_pid else a.get("routing_reason", ambig_note), now, a["asset_key"]),
            )
            if not prev_pid:
                unassigned_cnt += 1

    return {"routed_count": routed_cnt, "manual_locked_count": manual_cnt, "unassigned_count": unassigned_cnt}


def resolve_incoming_asset_project(
    conn: sqlite3.Connection,
    platform_name: str,
    raw_name: str = "",
    raw_url: str = "",
    device_id: str = "",
    fallback_profile_id: str = "",
) -> tuple[str, str, str]:
    """
    Reverse-route an incoming Threads comment or scraped Page metric to its exact `(profile_id, channel_id, channel_name)` across 2–3 Projects!
    Priority:
      1. Exact asset_key / @handle / URL match in `social_assets_pool` (honoring Manual Lock & AI Route).
      2. Exact channel match across ALL `profiles.channels_json` (even if scanned from a shared multi-profile Mac!).
      3. High-confidence AI match against project brand stems / routing_keywords.
      4. `device_id` -> `profile_bindings.profile_id` / `fallback_profile_id` ONLY when `raw_name`/`raw_url` doesn't contradict another project.
    """
    pl = (platform_name or "threads").strip().lower()
    clean_name = (raw_name or "").strip()
    clean_url = (raw_url or "").strip()
    handle = _extract_handle_from_name_or_url(pl, clean_name, clean_url).lstrip("@")

    # 1. Check social_assets_pool first
    if clean_name or clean_url:
        akey = _build_asset_key(pl, handle and f"@{handle}" or "", clean_name, clean_url)
        arow = conn.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
        if arow and arow["assigned_profile_id"]:
            return arow["assigned_profile_id"], arow["channel_id"] or akey, arow["name"] or clean_name
        if arow and arow["routing_mode"] == "manual" and not arow["assigned_profile_id"]:
            return "", "", clean_name

    # 2. Check all profiles' channels_json for exact @handle, URL, or Page name match
    prows = [dict(r) for r in conn.execute("SELECT id, name, eagle_tag, channels_json, routing_keywords FROM profiles ORDER BY id").fetchall()]
    if not prows:
        return "", "", clean_name

    clean_u_norm = clean_url.split("?")[0].rstrip("/").lower()
    for pr in prows:
        try:
            chs = json.loads(pr.get("channels_json") or "[]")
        except Exception:
            chs = []
        for ch in chs:
            if ch.get("platform") != pl or ch.get("active") is False:
                continue
            cn = str(ch.get("name") or "").strip()
            cu = str(ch.get("url") or "").split("?")[0].rstrip("/").lower()
            ch_h = _extract_handle_from_name_or_url(pl, cn, cu).lstrip("@")
            if (handle and ch_h and handle == ch_h) or (clean_u_norm and cu and clean_u_norm == cu and not cu.endswith(("facebook.com", "threads.com", "tiktok.com"))) or (clean_name and _norm_ascii_text(cn) == _norm_ascii_text(clean_name)):
                return pr["id"], str(ch.get("id") or ""), cn
            if device_id and ch.get("device_id") == device_id and not handle and not clean_name:
                return pr["id"], str(ch.get("id") or ""), cn

    # 3. AI score across projects if handle/name was provided
    if clean_name or clean_url:
        temp_asset = {"platform": pl, "name": clean_name, "url": clean_url, "external_id": f"@{handle}" if handle else "", "device_id": device_id}
        scored = sorted([(score_asset_for_project(temp_asset, pr, prows)[0], pr) for pr in prows], key=lambda x: x[0], reverse=True)
        best_sc, best_pr = scored[0]
        second_sc = scored[1][0] if len(scored) > 1 else 0
        if best_sc >= 58 and (best_sc - second_sc) >= 14:
            try:
                b_chs = json.loads(best_pr.get("channels_json") or "[]")
            except Exception:
                b_chs = []
            cid, cname = _match_metric_entry_to_channel(pl, clean_name, clean_url, b_chs)
            return best_pr["id"], cid, cname
        # If multiple projects exist and an explicit unknown @handle came in with 0 match, don't pollute fallback project unless caller explicitly specified fallback_profile_id!
        if len(prows) > 1 and (handle or clean_name) and not fallback_profile_id:
            return "", "", clean_name

    # 4. Fallback to explicit profile_id or device's bound profile_id
    fb_pid = (fallback_profile_id or "").strip()
    if not fb_pid and device_id:
        drow = conn.execute("SELECT profile_id FROM profile_bindings WHERE device_id=?", (device_id,)).fetchone()
        if drow and drow["profile_id"]:
            fb_pid = drow["profile_id"]
    if not fb_pid and len(prows) == 1:
        fb_pid = prows[0]["id"]
    if not fb_pid:
        return "", "", clean_name

    target_pr = next((p for p in prows if p["id"] == fb_pid), None)
    if not target_pr:
        return "", "", clean_name
    try:
        t_chs = json.loads(target_pr.get("channels_json") or "[]")
    except Exception:
        t_chs = []
    cid, cname = _match_metric_entry_to_channel(pl, clean_name, clean_url, t_chs)
    return fb_pid, cid, cname


def _ingest_fleet_batch_on_conn(conn: sqlite3.Connection, profiles_batch: list[dict[str, Any]]) -> int:
    """Ingest a batch of scanned Chrome Profiles (and all Threads/TikTok/FB channels inside them) into social_assets_pool and run AI Auto-Router."""
    now = _now()
    upserted = 0
    for mp in (profiles_batch or []):
        if not isinstance(mp, dict):
            continue
        dev_id = str(mp.get("stable_device_id") or mp.get("device_id") or "").strip()
        cdir = str(mp.get("chrome_profile_dir") or "").strip()
        cname = str(mp.get("chrome_profile_name") or cdir).strip()
        mname = str(mp.get("machine_name") or "").strip()
        for ch in (mp.get("channels") or []):
            if not isinstance(ch, dict):
                continue
            pl = str(ch.get("platform") or "").strip().lower()
            if pl not in PLATFORMS:
                continue
            raw_name = str(ch.get("name") or "").strip()
            raw_url = str(ch.get("url") or "").strip()
            if not raw_name or raw_name.lower() in ("facebook", "threads", "tiktok", "instagram", "home", "trang chủ"):
                continue
            ext_id = str(ch.get("page_id") or ch.get("asset_id") or _extract_handle_from_name_or_url(pl, raw_name, raw_url)).strip()
            akey = _build_asset_key(pl, ext_id, raw_name, raw_url)
            prev = conn.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
            if prev:
                conn.execute(
                    """
                    UPDATE social_assets_pool
                    SET name=CASE WHEN ? != '' THEN ? ELSE name END,
                        url=CASE WHEN ? != '' THEN ? ELSE url END,
                        device_id=CASE WHEN ? != '' THEN ? ELSE device_id END,
                        chrome_profile_dir=CASE WHEN ? != '' THEN ? ELSE chrome_profile_dir END,
                        chrome_profile_name=CASE WHEN ? != '' THEN ? ELSE chrome_profile_name END,
                        machine_name=CASE WHEN ? != '' THEN ? ELSE machine_name END,
                        updated_at=?
                    WHERE asset_key=?
                    """,
                    (raw_name, raw_name, raw_url, raw_url, dev_id, dev_id, cdir, cdir, cname, cname, mname, mname, now, akey),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO social_assets_pool(
                        asset_key, platform, external_id, name, url, source,
                        device_id, chrome_profile_dir, chrome_profile_name, machine_name,
                        routing_mode, updated_at
                    )
                    VALUES(?,?,?,?,?,'chrome_fleet_scan',?,?,?,?,'ai',?)
                    """,
                    (akey, pl, ext_id, raw_name, raw_url, dev_id, cdir, cname, mname, now),
                )
            upserted += 1
    if upserted > 0:
        auto_route_social_assets(conn)
    return upserted


def ingest_fleet_scanned_profiles(profiles_batch: list[dict[str, Any]], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Public batch endpoint handler: Chrome Extension / Local Bridge sweeps N Chrome Profiles -> Server ingests & AI-routes all channels across Projects."""
    with get_db(db_path) as db:
        now = _now()
        for mp in (profiles_batch or []):
            if not isinstance(mp, dict):
                continue
            did = str(mp.get("stable_device_id") or mp.get("device_id") or "").strip()
            if not did:
                continue
            mname = str(mp.get("machine_name") or "Máy Content").strip()
            cdir = str(mp.get("chrome_profile_dir") or "").strip()
            cname = str(mp.get("chrome_profile_name") or cdir).strip()
            mlabel = str(mp.get("machine_label") or f"{mname} · {cname}").strip()
            minfo = mp.get("machine_info") if isinstance(mp.get("machine_info"), dict) else {}
            mchs = mp.get("channels") if isinstance(mp.get("channels"), list) else []
            ex = db.execute("SELECT device_id FROM profile_bindings WHERE device_id=?", (did,)).fetchone()
            if not ex:
                db.execute(
                    """
                    INSERT INTO profile_bindings(device_id, profile_id, user_id, staff_name, machine_label, machine_name, machine_info_json, chrome_profile_dir, chrome_profile_name, channels_json, accounts_json, active_platform, active_url, auth_state, last_action, notifications_json, metrics_json, telemetry_updated_at, last_seen_at, updated_at)
                    VALUES(?,'','','',?,?,?,?,?,?,'{}','','','ok',?,'{}','{}','','2000-01-01T00:00:00',?)
                    """,
                    (did, mlabel, mname, json.dumps(minfo, ensure_ascii=False), cdir, cname, json.dumps(mchs, ensure_ascii=False), f"Quét hàng loạt ({len(mchs)} kênh)", now),
                )
            elif mchs:
                db.execute(
                    "UPDATE profile_bindings SET machine_name=?, chrome_profile_dir=?, chrome_profile_name=?, machine_label=?, channels_json=?, updated_at=? WHERE device_id=?",
                    (mname, cdir, cname, mlabel, json.dumps(mchs, ensure_ascii=False), now, did),
                )
        ingested = _ingest_fleet_batch_on_conn(db, profiles_batch)
        summary = auto_route_social_assets(db)
    return {"ok": True, "profiles_swept": len(profiles_batch or []), "assets_ingested": ingested, "routing": summary}


def list_meta_bm_connections(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM meta_bm_connections ORDER BY created_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        tok = str(d.pop("access_token", "") or "")
        d["has_token"] = bool(tok)
        d["token_preview"] = f"{tok[:6]}...{tok[-4:]}" if len(tok) > 12 else ("***" if tok else "")
        out.append(d)
    return out


def upsert_meta_bm_connection(
    label: str,
    access_token: str = "",
    bm_id: str = "",
    sync_now: bool = True,
    app_id: str = "",
    app_secret: str = "",
    target_profile_id: str = "",
    assign_unmatched_to_target: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Save 1 Meta Facebook User Access Token (or BM System User / Page Token), optionally exchange
    short-lived User Token -> 60-day Long-Lived User Token via `app_id` + `app_secret` so child
    Page Access Tokens NEVER EXPIRE, and pull & route all managed Fanpages across Projects.
    """
    now = _now()
    cid = (bm_id or "").strip() or f"bm_{int(time.time()*1000)}_{random.randint(10,99)}"
    clean_label = (label or "").strip() or "Facebook User Access Token"
    clean_tok = (access_token or "").strip()
    clean_aid = (app_id or "").strip()
    clean_sec = (app_secret or "").strip()
    token_kind = "user_token"
    token_expires_at = ""

    if clean_tok and clean_aid and clean_sec:
        ex = exchange_fb_long_lived_user_token(clean_tok, clean_aid, clean_sec)
        clean_tok = ex["access_token"]
        token_kind = "user_long_lived"
        token_expires_at = "never_page_tokens"

    with get_db(db_path) as db:
        prev = db.execute("SELECT * FROM meta_bm_connections WHERE id=?", (cid,)).fetchone()
        if not clean_tok and prev:
            clean_tok = prev["access_token"]
            token_kind = str(prev["token_kind"] or token_kind)
            token_expires_at = str(prev["token_expires_at"] or token_expires_at)
            if not clean_aid:
                clean_aid = str(prev["app_id"] or "")
        if not clean_tok:
            raise ValueError("Cần dán Facebook User Access Token (hoặc System User / Page Token).")
        db.execute(
            """
            INSERT INTO meta_bm_connections(
                id, label, access_token, business_name, pages_count, last_synced_at,
                app_id, token_kind, owner_name, token_expires_at, created_at, updated_at
            )
            VALUES(?,?,?,'',0,'',?,?,'',?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                label=excluded.label,
                access_token=excluded.access_token,
                app_id=CASE WHEN excluded.app_id != '' THEN excluded.app_id ELSE meta_bm_connections.app_id END,
                token_kind=excluded.token_kind,
                token_expires_at=CASE WHEN excluded.token_expires_at != '' THEN excluded.token_expires_at ELSE meta_bm_connections.token_expires_at END,
                updated_at=excluded.updated_at
            """,
            (cid, clean_label, clean_tok, clean_aid, token_kind, token_expires_at, now, now),
        )
    sync_res = None
    if sync_now:
        sync_res = sync_meta_bm_pages(
            cid,
            target_profile_id=target_profile_id,
            assign_unmatched_to_target=assign_unmatched_to_target,
            db_path=db_path,
        )
    conns = [c for c in list_meta_bm_connections(db_path=db_path) if c["id"] == cid]
    return {"ok": True, "bm": conns[0] if conns else {"id": cid, "label": clean_label}, "sync": sync_res}


def sync_meta_bm_pages(
    bm_id: str,
    target_profile_id: str = "",
    assign_unmatched_to_target: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Use 1 Facebook User Access Token (or System User / Page Token) to fetch ALL Fanpages (`/v21.0/me/accounts`),
    split out each Fanpage's dedicated child `Page Access Token`, and run AI Auto-Router across Projects!
    Also handles direct single-Page Access Tokens seamlessly via `/v21.0/me`.
    """
    with get_db(db_path) as db:
        bm = db.execute("SELECT * FROM meta_bm_connections WHERE id=?", (bm_id.strip(),)).fetchone()
        if not bm:
            raise KeyError(f"Không tìm thấy nguồn Token '{bm_id}'.")
        master_tok = str(bm["access_token"] or "").strip()
        cur_kind = str(bm["token_kind"] or "user_token")

    owner_name = ""
    me_info: dict[str, Any] = {}
    try:
        me_info = _graph_api_request(
            "https://graph.facebook.com/v21.0/me",
            method="GET",
            form_fields={"fields": "id,name,category,link,followers_count,fan_count", "access_token": master_tok},
        )
        owner_name = str(me_info.get("name") or "").strip()
    except Exception:
        me_info = {}

    pages: list[dict[str, Any]] = []
    next_url = "https://graph.facebook.com/v21.0/me/accounts"
    first_req = True
    try:
        for _ in range(3):
            if not next_url:
                break
            if first_req:
                resp = _graph_api_request(
                    next_url,
                    method="GET",
                    form_fields={
                        "fields": "id,name,access_token,category,link,followers_count,fan_count",
                        "limit": "100",
                        "access_token": master_tok,
                    },
                )
                first_req = False
            else:
                resp = _graph_api_request(next_url, method="GET")
            batch = resp.get("data") if isinstance(resp.get("data"), list) else []
            pages.extend(batch)
            paging = resp.get("paging") if isinstance(resp.get("paging"), dict) else {}
            next_url = str(paging.get("next") or "").strip()
    except Exception as exc:
        # If master_tok is actually a single Page Access Token, `/me/accounts` fails or returns empty while `/me` has `id` + `category`
        if not me_info.get("id"):
            raise
        if not me_info.get("category"):
            raise exc

    if not pages and me_info.get("id") and me_info.get("category"):
        cur_kind = "page_token"
        pages = [{
            "id": str(me_info["id"]),
            "name": str(me_info.get("name") or me_info["id"]),
            "access_token": master_tok,
            "category": str(me_info.get("category") or ""),
            "link": str(me_info.get("link") or f"https://www.facebook.com/{me_info['id']}"),
            "followers_count": me_info.get("followers_count") or 0,
            "fan_count": me_info.get("fan_count") or 0,
        }]

    now = _now()
    today_str = dt.date.today().isoformat()
    discovered_keys: list[str] = []

    with get_db(db_path) as db:
        resolved_target_pid = ""
        if (target_profile_id or "").strip():
            try:
                resolved_target_pid = _resolve_profile_id(db, target_profile_id.strip())
            except Exception:
                resolved_target_pid = ""

        for pg in pages:
            if not isinstance(pg, dict) or not pg.get("id"):
                continue
            page_id = str(pg["id"]).strip()
            pname = str(pg.get("name") or page_id).strip()
            plink = str(pg.get("link") or f"https://www.facebook.com/{page_id}").strip()
            pcat = str(pg.get("category") or "").strip()
            child_tok = str(pg.get("access_token") or master_tok).strip()
            akey = _build_asset_key("fb", page_id, pname, plink)
            discovered_keys.append(akey)

            # Check if an existing URL/name-based FB asset in pool matches this page name so we merge cleanly without duplicating!
            existing = db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
            if not existing:
                by_name = db.execute(
                    "SELECT * FROM social_assets_pool WHERE platform='fb' AND LOWER(name)=LOWER(?)",
                    (pname,),
                ).fetchone()
                if by_name:
                    old_key = by_name["asset_key"]
                    db.execute(
                        "UPDATE social_assets_pool SET asset_key=?, external_id=?, url=?, category=?, source='meta_bm_token', bm_id=?, access_token=?, updated_at=? WHERE asset_key=?",
                        (akey, page_id, plink, pcat, bm["id"], child_tok, now, old_key),
                    )
                    existing = db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()

            if existing:
                db.execute(
                    """
                    UPDATE social_assets_pool
                    SET external_id=?, name=?, url=?, category=?, source='meta_bm_token', bm_id=?, access_token=?, updated_at=?
                    WHERE asset_key=?
                    """,
                    (page_id, pname, plink, pcat, bm["id"], child_tok, now, akey),
                )
            else:
                db.execute(
                    """
                    INSERT INTO social_assets_pool(
                        asset_key, platform, external_id, name, url, category, source, bm_id, access_token, routing_mode, updated_at
                    )
                    VALUES(?,'fb',?,?,?,?,'meta_bm_token',?,?,'ai',?)
                    """,
                    (akey, page_id, pname, plink, pcat, bm["id"], child_tok, now),
                )

        routing_summary = auto_route_social_assets(db)

        # Optional convenience when connecting User Token directly inside a specific Project's Facebook tab:
        if resolved_target_pid and assign_unmatched_to_target:
            t_prof = db.execute("SELECT id, name FROM profiles WHERE id=?", (resolved_target_pid,)).fetchone()
            if t_prof:
                for akey in discovered_keys:
                    ar = db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
                    if ar and not ar["assigned_profile_id"] and ar["routing_mode"] != "manual":
                        db.execute(
                            """
                            UPDATE social_assets_pool
                            SET assigned_profile_id=?, routing_mode='ai', routing_confidence=85,
                                routing_reason=?, updated_at=?
                            WHERE asset_key=?
                            """,
                            (resolved_target_pid, f"📘 Gắn trực tiếp vào dự án '{t_prof['name']}' khi nạp User Token", now, akey),
                        )
                        ar_up = dict(db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone())
                        _sync_routed_asset_into_profiles(db, ar_up)
                        routing_summary["routed_count"] = int(routing_summary.get("routed_count", 0)) + 1
                        routing_summary["unassigned_count"] = max(0, int(routing_summary.get("unassigned_count", 0)) - 1)

        # Also record initial followers/likes metrics for routed pages right away!
        page_summaries = []
        for pg in pages:
            if not isinstance(pg, dict) or not pg.get("id"):
                continue
            akey = _build_asset_key("fb", str(pg["id"]), str(pg.get("name") or ""), str(pg.get("link") or ""))
            arow = db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
            assigned_pid = arow["assigned_profile_id"] if arow else ""
            page_summaries.append({
                "page_id": str(pg["id"]),
                "name": str(pg.get("name") or pg["id"]),
                "assigned_profile_id": assigned_pid,
                "has_page_token": bool(pg.get("access_token") or master_tok),
            })
            if arow and assigned_pid and arow["channel_id"]:
                flw = int(pg.get("followers_count") or 0)
                lks = int(pg.get("fan_count") or 0)
                if flw > 0 or lks > 0:
                    _upsert_daily_metric_row(
                        db, today_str, assigned_pid, arow["channel_id"],
                        arow["name"], "fb", "meta_bm_api", flw, 0, lks, extra={"source": "meta_bm_api"},
                    )

        db.execute(
            "UPDATE meta_bm_connections SET pages_count=?, owner_name=CASE WHEN ? != '' THEN ? ELSE owner_name END, token_kind=?, last_synced_at=?, updated_at=? WHERE id=?",
            (len(pages), owner_name, owner_name, cur_kind, now, now, bm["id"]),
        )
    return {
        "ok": True,
        "bm_id": bm["id"],
        "owner_name": owner_name,
        "token_kind": cur_kind,
        "pages_discovered": len(pages),
        "pages": page_summaries,
        "routing": routing_summary,
    }


def delete_meta_bm_connection(bm_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        cur = db.execute("DELETE FROM meta_bm_connections WHERE id=?", (bm_id.strip(),))
        if cur.rowcount == 0:
            raise KeyError(f"Không tìm thấy nguồn BM '{bm_id}'.")
    return {"ok": True, "deleted": bm_id}


def list_social_assets_pool(platform_name: str = "", assigned_profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        _seed_existing_profile_channels_into_pool(db)
        clauses, params = [], []
        if platform_name:
            clauses.append("platform = ?")
            params.append(platform_name.strip().lower())
        if assigned_profile_id == "__unassigned__":
            clauses.append("COALESCE(assigned_profile_id, '') = ''")
        elif assigned_profile_id:
            clauses.append("assigned_profile_id = ?")
            params.append(assigned_profile_id.strip())
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = db.execute(
            f"SELECT * FROM social_assets_pool {where} ORDER BY CASE WHEN COALESCE(assigned_profile_id,'')='' THEN 0 ELSE 1 END, platform, name",
            params,
        ).fetchall()
        p_names = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM profiles").fetchall()}

    assets = []
    for r in rows:
        d = dict(r)
        raw_tok = str(d.pop("access_token", "") or "")
        d["has_token"] = bool(raw_tok)
        d["assigned_profile_name"] = p_names.get(d.get("assigned_profile_id") or "", "")
        assets.append(d)

    return {
        "summary": {
            "total": len(assets),
            "ai_routed": sum(1 for a in assets if a["routing_mode"] == "ai" and a["assigned_profile_id"]),
            "manual_locked": sum(1 for a in assets if a["routing_mode"] == "manual"),
            "unassigned": sum(1 for a in assets if not a["assigned_profile_id"]),
            "tokenized_fb": sum(1 for a in assets if a["platform"] == "fb" and a["has_token"]),
            "threads_profiles": sum(1 for a in assets if a["platform"] == "threads"),
        },
        "assets": assets,
    }


def set_asset_routing(
    asset_key: str,
    assigned_profile_id: str = "",
    routing_mode: str = "manual",
    reason: str = "",
    persona: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Manual override (or unlock back to AI):
    - `routing_mode='manual'`: Locks this Fanpage / @threads handle to `assigned_profile_id` (or unassigned `""`) so AI never overrides it!
    - `routing_mode='ai'`: Unlocks manual lock and lets AI re-evaluate immediately.
    """
    mode = (routing_mode or "manual").strip().lower()
    if mode not in ("ai", "manual"):
        mode = "manual"
    target_pid = (assigned_profile_id or "").strip()
    if target_pid:
        target_pid = get_profile(target_pid, db_path=db_path)["id"]

    now = _now()
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (asset_key.strip(),)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy tài sản kênh '{asset_key}'.")
        prev_pid = str(row["assigned_profile_id"] or "")

        if mode == "ai" and not target_pid:
            db.execute("UPDATE social_assets_pool SET routing_mode='ai', assigned_profile_id='', updated_at=? WHERE asset_key=?", (now, row["asset_key"]))
            auto_route_social_assets(db)
        else:
            final_reason = reason.strip() or ("✋ Định tuyến tay cố định bởi Admin" if mode == "manual" else "🤖 Định tuyến bởi AI")
            conf = 100 if mode == "manual" else 92
            db.execute(
                """
                UPDATE social_assets_pool
                SET assigned_profile_id=?, routing_mode=?, routing_confidence=?, routing_reason=?, updated_at=?
                WHERE asset_key=?
                """,
                (target_pid, mode, conf, final_reason, now, row["asset_key"]),
            )
            updated_row = dict(db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (row["asset_key"],)).fetchone())
            cid = _sync_routed_asset_into_profiles(db, updated_row, prev_profile_id=prev_pid)
            if persona and target_pid and cid:
                # Apply optional AI-suggested persona to the newly routed channel
                t_pr = db.execute("SELECT channels_json FROM profiles WHERE id=?", (target_pid,)).fetchone()
                if t_pr:
                    chs = json.loads(t_pr["channels_json"] or "[]")
                    for c in chs:
                        if c.get("id") == cid and not c.get("persona"):
                            c["persona"] = persona.strip()
                    db.execute("UPDATE profiles SET channels_json=?, updated_at=? WHERE id=?", (json.dumps(chs, ensure_ascii=False), now, target_pid))

        final = dict(db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (row["asset_key"],)).fetchone())
    final.pop("access_token", None)
    return {"ok": True, "asset": final}


def apply_ai_asset_routes(
    assignments: list[dict[str, Any]] | None = None,
    rerun_heuristics: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Used by Anti via MCP `hub_auto_route_assets` to semantically route tricky channels across Projects (never touches manual locks!)."""
    applied = 0
    skipped_manual = 0
    with get_db(db_path) as db:
        if rerun_heuristics:
            auto_route_social_assets(db)
        for item in (assignments or []):
            if not isinstance(item, dict) or not item.get("asset_key"):
                continue
            akey = str(item["asset_key"]).strip()
            row = db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone()
            if not row:
                continue
            if row["routing_mode"] == "manual":
                skipped_manual += 1
                continue
            raw_pid = str(item.get("profile_id") or "").strip()
            target_pid = _resolve_profile_id(db, raw_pid) if raw_pid else ""
            reason = str(item.get("reason") or "🤖 Anti AI phân tích ngữ nghĩa & định tuyến vào dự án").strip()
            prev_pid = str(row["assigned_profile_id"] or "")
            now = _now()
            db.execute(
                "UPDATE social_assets_pool SET assigned_profile_id=?, routing_mode='ai', routing_confidence=95, routing_reason=?, updated_at=? WHERE asset_key=?",
                (target_pid, reason, now, akey),
            )
            updated_row = dict(db.execute("SELECT * FROM social_assets_pool WHERE asset_key=?", (akey,)).fetchone())
            cid = _sync_routed_asset_into_profiles(db, updated_row, prev_profile_id=prev_pid)
            if item.get("persona") and target_pid and cid:
                t_pr = db.execute("SELECT channels_json FROM profiles WHERE id=?", (target_pid,)).fetchone()
                if t_pr:
                    chs = json.loads(t_pr["channels_json"] or "[]")
                    for c in chs:
                        if c.get("id") == cid:
                            c["persona"] = str(item["persona"]).strip()
                    db.execute("UPDATE profiles SET channels_json=?, updated_at=? WHERE id=?", (json.dumps(chs, ensure_ascii=False), now, target_pid))
            applied += 1
    pool = list_social_assets_pool(db_path=db_path)
    return {"ok": True, "ai_applied": applied, "skipped_manual": skipped_manual, "summary": pool["summary"], "assets": pool["assets"]}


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
    prof_map = {pr["id"]: pr for pr in profiles}
    media_todo = []
    for p in posts:
        has_media = bool(p.get("media") or p.get("image_path") or p.get("eagle_id"))
        if has_media or p.get("post_format") == "text_only" or p.get("status") == "posted":
            continue
        if p.get("next_actor") == "anti":
            pmeta = p.get("platform_meta") if isinstance(p.get("platform_meta"), dict) else {}
            media_todo.append({
                "id": p["id"],
                "ref_code": f"#{p['ref_code']}" if p.get("ref_code") else p["id"],
                "platform": p.get("platform", "fb"),
                "profile_id": p["profile_id"],
                "eagle_tag": (prof_map.get(p["profile_id"]) or {}).get("eagle_tag", ""),
                "title": p.get("title", ""),
                "photo_brief": str(pmeta.get("photo_brief") or p.get("handoff_note") or "").strip(),
                "caption_preview": (p.get("caption") or "").replace("\n", " ")[:140],
            })
    recent_results = sorted(posts, key=lambda x: x.get("updated_at", ""), reverse=True)[:15]
    unread_msgs = read_agent_messages(recipient=actor or "", unread_only=True, limit=20, db_path=db_path)

    return {
        "actor": actor or "all",
        "turn_counts": turn_counts,
        "my_turn_tasks": my_turn,
        "media_todo_for_anti": media_todo[:40],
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
    """Ultra-fast (<8ms) SQL-only Operation & Shopee summary stats for Sidebar badges & KPI headers."""
    sp_stats: dict[str, Any] = {}
    try:
        import shopee_hub
        sp_stats = shopee_hub.get_shopee_summary_stats(db_path=db_path)
    except Exception:
        sp_stats = {}

    with get_db(db_path) as db:
        h_row = db.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN COALESCE(NULLIF(ops_status, ''), 'pending') = 'pending' THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN ops_status = 'running' THEN 1 ELSE 0 END) AS running
            FROM posts
            WHERE COALESCE(deleted_at, '') = '' AND COALESCE(ops_handoff, '') != ''
            """
        ).fetchone()
        p_row = db.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status = 'waiting_it' THEN 1 ELSE 0 END) AS waiting_it,
                   SUM(CASE WHEN status = 'issue' THEN 1 ELSE 0 END) AS issue,
                   SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) AS published,
                   SUM(CASE WHEN channel = 'web_derma' THEN 1 ELSE 0 END) AS derma_total,
                   SUM(CASE WHEN channel = 'web_derma' AND COALESCE(in_stock, 1) != 0 THEN 1 ELSE 0 END) AS derma_instock,
                   SUM(CASE WHEN channel = 'web_pharma' THEN 1 ELSE 0 END) AS pharma_total,
                   SUM(CASE WHEN channel = 'web_pharma' AND COALESCE(in_stock, 1) != 0 THEN 1 ELSE 0 END) AS pharma_instock,
                   SUM(CASE WHEN channel LIKE 'web_%' THEN 1 ELSE 0 END) AS web_total
            FROM ops_products
            """
        ).fetchone()
        ads_board_total = 0
        try:
            an_row = db.execute("SELECT COUNT(*) AS c FROM workspace_notes WHERE scope = 'ops_ads'").fetchone()
            ads_board_total = int(an_row["c"] or 0) if an_row else 0
        except Exception:
            ads_board_total = 0
        campaigns_total = 0
        try:
            c_row = db.execute("SELECT COUNT(*) AS c FROM ops_campaigns").fetchone()
            campaigns_total = int(c_row["c"] or 0) if c_row else 0
        except Exception:
            campaigns_total = 0

    derma_instock = int(p_row["derma_instock"] or 0) if p_row else 0
    return {
        "handoff_total": int(h_row["total"] or 0) if h_row else 0,
        "handoff_pending": int(h_row["pending"] or 0) if h_row else 0,
        "handoff_running": int(h_row["running"] or 0) if h_row else 0,
        "ads_board_total": ads_board_total,
        "campaigns_total": campaigns_total,
        "products_total": int(p_row["total"] or 0) if p_row else 0,
        "web_total": int(p_row["web_total"] or 0) if p_row else 0,
        "products_waiting_it": int(p_row["waiting_it"] or 0) if p_row else 0,
        "products_issue": int(p_row["issue"] or 0) if p_row else 0,
        "products_published": int(p_row["published"] or 0) if p_row else 0,
        "web_derma_total": int(p_row["derma_total"] or 0) if p_row else 0,
        "web_derma_in_stock": derma_instock,
        "web_derma_unposted": derma_instock,
        "web_pharma_total": int(p_row["pharma_total"] or 0) if p_row else 0,
        "web_pharma_in_stock": int(p_row["pharma_instock"] or 0) if p_row else 0,
        "shopee_products_total": int(sp_stats.get("master_products_total", 0) or 0),
        "shopee_returns_pending": int(sp_stats.get("returns_pending", 0) or 0),
        "shopee_returns_red": int(sp_stats.get("returns_red_pending", 0) or 0),
        "shopee_inventory_total": int(sp_stats.get("inventory_total", 0) or 0),
        "shopee_replacements_queued": int(sp_stats.get("replacements_queued", 0) or 0),
        "shopee_insights_total": int(sp_stats.get("insights_total", 0) or 0),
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
# v9.0 Hot Thread Radar (`threads_hot_feed`) & Daily Performance Summary for Gemini Web
# ---------------------------------------------------------------------------

VALID_HOT_THREAD_STATUSES = ("new", "drafted", "batch_ready", "drip_queued", "replied", "ignored")


def _normalize_hot_thread_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        return ""
    u = u.split("#", 1)[0].strip()
    if "?" in u:
        base, qs = u.split("?", 1)
        kept = [p for p in qs.split("&") if p and not p.lower().startswith(("xmt=", "utm_", "igshid=", "fbclid="))]
        u = f"{base.rstrip('/')}?{'&'.join(kept)}" if kept else base.rstrip("/")
    else:
        u = u.rstrip("/")
    return u


_MALAY_DERMA_SPAM_TERMS = (
    "derma darah", "pusatdarah", "sumbangan", "tabung", "bantuan",
    "mangsa", "banjir", "pertubuhan", "yayasan", "penderma",
    "malaysia", "ringgit", "akaun bank", "kutipan", "kebajikan",
    "sedekah", "wakaf", "berderma", "menderma", "infaq", "zakat",
    "dermawan", "majlis", "kerajaan", "rakyat", "orang ramai",
)
_VIET_SKINCARE_HINTS = (
    "da ", "mụn", "mun ", "nám", "nam ", "thâm", "tham ", "skincare",
    "dược", "duoc", "kem ", "serum", "peel", "retinol", "bha", "aha",
    "spa", "chống nắng", "chong nang", "sữa rửa mặt", "phục hồi",
    "tretinoin", "niacinamide", "ceramide", "dưỡng ẩm", "da liễu",
    "khải hoàn", "phan thiết", "treatment", "lỗ chân lông",
)


def _is_malay_derma_noise(content: str, author: str = "", keyword: str = "") -> bool:
    """Detect non-Vietnamese Malay charity/blood-donation posts falsely matched on keyword 'derma'."""
    low = f"{content or ''} {author or ''}".lower()
    kw_low = (keyword or "").lower()
    if any(h in low for h in _VIET_SKINCARE_HINTS):
        return False
    if any(term in low for term in _MALAY_DERMA_SPAM_TERMS):
        return True
    if "derma" in kw_low:
        # Check strong Malay function words when matched only via 'derma' and lacking Vietnamese skincare terms
        malay_hits = sum(
            1 for w in (" yang ", " untuk ", " dengan ", " tidak ", " kepada ", " daripada ", " boleh ", " akan ", " ini ", " kita ", " kami ", " dalam ")
            if w in f" {low} "
        )
        if malay_hits >= 2:
            return True
    return False


def ingest_hot_threads(
    items: list[dict[str, Any]],
    profile_id: str = "",
    channel_handle: str = "",
    device_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Ingest scraped viral/hot Threads posts from Mac Chrome Extension into `threads_hot_feed`
    (upserting by `post_url` UNIQUE while preserving existing `drafted_reply` & non-'new' status).
    """
    import hashlib

    now = _now()
    inserted_cnt = 0
    updated_cnt = 0
    saved_items: list[dict[str, Any]] = []

    with get_db(db_path) as db:
        explicit_pid = ""
        if profile_id and profile_id.strip() and profile_id.strip().lower() != "auto":
            resolved = _resolve_profile_id(db, profile_id)
            if db.execute("SELECT 1 FROM profiles WHERE id=?", (resolved,)).fetchone():
                explicit_pid = resolved

        for raw in (items or []):
            if not isinstance(raw, dict):
                continue
            post_url = _normalize_hot_thread_url(
                str(raw.get("post_url") or raw.get("thread_url") or raw.get("url") or "")
            )
            if not post_url:
                continue

            ch_handle = str(
                raw.get("channel_handle") or raw.get("account_name") or raw.get("channel_name") or channel_handle or ""
            ).strip()
            if ch_handle and not ch_handle.startswith("@") and " " not in ch_handle:
                ch_handle = "@" + ch_handle

            author_h = str(raw.get("author_handle") or raw.get("author") or "").strip()
            if author_h and not author_h.startswith("@") and " " not in author_h:
                author_h = "@" + author_h

            content = str(raw.get("content") or raw.get("text") or raw.get("caption") or "").strip()
            kw_raw = raw.get("keyword_matched") or raw.get("keyword") or raw.get("keywords") or ""
            if isinstance(kw_raw, list):
                kw_matched = ", ".join(str(x).strip() for x in kw_raw if str(x).strip())
            else:
                kw_matched = str(kw_raw).strip()

            likes = max(0, int(raw.get("likes") or 0))
            replies = max(0, int(raw.get("replies") or 0))
            reposts = max(0, int(raw.get("reposts") or 0))
            scraped_at = str(raw.get("scraped_at") or "").strip() or now

            if _is_malay_derma_noise(content, author_h, kw_matched):
                continue

            # Resolve target project (profile_id)
            item_pid = ""
            raw_item_pid = str(raw.get("profile_id") or "").strip()
            if raw_item_pid and raw_item_pid.lower() != "auto":
                cand = _resolve_profile_id(db, raw_item_pid)
                if db.execute("SELECT 1 FROM profiles WHERE id=?", (cand,)).fetchone():
                    item_pid = cand
            if not item_pid:
                item_pid = explicit_pid
            if not item_pid:
                r_pid, _, r_cname = resolve_incoming_asset_project(
                    db,
                    platform_name="threads",
                    raw_name=ch_handle or kw_matched,
                    raw_url="",
                    device_id=str(raw.get("device_id") or device_id or ""),
                    fallback_profile_id="",
                )
                item_pid = r_pid
                if not ch_handle and r_cname.startswith("@"):
                    ch_handle = r_cname

            existing = db.execute("SELECT * FROM threads_hot_feed WHERE post_url=?", (post_url,)).fetchone()
            req_status = str(raw.get("status") or "").strip().lower()
            req_draft = str(raw.get("drafted_reply") or "").strip()
            raw_time_label = str(raw.get("time_label") or raw.get("age") or "").strip()
            content, time_label, rescued_age = clean_scraped_thread_text_and_age(content, raw_time_label)
            if content and is_follow_bio_garbage(content):
                continue
            if not existing and (not content or len(content) < 8):
                continue
            if raw.get("age_minutes") is not None and str(raw.get("age_minutes")).strip().lstrip("-").isdigit():
                parsed_raw_age = int(raw["age_minutes"])
                age_min = parsed_raw_age if 0 <= parsed_raw_age < 9000 else rescued_age
            else:
                age_min = rescued_age

            if existing:
                hid = existing["id"]
                next_status = existing["status"]
                if req_status in VALID_HOT_THREAD_STATUSES and (req_status != "new" or existing["status"] == "new"):
                    next_status = req_status
                next_draft = req_draft if req_draft else (existing["drafted_reply"] or "")
                if next_draft and next_status == "new":
                    next_status = "drafted"
                final_tlabel = time_label or str(existing["time_label"] if "time_label" in existing.keys() else "")
                prev_age = int(existing["age_minutes"]) if ("age_minutes" in existing.keys() and existing["age_minutes"] is not None) else -1
                final_age = age_min if age_min >= 0 else prev_age

                db.execute(
                    """
                    UPDATE threads_hot_feed
                    SET profile_id = CASE WHEN ? != '' THEN ? ELSE profile_id END,
                        channel_handle = CASE WHEN ? != '' THEN ? ELSE channel_handle END,
                        author_handle = CASE WHEN ? != '' THEN ? ELSE author_handle END,
                        content = CASE WHEN ? != '' THEN ? ELSE content END,
                        keyword_matched = CASE WHEN ? != '' THEN ? ELSE keyword_matched END,
                        likes = MAX(likes, ?),
                        replies = MAX(replies, ?),
                        reposts = MAX(reposts, ?),
                        status = ?,
                        drafted_reply = ?,
                        time_label = ?,
                        age_minutes = ?,
                        scraped_at = ?
                    WHERE post_url = ?
                    """,
                    (
                        item_pid, item_pid,
                        ch_handle, ch_handle,
                        author_h, author_h,
                        content, content,
                        kw_matched, kw_matched,
                        likes, replies, reposts,
                        next_status, next_draft, final_tlabel, final_age, scraped_at,
                        post_url,
                    ),
                )
                updated_cnt += 1
            else:
                url_hash = hashlib.sha1(post_url.encode("utf-8")).hexdigest()[:12]
                hid = str(raw.get("id") or "").strip() or f"thot_{url_hash}"
                if db.execute("SELECT 1 FROM threads_hot_feed WHERE id=?", (hid,)).fetchone():
                    hid = f"thot_{url_hash}_{random.randint(100,999)}"
                init_status = req_status if req_status in VALID_HOT_THREAD_STATUSES else ("drafted" if req_draft else "new")
                db.execute(
                    """
                    INSERT INTO threads_hot_feed(
                        id, profile_id, channel_handle, post_url, author_handle, content,
                        keyword_matched, likes, replies, reposts, status, drafted_reply,
                        time_label, age_minutes, scraped_at
                    )
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        hid, item_pid, ch_handle, post_url, author_h, content,
                        kw_matched, likes, replies, reposts, init_status, req_draft,
                        time_label, age_min, scraped_at,
                    ),
                )
                inserted_cnt += 1
                if 0 <= age_min <= 180:
                    age_disp = time_label or (f"{age_min}p" if age_min < 60 else f"{age_min // 60}h{age_min % 60:02d}")
                    _insert_hub_notification_on_conn(
                        db,
                        category="hot_thread_fresh",
                        severity="priority",
                        title=f"🔥 Hot Thread <3h ({age_disp}) · {author_h or '@threads'}",
                        body=f"{f'[{kw_matched}] ' if kw_matched else ''}{content[:165]} (❤️ {likes} · 💬 {replies})",
                        profile_id=item_pid,
                        link_url=post_url,
                        meta={
                            "subtab": "mod_threads",
                            "hot_thread_id": hid,
                            "age_minutes": age_min,
                            "time_label": time_label or age_disp,
                            "author_handle": author_h,
                        },
                        dedupe_key=f"hot3h:{post_url}",
                        cooldown_sec=3600,
                    )

            saved = db.execute("SELECT * FROM threads_hot_feed WHERE post_url=?", (post_url,)).fetchone()
            if saved:
                saved_items.append(dict(saved))

    return {
        "ok": True,
        "ingested_count": len(saved_items),
        "inserted_count": inserted_cnt,
        "updated_count": updated_cnt,
        "items": saved_items,
    }


def list_hot_threads(
    profile_id: str = "",
    status: str = "new",
    channel_handle: str = "",
    limit: int = 20,
    include_unassigned: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    lim = min(max(int(limit or 20), 1), 200)
    st = (status or "").strip().lower()
    ch_h = (channel_handle or "").strip().lower()
    if ch_h and not ch_h.startswith("@"):
        ch_h = "@" + ch_h

    with get_db(db_path) as db:
        clauses: list[str] = []
        params: list[Any] = []
        resolved_pid = ""
        if profile_id and profile_id.strip() and profile_id.strip().lower() != "all":
            resolved_pid = _resolve_profile_id(db, profile_id)
            if include_unassigned:
                clauses.append("(profile_id = ? OR COALESCE(profile_id, '') = '')")
                params.append(resolved_pid)
            else:
                clauses.append("profile_id = ?")
                params.append(resolved_pid)

        if st and st != "all":
            if st not in VALID_HOT_THREAD_STATUSES:
                raise ValueError(f"Trạng thái '{st}' không hợp lệ. Chọn từ: {VALID_HOT_THREAD_STATUSES}")
            clauses.append("status = ?")
            params.append(st)

        if ch_h:
            clauses.append("LOWER(channel_handle) = ?")
            params.append(ch_h)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        fetch_lim = min(lim * 4, 400) if st in ("", "new") else lim
        rows = db.execute(
            f"""
            SELECT * FROM threads_hot_feed
            {where}
            ORDER BY
                CASE status WHEN 'new' THEN 0 WHEN 'drafted' THEN 1 WHEN 'replied' THEN 2 ELSE 3 END ASC,
                (likes + replies * 3 + reposts * 2) DESC,
                scraped_at DESC
            LIMIT ?
            """,
            [*params, fetch_lim],
        ).fetchall()
        filtered_items = []
        skipped_noise = 0
        for r in rows:
            d = dict(r)
            if st in ("", "new") and _is_malay_derma_noise(d.get("content", ""), d.get("author_handle", ""), d.get("keyword_matched", "")):
                skipped_noise += 1
                continue
            filtered_items.append(d)
            if len(filtered_items) >= lim:
                break

        sum_clauses: list[str] = []
        sum_params: list[Any] = []
        if resolved_pid:
            if include_unassigned:
                sum_clauses.append("(profile_id = ? OR COALESCE(profile_id, '') = '')")
            else:
                sum_clauses.append("profile_id = ?")
            sum_params.append(resolved_pid)
        sum_where = ("WHERE " + " AND ".join(sum_clauses)) if sum_clauses else ""
        cnt_rows = db.execute(
            f"SELECT status, COUNT(*) AS cnt FROM threads_hot_feed {sum_where} GROUP BY status",
            sum_params,
        ).fetchall()
        counts = {k: 0 for k in VALID_HOT_THREAD_STATUSES}
        for cr in cnt_rows:
            if cr["status"] in counts:
                counts[cr["status"]] = int(cr["cnt"])
        counts["total"] = sum(counts.values())

    return {
        "ok": True,
        "profile_id": resolved_pid,
        "status_filter": st or "all",
        "summary": counts,
        "filtered_malay_noise": skipped_noise,
        "items": filtered_items,
    }


def save_hot_thread_reply(
    hot_id: str,
    drafted_reply: str,
    status: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Save Gemini Web / Anti's drafted bait/expert reply onto a `threads_hot_feed` item so Mac Extension can pick it up and post."""
    hid = (hot_id or "").strip()
    if not hid:
        raise ValueError("Thiếu id của bài Hot Thread.")
    clean_reply = (drafted_reply or "").strip()
    req_st = (status or "").strip().lower()
    if req_st:
        if req_st not in VALID_HOT_THREAD_STATUSES:
            raise ValueError(f"status phải thuộc {VALID_HOT_THREAD_STATUSES}")
        next_status = req_st
    else:
        next_status = "drafted" if clean_reply else "ignored"

    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (hid,)).fetchone()
        if not row:
            norm_u = _normalize_hot_thread_url(hid)
            if norm_u:
                row = db.execute("SELECT * FROM threads_hot_feed WHERE post_url=?", (norm_u,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy Hot Thread '{hid}'.")
        db.execute(
            "UPDATE threads_hot_feed SET drafted_reply=?, status=? WHERE id=?",
            (clean_reply, next_status, row["id"]),
        )
        updated = dict(db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (row["id"],)).fetchone())
    return {"ok": True, "item": updated}


def get_daily_performance_summary(
    profile_id: str = "",
    days: int = 1,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    24h/N-day Performance & Learning Digest for Gemini Web / Anti:
    Aggregates top engaging posts, flop/stalled posts, frequent customer questions in comments,
    channel follower/view deltas, and viral Hot Threads hooks so AI can extract daily learnings into `[DAILY_LEARNINGS]`.
    """
    window_days = min(max(int(days or 1), 1), 30)
    cutoff_dt = dt.datetime.now() - dt.timedelta(days=window_days)
    cutoff_date = cutoff_dt.date().isoformat()
    cutoff_iso = cutoff_dt.isoformat(timespec="seconds")

    with get_db(db_path) as db:
        resolved_pid = _resolve_profile_id(db, profile_id) if (profile_id and profile_id.strip()) else ""
        p_clause = "AND profile_id = ?" if resolved_pid else ""
        p_params = [resolved_pid] if resolved_pid else []

        post_rows = db.execute(
            f"""
            SELECT * FROM posts
            WHERE COALESCE(deleted_at, '') = '' {p_clause}
              AND (scheduled_date >= ? OR updated_at >= ?)
            ORDER BY updated_at DESC
            LIMIT 80
            """,
            [*p_params, cutoff_date, cutoff_iso],
        ).fetchall()
        if len(post_rows) < 4:
            post_rows = db.execute(
                f"SELECT * FROM posts WHERE COALESCE(deleted_at, '') = '' {p_clause} ORDER BY updated_at DESC LIMIT 20",
                p_params,
            ).fetchall()

        cmt_Clause = "WHERE created_at >= ?" + (" AND profile_id = ?" if resolved_pid else "")
        cmt_params: list[Any] = [cutoff_iso, *p_params]
        cmt_rows = db.execute(
            f"SELECT * FROM social_comments_inbox {cmt_Clause} ORDER BY created_at DESC LIMIT 200",
            cmt_params,
        ).fetchall()
        if not cmt_rows:
            fallback_cmt_where = "WHERE profile_id = ?" if resolved_pid else ""
            cmt_rows = db.execute(
                f"SELECT * FROM social_comments_inbox {fallback_cmt_where} ORDER BY created_at DESC LIMIT 40",
                p_params,
            ).fetchall()

        replies_by_post: dict[str, int] = {}
        replies_by_channel: dict[str, int] = {}
        for cr in cmt_rows:
            if cr["post_id"]:
                replies_by_post[cr["post_id"]] = replies_by_post.get(cr["post_id"], 0) + 1
            if cr["channel_id"]:
                replies_by_channel[cr["channel_id"]] = replies_by_channel.get(cr["channel_id"], 0) + 1

        hot_where = "WHERE (profile_id = ? OR COALESCE(profile_id, '') = '')" if resolved_pid else ""
        hot_rows = db.execute(
            f"""
            SELECT id, profile_id, channel_handle, author_handle, content, keyword_matched, likes, replies, reposts, status, post_url, scraped_at
            FROM threads_hot_feed
            {hot_where}
            ORDER BY (likes + replies * 3 + reposts * 2) DESC, scraped_at DESC
            LIMIT 8
            """,
            p_params,
        ).fetchall()

    # Score posts to separate top performers vs flop/underperforming posts
    metrics_dash = get_channel_metrics_dashboard(profile_id=resolved_pid, days=max(2, window_days + 1), db_path=db_path)
    ch_delta_map = {
        c["channel_id"]: int((c.get("delta_1d") or {}).get("views", 0)) + int((c.get("delta_1d") or {}).get("followers", 0)) * 5
        for c in (metrics_dash.get("channels") or [])
    }

    scored_posts: list[dict[str, Any]] = []
    today_iso = dt.date.today().isoformat()
    for pr in post_rows:
        hp = _hydrate_post(pr)
        p_cmts = max(int(hp.get("metrics_replies") or 0), replies_by_post.get(hp["id"], 0))
        p_views = int(hp.get("metrics_views") or 0)
        p_likes = int(hp.get("metrics_likes") or 0)
        p_reposts = int(hp.get("metrics_reposts") or 0)
        ch_boost = max(0, ch_delta_map.get(hp.get("channel_id", ""), 0))
        audit = audit_post_content(hp.get("caption", ""), hp["platform"], db_path=db_path)
        status_weight = 25 if hp["status"] == "posted" else (10 if hp["status"] in ("approved", "filled") else 0)
        engagement_score = (
            min(250, p_views // 20)
            + p_likes * 4
            + p_cmts * 20
            + p_reposts * 8
            + status_weight
            + min(40, ch_boost // 25)
            - len(audit.get("warnings") or []) * 8
        )
        first_line = ((hp.get("caption") or "").splitlines() or [""])[0][:140]
        scored_posts.append({
            "id": hp["id"],
            "ref_code": hp.get("ref_code", ""),
            "profile_id": hp["profile_id"],
            "platform": hp["platform"],
            "pillar": hp.get("pillar", ""),
            "title": hp.get("title", ""),
            "hook_first_line": first_line,
            "status": hp["status"],
            "post_url": hp.get("post_url", ""),
            "scheduled_date": hp.get("scheduled_date", ""),
            "views": p_views,
            "likes": p_likes,
            "replies": p_cmts,
            "reposts": p_reposts,
            "metrics_updated_at": hp.get("metrics_updated_at", ""),
            "comments_count": p_cmts,
            "thread_parts_count": len((hp.get("platform_meta") or {}).get("thread_parts") or []),
            "audit_warnings": audit.get("warnings") or [],
            "performance_score": engagement_score,
        })

    scored_posts.sort(key=lambda x: x["performance_score"], reverse=True)
    top_posts = [p for p in scored_posts if p["performance_score"] > 0][:5]
    flop_candidates = [
        p for p in reversed(scored_posts)
        if (p["status"] in ("posted", "filled") and p["comments_count"] == 0 and p["views"] < 500 and p["likes"] < 5)
        or (p["scheduled_date"] and p["scheduled_date"] < today_iso and p["status"] != "posted")
        or len(p["audit_warnings"]) > 0
    ][:5]

    # Cluster customer comment topics / frequent questions (excluding self/brand replies & cleaning scrape artifacts)
    own_handles: set[str] = set()
    for c_meta in (metrics_dash.get("channels") or []):
        cn_clean = str(c_meta.get("channel_name") or c_meta.get("name") or "").strip().lower().lstrip("@")
        if cn_clean:
            own_handles.add(cn_clean)

    def _clean_scraped_comment_text(raw: str) -> str:
        t = re.sub(r"\s+", " ", str(raw or "")).strip()
        # Strip leading Threads/FB date/author scrape prefixes like "10/27/26 · Author " or "Threads 12/05/26 "
        t = re.sub(r"^(?:Threads\s+)?\d{1,2}/\d{1,2}/\d{2,4}(?:\s*·\s*Author)?\s*", "", t, flags=re.IGNORECASE)
        t = re.sub(r"^(?:Follow[A-Za-z0-9._]+\d+[hdw]\s*More\s*)", "", t, flags=re.IGNORECASE)
        # Strip trailing UI button words like "Translate 1 1" or "TranslateLike174Reply20..."
        t = re.sub(r"\s*Translate(?:\s*\d+)*\s*$", "", t, flags=re.IGNORECASE)
        t = re.sub(r"\s*TranslateLike\d+.*$", "", t, flags=re.IGNORECASE)
        return t.strip()

    topic_buckets = {
        "gia_chi_phi": {"label": "Hỏi giá / chi phí liệu trình", "keywords": ("giá", "bao nhiêu", "chi phí", "bn tiền"), "count": 0},
        "kich_ung_phuc_hoi": {"label": "Da kích ứng / đỏ rát / phục hồi sau peel", "keywords": ("kích ứng", "đỏ", "rát", "bong", "peel", "phục hồi", "b5", "treatment"), "count": 0},
        "mun_tham": {"label": "Mụn ẩn / mụn viêm / thâm sạm", "keywords": ("mụn", "thâm", "sạm", "nám", "lỗ chân lông", "dầu", "bã nhờn"), "count": 0},
        "dat_lich_dia_chi": {"label": "Đặt lịch soi da / hỏi địa chỉ", "keywords": ("đặt lịch", "địa chỉ", "ở đâu", "soi da", "cuối tuần", "giờ mở"), "count": 0},
        "san_pham_hoat_chat": {"label": "Tư vấn hoạt chất / sản phẩm đang dùng", "keywords": ("kem", "serum", "sữa rửa mặt", "chống nắng", "retinol", "aha", "bha", "dưỡng ẩm", "skincare"), "count": 0},
    }
    sample_questions: list[dict[str, Any]] = []
    seen_q_texts: set[str] = set()
    medical_cnt = 0
    customer_cmt_cnt = 0
    for cr in cmt_rows:
        auth_h = str(cr["author_handle"] or "").strip()
        auth_norm = auth_h.lower().lstrip("@")
        ch_norm = str(cr["channel_name"] or "").strip().lower().lstrip("@")
        if auth_norm and (auth_norm == ch_norm or auth_norm in own_handles):
            continue
        txt = _clean_scraped_comment_text(cr["comment_text"] or "")
        if len(txt) < 8:
            continue
        customer_cmt_cnt += 1
        low = txt.lower()
        if cr["risk_level"] == "medical_sales":
            medical_cnt += 1
        for bucket in topic_buckets.values():
            if any(k in low for k in bucket["keywords"]):
                bucket["count"] += 1
        dedupe_sig = low[:60]
        if dedupe_sig in seen_q_texts:
            continue
        is_real_inquiry = (
            "?" in txt
            or any(w in low for w in ("tư vấn", "giúp", "không ạ", "ko ạ", "hong", "sao", "nên dùng", "loại nào", "bao nhiêu", "giá", "ở đâu", "bị mụn", "kích ứng", "bong tróc"))
            or cr["risk_level"] == "medical_sales"
        )
        if is_real_inquiry and len(txt) >= 18:
            if len(sample_questions) < 15:
                seen_q_texts.add(dedupe_sig)
                sample_questions.append({
                    "comment_id": cr["id"],
                    "profile_id": cr["profile_id"],
                    "channel_id": cr["channel_id"],
                    "platform": cr["platform"],
                    "channel_name": cr["channel_name"],
                    "author": auth_h or "Khách hàng",
                    "author_handle": auth_h,
                    "text": txt,
                    "comment_text": txt,
                    "risk_level": cr["risk_level"],
                    "status": cr["status"],
                })

    ranked_topics = sorted(
        [{"topic": b["label"], "count": b["count"]} for b in topic_buckets.values() if b["count"] > 0],
        key=lambda x: x["count"],
        reverse=True,
    )

    skills_raw = list_platform_skills(db_path=db_path)
    skills_summary = [
        {
            "skill_id": s["id"],
            "platform": s["platform"],
            "name": s["name"],
            "description": s.get("description", ""),
            "prompt_guide": s.get("prompt_guide", ""),
            "daily_learnings": s.get("daily_learnings", ""),
            "has_daily_learnings": bool(s.get("daily_learnings")),
            "latest_version_id": s.get("latest_version_id", ""),
            "versions_count": s.get("versions_count", 0),
        }
        for s in skills_raw
    ]

    # Build Project / Brand Voice metadata for selected project or all projects
    all_profs = list_profiles(db_path=db_path)
    scoped_profs = [p for p in all_profs if not resolved_pid or p["id"] == resolved_pid]
    projects_voice = [
        {
            "profile_id": p["id"],
            "name": p["name"],
            "brand_voice": p.get("brand_voice", ""),
            "routing_keywords": p.get("routing_keywords", ""),
            "channels": [
                {
                    "id": c.get("id", ""),
                    "name": c.get("name", ""),
                    "platform": c.get("platform", ""),
                    "persona": c.get("persona", ""),
                }
                for c in (p.get("channels") or [])
                if c.get("active", True)
            ],
        }
        for p in scoped_profs
    ]

    return {
        "generated_at": _now(),
        "profile_id": resolved_pid or "all",
        "window_days": window_days,
        "cutoff_iso": cutoff_iso,
        "projects_voice": projects_voice,
        "top_posts": top_posts,
        "flop_posts": flop_candidates,
        "top_customer_questions": sample_questions,
        "top_question_topics": ranked_topics,
        "customer_comments_summary": {
            "total_comments_analyzed": customer_cmt_cnt,
            "medical_or_sales_inquiries": medical_cnt,
            "top_question_topics": ranked_topics,
            "sample_questions": sample_questions,
        },
        "channel_growth": [
            {
                "profile_id": c.get("profile_id", ""),
                "channel_id": c.get("channel_id", ""),
                "platform": c.get("platform", ""),
                "name": c.get("name", ""),
                "followers": c.get("followers", 0),
                "views": c.get("views", 0),
                "delta_1d": c.get("delta_1d") or {},
                "delta_7d": c.get("delta_7d") or {},
                "health": c.get("health", ""),
            }
            for c in (metrics_dash.get("channels") or [])
        ],
        "hot_threads_radar": [dict(r) for r in hot_rows],
        "active_skills": skills_summary,
        "skill_update_guide": (
            "Để cập nhật bài học mới vào Skill mà KHÔNG làm hỏng phần cốt lõi [CORE], hãy gọi "
            "hub_upsert_skill(skill_id=..., platform=..., name=..., daily_learnings='...', append_daily=True, overwrite_core=False). "
            "Nếu cần hoàn tác, gọi hub_rollback_skill(skill_id=..., version_id=...)."
        ),
    }


# ---------------------------------------------------------------------------
# Phase 1B: Live SSE Notification Center, Per-Account Quotas, Checkpoint
# Circuit Breaker & Auto-Scheduler Selection / Command Side-Effects Engine
# ---------------------------------------------------------------------------

BUYING_INTENT_KEYWORDS: tuple[str, ...] = (
    "giá",
    "bao nhiêu",
    "bn tiền",
    "chi phí",
    "địa chỉ",
    "ở đâu",
    "tư vấn",
    "ib",
    "inbox",
    "nhắn tin",
    "đặt lịch",
    "soi da",
    "liệu trình",
)

_NOTIFICATION_HOOKS: list[Any] = []
_NOTIF_DEDUPE_CACHE: dict[str, float] = {}


def register_notification_hook(callback: Any) -> None:
    if callback not in _NOTIFICATION_HOOKS:
        _NOTIFICATION_HOOKS.append(callback)


def detect_buying_intent_keywords(text: str) -> list[str]:
    low = f" {(text or '').lower()} "
    hits: list[str] = []
    for kw in BUYING_INTENT_KEYWORDS:
        if kw == "ib":
            if re.search(r"\bib\b", low):
                hits.append("ib")
        elif kw in low:
            hits.append(kw)
    return hits


def parse_thread_age_minutes(time_label: str) -> int:
    """Parse scraped Threads <time> label (e.g. '25m', '2h', '15 phút', '2 giờ', '1d', or ISO datetime) into age in minutes (-1 if unknown)."""
    raw = str(time_label or "").strip()
    if not raw:
        return -1
    low = raw.lower().strip()
    if low in ("now", "just now", "vừa xong", "mới đây"):
        return 0

    # Try ISO datetime string (e.g. 2026-12-10T01:15:00.000Z)
    if len(raw) >= 16 and ("T" in raw or "-" in raw[:8]):
        try:
            iso_s = raw.replace("Z", "+00:00")
            parsed = dt.datetime.fromisoformat(iso_s)
            if parsed.tzinfo is not None:
                now_tz = dt.datetime.now(dt.timezone.utc)
                diff_min = int((now_tz - parsed.astimezone(dt.timezone.utc)).total_seconds() // 60)
            else:
                diff_min = int((dt.datetime.now() - parsed).total_seconds() // 60)
            if diff_min >= 0:
                return diff_min
        except Exception:
            pass

    m = re.search(
        r"(\d+(?:\.\d+)?)\s*(s|sec|secs|giây|m|min|mins|phút|p|h|hr|hrs|giờ|g|d|day|days|ngày|w|wk|tuần)\b",
        low,
    )
    if m:
        val = float(m.group(1))
        unit = m.group(2)
        if unit in ("s", "sec", "secs", "giây"):
            return max(0, int(val // 60))
        if unit in ("m", "min", "mins", "phút", "p"):
            return max(0, int(round(val)))
        if unit in ("h", "hr", "hrs", "giờ", "g"):
            return max(1, int(round(val * 60)))
        if unit in ("d", "day", "days", "ngày"):
            return int(round(val * 1440))
        if unit in ("w", "wk", "tuần"):
            return int(round(val * 10080))
    return -1


def _hydrate_hub_notification(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    raw_meta = d.pop("meta_json", "{}") or "{}"
    try:
        d["meta"] = json.loads(raw_meta) if isinstance(raw_meta, str) else (raw_meta or {})
    except Exception:
        d["meta"] = {}
    d["is_read"] = bool(d.get("is_read", 0))
    return d


def _insert_hub_notification_on_conn(
    conn: sqlite3.Connection,
    category: str,
    title: str,
    body: str = "",
    severity: str = "info",
    profile_id: str = "",
    link_url: str = "",
    meta: dict[str, Any] | None = None,
    dedupe_key: str = "",
    cooldown_sec: int = 0,
) -> dict[str, Any] | None:
    now_ts = time.time()
    if dedupe_key and cooldown_sec > 0:
        prev_ts = _NOTIF_DEDUPE_CACHE.get(dedupe_key, 0.0)
        if (now_ts - prev_ts) < cooldown_sec:
            return None
        _NOTIF_DEDUPE_CACHE[dedupe_key] = now_ts
        if len(_NOTIF_DEDUPE_CACHE) > 600:
            for k in [k for k, ts in _NOTIF_DEDUPE_CACHE.items() if now_ts - ts > 7200]:
                _NOTIF_DEDUPE_CACHE.pop(k, None)

    nid = f"ntf_{int(now_ts * 1000)}_{random.randint(100, 999)}"
    now = _now()
    sev = severity if severity in ("info", "success", "warn", "error", "priority", "critical") else "info"
    conn.execute(
        """
        INSERT INTO hub_notifications(id, profile_id, category, severity, title, body, link_url, meta_json, is_read, created_at)
        VALUES(?,?,?,?,?,?,?,?,0,?)
        """,
        (
            nid,
            str(profile_id or "").strip(),
            str(category or "system").strip(),
            sev,
            str(title or "Thông báo hệ thống").strip()[:220],
            str(body or "").strip()[:500],
            str(link_url or "").strip()[:400],
            json.dumps(meta or {}, ensure_ascii=False),
            now,
        ),
    )
    row = conn.execute("SELECT * FROM hub_notifications WHERE id=?", (nid,)).fetchone()
    notif = _hydrate_hub_notification(row)
    for cb in list(_NOTIFICATION_HOOKS):
        try:
            cb(notif)
        except Exception:
            pass
    return notif


def create_hub_notification(
    category: str,
    title: str,
    body: str = "",
    severity: str = "info",
    profile_id: str = "",
    link_url: str = "",
    meta: dict[str, Any] | None = None,
    dedupe_key: str = "",
    cooldown_sec: int = 0,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    with get_db(db_path) as db:
        return _insert_hub_notification_on_conn(
            db,
            category=category,
            title=title,
            body=body,
            severity=severity,
            profile_id=profile_id,
            link_url=link_url,
            meta=meta,
            dedupe_key=dedupe_key,
            cooldown_sec=cooldown_sec,
        )


def list_hub_notifications(
    profile_id: str = "",
    unread_only: bool = False,
    limit: int = 40,
    allowed_profile_ids: set[str] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    lim = min(max(int(limit or 40), 1), 200)
    clauses: list[str] = []
    params: list[Any] = []
    with get_db(db_path) as db:
        if profile_id and profile_id.strip() and profile_id.strip().lower() != "all":
            resolved = _resolve_profile_id(db, profile_id)
            clauses.append("(profile_id = ? OR COALESCE(profile_id, '') = '')")
            params.append(resolved)
        if allowed_profile_ids is not None:
            if allowed_profile_ids:
                ph = ",".join("?" for _ in allowed_profile_ids)
                clauses.append(f"(COALESCE(profile_id, '') = '' OR profile_id IN ({ph}))")
                params.extend(sorted(allowed_profile_ids))
            else:
                clauses.append("COALESCE(profile_id, '') = ''")
        count_where = ("WHERE " + " AND ".join([*clauses, "is_read = 0"])) if clauses else "WHERE is_read = 0"
        unread_total = int(
            db.execute(f"SELECT COUNT(*) AS cnt FROM hub_notifications {count_where}", params).fetchone()["cnt"]
        )
        list_clauses = list(clauses)
        if unread_only:
            list_clauses.append("is_read = 0")
        where = ("WHERE " + " AND ".join(list_clauses)) if list_clauses else ""
        rows = db.execute(
            f"SELECT * FROM hub_notifications {where} ORDER BY created_at DESC LIMIT ?",
            [*params, lim],
        ).fetchall()
    return {
        "ok": True,
        "unread_count": unread_total,
        "items": [_hydrate_hub_notification(r) for r in rows],
    }


def mark_hub_notifications_read(
    notif_id: str = "",
    profile_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    with get_db(db_path) as db:
        if notif_id and notif_id.strip() and notif_id.strip().lower() != "all":
            cur = db.execute("UPDATE hub_notifications SET is_read = 1 WHERE id = ?", (notif_id.strip(),))
        elif profile_id and profile_id.strip() and profile_id.strip().lower() != "all":
            resolved = _resolve_profile_id(db, profile_id)
            cur = db.execute(
                "UPDATE hub_notifications SET is_read = 1 WHERE is_read = 0 AND (profile_id = ? OR COALESCE(profile_id, '') = '')",
                (resolved,),
            )
        else:
            cur = db.execute("UPDATE hub_notifications SET is_read = 1 WHERE is_read = 0")
        updated_cnt = cur.rowcount
    summary = list_hub_notifications(profile_id=profile_id, limit=30, db_path=db_path)
    return {"ok": True, "marked_count": updated_cnt, "unread_count": summary["unread_count"], "items": summary["items"]}


def resolve_account_key(profile_id: str, platform_name: str, channel_id: str = "", device_id: str = "") -> str:
    plat = (platform_name or "threads").strip().lower()
    pid = (profile_id or "").strip()
    cid = (channel_id or "").strip()
    did = (device_id or "").strip()
    if cid:
        return f"{pid or 'global'}:{plat}:{cid}"
    if did:
        return f"dev:{did}:{plat}"
    return f"{pid or 'global'}:{plat}:default"


def _seed_account_quotas_on_conn(conn: sqlite3.Connection) -> None:
    now = _now()
    prows = conn.execute("SELECT id, name, channels_json FROM profiles").fetchall()
    for pr in prows:
        try:
            chs = json.loads(pr["channels_json"] or "[]")
        except Exception:
            chs = []
        for ch in chs:
            if not isinstance(ch, dict) or ch.get("active") is False:
                continue
            plat = str(ch.get("platform") or "").strip().lower()
            if plat not in PLATFORMS:
                continue
            cid = str(ch.get("id") or "").strip()
            if not cid:
                continue
            akey = resolve_account_key(pr["id"], plat, cid, str(ch.get("device_id") or ""))
            exists = conn.execute("SELECT 1 FROM account_quotas WHERE account_key=?", (akey,)).fetchone()
            if not exists:
                default_posts = 6 if plat == "threads" else 5
                default_replies = 30 if plat == "threads" else 20
                conn.execute(
                    """
                    INSERT INTO account_quotas(
                        account_key, profile_id, platform, channel_id, device_id, label,
                        max_posts_day, max_replies_day, min_reply_gap_min, auto_schedule_enabled,
                        paused_reason, last_post_at, last_reply_at, updated_at
                    )
                    VALUES(?,?,?,?,?,?,?,?,?,1,'','','',?)
                    """,
                    (
                        akey,
                        pr["id"],
                        plat,
                        cid,
                        str(ch.get("device_id") or ""),
                        f"{ch.get('name') or cid} ({pr['name']})",
                        default_posts,
                        default_replies,
                        3,
                        now,
                    ),
                )


def _compute_account_usage_today_on_conn(
    conn: sqlite3.Connection,
    profile_id: str,
    platform_name: str,
    channel_id: str = "",
    device_id: str = "",
) -> tuple[int, int, str]:
    today_iso = dt.date.today().isoformat()
    plat = (platform_name or "threads").strip().lower()
    if channel_id:
        posts_cnt = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM posts WHERE COALESCE(deleted_at,'')='' AND profile_id=? AND platform=? AND (channel_id=? OR channel_id='') AND status='posted' AND substr(updated_at,1,10)=?",
                (profile_id, plat, channel_id, today_iso),
            ).fetchone()["c"]
        )
    elif profile_id:
        posts_cnt = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM posts WHERE COALESCE(deleted_at,'')='' AND profile_id=? AND platform=? AND status='posted' AND substr(updated_at,1,10)=?",
                (profile_id, plat, today_iso),
            ).fetchone()["c"]
        )
    else:
        posts_cnt = 0

    inbox_replies = 0
    if profile_id:
        if channel_id:
            inbox_replies = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM social_comments_inbox WHERE profile_id=? AND platform=? AND (channel_id=? OR channel_id='') AND status='replied' AND substr(COALESCE(NULLIF(replied_at,''), updated_at),1,10)=?",
                    (profile_id, plat, channel_id, today_iso),
                ).fetchone()["c"]
            )
        else:
            inbox_replies = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM social_comments_inbox WHERE profile_id=? AND platform=? AND status='replied' AND substr(COALESCE(NULLIF(replied_at,''), updated_at),1,10)=?",
                    (profile_id, plat, today_iso),
                ).fetchone()["c"]
            )

    cmd_clauses = ["action='reply_comment'", "status IN ('done','running','pending')", "substr(created_at,1,10)=?"]
    cmd_params: list[Any] = [today_iso]
    if device_id:
        cmd_clauses.append("(device_id=? OR (device_id='' AND profile_id=?))")
        cmd_params.extend([device_id, profile_id])
    elif profile_id:
        cmd_clauses.append("profile_id=?")
        cmd_params.append(profile_id)
    cmd_row = conn.execute(
        f"SELECT COUNT(*) AS c, MAX(created_at) AS latest_at FROM ext_commands WHERE {' AND '.join(cmd_clauses)}",
        cmd_params,
    ).fetchone()
    cmd_replies = int(cmd_row["c"] or 0)
    latest_cmd_reply = str(cmd_row["latest_at"] or "")
    return posts_cnt, max(inbox_replies, cmd_replies), latest_cmd_reply


def list_account_quotas(profile_id: str = "", db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    devices = list_device_bindings(db_path=db_path)
    dev_map = {d["device_id"]: d for d in devices}
    with get_db(db_path) as db:
        _seed_account_quotas_on_conn(db)
        resolved_pid = _resolve_profile_id(db, profile_id) if (profile_id and profile_id.strip() and profile_id.strip().lower() != "all") else ""
        if resolved_pid:
            rows = db.execute("SELECT * FROM account_quotas WHERE profile_id=? ORDER BY platform, label", (resolved_pid,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM account_quotas ORDER BY profile_id, platform, label").fetchall()

        profs = {r["id"]: json.loads(r["channels_json"] or "[]") for r in db.execute("SELECT id, channels_json FROM profiles").fetchall()}
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["auto_schedule_enabled"] = bool(d.get("auto_schedule_enabled", 1))
            ch_list = profs.get(d["profile_id"], [])
            ch_obj = next((c for c in ch_list if c.get("id") == d.get("channel_id")), None)
            prof_devs = [dv for dv in devices if dv.get("profile_id") == d["profile_id"]]
            matched_dev = (
                dev_map.get(d.get("device_id") or "")
                or _match_channel_to_device(ch_obj, prof_devs)
                or _match_channel_to_device(ch_obj, devices)
            )
            eff_did = matched_dev["device_id"] if matched_dev else (d.get("device_id") or "")
            auth_st = matched_dev.get("auth_state", "ok") if matched_dev else "unknown"
            is_online = bool(matched_dev and matched_dev.get("is_online"))
            posts_today, replies_today, latest_cmd_rep = _compute_account_usage_today_on_conn(
                db, d["profile_id"], d["platform"], d.get("channel_id", ""), eff_did
            )
            d["resolved_device_id"] = eff_did
            d["device_label"] = (matched_dev.get("machine_label") or eff_did) if matched_dev else ""
            d["auth_state"] = auth_st
            d["is_online"] = is_online
            d["posts_today"] = posts_today
            d["replies_today"] = replies_today
            if latest_cmd_rep and latest_cmd_rep > (d.get("last_reply_at") or ""):
                d["last_reply_at"] = latest_cmd_rep
            d["is_circuit_broken"] = (auth_st == "checkpoint") or str(d.get("paused_reason") or "").upper().startswith("CHECKPOINT")
            out.append(d)
    return out


def upsert_account_quota(account_key: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    akey = (account_key or "").strip()
    if not akey:
        raise ValueError("Thiếu account_key.")
    now = _now()
    with get_db(db_path) as db:
        _seed_account_quotas_on_conn(db)
        existing = db.execute("SELECT * FROM account_quotas WHERE account_key=?", (akey,)).fetchone()
        base = dict(existing) if existing else {
            "account_key": akey,
            "profile_id": str(fields.get("profile_id") or "").strip(),
            "platform": str(fields.get("platform") or "threads").strip().lower(),
            "channel_id": str(fields.get("channel_id") or "").strip(),
            "device_id": str(fields.get("device_id") or "").strip(),
            "label": str(fields.get("label") or akey).strip(),
            "max_posts_day": 6,
            "max_replies_day": 25,
            "min_reply_gap_min": 3,
            "auto_schedule_enabled": 1,
            "paused_reason": "",
            "last_post_at": "",
            "last_reply_at": "",
        }
        if "max_posts_day" in fields:
            base["max_posts_day"] = max(0, min(100, int(fields["max_posts_day"])))
        if "max_replies_day" in fields:
            base["max_replies_day"] = max(0, min(300, int(fields["max_replies_day"])))
        if "min_reply_gap_min" in fields:
            base["min_reply_gap_min"] = max(0, min(240, int(fields["min_reply_gap_min"])))
        if "auto_schedule_enabled" in fields:
            base["auto_schedule_enabled"] = 1 if bool(fields["auto_schedule_enabled"]) else 0
        if "paused_reason" in fields:
            base["paused_reason"] = str(fields.get("paused_reason") or "").strip()
        if "label" in fields and str(fields["label"]).strip():
            base["label"] = str(fields["label"]).strip()
        if "device_id" in fields:
            base["device_id"] = str(fields.get("device_id") or "").strip()

        db.execute(
            """
            INSERT INTO account_quotas(
                account_key, profile_id, platform, channel_id, device_id, label,
                max_posts_day, max_replies_day, min_reply_gap_min, auto_schedule_enabled,
                paused_reason, last_post_at, last_reply_at, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(account_key) DO UPDATE SET
                device_id=excluded.device_id,
                label=excluded.label,
                max_posts_day=excluded.max_posts_day,
                max_replies_day=excluded.max_replies_day,
                min_reply_gap_min=excluded.min_reply_gap_min,
                auto_schedule_enabled=excluded.auto_schedule_enabled,
                paused_reason=excluded.paused_reason,
                updated_at=excluded.updated_at
            """,
            (
                akey,
                base["profile_id"],
                base["platform"],
                base["channel_id"],
                base["device_id"],
                base["label"],
                base["max_posts_day"],
                base["max_replies_day"],
                base["min_reply_gap_min"],
                base["auto_schedule_enabled"],
                base["paused_reason"],
                base.get("last_post_at", ""),
                base.get("last_reply_at", ""),
                now,
            ),
        )
    items = [q for q in list_account_quotas(db_path=db_path) if q["account_key"] == akey]
    return items[0] if items else base


def touch_account_quota_usage_on_conn(
    conn: sqlite3.Connection,
    profile_id: str,
    platform_name: str,
    channel_id: str = "",
    device_id: str = "",
    action_kind: str = "post",
) -> None:
    _seed_account_quotas_on_conn(conn)
    akey = resolve_account_key(profile_id, platform_name, channel_id, device_id)
    now = _now()
    col = "last_post_at" if action_kind == "post" else "last_reply_at"
    cur = conn.execute(f"UPDATE account_quotas SET {col}=?, updated_at=? WHERE account_key=?", (now, now, akey))
    if cur.rowcount == 0:
        conn.execute(
            """
            INSERT INTO account_quotas(
                account_key, profile_id, platform, channel_id, device_id, label,
                max_posts_day, max_replies_day, min_reply_gap_min, auto_schedule_enabled,
                paused_reason, last_post_at, last_reply_at, updated_at
            )
            VALUES(?,?,?,?,?,?,6,25,3,1,'',?,?,?)
            """,
            (
                akey,
                profile_id,
                platform_name,
                channel_id,
                device_id,
                akey,
                now if action_kind == "post" else "",
                now if action_kind != "post" else "",
                now,
            ),
        )


def check_account_quota_and_health_on_conn(
    conn: sqlite3.Connection,
    profile_id: str,
    platform_name: str,
    channel_id: str = "",
    device_id: str = "",
    action_kind: str = "post",
    enforce_enabled: bool = False,
    enforce_reply_gap: bool = True,
    ignore_device_checkpoint: bool = False,
) -> tuple[bool, str, dict[str, Any]]:
    _seed_account_quotas_on_conn(conn)
    plat = (platform_name or "threads").strip().lower()
    akey = resolve_account_key(profile_id, plat, channel_id, device_id)
    qrow = conn.execute("SELECT * FROM account_quotas WHERE account_key=?", (akey,)).fetchone()
    if not qrow and profile_id:
        qrow = conn.execute(
            "SELECT * FROM account_quotas WHERE profile_id=? AND platform=? ORDER BY updated_at DESC LIMIT 1",
            (profile_id, plat),
        ).fetchone()
    q = dict(qrow) if qrow else {
        "account_key": akey,
        "profile_id": profile_id,
        "platform": plat,
        "channel_id": channel_id,
        "device_id": device_id,
        "max_posts_day": 6,
        "max_replies_day": 25,
        "min_reply_gap_min": 3,
        "auto_schedule_enabled": 1,
        "paused_reason": "",
        "last_post_at": "",
        "last_reply_at": "",
    }

    # 1. Checkpoint Circuit Breaker check on target device or bound project device
    chk_dev = None
    if not ignore_device_checkpoint:
        if device_id:
            chk_dev = conn.execute("SELECT device_id, machine_label, auth_state FROM profile_bindings WHERE device_id=?", (device_id,)).fetchone()
        if (not chk_dev or chk_dev["auth_state"] != "checkpoint") and profile_id:
            chk_dev_prof = conn.execute(
                "SELECT device_id, machine_label, auth_state FROM profile_bindings WHERE profile_id=? AND auth_state='checkpoint' LIMIT 1",
                (profile_id,),
            ).fetchone()
            if chk_dev_prof and (not device_id or chk_dev_prof["device_id"] == device_id):
                chk_dev = chk_dev_prof

    if chk_dev and chk_dev["auth_state"] == "checkpoint":
        reason = f"🚨 Thiết bị '{chk_dev['machine_label'] or chk_dev['device_id']}' đang dính CHECKPOINT — Tự ngắt hàng đợi để bảo vệ tài khoản!"
        conn.execute(
            "UPDATE account_quotas SET paused_reason=?, updated_at=? WHERE account_key=?",
            (f"CHECKPOINT trên {chk_dev['device_id']}", _now(), q["account_key"]),
        )
        return False, reason, q

    if str(q.get("paused_reason") or "").strip():
        return False, f"⏸ Hàng đợi kênh đang tạm ngắt: {q['paused_reason']}", q

    if enforce_enabled and not bool(q.get("auto_schedule_enabled", 1)):
        return False, "Kênh này đang tắt chế độ Tự đăng theo lịch (auto_schedule_enabled=0).", q

    posts_today, replies_today, latest_cmd_rep = _compute_account_usage_today_on_conn(
        conn, profile_id, plat, channel_id, device_id
    )
    q["posts_today"] = posts_today
    q["replies_today"] = replies_today

    if action_kind == "post":
        max_p = int(q.get("max_posts_day") or 0)
        if max_p <= 0 or posts_today >= max_p:
            return False, f"Đã chạm trần quota đăng bài trong ngày ({posts_today}/{max_p} bài/ngày).", q
    else:
        max_r = int(q.get("max_replies_day") or 0)
        if max_r <= 0 or replies_today >= max_r:
            return False, f"Đã chạm trần quota reply trong ngày ({replies_today}/{max_r} reply/ngày).", q
        min_gap = int(q.get("min_reply_gap_min") or 0) if enforce_reply_gap else 0
        last_rep_str = max(str(q.get("last_reply_at") or ""), latest_cmd_rep)
        if min_gap > 0 and last_rep_str:
            try:
                last_dt = dt.datetime.fromisoformat(last_rep_str)
                elapsed_sec = (dt.datetime.now() - last_dt).total_seconds()
                if 0 <= elapsed_sec < (min_gap * 60):
                    rem_sec = int(min_gap * 60 - elapsed_sec)
                    return False, f"Chưa đủ giãn cách tối thiểu {min_gap} phút giữa 2 lần reply (còn {rem_sec}s).", q
            except Exception:
                pass

    return True, "ok", q


def check_account_quota_and_health(
    profile_id: str,
    platform_name: str,
    channel_id: str = "",
    device_id: str = "",
    action_kind: str = "post",
    enforce_enabled: bool = False,
    enforce_reply_gap: bool = True,
    ignore_device_checkpoint: bool = False,
    db_path: Path = DB_PATH,
) -> tuple[bool, str, dict[str, Any]]:
    with get_db(db_path) as db:
        return check_account_quota_and_health_on_conn(
            db,
            profile_id=profile_id,
            platform_name=platform_name,
            channel_id=channel_id,
            device_id=device_id,
            action_kind=action_kind,
            enforce_enabled=enforce_enabled,
            enforce_reply_gap=enforce_reply_gap,
            ignore_device_checkpoint=ignore_device_checkpoint,
        )


def resolve_owning_device_for_channel(
    post: dict[str, Any],
    all_devs: list[dict[str, Any]],
    prof: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """
    Return (online_owning_device, checkpoint_device_if_any) for a post's channel.
    Strictly selects an online device that actually owns the channel or project+platform.
    """
    plat = str(post.get("platform") or "").lower()
    chs = prof.get("channels") or []
    ch = next((c for c in chs if c.get("id") == post.get("channel_id")), None)
    if not ch:
        plat_chs = [c for c in chs if c.get("platform") == plat and c.get("active", True)]
        if len(plat_chs) == 1:
            ch = plat_chs[0]

    prof_devs = _rank_devices_active_standby([d for d in all_devs if d.get("profile_id") == post["profile_id"]])
    ranked_all_devs = _rank_devices_active_standby(all_devs)

    # Detect if any device explicitly owning this channel or project is in checkpoint!
    explicit_did = str((ch or {}).get("device_id") or "").strip()
    if explicit_did:
        exp_dev = next((d for d in ranked_all_devs if d["device_id"] == explicit_did), None)
        if exp_dev and exp_dev.get("auth_state") == "checkpoint":
            return None, exp_dev
    chk_prof_dev = next((d for d in prof_devs if d.get("auth_state") == "checkpoint"), None)
    if chk_prof_dev:
        return None, chk_prof_dev

    # Active-Standby ranking ensures Online Primary (Mac) ALWAYS takes priority over Online Standby (Xeon);
    # Standby only triggers automatically when Primary devices are Offline!
    matched = _match_channel_to_device(ch, prof_devs) or _match_channel_to_device(ch, ranked_all_devs)
    if matched:
        if matched.get("auth_state") == "checkpoint":
            return None, matched
        if matched.get("is_online"):
            return matched, None

    # Fallback ONLY within devices bound to this project that either carry this platform or have no conflicting channels
    for d in [x for x in prof_devs if x.get("is_online")]:
        if d.get("auth_state") == "checkpoint":
            return None, d
        d_plats = {str(dc.get("platform") or "").lower() for dc in (d.get("channels") or [])}
        d_accs = {k.lower() for k, v in (d.get("accounts") or {}).items() if v}
        if plat in d_plats or plat in d_accs or str(d.get("active_platform") or "").lower() == plat or (not d_plats and not d_accs):
            return d, None

    return None, None


def claim_due_scheduled_posts(
    max_batch: int = 3,
    lookback_days: int | None = None,
    max_attempts: int = 2,
    graph_max_batch: int | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Scan posts with status='approved' whose scheduled_date + scheduled_time has arrived.
    Claims Graph API posts in a dedicated larger lane (`graph_max_batch`) so slow Chrome Extension tasks
    never starve 100-page Facebook Graph API publishing.
    """
    now_dt = dt.datetime.now()
    now_slot = now_dt.strftime("%Y-%m-%d %H:%M")
    lb_days = lookback_days if lookback_days is not None else int(os.environ.get("CONTENT_HUB_SCHEDULER_LOOKBACK_DAYS", "2"))
    min_date = (now_dt.date() - dt.timedelta(days=max(0, lb_days))).isoformat()

    all_devs = list_device_bindings(db_path=db_path)
    profs_map = {p["id"]: p for p in list_profiles(db_path=db_path)}

    claimed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    ext_claimed = 0
    graph_claimed = 0
    g_cap = graph_max_batch if graph_max_batch is not None else max_batch

    with get_db(db_path) as db:
        active_cmd_rows = db.execute(
            "SELECT payload_json FROM ext_commands WHERE action IN ('inject_post','schedule_post') AND status IN ('pending','running')"
        ).fetchall()
        inflight_pids: set[str] = set()
        for cr in active_cmd_rows:
            try:
                pld = json.loads(cr["payload_json"] or "{}")
                if pld.get("post_id"):
                    inflight_pids.add(str(pld["post_id"]))
            except Exception:
                pass

        rows = db.execute(
            """
            SELECT * FROM posts
            WHERE COALESCE(deleted_at, '') = ''
              AND status = 'approved'
              AND scheduled_date >= ?
              AND (scheduled_date || ' ' || substr(COALESCE(NULLIF(scheduled_time, ''), '09:00'), 1, 5)) <= ?
              AND COALESCE(auto_attempt_count, 0) < ?
            ORDER BY scheduled_date ASC, scheduled_time ASC, updated_at ASC
            LIMIT 60
            """,
            (min_date, now_slot, max_attempts),
        ).fetchall()

        for r in rows:
            if ext_claimed >= max_batch and graph_claimed >= g_cap:
                break
            post = _hydrate_post(r)
            pid = post["id"]
            if pid in inflight_pids:
                skipped.append({"post_id": pid, "reason": "inflight_command"})
                continue
            prof = profs_map.get(post["profile_id"])
            if not prof:
                skipped.append({"post_id": pid, "reason": "missing_profile"})
                continue

            # Check if Facebook channel has valid Meta Graph API token
            _, _, raw_chs = _get_raw_profile_channels(post["profile_id"], db_path=db_path)
            ch_raw = next((c for c in raw_chs if c.get("id") == post.get("channel_id")), None)
            tok_expired = bool(ch_raw and ch_raw.get("token_health") == "expired")
            has_fb_api = bool(
                post["platform"] == "fb"
                and ch_raw
                and not tok_expired
                and str(ch_raw.get("access_token") or "").strip()
                and _extract_fb_page_id_from_channel(ch_raw)
            )
            if has_fb_api and graph_claimed >= g_cap:
                continue
            if not has_fb_api and ext_claimed >= max_batch:
                continue

            target_dev, chk_dev = resolve_owning_device_for_channel(post, all_devs, prof)
            if chk_dev and not has_fb_api:
                err_msg = f"Ngắt hàng đợi tự động: Thiết bị {chk_dev.get('machine_label') or chk_dev['device_id']} đang dính CHECKPOINT."
                _insert_hub_notification_on_conn(
                    db,
                    category="checkpoint",
                    severity="critical",
                    title=f"🚨 Đã chặn tự đăng #{post.get('ref_code') or pid} do CHECKPOINT",
                    body=err_msg,
                    profile_id=post["profile_id"],
                    meta={"post_id": pid, "device_id": chk_dev["device_id"], "subtab": "mod_threads"},
                    dedupe_key=f"chk_block:{chk_dev['device_id']}",
                    cooldown_sec=900,
                )
                skipped.append({"post_id": pid, "reason": "checkpoint", "detail": err_msg})
                continue

            eff_dev_id = target_dev["device_id"] if target_dev else ""
            if not has_fb_api and not eff_dev_id:
                try:
                    t_part = (post.get("scheduled_time") or "09:00").strip()[:5]
                    due_dt = dt.datetime.fromisoformat(f"{post['scheduled_date']}T{t_part}:00")
                    overdue_min = int((now_dt - due_dt).total_seconds() // 60)
                except Exception:
                    overdue_min = 0
                if 10 <= overdue_min <= 1080:
                    ref_lbl = post.get("ref_code") or pid
                    ch_lbl = (ch_raw or {}).get("name") or post["platform"].upper()
                    _insert_hub_notification_on_conn(
                        db,
                        category="device_offline_due",
                        severity="warning",
                        title=f"⚠️ Trễ lịch đăng #{ref_lbl} ({overdue_min} phút) — Chrome máy Mac đang Offline",
                        body=f"Bài hẹn lúc {post.get('scheduled_time') or '09:00'} trên {ch_lbl} chưa đăng được vì Chrome gắn Extension đang đóng hoặc mất kết nối. Mở Chrome lên Server sẽ tự đăng bù ngay!",
                        profile_id=post["profile_id"],
                        meta={"post_id": pid, "ref_code": ref_lbl, "subtab": "mod_threads"},
                        dedupe_key=f"offline_due:{pid}",
                        cooldown_sec=3600,
                    )
                skipped.append({"post_id": pid, "reason": "no_online_device", "overdue_minutes": overdue_min})
                continue

            ok_quota, quota_reason, _ = check_account_quota_and_health_on_conn(
                db,
                profile_id=post["profile_id"],
                platform_name=post["platform"],
                channel_id=post.get("channel_id", ""),
                device_id="" if has_fb_api else eff_dev_id,
                action_kind="post",
                enforce_enabled=True,
                ignore_device_checkpoint=has_fb_api,
            )
            if not ok_quota:
                skipped.append({"post_id": pid, "reason": "quota_or_paused", "detail": quota_reason})
                continue

            now_iso = _now()
            db.execute(
                "UPDATE posts SET auto_attempt_count = COALESCE(auto_attempt_count, 0) + 1, last_auto_attempt_at = ?, updated_at = ? WHERE id = ?",
                (now_iso, now_iso, pid),
            )
            if has_fb_api:
                graph_claimed += 1
            else:
                ext_claimed += 1
            claimed.append({
                "post": post,
                "engine": "graph_api" if has_fb_api else "chrome_extension",
                "device_id": eff_dev_id,
                "device_label": (target_dev.get("machine_label") or eff_dev_id) if target_dev else "Meta Graph API",
            })

    return {"now_slot": now_slot, "min_date": min_date, "claimed": claimed, "skipped": skipped}


def finalize_ext_command_side_effects(cmd_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Deterministically reconcile database & notifications when an Extension command completes or times out:
    - `inject_post` with `auto_submit=True`:
      * `status == 'done'` and `result.submitted == True` -> mark post `status='posted'`, clear error, update quota, emit `auto_post_ok` notification!
      * `status in ('error', 'timeout')` or `submitted == False` -> record `auto_publish_error`, log activity, emit `auto_post_fail` notification!
    - `reply_comment` with `hot_thread_id` / `comment_id`:
      * `status == 'done'` and (`result.submitted == True` or `result.ok == True`) -> mark `threads_hot_feed` / `social_comments_inbox` `status='replied'` and touch reply quota!
    """
    with get_db(db_path) as db:
        crow = db.execute("SELECT * FROM ext_commands WHERE id=?", (cmd_id,)).fetchone()
        if not crow:
            return {}
        cmd = _hydrate_ext_cmd(crow)
        action = cmd.get("action") or ""
        payload = cmd.get("payload") if isinstance(cmd.get("payload"), dict) else {}
        result = cmd.get("result") if isinstance(cmd.get("result"), dict) else {}
        st = cmd.get("status") or ""
        now = _now()

        if action == "inject_post" and payload.get("auto_submit") and payload.get("post_id"):
            pid = str(payload["post_id"])
            prow = db.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
            if not prow:
                return {}
            post = _hydrate_post(prow)
            ref = post.get("ref_code") or pid
            plat = (post.get("platform") or "threads").upper()
            title_disp = (post.get("title") or (post.get("caption") or "")[:70] or ref).strip()
            submitted_ok = (st == "done") and bool(result.get("submitted") is True)

            if submitted_ok:
                if post["status"] == "posted" and not post.get("auto_publish_error"):
                    return {"already_finalized": True, "post_id": pid, "status": "posted"}
                notes_arr = result.get("notes") if isinstance(result.get("notes"), list) else []
                note_str = f"Đã tự đăng thành công ({', '.join(str(x) for x in notes_arr[:4]) or 'auto_submit'})"
                post_url = str(result.get("post_url") or post.get("post_url") or "").strip()
                db.execute(
                    "UPDATE posts SET status='posted', post_url=CASE WHEN ? != '' THEN ? ELSE post_url END, auto_publish_error='', next_actor='done', handoff_note=?, updated_at=? WHERE id=?",
                    (post_url, post_url, note_str[:240], now, pid),
                )
                touch_account_quota_usage_on_conn(
                    db, post["profile_id"], post["platform"], post.get("channel_id", ""), cmd.get("device_id", ""), "post"
                )
                db.execute(
                    "INSERT INTO activity_logs(user_id, actor_name, action, target_type, target_id, detail, created_at) VALUES('',?,?,?,?,?,?)",
                    ("Auto-Scheduler", "auto_publish_ok", "post", pid, f"Đăng thành công #{ref} ({plat})", now),
                )
                notif = _insert_hub_notification_on_conn(
                    db,
                    category="auto_post_ok",
                    severity="success",
                    title=f"✅ Đã tự đăng thành công #{ref} ({plat})",
                    body=f"{title_disp}",
                    profile_id=post["profile_id"],
                    link_url=post_url,
                    meta={"post_id": pid, "ref_code": ref, "platform": post["platform"], "subtab": "mod_threads"},
                    dedupe_key=f"autopost_ok:{cmd_id}",
                    cooldown_sec=300,
                )
                return {"post_id": pid, "published": True, "status": "posted", "notification": notif}
            else:
                notes_arr = result.get("notes") if isinstance(result.get("notes"), list) else []
                err_reason = (
                    str(cmd.get("error") or "").strip()
                    or str(result.get("error") or "").strip()
                    or (", ".join(str(x) for x in notes_arr) if notes_arr else "")
                    or "Extension không xác nhận được nút Đăng (submitted=False)."
                )
                db.execute(
                    "UPDATE posts SET auto_publish_error=?, updated_at=? WHERE id=?",
                    (err_reason[:300], now, pid),
                )
                db.execute(
                    "INSERT INTO activity_logs(user_id, actor_name, action, target_type, target_id, detail, created_at) VALUES('',?,?,?,?,?,?)",
                    ("Auto-Scheduler", "auto_publish_fail", "post", pid, f"Lỗi đăng #{ref} ({plat}): {err_reason[:140]}", now),
                )
                notif = _insert_hub_notification_on_conn(
                    db,
                    category="auto_post_fail",
                    severity="error",
                    title=f"❌ Lỗi tự đăng bài #{ref} ({plat})",
                    body=f"{title_disp} — {err_reason[:180]}",
                    profile_id=post["profile_id"],
                    meta={"post_id": pid, "ref_code": ref, "platform": post["platform"], "error": err_reason[:200], "subtab": "mod_threads"},
                    dedupe_key=f"autopost_err:{cmd_id}",
                    cooldown_sec=60,
                )
                return {"post_id": pid, "published": False, "error": err_reason, "notification": notif}

        if action == "reply_comment":
            rep_ok = (st == "done") and bool(result.get("submitted") is True or result.get("ok") is True)
            hid = str(payload.get("hot_thread_id") or "").strip()
            cid = str(payload.get("comment_id") or "").strip()
            ch_id_p = str(payload.get("channel_id") or "").strip()
            ch_handle_p = str(payload.get("channel_handle") or "").strip()
            if rep_ok:
                touch_account_quota_usage_on_conn(
                    db,
                    str(cmd.get("profile_id") or ""),
                    "threads",
                    ch_id_p,
                    str(cmd.get("device_id") or ""),
                    "reply",
                )
                if hid:
                    rep_txt = str(payload.get("reply_text") or "").strip()
                    db.execute(
                        """
                        UPDATE threads_hot_feed
                        SET status='replied',
                            drafted_reply=CASE WHEN ? != '' THEN ? ELSE drafted_reply END,
                            assigned_channel_id=CASE WHEN ? != '' THEN ? ELSE assigned_channel_id END,
                            assigned_handle=CASE WHEN ? != '' THEN ? ELSE assigned_handle END,
                            replied_at=?,
                            replied_by=CASE WHEN ? != '' THEN ? ELSE COALESCE(NULLIF(assigned_handle,''), channel_handle) END,
                            reply_error=''
                        WHERE id=?
                        """,
                        (rep_txt, rep_txt, ch_id_p, ch_id_p, ch_handle_p, ch_handle_p, now, ch_handle_p, ch_handle_p, hid),
                    )
                if cid:
                    rep_txt = str(payload.get("reply_text") or "").strip()
                    db.execute(
                        "UPDATE social_comments_inbox SET status='replied', final_reply=CASE WHEN ? != '' THEN ? ELSE final_reply END, replied_at=?, updated_at=? WHERE id=?",
                        (rep_txt, rep_txt, now, now, cid),
                    )
                return {"replied": True, "hot_thread_id": hid, "comment_id": cid}
            elif hid:
                err_msg = str(cmd.get("error") or result.get("error") or "Extension chưa xác nhận bấm Reply thành công.")[:240]
                db.execute(
                    "UPDATE threads_hot_feed SET status=CASE WHEN status='drip_queued' THEN 'batch_ready' ELSE status END, reply_error=? WHERE id=?",
                    (err_msg, hid),
                )
                return {"replied": False, "hot_thread_id": hid, "error": err_msg}

        if action in ("patrol_threads_round", "scrape_post_metrics") and st == "done":
            raw_metrics = result.get("post_metrics")
            entries = raw_metrics if isinstance(raw_metrics, list) else ([raw_metrics] if isinstance(raw_metrics, dict) else [])
            updated_pids = []
            for m_ent in entries:
                if not isinstance(m_ent, dict) or not m_ent.get("post_id"):
                    continue
                mpid = str(m_ent["post_id"]).strip()
                vw = max(0, int(m_ent.get("views") or 0))
                lk = max(0, int(m_ent.get("likes") or 0))
                rp = max(0, int(m_ent.get("replies") or 0))
                rt = max(0, int(m_ent.get("reposts") or 0))
                db.execute(
                    """
                    UPDATE posts
                    SET metrics_views = MAX(COALESCE(metrics_views, 0), ?),
                        metrics_likes = MAX(COALESCE(metrics_likes, 0), ?),
                        metrics_replies = MAX(COALESCE(metrics_replies, 0), ?),
                        metrics_reposts = MAX(COALESCE(metrics_reposts, 0), ?),
                        metrics_updated_at = ?
                    WHERE id = ?
                    """,
                    (vw, lk, rp, rt, now, mpid),
                )
                updated_pids.append(mpid)
            return {"patrol_done": True, "metrics_updated_posts": updated_pids}
    return {}


PATROL_DEFAULT_KEYWORDS = [
    "mụn",
    "chăm sóc da",
    "skincare",
    "phục hồi da",
    "peel da",
    "kem chống nắng",
    "thâm mụn",
    "retinol",
    "da mỏng đỏ",
    "dưỡng ẩm",
]


def update_post_engagement_metrics(
    post_id: str,
    views: int = 0,
    likes: int = 0,
    replies: int = 0,
    reposts: int = 0,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = _now()
    with get_db(db_path) as db:
        resolved = _resolve_post_id(db, post_id)
        db.execute(
            """
            UPDATE posts
            SET metrics_views = MAX(COALESCE(metrics_views, 0), ?),
                metrics_likes = MAX(COALESCE(metrics_likes, 0), ?),
                metrics_replies = MAX(COALESCE(metrics_replies, 0), ?),
                metrics_reposts = MAX(COALESCE(metrics_reposts, 0), ?),
                metrics_updated_at = ?
            WHERE id = ?
            """,
            (max(0, int(views or 0)), max(0, int(likes or 0)), max(0, int(replies or 0)), max(0, int(reposts or 0)), now, resolved),
        )
        row = db.execute("SELECT * FROM posts WHERE id=?", (resolved,)).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy bài viết '{post_id}'")
    return _hydrate_post(row)


def plan_due_threads_patrol_jobs(
    force: bool = False,
    target_profile_id: str = "",
    target_device_id: str = "",
    interval_minutes: int | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Proactive Server Auto-Patrol Loop (solves passive tab staleness!):
    Every ~30 min during active hours (07:30-23:30, or immediately when `force=True`),
    dispatches a quiet background-tab `patrol_threads_round` job to online Threads Chrome profiles to:
      1. Check `/activity` for new customer comments/replies on our own posts.
      2. Search 2 rotating niche keywords for fresh `<3h` Hot Threads (which then auto-curate into a 3-4 reply batch!).
      3. Re-visit up to 2 recent `status='posted'` Threads URLs (e.g. `#KH-007`) to measure real Views / Likes / Replies!
    """
    now_dt = dt.datetime.now()
    now_iso = now_dt.isoformat(timespec="seconds")
    eff_interval = max(5, int(interval_minutes or os.environ.get("CONTENT_HUB_PATROL_INTERVAL_MIN", "30")))

    # Quiet night window unless manually forced
    hm = now_dt.strftime("%H:%M")
    if not force and not ("07:30" <= hm <= "23:30"):
        return {"ok": True, "queued": [], "count": 0, "skipped_reason": "quiet_hours"}

    devs = list_device_bindings(db_path=db_path)
    online_devs = _rank_devices_active_standby([
        d for d in devs
        if (d.get("is_online") or d.get("online")) and d.get("auth_state") != "checkpoint"
        and (not target_device_id or d["device_id"] == target_device_id.strip())
    ])
    if not online_devs:
        return {"ok": True, "queued": [], "count": 0, "skipped_reason": "no_online_devices"}

    profs = {p["id"]: p for p in list_profiles(db_path=db_path)}
    queued_jobs: list[dict[str, Any]] = []
    patrolled_projects: set[str] = set()

    with get_db(db_path) as db:
        busy_devs = {
            str(r["device_id"])
            for r in db.execute(
                "SELECT DISTINCT device_id FROM ext_commands WHERE status IN ('pending','running') AND COALESCE(device_id,'') != ''"
            ).fetchall()
        }
        resolved_target_pid = _resolve_profile_id(db, target_profile_id.strip()) if (target_profile_id or "").strip() else ""

        for dev in online_devs:
            did = dev["device_id"]
            if not force and did in busy_devs:
                continue

            # Determine which project & Threads channels belong to this Chrome profile
            dev_pid = str(dev.get("profile_id") or "")
            dev_chs = dev.get("channels") if isinstance(dev.get("channels"), list) else []
            has_threads = any(c.get("platform") == "threads" for c in dev_chs) or dev.get("active_platform") == "threads"
            matched_prof = profs.get(dev_pid)
            if not matched_prof:
                for pr in profs.values():
                    if any(c.get("platform") == "threads" and (c.get("device_id") == did or has_threads) for c in (pr.get("channels") or [])):
                        matched_prof = pr
                        break
            if not matched_prof:
                continue
            if resolved_target_pid and matched_prof["id"] != resolved_target_pid:
                continue
            # Active-Standby deduplication: NEVER let Standby Xeon Chrome double-patrol if Primary Mac already patrolled or took this project!
            if matched_prof["id"] in patrolled_projects:
                continue

            # Check latest patrol across ANY device of this project so Mac->Xeon failover preserves the 30-min cadence!
            if not force:
                recent_patrol_rows = db.execute(
                    "SELECT last_patrol_at FROM profile_bindings WHERE (device_id=? OR profile_id=?) AND COALESCE(last_patrol_at,'') != '' ORDER BY last_patrol_at DESC LIMIT 1",
                    (did, matched_prof["id"]),
                ).fetchall()
                last_patrol = str((recent_patrol_rows[0]["last_patrol_at"] if recent_patrol_rows else "") or "")
                if last_patrol:
                    try:
                        elapsed_min = (now_dt - dt.datetime.fromisoformat(last_patrol)).total_seconds() / 60.0
                        if elapsed_min < eff_interval:
                            patrolled_projects.add(matched_prof["id"])
                            continue
                    except Exception:
                        pass

            th_channels = [c for c in (matched_prof.get("channels") or []) if c.get("platform") == "threads" and c.get("active") is not False]
            if not th_channels and not has_threads:
                continue

            # Pick 2 rotating niche keywords for this patrol round
            raw_rk = [k.strip() for k in str(matched_prof.get("routing_keywords") or "").replace(";", ",").split(",") if len(k.strip()) >= 3]
            kw_pool = list(dict.fromkeys([*raw_rk, *PATROL_DEFAULT_KEYWORDS]))
            rot_seed = int(now_dt.timestamp() // 600) % max(1, len(kw_pool))
            chosen_kws = [kw_pool[(rot_seed + offset) % len(kw_pool)] for offset in range(min(2, len(kw_pool)))]

            # Find up to 2 recent posted Threads posts (last 72h) needing fresh View/Like/Reply metrics!
            cutoff_72h = (now_dt - dt.timedelta(hours=72)).date().isoformat()
            stale_metrics_cutoff = (now_dt - dt.timedelta(minutes=0 if force else 90)).isoformat(timespec="seconds")
            post_rows = db.execute(
                """
                SELECT id, ref_code, post_url, channel_id, metrics_updated_at
                FROM posts
                WHERE COALESCE(deleted_at, '') = ''
                  AND profile_id = ?
                  AND platform = 'threads'
                  AND status = 'posted'
                  AND COALESCE(post_url, '') LIKE 'http%'
                  AND scheduled_date >= ?
                  AND (COALESCE(metrics_updated_at, '') = '' OR metrics_updated_at <= ?)
                ORDER BY COALESCE(metrics_updated_at, '') ASC, updated_at DESC
                LIMIT 2
                """,
                (matched_prof["id"], cutoff_72h, stale_metrics_cutoff),
            ).fetchall()
            track_posts = [
                {"post_id": r["id"], "ref_code": r["ref_code"], "post_url": r["post_url"]}
                for r in post_rows
            ]

            db.execute("UPDATE profile_bindings SET last_patrol_at=? WHERE device_id=?", (now_iso, did))
            patrolled_projects.add(matched_prof["id"])
            queued_jobs.append({
                "device_id": did,
                "device_role": dev.get("device_role", "primary"),
                "profile_id": matched_prof["id"],
                "channel_id": th_channels[0]["id"] if th_channels else "",
                "keywords": chosen_kws,
                "track_posts": track_posts,
            })

    dispatched = []
    for job in queued_jobs:
        cmd = enqueue_ext_command(
            action="patrol_threads_round",
            payload={
                "profile_id": job["profile_id"],
                "channel_id": job["channel_id"],
                "check_activity": True,
                "keywords": job["keywords"],
                "track_posts": job["track_posts"],
                "limit": 16,
            },
            device_id=job["device_id"],
            profile_id=job["profile_id"],
            created_by="auto_patrol",
            db_path=db_path,
        )
        dispatched.append({**job, "command_id": cmd["id"]})

    return {"ok": True, "queued": dispatched, "count": len(dispatched)}


# ---------------------------------------------------------------------------
# Phase 2 Threads Operations:
#   - Project -> Per-Account (@handle) Switcher + Aggregate View
#   - Tab 1: Daily Wall Post Schedule (3 slots/day + Tier-2 media + Own-post Comments)
#   - Tab 2: Curated 3-4 Thread Reply Batch (AI Auto-Draft + Batch Notification)
#            + Spaced Drip Queue (3-5 min/reply) + Per-Account Reply History
# ---------------------------------------------------------------------------

SKINCARE_NICHE_KEYWORDS: tuple[str, ...] = (
    "mụn", "mụn ẩn", "mụn viêm", "mụn lưng", "mụn đầu đen", "nấm men", "viêm nang lông",
    "da dầu", "da khô", "da nhạy cảm", "da hỗn hợp", "nền da", "chăm da", "chăm sóc da",
    "skincare", "dưỡng da", "dưỡng ẩm", "phục hồi", "kích ứng", "đỏ rát", "bong tróc",
    "peel", "retinol", "tretinoin", "adapalene", "bha", "aha", "azelaic", "niacinamide",
    "vitamin c", "b5", "ceramide", "ha", "serum", "kem dưỡng", "kem chống nắng", "kcn",
    "sữa rửa mặt", "srm", "tẩy trang", "toner", "sữa tắm", "thâm", "thâm đỏ", "thâm đen",
    "sạm", "nám", "tàn nhang", "lỗ chân lông", "sẹo", "lão hóa", "trắng da", "sáng da",
    "dược mỹ phẩm", "da liễu", "soi da", "spa", "liệu trình", "nặn mụn", "lấy nhân mụn",
)


def is_follow_bio_garbage(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if re.search(r"\bFollow\b[\s\S]{0,160}\b[\d.,]+[KMBkmb]?\s*followers\b", t, flags=re.IGNORECASE):
        return True
    if re.search(r"^[A-Z0-9_.\s-]{2,45}\s+Follow\s+", t) and "?" not in t:
        return True
    if re.search(r"\b(Presets\s*\||Join the Design|We sell antiques)\b", t, flags=re.IGNORECASE):
        return True
    return False


def clean_scraped_thread_text_and_age(content: str, time_label: str = "") -> tuple[str, str, int]:
    txt = re.sub(r"\s+", " ", (content or "")).strip()
    t_lbl = (time_label or "").strip()

    # Rescue leading topic/time prefix like "Viral Thread 37m Mng ơi..." or "Skincare 11/26/26 Mn ơi..." or "Viral Reels ..."
    m_lead_rel = re.match(
        r"^(?:[A-ZÀ-Ỹ][\wÀ-ỹ&/-]*(?:\s+[A-ZÀ-Ỹa-zà-ỹ&/-]+){0,2}\s+)?(\d+\s*(?:s|m|h|d|w|giờ|phút|ngày))\s+(.+)$",
        txt,
    )
    if m_lead_rel and len(m_lead_rel.group(2)) >= 12:
        if not t_lbl:
            t_lbl = m_lead_rel.group(1).strip()
        txt = m_lead_rel.group(2).strip()
    else:
        m_lead_date = re.match(
            r"^(?:[A-ZÀ-Ỹ][\wÀ-ỹ&/-]*(?:\s+[A-ZÀ-Ỹa-zà-ỹ&/-]+){0,2}\s+)?(\d{1,2}/\d{1,2}/\d{2,4})\s+(.+)$",
            txt,
        )
        if m_lead_date and len(m_lead_date.group(2)) >= 12:
            if not t_lbl:
                t_lbl = m_lead_date.group(1).strip()
            txt = m_lead_date.group(2).strip()
        else:
            txt = re.sub(r"^(?:Viral\s+Reels|Viral\s+Thread|Suggested\s+for\s+you)\s+", "", txt, flags=re.IGNORECASE).strip()

    age_min = parse_thread_age_minutes(t_lbl)
    return txt, t_lbl, age_min


def get_gemini_ai_config(db_path: Path = DB_PATH) -> dict[str, Any]:
    env_gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    env_ds_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    env_oa_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    saved: dict[str, Any] = {}
    with get_db(db_path) as db:
        row = db.execute("SELECT value FROM settings WHERE key='gemini_ai_config'").fetchone()
        if row and row["value"]:
            try:
                saved = json.loads(row["value"])
            except Exception:
                saved = {}
    key = str(saved.get("api_key") or env_gemini_key or "").strip()
    model = str(saved.get("model") or os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    ds_key = str(saved.get("deepseek_api_key") or env_ds_key or "").strip()
    ds_base = str(saved.get("deepseek_base_url") or os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip().rstrip("/")
    ds_model = str(saved.get("deepseek_model") or os.environ.get("DEEPSEEK_MODEL") or "deepseek-chat").strip()
    oa_key = str(saved.get("openai_api_key") or env_oa_key or "").strip()
    oa_base = str(saved.get("openai_base_url") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/")
    oa_model = str(saved.get("openai_model") or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip()

    active_provider = "none"
    active_model = ""
    if ds_key:
        active_provider = "deepseek"
        active_model = ds_model
    elif key:
        active_provider = "gemini"
        active_model = model
    elif oa_key:
        active_provider = "openai"
        active_model = oa_model

    any_key = ds_key or key or oa_key
    return {
        "has_key": bool(any_key),
        "provider": active_provider,
        "active_model": active_model,
        "key_preview": f"{any_key[:6]}...{any_key[-4:]}" if len(any_key) > 12 else ("***" if any_key else ""),
        "model": model,
        "deepseek_model": ds_model,
        "deepseek_base_url": ds_base,
        "_raw_key": key,
        "_deepseek_key": ds_key,
        "_openai_key": oa_key,
        "_openai_base": oa_base,
        "_openai_model": oa_model,
    }


def save_gemini_ai_config(
    api_key: str | None = None,
    model: str = "gemini-2.5-flash",
    deepseek_api_key: str | None = None,
    deepseek_base_url: str | None = None,
    deepseek_model: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    cur = get_gemini_ai_config(db_path=db_path)
    next_key = cur["_raw_key"] if api_key is None else str(api_key).strip()
    next_ds_key = cur.get("_deepseek_key", "") if deepseek_api_key is None else str(deepseek_api_key).strip()
    # Auto-detect if admin pasted an sk-... DeepSeek key into the single API key prompt
    if api_key is not None and next_key.startswith("sk-") and deepseek_api_key is None:
        next_ds_key = next_key
        next_key = cur["_raw_key"]
    next_model = (model or cur["model"] or "gemini-2.5-flash").strip()
    next_ds_base = (deepseek_base_url or cur.get("deepseek_base_url") or "https://api.deepseek.com").strip().rstrip("/")
    next_ds_model = (deepseek_model or cur.get("deepseek_model") or "deepseek-chat").strip()
    payload = {
        "api_key": next_key,
        "model": next_model,
        "deepseek_api_key": next_ds_key,
        "deepseek_base_url": next_ds_base,
        "deepseek_model": next_ds_model,
        "updated_at": _now(),
    }
    with get_db(db_path) as db:
        db.execute(
            "INSERT INTO settings(key, value) VALUES('gemini_ai_config', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(payload, ensure_ascii=False),),
        )
    res = get_gemini_ai_config(db_path=db_path)
    for k in list(res.keys()):
        if k.startswith("_"):
            res.pop(k, None)
    return res


def call_hub_llm(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.35,
    max_tokens: int = 1600,
    json_mode: bool = False,
    db_path: Path = DB_PATH,
) -> tuple[str, str]:
    """
    Unified real LLM caller for Content Hub (DeepSeek -> Gemini -> OpenAI-compatible).
    Returns `(response_text, "provider:model")`, or raises RuntimeError if no LLM works.
    """
    cfg = get_gemini_ai_config(db_path=db_path)
    last_err = "Chưa cấu hình khóa AI (DeepSeek / Gemini / OpenAI)."

    # 1. DeepSeek (OpenAI-compatible API)
    ds_key = cfg.get("_deepseek_key") or ""
    if ds_key:
        ds_base = cfg.get("deepseek_base_url") or "https://api.deepseek.com"
        ds_model = cfg.get("deepseek_model") or "deepseek-chat"
        endpoint = f"{ds_base}/chat/completions" if ds_base.endswith("/v1") else f"{ds_base}/v1/chat/completions"
        body: dict[str, Any] = {
            "model": ds_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {ds_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                out = json.loads(resp.read().decode("utf-8", errors="replace"))
                txt = str(((out.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                if txt:
                    return txt, f"deepseek:{ds_model}"
        except Exception as exc:
            last_err = f"DeepSeek lỗi: {exc}"

    # 2. Google Gemini API
    gm_key = cfg.get("_raw_key") or ""
    if gm_key:
        gm_model = cfg.get("model") or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(gm_model)}:generateContent?key={urllib.parse.quote(gm_key)}"
        gen_cfg: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        req_body = {
            "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]}],
            "generationConfig": gen_cfg,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(req_body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                out = json.loads(resp.read().decode("utf-8", errors="replace"))
                cands = out.get("candidates") or []
                if cands:
                    parts = ((cands[0].get("content") or {}).get("parts")) or []
                    txt = "".join(str(p.get("text") or "") for p in parts).strip()
                    if txt:
                        return txt, f"gemini:{gm_model}"
        except Exception as exc:
            last_err = f"Gemini lỗi: {exc}"

    # 3. OpenAI-compatible fallback
    oa_key = cfg.get("_openai_key") or ""
    if oa_key and not oa_key.endswith("..."):
        oa_base = cfg.get("_openai_base") or "https://api.openai.com/v1"
        oa_model = cfg.get("_openai_model") or "gpt-4o-mini"
        endpoint = f"{oa_base}/chat/completions" if oa_base.endswith("/v1") else f"{oa_base}/v1/chat/completions"
        body_oa: dict[str, Any] = {
            "model": oa_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body_oa["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body_oa, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {oa_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                out = json.loads(resp.read().decode("utf-8", errors="replace"))
                txt = str(((out.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                if txt:
                    return txt, f"openai:{oa_model}"
        except Exception as exc:
            last_err = f"OpenAI lỗi: {exc}"

    raise RuntimeError(last_err)


def _extract_project_niche_keywords(prof: dict[str, Any]) -> list[str]:
    kws: list[str] = []
    for raw_part in str(prof.get("routing_keywords") or "").split(","):
        k = raw_part.strip().lower()
        if len(k) >= 2 and k not in kws:
            kws.append(k)
    hay = f"{prof.get('name','')} {prof.get('brand_voice','')} {prof.get('eagle_tag','')}".lower()
    if any(w in hay for w in ("skincare", "spa", "da", "derma", "nhà thuốc", "dược", "khải hoàn", "mụn")):
        for sk in SKINCARE_NICHE_KEYWORDS:
            if sk not in kws:
                kws.append(sk)
    return kws


def score_thread_niche_relevance(content: str, keyword_matched: str, prof: dict[str, Any]) -> tuple[int, list[str]]:
    low = f" {(content or '').lower()} "
    kw_low = (keyword_matched or "").strip().lower()
    niche_kws = _extract_project_niche_keywords(prof)
    hits: list[str] = []
    for k in niche_kws:
        if len(k) <= 3:
            if re.search(rf"\b{re.escape(k)}\b", low):
                hits.append(k)
        elif k in low:
            hits.append(k)
    if kw_low and kw_low in niche_kws and kw_low not in hits:
        hits.insert(0, kw_low)

    if not hits and niche_kws:
        return 0, []

    is_question = ("?" in content) or bool(
        re.search(r"\b(hỏi|tư vấn|cứu|giúp|loại nào|sản phẩm nào|spham|cách nào|sao để|không ạ|ko ạ|kh ạ|rcm)\b", low)
    )
    score = len(hits) * 25 + (35 if is_question else 0)
    return score, hits[:4]


def _contextual_Vietnamese_reply_fallback(content: str, persona: str, channel_name: str) -> str:
    low = (content or "").lower()
    tone_prefix = ""
    if persona and any(w in persona.lower() for w in ("dược sĩ", "bác sĩ", "y khoa", "nhà thuốc")):
        tone_prefix = "Góc nhìn Dược sĩ thì "
    elif "nhathuoc" in (channel_name or "").lower():
        tone_prefix = "Theo kinh nghiệm soi da tại quầy Dược sĩ thì "

    if any(k in low for k in ("nấm men", "malassezia")):
        return (
            f"{tone_prefix}mụn nấm men thường lên đều tăm tắp ở trán/quai hàm và rất ngứa khi đổ mồ hôi, khác mụn ẩn cổ điển ở chỗ dùng BHA/kháng sinh thường không xẹp. "
            "Bạn ưu tiên tối giản dầu dưỡng nặng (ester/oil), giữ da thoáng sạch và chấm nhóm kháng nấm đúng phác đồ vài hôm là dịu rõ nha!"
        )
    if any(k in low for k in ("mụn lưng", "viêm nang lông", "sữa tắm")):
        return (
            f"{tone_prefix}mụn lưng dai dẳng thường do bít tắc cổ nang lông cộng với mồ hôi và cặn dầu xả tóc trôi xuống lưng. "
            "Khi tắm bạn xả sạch tóc trước rồi mới dùng sữa tắm có Salicylic Acid 2% (lưu trên da tầm 60 giây rồi xả) + mặc áo cotton thoáng là lưng mịn đi nhanh lắm!"
        )
    if any(k in low for k in ("mờ thâm", "sáng da")) and any(k in low for k in ("mụn ẩn", "lên mụn")):
        return (
            f"{tone_prefix}nền da dễ lên mụn ẩn khi muốn mờ thâm sáng da thì đừng vội vào Vitamin C nồng độ cao hay kem đặc dễ bí. "
            "Bạn đi cặp Niacinamide 5% kết hợp Azelaic Acid dẫn xuất nhẹ trên nền gel thoáng — vừa gom cồi êm vừa nhả thâm đỏ mà không sợ bít lỗ chân lông nha!"
        )
    if any(k in low for k in ("đỏ rát", "kích ứng", "bong", "retinol", "peel", "mẩn đỏ")):
        return (
            f"{tone_prefix}khi nền da đang mẩn đỏ/kích ứng thì việc đầu tiên là ngưng toàn bộ acid/treatment 3–5 ngày để khép lại hàng rào lipid đã. "
            "Giai đoạn này chỉ rửa mặt dịu nhẹ + vỗ B5/Ceramide thuần và chống nắng vật lý là da êm lại nhanh nhất, đừng đắp thêm nhiều lớp dễ quá tải nha!"
        )
    if any(k in low for k in ("mụn ẩn", "cục đáng ghét", "mụn viêm", "lên mụn", "nặn mụn")):
        return (
            f"{tone_prefix}mụn ẩn/mụn sưng mà càng đè cạy hoặc đổi 3–4 loại hoạt chất cùng lúc thì nền da càng viêm sâu và để thâm lâu. "
            "Mấu chốt là làm sạch kép thật kỹ buổi tối, cấp ẩm mỏng nhẹ không chứa dầu nặng và mở cổ nang lông từ từ 2–3 tối/tuần là nhân tự gom khô gọn nha!"
        )
    if any(k in low for k in ("chống nắng", "kcn", "dầu", "lỗ chân lông")):
        return (
            f"{tone_prefix}da dầu lỗ chân lông thoáng hay bí quyết định 70% ở kết cấu kem chống nắng và bước nhũ hóa cuối ngày. "
            "Bạn ưu tiên dòng finish ráo mịn kiềm dầu vừa phải và tẩy trang kỹ vùng cánh mũi/quai hàm mỗi tối là nền da đỡ sần hẳn luôn!"
        )
    return (
        f"{tone_prefix}chăm da bền nhất vẫn là hiểu đúng tình trạng hàng rào bảo vệ da hiện tại trước khi nhồi thêm hoạt chất mạnh. "
        "Nền da bạn đang thiên dầu hay nhạy cảm dễ đỏ để mình gợi ý hướng tối giản hợp nhất cho đỡ tốn kém nè?"
    )


def draft_ai_reply_for_hot_thread(
    hot_item: dict[str, Any],
    prof: dict[str, Any],
    channel: dict[str, Any] | None = None,
    db_path: Path = DB_PATH,
) -> tuple[str, str]:
    """
    Generate a natural, high-value, non-spammy Vietnamese comment for a Hot Thread:
    - Uses Google Gemini API (`gemini-2.5-flash`) + Channel Persona + Threads SKILL.md if `GEMINI_API_KEY` is configured.
    - Seamlessly falls back to the Contextual Vietnamese Domain Drafter so batches NEVER have empty drafts!
    """
    content = str(hot_item.get("content") or "").strip()
    ch_name = str((channel or {}).get("name") or hot_item.get("assigned_handle") or hot_item.get("channel_handle") or "@threads").strip()
    persona = str((channel or {}).get("persona") or "").strip()
    brand_voice = str(prof.get("brand_voice") or "").strip()

    ai_cfg = get_gemini_ai_config(db_path=db_path)
    if ai_cfg.get("has_key") and content:
        skills = list_platform_skills(platform_name="threads", db_path=db_path)
        skill_guide = ""
        if skills:
            s0 = skills[0]
            skill_guide = f"{s0.get('core_guide','')[:900]}\n{s0.get('daily_learnings','')[:500]}".strip()

        sys_p = "Bạn là chuyên gia nội dung thực chiến trên Threads Việt Nam. Chỉ trả về đúng 1 bình luận tiếng Việt tự nhiên, không ngoặc kép, không lời dẫn."
        user_p = (
            f"- Dự án: {prof.get('name', '')}\n"
            f"- Tài khoản đi comment: {ch_name}\n"
            f"- Vai diễn (Persona) riêng của tài khoản: {persona or brand_voice or 'Dược sĩ / Chuyên gia chăm sóc da gần gũi, chia sẻ thật tâm'}\n"
            f"{f'- Quy tắc Skill Threads:{chr(10)}{skill_guide}{chr(10)}' if skill_guide else ''}"
            "YÊU CẦU BẮT BUỘC:\n"
            "1. Viết ĐÚNG 1 câu trả lời/bình luận tiếng Việt tự nhiên (2-3 câu ngắn, dưới 320 ký tự) phản hồi thẳng vào vấn đề trong bài Threads gốc dưới đây.\n"
            "2. Chia sẻ giá trị chuyên môn thật sự giúp chủ bài viết, giọng đời thường như người thật lướt Threads, TUYỆT ĐỐI KHÔNG chèn link, KHÔNG hashtag, KHÔNG chèo kéo lộ liễu kiểu 'inbox shop ngay'.\n\n"
            f"BÀI THREADS GỐC ({hot_item.get('author_handle','')}): {content}"
        )
        try:
            txt, model_tag = call_hub_llm(sys_p, user_p, temperature=0.6, max_tokens=280, json_mode=False, db_path=db_path)
            txt = txt.strip().strip('"').strip("'")
            if len(txt) >= 20:
                return txt[:460], model_tag
        except Exception:
            pass

    return _contextual_Vietnamese_reply_fallback(content, persona, ch_name), "contextual_smart"


_PLATFORM_ALGORITHM_RULES: dict[str, str] = {
    "fb": (
        "FACEBOOK FANPAGE & REELS (Meta Graph API 2026):\n"
        "- Thuật toán thưởng: Hook 3 giây đầu của Reels, thời lượng xem trung bình (giây), lượt xem lại (Replay), lượt bấm 'Xem thêm' đọc tiếp caption dài / mở album đa ảnh, và bình luận thảo luận 2 chiều.\n"
        "- Cấm kỵ: TUYỆT ĐỐI KHÔNG chèn URL/link ngoài trong thân bài chính (bóp reach nặng) — luôn đẩy link/đặt lịch/ưu đãi xuống First Comment.\n"
        "- Phân hóa rõ thực lực Organic Content vs lưu lượng chạy Paid Ads; tận dụng Reels để ăn đề xuất Non-followers rồi chốt bằng Case Study / Dược sĩ tư vấn 1:1 qua Inbox."
    ),
    "threads": (
        "THREADS (@account chuỗi thảo luận & cấy reply):\n"
        "- Thuật toán thưởng: Tốc độ và chiều sâu chuỗi đối đáp (reply-to-reply), góc nhìn chuyên môn phản biện / tư duy ngược (contrarian hook), câu hỏi mở kích thích tranh luận và chuỗi bài 2-4 tầng (<500 ký tự/tầng).\n"
        "- Chiến thuật đôi: (1) Đăng Wall ngắn gọn, đời thường như người thật chia sẻ kinh nghiệm; (2) Đi cấy bình luận chuyên môn có giá trị cao vào các Hot Threads cùng ngách đang viral để hút profile visits.\n"
        "- Cấm kỵ: Văn phong quảng cáo fanpage cứng nhắc, spam hashtag, chèo kéo 'inbox shop ngay' hoặc rải link thô."
    ),
    "tiktok": (
        "TIKTOK SHORT VIDEO:\n"
        "- Thuật toán thưởng: Tỷ lệ giữ chân qua 2-3 giây đầu (Visual + Text Hook trên màn hình + câu nói đầu tiên), tỷ lệ xem hết clip (Completion Rate), Replays, Saves (Lưu lại) và Search SEO trong caption/phụ đề.\n"
        "- Cấu trúc kịch bản: 0-3s nêu thẳng nỗi đau/sai lầm gây sốc -> 3-20s giải thích cơ chế ngắn gọn dễ hiểu + bằng chứng trực quan -> 5s cuối CTA lưu clip hoặc bình luận tình trạng da."
    ),
    "ig": (
        "INSTAGRAM REELS & CAROUSEL:\n"
        "- Thuật toán thưởng: Lượt Lưu (Saves) trên Carousel giáo dục (5-8 trang tỷ lệ 4:5) và lượt Chia sẻ qua DM (Shares) trên Reels thẩm mỹ sạch đẹp."
    ),
}


def _hub_vn_now_iso() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).isoformat(timespec="seconds")


def _parse_json_safe(raw: Any, default: Any) -> Any:
    if isinstance(raw, type(default)):
        return raw
    if not raw:
        return default
    try:
        val = json.loads(str(raw))
        return val if isinstance(val, type(default)) else default
    except Exception:
        return default


def _build_hub_channel_index(db_path: Path = DB_PATH) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    profs = list_profiles(db_path=db_path)
    by_channel: dict[str, dict[str, Any]] = {}
    by_page: dict[str, dict[str, Any]] = {}
    for prof in profs:
        pid = str(prof.get("id") or "").strip()
        pname = str(prof.get("name") or pid).strip()
        for ch in (prof.get("channels") or []):
            cid = str(ch.get("id") or "").strip()
            page_id = str(ch.get("page_id") or "").strip()
            entry = {
                "profile_id": pid,
                "profile_name": pname,
                "channel_id": cid,
                "channel_name": str(ch.get("name") or cid).strip(),
                "platform": str(ch.get("platform") or "").strip().lower(),
                "page_id": page_id,
                "url": str(ch.get("url") or "").strip(),
                "active": bool(ch.get("active", True)),
            }
            if cid:
                by_channel[cid] = entry
            if page_id:
                by_page[page_id] = entry
    return profs, by_channel, by_page


def _resolve_cockpit_base_urls(db_path: Path = DB_PATH) -> list[str]:
    candidates: list[str] = []
    for env_key in ("KH_ADS_COCKPIT_URL", "ADS_COCKPIT_URL"):
        val = (os.environ.get(env_key) or "").strip().rstrip("/")
        if val:
            candidates.append(val)
    try:
        with get_db(db_path) as db:
            row = db.execute("SELECT value FROM remote_kv_config WHERE key='ads_fb_board'").fetchone()
            if row and row["value"]:
                cfg = _parse_json_safe(row["value"], {})
                turl = str(cfg.get("tool_url") or "").strip().rstrip("/")
                if turl and "adsfacebook.kh" not in turl.lower():
                    candidates.append(turl)
    except Exception:
        pass
    for fallback in ("http://host.docker.internal:8897", "http://192.168.1.140:8897", "http://127.0.0.1:8897"):
        candidates.append(fallback)
    deduped: list[str] = []
    for item in candidates:
        if item and item not in deduped:
            deduped.append(item)
    return deduped


def _get_hub_mcp_bearer_token(db_path: Path = DB_PATH) -> str:
    env_tok = (os.environ.get("CONTENT_HUB_API_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    try:
        if hasattr(auth, "get_mcp_token"):
            tok = auth.get_mcp_token(db_path)
            if tok:
                return str(tok).strip()
    except Exception:
        pass
    try:
        with get_db(db_path) as db:
            row = db.execute("SELECT value FROM settings WHERE key='mcp_api_token'").fetchone()
            if row and row["value"]:
                return str(row["value"]).strip()
    except Exception:
        pass
    return ""


def record_ads_feedback_event(payload: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Persist structured Ads/Inbox learning feedback from Ads Cockpit with strict project/page/channel scope."""
    data = dict(payload or {})
    project_id = str(data.get("project_id") or "").strip()
    page_id = str(data.get("page_id") or "").strip()
    channel_id = str(data.get("channel_id") or data.get("hub_channel_id") or "").strip()
    profile_id = str(data.get("profile_id") or "").strip()
    source = str(data.get("source") or "ads_cockpit").strip() or "ads_cockpit"

    _, by_channel, by_page = _build_hub_channel_index(db_path=db_path)
    if not profile_id:
        if channel_id and channel_id in by_channel:
            profile_id = by_channel[channel_id]["profile_id"]
        elif page_id and page_id in by_page:
            profile_id = by_page[page_id]["profile_id"]
            if not channel_id:
                channel_id = by_page[page_id]["channel_id"]

    ev_id = "afb_" + uuid.uuid4().hex[:12]
    now_iso = _hub_vn_now_iso()
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ads_feedback_events
            (id, profile_id, project_id, page_id, channel_id, source, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ev_id,
                profile_id,
                project_id,
                page_id,
                channel_id,
                source,
                json.dumps(data, ensure_ascii=False),
                now_iso,
            ),
        )
    return {
        "ok": True,
        "id": ev_id,
        "profile_id": profile_id,
        "project_id": project_id,
        "page_id": page_id,
        "channel_id": channel_id,
        "created_at": now_iso,
    }


def list_ads_feedback_events(
    project_id: str = "",
    page_id: str = "",
    channel_id: str = "",
    profile_id: str = "",
    limit: int = 25,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    args: list[Any] = []
    if project_id:
        clauses.append("project_id=?")
        args.append(project_id.strip())
    if page_id:
        clauses.append("page_id=?")
        args.append(page_id.strip())
    if channel_id:
        clauses.append("channel_id=?")
        args.append(channel_id.strip())
    if profile_id and profile_id != "all":
        clauses.append("profile_id=?")
        args.append(profile_id.strip())
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    lim = max(1, min(int(limit or 25), 200))
    with get_db(db_path) as db:
        rows = db.execute(
            f"SELECT * FROM ads_feedback_events {where_sql} ORDER BY created_at DESC LIMIT ?",
            [*args, lim],
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "profile_id": r["profile_id"],
                "project_id": r["project_id"],
                "page_id": r["page_id"],
                "channel_id": r["channel_id"],
                "source": r["source"],
                "payload": _parse_json_safe(r["payload_json"], {}),
                "created_at": r["created_at"],
            }
        )
    return out


def upsert_ads_intelligence_snapshot(packet: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Store merged Ads Cockpit project packets into Hub SQLite keyed cleanly by project_id."""
    data = dict(packet or {})
    projects = data.get("projects")
    if not isinstance(projects, list):
        projects = [data] if data.get("project_id") else []
    routing_map = data.get("routing_map") if isinstance(data.get("routing_map"), dict) else {}

    _, by_channel, by_page = _build_hub_channel_index(db_path=db_path)
    now_iso = _hub_vn_now_iso()
    saved_ids: list[str] = []

    with get_db(db_path) as db:
        for proj in projects:
            if not isinstance(proj, dict):
                continue
            pid = str(proj.get("project_id") or "").strip()
            if not pid:
                continue
            page_ids = [str(x).strip() for x in (proj.get("page_ids") or []) if str(x).strip()]
            hub_chs = [
                str(c.get("id") if isinstance(c, dict) else c or "").strip()
                for c in (proj.get("hub_channels") or [])
                if str(c.get("id") if isinstance(c, dict) else c or "").strip()
            ]
            prof_id = str(proj.get("profile_id") or data.get("profile_id") or "").strip()
            if not prof_id:
                for cid in hub_chs:
                    if cid in by_channel:
                        prof_id = by_channel[cid]["profile_id"]
                        break
            if not prof_id:
                for pg in page_ids:
                    if pg in by_page:
                        prof_id = by_page[pg]["profile_id"]
                        break
            proj_routing = {
                "page_ids": page_ids,
                "channel_ids": hub_chs,
                "global_routing_map": routing_map,
            }
            db.execute(
                """
                INSERT INTO ads_intelligence_snapshots
                (project_id, project_name, profile_id, page_ids_json, channel_ids_json, routing_json, payload_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    project_name=excluded.project_name,
                    profile_id=excluded.profile_id,
                    page_ids_json=excluded.page_ids_json,
                    channel_ids_json=excluded.channel_ids_json,
                    routing_json=excluded.routing_json,
                    payload_json=excluded.payload_json,
                    synced_at=excluded.synced_at
                """,
                (
                    pid,
                    str(proj.get("project_name") or pid).strip(),
                    prof_id,
                    json.dumps(page_ids, ensure_ascii=False),
                    json.dumps(hub_chs, ensure_ascii=False),
                    json.dumps(proj_routing, ensure_ascii=False),
                    json.dumps(proj, ensure_ascii=False),
                    now_iso,
                ),
            )
            saved_ids.append(pid)
    return {"ok": True, "upserted": len(saved_ids), "project_ids": saved_ids, "synced_at": now_iso}


def list_ads_intelligence_snapshots(
    profile_id: str = "",
    project_id: str = "",
    page_id: str = "",
    channel_id: str = "",
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    with get_db(db_path) as db:
        rows = db.execute("SELECT * FROM ads_intelligence_snapshots ORDER BY synced_at DESC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        payload = _parse_json_safe(r["payload_json"], {})
        if not isinstance(payload, dict) or not payload:
            continue
        p_ids = [str(x).strip() for x in _parse_json_safe(r["page_ids_json"], []) if str(x).strip()]
        c_ids = [str(x).strip() for x in _parse_json_safe(r["channel_ids_json"], []) if str(x).strip()]
        prof_id = str(r["profile_id"] or "").strip()
        if project_id and r["project_id"] != project_id.strip():
            continue
        if page_id and page_id.strip() not in p_ids:
            continue
        if channel_id and channel_id.strip() not in c_ids:
            continue
        if profile_id and profile_id != "all" and prof_id and prof_id != profile_id.strip():
            continue
        out.append({**payload, "_snapshot_synced_at": r["synced_at"], "_hub_profile_id": prof_id})
    return out


def _fetch_live_ads_intelligence_from_cockpit(
    project_id: str = "ALL",
    page_id: str = "",
    channel_id: str = "",
    days: int = 7,
    live: bool = False,
    db_path: Path = DB_PATH,
) -> tuple[dict[str, Any] | None, str]:
    tok = _get_hub_mcp_bearer_token(db_path=db_path)
    qs = urllib.parse.urlencode(
        {
            "project_id": (project_id or "ALL").strip(),
            "page_id": (page_id or "").strip(),
            "channel_id": (channel_id or "").strip(),
            "days": str(max(1, min(int(days or 7), 30))),
            "live": "1" if live else "0",
        }
    )
    last_err = "no_candidate_url"
    for base in _resolve_cockpit_base_urls(db_path=db_path):
        url = f"{base}/api/system/hub-intelligence?{qs}"
        headers = {"Accept": "application/json"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("ok"):
                try:
                    upsert_ads_intelligence_snapshot(data, db_path=db_path)
                except Exception:
                    pass
                return data, base
            last_err = f"{base}: invalid_payload"
        except Exception as exc:
            last_err = f"{base}: {type(exc).__name__}: {exc}"
    return None, last_err


def get_content_plan_for_ads(
    profile_id: str = "",
    project_id: str = "",
    page_id: str = "",
    channel_id: str = "",
    platform_name: str = "fb",
    days_ahead: int = 35,
    days_back: int = 14,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Passive read-only view for Ads Cockpit & Anti:
    1) Upcoming planned posts (idea/draft/review/approved/filled) for pre-month Ads prep.
    2) Recent posted FB/social posts + live Organic metrics so Ads can pair winning organic content.
    Strictly scoped by project_id <-> page_id <-> channel_id <-> profile_id.
    """
    vn_tz = dt.timezone(dt.timedelta(hours=7))
    today_d = dt.datetime.now(vn_tz).date()
    ahead = max(7, min(int(days_ahead or 35), 90))
    back = max(3, min(int(days_back or 14), 60))
    today_str = today_d.isoformat()
    end_str = (today_d + dt.timedelta(days=ahead)).isoformat()
    back_str = (today_d - dt.timedelta(days=back)).isoformat()

    pid_norm = "" if (not profile_id or profile_id.strip().lower() == "all") else profile_id.strip()
    proj_req = "" if (not project_id or project_id.strip().upper() == "ALL") else project_id.strip()
    page_req = (page_id or "").strip()
    ch_req = (channel_id or "").strip()
    pl_norm = (platform_name or "fb").strip().lower()

    profs, by_channel, by_page = _build_hub_channel_index(db_path=db_path)
    allowed_channel_ids: set[str] = set()
    if ch_req:
        allowed_channel_ids.add(ch_req)
        if not pid_norm and ch_req in by_channel:
            pid_norm = by_channel[ch_req]["profile_id"]
    if page_req and page_req in by_page:
        if not pid_norm:
            pid_norm = by_page[page_req]["profile_id"]
        if by_page[page_req].get("channel_id"):
            allowed_channel_ids.add(by_page[page_req]["channel_id"])

    if proj_req:
        with get_db(db_path) as db:
            snap_row = db.execute(
                "SELECT profile_id, page_ids_json, channel_ids_json FROM ads_intelligence_snapshots WHERE project_id=?",
                (proj_req,),
            ).fetchone()
        if snap_row:
            if not pid_norm and snap_row["profile_id"]:
                pid_norm = str(snap_row["profile_id"]).strip()
            for cid in _parse_json_safe(snap_row["channel_ids_json"], []):
                if str(cid).strip():
                    allowed_channel_ids.add(str(cid).strip())
            for pg in _parse_json_safe(snap_row["page_ids_json"], []):
                ps = str(pg).strip()
                if ps in by_page and by_page[ps].get("channel_id"):
                    allowed_channel_ids.add(by_page[ps]["channel_id"])

    if not allowed_channel_ids and pid_norm:
        for p in profs:
            if p.get("id") == pid_norm:
                for ch in (p.get("channels") or []):
                    cid = str(ch.get("id") or "").strip()
                    if cid:
                        allowed_channel_ids.add(cid)

    upcoming_planned: list[dict[str, Any]] = []
    recent_posted: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {}
    pillar_counts: dict[str, int] = {}

    with get_db(db_path) as db:
        clauses: list[str] = ["COALESCE(deleted_at,'')=''"]
        args: list[Any] = []
        if pid_norm:
            clauses.append("profile_id=?")
            args.append(pid_norm)
        if pl_norm not in ("", "all"):
            clauses.append("platform=?")
            args.append(pl_norm)
        if allowed_channel_ids:
            ph = ",".join("?" for _ in allowed_channel_ids)
            clauses.append(f"channel_id IN ({ph})")
            args.extend(sorted(allowed_channel_ids))
        where_base = " AND ".join(clauses)

        up_rows = db.execute(
            f"SELECT * FROM posts WHERE {where_base} AND status IN ('idea','draft','review','approved','filled') AND scheduled_date >= ? AND scheduled_date <= ? ORDER BY scheduled_date ASC, scheduled_time ASC LIMIT 80",
            [*args, today_str, end_str],
        ).fetchall()
        for r in up_rows:
            p_h = _hydrate_post(r)
            cid = str(p_h.get("channel_id") or "").strip()
            ch_info = by_channel.get(cid) or {}
            pm = p_h.get("platform_meta") or {}
            st = str(p_h.get("status") or "")
            pil = str(p_h.get("pillar") or "")
            status_counts[st] = status_counts.get(st, 0) + 1
            if pil:
                pillar_counts[pil] = pillar_counts.get(pil, 0) + 1
            upcoming_planned.append(
                {
                    "id": p_h.get("id"),
                    "ref_code": p_h.get("ref_code") or "",
                    "profile_id": p_h.get("profile_id") or "",
                    "platform": p_h.get("platform") or "",
                    "channel_id": cid,
                    "channel_name": ch_info.get("channel_name", cid),
                    "page_id": ch_info.get("page_id", ""),
                    "title": str(p_h.get("title") or "")[:160],
                    "caption_preview": re.sub(r"\s+", " ", str(p_h.get("caption") or "")).strip()[:240],
                    "pillar": pil,
                    "post_format": p_h.get("post_format") or "",
                    "status": st,
                    "scheduled_date": p_h.get("scheduled_date") or "",
                    "scheduled_time": p_h.get("scheduled_time") or "",
                    "owner_agent": p_h.get("owner_agent") or "",
                    "next_actor": p_h.get("next_actor") or "",
                    "angle_note": str(p_h.get("angle_note") or "")[:160],
                    "video_script_excerpt": str(pm.get("video_script") or "")[:160],
                    "media_count": len(p_h.get("media") or []) or (1 if (p_h.get("image_path") or p_h.get("eagle_id")) else 0),
                }
            )

        post_rows = db.execute(
            f"SELECT * FROM posts WHERE {where_base} AND status='posted' AND scheduled_date >= ? ORDER BY scheduled_date DESC, scheduled_time DESC LIMIT 40",
            [*args, back_str],
        ).fetchall()
        for r in post_rows:
            p_h = _hydrate_post(r)
            cid = str(p_h.get("channel_id") or "").strip()
            ch_info = by_channel.get(cid) or {}
            recent_posted.append(
                {
                    "id": p_h.get("id"),
                    "ref_code": p_h.get("ref_code") or "",
                    "channel_id": cid,
                    "channel_name": ch_info.get("channel_name", cid),
                    "page_id": ch_info.get("page_id", ""),
                    "title": str(p_h.get("title") or "")[:160],
                    "caption_preview": re.sub(r"\s+", " ", str(p_h.get("caption") or "")).strip()[:220],
                    "pillar": p_h.get("pillar") or "",
                    "post_format": p_h.get("post_format") or "",
                    "scheduled_date": p_h.get("scheduled_date") or "",
                    "post_url": p_h.get("post_url") or "",
                    "views": int(p_h.get("metrics_views") or 0),
                    "likes": int(p_h.get("metrics_likes") or 0),
                    "comments": int(p_h.get("metrics_replies") or 0),
                    "shares": int(p_h.get("metrics_reposts") or 0),
                    "source": "hub_posted",
                }
            )

    # Also include live Facebook/Platform Graph posts from dashboard so organic winners without Hub draft show up
    seen_sigs = {str(x.get("post_url") or x.get("title") or "").strip().lower()[:60] for x in recent_posted if (x.get("post_url") or x.get("title"))}
    dash = get_channel_metrics_dashboard(profile_id=pid_norm, days=back, db_path=db_path)
    for c in (dash.get("channels") or []):
        cid = str(c.get("channel_id") or "").strip()
        cplat = str(c.get("platform") or "").strip().lower()
        if pl_norm not in ("", "all") and cplat != pl_norm:
            continue
        if allowed_channel_ids and cid not in allowed_channel_ids:
            continue
        ch_info = by_channel.get(cid) or {}
        for lp in (c.get("live_posts") or []):
            t_clean = str(lp.get("title") or "").strip()
            sig = str(lp.get("permalink_url") or t_clean).strip().lower()[:60]
            if not sig or sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            recent_posted.append(
                {
                    "id": str(lp.get("post_id") or ""),
                    "ref_code": "",
                    "channel_id": cid,
                    "channel_name": c.get("channel_name", cid),
                    "page_id": ch_info.get("page_id", ""),
                    "title": t_clean[:160],
                    "caption_preview": t_clean[:220],
                    "pillar": "",
                    "post_format": lp.get("format") or "post",
                    "scheduled_date": lp.get("created_date") or "",
                    "post_url": lp.get("permalink_url") or "",
                    "views": int(lp.get("views") or 0),
                    "video_3s": int(lp.get("video_3s") or 0),
                    "clicks": int(lp.get("clicks") or 0),
                    "likes": int(lp.get("likes") or 0),
                    "comments": int(lp.get("comments") or 0),
                    "shares": int(lp.get("shares") or 0),
                    "source": "meta_live_post",
                }
            )

    recent_posted.sort(
        key=lambda x: (str(x.get("scheduled_date") or ""), int(x.get("views") or 0)),
        reverse=True,
    )

    return {
        "ok": True,
        "generated_at": _hub_vn_now_iso(),
        "scope": {
            "profile_id": pid_norm or "all",
            "project_id": proj_req or "ALL",
            "page_id": page_req,
            "channel_id": ch_req,
            "platform": pl_norm,
            "today_vn": today_str,
            "window_end_vn": end_str,
            "back_start_vn": back_str,
        },
        "summary": {
            "planned_count": len(upcoming_planned),
            "by_status": status_counts,
            "by_pillar": pillar_counts,
            "recent_posted_count": len(recent_posted),
        },
        "upcoming_planned_posts": upcoming_planned[:60],
        "recent_posted_posts": recent_posted[:40],
    }


def get_unified_ads_content_intelligence(
    profile_id: str = "",
    project_id: str = "",
    page_id: str = "",
    channel_id: str = "",
    platform_name: str = "fb",
    days: int = 14,
    live_meta: bool = False,
    include_live_cockpit: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Hub-centric merged intelligence across Paid Ads (Cockpit), Hub Organic Metrics/Posts/Comments,
    FB Inbox Leads (BOOKED_OR_PHONE / phone leads), Ops Campaigns & Workspace Notes.
    Strictly isolated by project_id <-> page_id <-> channel_id so projects never cross-contaminate.
    """
    w_days = max(3, min(int(days or 14), 56))
    pid_norm = "" if (not profile_id or profile_id == "all") else profile_id.strip()
    proj_req = project_id.strip() if project_id and project_id.strip().upper() != "ALL" else ""
    page_req = page_id.strip()
    ch_req = channel_id.strip()
    pl_norm = (platform_name or "fb").strip().lower()

    profs, by_channel, by_page = _build_hub_channel_index(db_path=db_path)
    if not pid_norm:
        if ch_req and ch_req in by_channel:
            pid_norm = by_channel[ch_req]["profile_id"]
        elif page_req and page_req in by_page:
            pid_norm = by_page[page_req]["profile_id"]
    if not page_req and ch_req and ch_req in by_channel:
        page_req = by_channel[ch_req].get("page_id", "")

    scoped_profs = [p for p in profs if not pid_norm or p.get("id") == pid_norm]
    profile_channel_ids: set[str] = set()
    profile_page_ids: set[str] = set()
    for p in scoped_profs:
        for ch in (p.get("channels") or []):
            cid = str(ch.get("id") or "").strip()
            pg = str(ch.get("page_id") or "").strip()
            if cid:
                profile_channel_ids.add(cid)
            if pg:
                profile_page_ids.add(pg)

    cockpit_live_data: dict[str, Any] | None = None
    cockpit_source = "sqlite_snapshot"
    cockpit_error = ""
    if include_live_cockpit:
        cockpit_live_data, cockpit_note = _fetch_live_ads_intelligence_from_cockpit(
            project_id=proj_req or "ALL",
            page_id=page_req,
            channel_id=ch_req,
            days=min(w_days, 30),
            live=live_meta,
            db_path=db_path,
        )
        if cockpit_live_data:
            cockpit_source = f"cockpit_live ({cockpit_note})"
        else:
            cockpit_error = cockpit_note

    if cockpit_live_data and isinstance(cockpit_live_data.get("projects"), list):
        raw_projects = list(cockpit_live_data["projects"])
    else:
        raw_projects = list_ads_intelligence_snapshots(db_path=db_path)

    def _matches_project(proj: dict[str, Any]) -> bool:
        p_pid = str(proj.get("project_id") or "").strip()
        p_pages = {str(x).strip() for x in (proj.get("page_ids") or []) if str(x).strip()}
        p_chs = {
            str(c.get("id") if isinstance(c, dict) else c or "").strip()
            for c in (proj.get("hub_channels") or [])
            if str(c.get("id") if isinstance(c, dict) else c or "").strip()
        }
        p_prof = str(proj.get("_hub_profile_id") or proj.get("profile_id") or "").strip()
        if proj_req:
            return p_pid == proj_req
        if ch_req:
            return (ch_req in p_chs) or bool(page_req and page_req in p_pages)
        if page_req:
            return page_req in p_pages
        if pid_norm:
            if p_prof and p_prof == pid_norm:
                return True
            if p_chs & profile_channel_ids:
                return True
            if p_pages & profile_page_ids:
                return True
            return False
        return True

    matched_projects = [p for p in raw_projects if isinstance(p, dict) and _matches_project(p)]

    allowed_channel_ids: set[str] = set()
    allowed_page_ids: set[str] = set()
    if ch_req:
        allowed_channel_ids.add(ch_req)
    if page_req:
        allowed_page_ids.add(page_req)
        if page_req in by_page and by_page[page_req]["channel_id"]:
            allowed_channel_ids.add(by_page[page_req]["channel_id"])
    if proj_req and matched_projects:
        for mp in matched_projects:
            for c in (mp.get("hub_channels") or []):
                cid_v = str(c.get("id") if isinstance(c, dict) else c or "").strip()
                if cid_v:
                    allowed_channel_ids.add(cid_v)
            for pg in (mp.get("page_ids") or []):
                ps = str(pg).strip()
                if ps:
                    allowed_page_ids.add(ps)
                    if ps in by_page and by_page[ps]["channel_id"]:
                        allowed_channel_ids.add(by_page[ps]["channel_id"])
    if not allowed_channel_ids and not allowed_page_ids and pid_norm:
        allowed_channel_ids = set(profile_channel_ids)
        allowed_page_ids = set(profile_page_ids)

    dash = get_channel_metrics_dashboard(profile_id=pid_norm, days=w_days, db_path=db_path)
    chs_scoped: list[dict[str, Any]] = []
    for c in (dash.get("channels") or []):
        cid = str(c.get("channel_id") or "").strip()
        cplat = str(c.get("platform") or "").strip().lower()
        if pl_norm not in ("", "all") and cplat != pl_norm:
            continue
        if allowed_channel_ids and cid not in allowed_channel_ids:
            continue
        chs_scoped.append(c)

    org_views = 0
    paid_views = 0
    vid_3s = 0
    eng_total = 0
    inbox_metric = 0
    live_posts: list[dict[str, Any]] = []
    channel_summaries: list[dict[str, Any]] = []
    for c in chs_scoped:
        c_views = 0
        c_eng = 0
        for h in (c.get("history") or [])[-w_days:]:
            v = int(h.get("views") or 0)
            ov = int(h.get("organic_views") if "organic_views" in h else v)
            pv = int(h.get("paid_views") or 0)
            e = int(h.get("engagements") or 0)
            org_views += ov
            paid_views += pv
            vid_3s += int(h.get("video_views") or 0)
            eng_total += e
            inbox_metric += int(h.get("inbox_threads") or 0)
            c_views += v
            c_eng += e
        channel_summaries.append(
            {
                "channel_id": c.get("channel_id"),
                "channel_name": c.get("channel_name"),
                "platform": c.get("platform"),
                "followers": int(c.get("followers") or 0),
                "views_window": c_views,
                "engagements_window": c_eng,
                "posted_7d": int(c.get("posted_7d") or 0),
                "data_source": c.get("data_source", ""),
            }
        )
        for lp in (c.get("live_posts") or []):
            live_posts.append({**lp, "channel_id": c.get("channel_id"), "channel_name": c.get("channel_name")})

    live_posts.sort(
        key=lambda x: int(x.get("views") or 0) + int(x.get("likes") or 0) * 5 + int(x.get("comments") or 0) * 15,
        reverse=True,
    )

    fb_inbox_summary: dict[str, Any] = {
        "total_threads": 0,
        "with_phone_count": 0,
        "waiting_customer_reply": 0,
        "avg_wait_minutes": 0,
        "recent_leads": [],
    }
    customer_questions: list[dict[str, Any]] = []
    ops_campaigns_active: list[dict[str, Any]] = []
    pinned_notes: list[dict[str, Any]] = []

    with get_db(db_path) as db:
        fb_clauses: list[str] = []
        fb_args: list[Any] = []
        if pid_norm:
            fb_clauses.append("profile_id=?")
            fb_args.append(pid_norm)
        or_scope: list[str] = []
        if allowed_channel_ids:
            ph = ",".join("?" for _ in allowed_channel_ids)
            or_scope.append(f"channel_id IN ({ph})")
            fb_args.extend(sorted(allowed_channel_ids))
        if allowed_page_ids:
            ph = ",".join("?" for _ in allowed_page_ids)
            or_scope.append(f"page_id IN ({ph})")
            fb_args.extend(sorted(allowed_page_ids))
        if or_scope:
            fb_clauses.append("(" + " OR ".join(or_scope) + ")")
        fb_where = ("WHERE " + " AND ".join(fb_clauses)) if fb_clauses else ""
        fb_rows = db.execute(
            f"SELECT conversation_id, channel_id, channel_name, page_id, customer_name, detected_phone, last_message, last_sender_is_customer, wait_minutes, updated_time FROM fb_conversations_inbox {fb_where} ORDER BY updated_time DESC LIMIT 120",
            fb_args,
        ).fetchall()

        waits: list[int] = []
        for r in fb_rows:
            fb_inbox_summary["total_threads"] += 1
            phone = str(r["detected_phone"] or "").strip()
            if phone:
                fb_inbox_summary["with_phone_count"] += 1
            if int(r["last_sender_is_customer"] or 0) == 1:
                fb_inbox_summary["waiting_customer_reply"] += 1
            wm = int(r["wait_minutes"] or 0)
            if wm > 0:
                waits.append(wm)
            if (phone or int(r["last_sender_is_customer"] or 0) == 1) and len(fb_inbox_summary["recent_leads"]) < 6:
                masked_phone = (phone[:3] + "****" + phone[-3:]) if len(phone) >= 7 else ("yes" if phone else "")
                fb_inbox_summary["recent_leads"].append(
                    {
                        "customer_name": str(r["customer_name"] or "")[:40],
                        "channel_name": str(r["channel_name"] or "")[:60],
                        "page_id": str(r["page_id"] or ""),
                        "has_phone": bool(phone),
                        "phone_masked": masked_phone,
                        "waiting_reply": int(r["last_sender_is_customer"] or 0) == 1,
                        "last_message_excerpt": str(r["last_message"] or "")[:120],
                        "updated_time": str(r["updated_time"] or ""),
                    }
                )
        if waits:
            fb_inbox_summary["avg_wait_minutes"] = round(sum(waits) / len(waits), 1)

        sc_clauses: list[str] = ["COALESCE(comment_text,'') != ''"]
        sc_args: list[Any] = []
        if pid_norm:
            sc_clauses.append("profile_id=?")
            sc_args.append(pid_norm)
        if pl_norm not in ("", "all"):
            sc_clauses.append("platform=?")
            sc_args.append(pl_norm)
        if allowed_channel_ids:
            ph = ",".join("?" for _ in allowed_channel_ids)
            sc_clauses.append(f"channel_id IN ({ph})")
            sc_args.extend(sorted(allowed_channel_ids))
        sc_rows = db.execute(
            f"SELECT author_handle, comment_text, channel_name, platform, is_priority, has_phone, status, created_at FROM social_comments_inbox WHERE {' AND '.join(sc_clauses)} ORDER BY is_priority DESC, created_at DESC LIMIT 10",
            sc_args,
        ).fetchall()
        for r in sc_rows:
            customer_questions.append(
                {
                    "author": str(r["author_handle"] or "")[:40],
                    "text": str(r["comment_text"] or "")[:180],
                    "channel": str(r["channel_name"] or "")[:60],
                    "platform": r["platform"],
                    "is_priority": bool(r["is_priority"]),
                    "has_phone": bool(r["has_phone"]),
                    "status": r["status"],
                }
            )

        ops_rows = db.execute(
            "SELECT id, kind, title, source_channel, status, target_count, done_count, keywords_or_script, applied_date FROM ops_campaigns ORDER BY updated_at DESC LIMIT 40"
        ).fetchall()
        ch_name_tokens = [c["channel_name"].lower().split("-")[0].strip() for c in channel_summaries if c.get("channel_name")]
        for r in ops_rows:
            st_lower = str(r["status"] or "").lower()
            if "hoàn thành" in st_lower and len(ops_campaigns_active) >= 6:
                continue
            sc_txt = str(r["source_channel"] or "")
            if ch_req and ch_name_tokens:
                if not any(tok and tok[:12] in sc_txt.lower() for tok in ch_name_tokens) and str(r["kind"] or "") == "seeding":
                    continue
            ops_campaigns_active.append(
                {
                    "kind": r["kind"],
                    "title": str(r["title"] or "")[:100],
                    "source_channel": sc_txt[:80],
                    "status": r["status"],
                    "done_count": int(r["done_count"] or 0),
                    "target_count": int(r["target_count"] or 0),
                    "keywords_excerpt": str(r["keywords_or_script"] or "")[:220],
                    "applied_date": r["applied_date"],
                }
            )
            if len(ops_campaigns_active) >= 6:
                break

        wn_sql = "SELECT id, title, category, content, updated_at FROM workspace_notes"
        wn_args: list[Any] = []
        if pid_norm:
            wn_sql += " WHERE profile_id=? OR COALESCE(profile_id,'')=''"
            wn_args.append(pid_norm)
        wn_sql += " ORDER BY is_pinned DESC, updated_at DESC LIMIT 5"
        for r in db.execute(wn_sql, wn_args).fetchall():
            pinned_notes.append(
                {
                    "title": str(r["title"] or "")[:80],
                    "category": r["category"],
                    "excerpt": str(r["content"] or "")[:240],
                }
            )

    ads_summary = {
        "projects_count": len(matched_projects),
        "total_spend_vnd_7d": round(sum(float((p.get("metrics_7d") or {}).get("spend_vnd") or (p.get("metrics_7d") or {}).get("spend") or 0) for p in matched_projects), 2),
        "total_messages_7d": sum(int((p.get("metrics_7d") or {}).get("meta_started") or (p.get("metrics_7d") or {}).get("messages") or 0) for p in matched_projects),
        "total_replied_7d": sum(int((p.get("metrics_7d") or {}).get("meta_replied") or 0) for p in matched_projects),
        "total_booked_or_phone_7d": sum(int((p.get("metrics_7d") or {}).get("booked_or_phone") or 0) for p in matched_projects),
        "total_closing_gap_7d": sum(int((p.get("metrics_7d") or {}).get("missing_close_count") or (p.get("metrics_7d") or {}).get("closing_gap") or 0) for p in matched_projects),
        "total_manual_revenue_vnd_7d": sum(int((p.get("metrics_7d") or {}).get("manual_revenue_vnd") or 0) for p in matched_projects),
        "total_winners": sum(len(p.get("winners") or []) for p in matched_projects),
        "total_losers": sum(len(p.get("losers") or []) for p in matched_projects),
    }

    matched_proj_ids = [str(p.get("project_id") or "") for p in matched_projects if p.get("project_id")]
    feedback_recent = list_ads_feedback_events(
        project_id=matched_proj_ids[0] if len(matched_proj_ids) == 1 else "",
        page_id=page_req,
        channel_id=ch_req,
        profile_id=pid_norm if not matched_proj_ids else "",
        limit=8,
        db_path=db_path,
    )

    data_gaps: list[str] = []
    if not matched_projects:
        data_gaps.append("Chua co du lieu Paid Ads khop voi project/page/channel dang chon.")
    elif ads_summary["total_spend_vnd_7d"] == 0 and ads_summary["total_messages_7d"] == 0:
        data_gaps.append("Paid Ads Spend & Tin nhan 7 ngay = 0 hoac chua sync snapshot live tu Cockpit.")
    if org_views == 0 and not live_posts:
        data_gaps.append(f"Hub Organic {pl_norm} chua co so lieu view/post trong cua so {w_days} ngay.")
    if cockpit_error:
        data_gaps.append(f"Cockpit live unreachable, dang doc SQLite snapshot ({cockpit_error}).")

    return {
        "ok": True,
        "generated_at": _hub_vn_now_iso(),
        "source_status": cockpit_source,
        "scope": {
            "profile_id": pid_norm or "all",
            "project_id": proj_req or (matched_proj_ids[0] if len(matched_proj_ids) == 1 else "ALL"),
            "page_id": page_req,
            "channel_id": ch_req,
            "platform": pl_norm,
            "window_days": w_days,
        },
        "paid_ads": {
            "summary": ads_summary,
            "projects": matched_projects,
        },
        "hub_organic": {
            "kpi_totals": {
                "organic_views": org_views,
                "paid_views": paid_views,
                "video_3s_views": vid_3s,
                "engagements": eng_total,
                "inbox_threads_metric": inbox_metric,
            },
            "channels": channel_summaries,
            "top_posts": live_posts[:5],
            "flop_posts": [p for p in reversed(live_posts) if p not in live_posts[:5]][:4],
        },
        "inbox_and_comments": {
            "fb_inbox_summary": fb_inbox_summary,
            "customer_questions": customer_questions,
        },
        "ops_context": {
            "active_campaigns": ops_campaigns_active,
            "pinned_notes": pinned_notes,
        },
        "content_pipeline": get_content_plan_for_ads(
            profile_id=pid_norm,
            project_id=proj_req,
            page_id=page_req,
            channel_id=ch_req,
            platform_name=pl_norm,
            days_ahead=35,
            days_back=w_days,
            db_path=db_path,
        ),
        "ads_feedback_recent": feedback_recent,
        "data_gaps": data_gaps,
    }


def _build_compact_ads_evidence(
    profile_id: str,
    platform_name: str,
    channel_id: str,
    days: int,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Build compact strictly-scoped Paid Ads + FB Inbox Lead + Ops context for DeepSeek strategy synthesis."""
    try:
        uni = get_unified_ads_content_intelligence(
            profile_id=profile_id,
            channel_id=channel_id,
            platform_name=platform_name,
            days=days,
            live_meta=False,
            include_live_cockpit=True,
            db_path=db_path,
        )
        compact_projs = []
        for p in (uni.get("paid_ads") or {}).get("projects") or []:
            compact_projs.append(
                {
                    "project_id": p.get("project_id"),
                    "project_name": p.get("project_name"),
                    "page_ids": p.get("page_ids") or [],
                    "metrics_7d": p.get("metrics_7d") or {},
                    "winners": (p.get("winners") or [])[:4],
                    "losers": (p.get("losers") or [])[:4],
                    "closing_gap_examples": (p.get("closing_gap_examples") or [])[:3],
                    "ads_skill_rules": (p.get("ads_skill_rules") or [])[:5],
                    "watchdog_alerts": (p.get("watchdog_alerts") or [])[:4],
                    "ads_playbook_excerpt": str(p.get("ads_playbook_excerpt") or "")[:600],
                }
            )
        return {
            "source_status": uni.get("source_status", ""),
            "ads_summary": (uni.get("paid_ads") or {}).get("summary") or {},
            "projects": compact_projs,
            "fb_inbox_funnel": (uni.get("inbox_and_comments") or {}).get("fb_inbox_summary") or {},
            "ops_campaigns_active": (uni.get("ops_context") or {}).get("active_campaigns") or [],
            "recent_ads_feedback": (uni.get("ads_feedback_recent") or [])[:4],
            "data_gaps": uni.get("data_gaps") or [],
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "projects": []}


def _build_platform_evidence_bundle(
    profile_id: str,
    platform_name: str,
    channel_id: str = "",
    days: int = 14,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Gather 100% verified metrics, top/flop posts, customer inquiries, hot threads & brand voice for 1 specific platform."""
    pl = (platform_name or "fb").strip().lower()
    window_days = max(7, min(int(days or 14), 56))
    pid_norm = "" if (not profile_id or profile_id == "all") else profile_id.strip()

    dash = get_channel_metrics_dashboard(profile_id=pid_norm, days=window_days, db_path=db_path)
    perf = get_daily_performance_summary(profile_id=pid_norm, days=min(window_days, 30), db_path=db_path)
    all_profs = list_profiles(db_path=db_path)
    scoped_profs = [p for p in all_profs if not pid_norm or p["id"] == pid_norm]

    chs = [
        c for c in (dash.get("channels") or [])
        if c.get("platform") == pl and (not channel_id or c.get("channel_id") == channel_id)
    ]

    tot_views = 0
    org_views = 0
    paid_views = 0
    nonfol_views = 0
    vid_3s = 0
    vid_30s = 0
    vid_ms = 0
    eng = 0
    visits = 0
    clicks = 0
    link_clicks = 0
    other_clicks = 0
    inbox = 0
    new_conv = 0
    fol_new = 0
    fol_un = 0
    followers_now = sum(int(c.get("followers") or 0) for c in chs)
    posted_7d = sum(int(c.get("posted_7d") or 0) for c in chs)

    live_posts_all: list[dict[str, Any]] = []
    for c in chs:
        for h in (c.get("history") or [])[-window_days:]:
            tot_views += int(h.get("views") or 0)
            org_views += int(h.get("organic_views") if "organic_views" in h else (h.get("views") or 0))
            paid_views += int(h.get("paid_views") or 0)
            nonfol_views += int(h.get("non_follower_views") or 0)
            vid_3s += int(h.get("video_views") or 0)
            vid_30s += int(h.get("video_complete_30s") or 0)
            vid_ms += int(h.get("video_time_ms") or 0)
            eng += int(h.get("engagements") or 0)
            visits += int(h.get("page_visits") or 0)
            clicks += int(h.get("post_clicks") or 0)
            link_clicks += int(h.get("link_clicks") or 0)
            other_clicks += int(h.get("other_clicks") or 0)
            inbox += int(h.get("inbox_threads") or 0)
            new_conv += int(h.get("new_conversations") or 0)
            fol_new += int(h.get("follows") or 0)
            fol_un += int(h.get("unfollows") or 0)
        for lp in (c.get("live_posts") or []):
            live_posts_all.append({**lp, "channel_name": c.get("channel_name", ""), "channel_id": c.get("channel_id", "")})

    # Merge Hub DB posted posts for this platform (critical for Threads & TikTok where Graph API live_posts isn't used)
    with get_db(db_path) as db:
        q_sql = "SELECT * FROM posts WHERE platform=? AND status='posted' AND COALESCE(deleted_at,'')=''"
        q_args: list[Any] = [pl]
        if pid_norm:
            q_sql += " AND profile_id=?"
            q_args.append(pid_norm)
        if channel_id:
            q_sql += " AND channel_id=?"
            q_args.append(channel_id)
        q_sql += " ORDER BY scheduled_date DESC, updated_at DESC LIMIT 40"
        hub_posted = [_hydrate_post(r) for r in db.execute(q_sql, q_args).fetchall()]

    seen_titles: set[str] = set()
    unified_posts: list[dict[str, Any]] = []
    for lp in live_posts_all:
        t_clean = str(lp.get("title") or "").strip()
        sig = (lp.get("permalink_url") or t_clean[:50]).lower()
        if not sig or sig in seen_titles:
            continue
        seen_titles.add(sig)
        unified_posts.append({
            "title": t_clean[:140],
            "channel_name": lp.get("channel_name", ""),
            "format": lp.get("format", "post"),
            "date": lp.get("created_date", ""),
            "views": int(lp.get("views") or 0),
            "video_3s": int(lp.get("video_3s") or 0),
            "avg_watch_sec": round(int(lp.get("avg_watch_ms") or 0) / 1000.0, 1),
            "replays": int(lp.get("replays") or 0),
            "clicks": int(lp.get("clicks") or 0),
            "other_clicks": int(lp.get("other_clicks") or 0),
            "likes": int(lp.get("likes") or 0),
            "comments": int(lp.get("comments") or 0),
            "shares": int(lp.get("shares") or 0),
        })
    for hp in hub_posted:
        t_clean = (str(hp.get("title") or "").strip() or str(hp.get("caption") or "").strip().splitlines()[0] if str(hp.get("caption") or "").strip() else "").strip()
        sig = (hp.get("post_url") or t_clean[:50]).lower()
        if not sig or sig in seen_titles:
            continue
        seen_titles.add(sig)
        pm = hp.get("platform_meta") or {}
        unified_posts.append({
            "title": t_clean[:140],
            "caption_preview": re.sub(r"\s+", " ", str(hp.get("caption") or "")).strip()[:200],
            "thread_parts": len(pm.get("thread_parts") or []),
            "video_script": str(pm.get("video_script") or "")[:160],
            "format": hp.get("post_format") or "post",
            "date": hp.get("scheduled_date") or "",
            "views": int(hp.get("metrics_views") or 0),
            "likes": int(hp.get("metrics_likes") or 0),
            "comments": int(hp.get("metrics_replies") or 0),
            "shares": int(hp.get("metrics_reposts") or 0),
            "clicks": int(pm.get("metrics_clicks") or 0),
        })

    unified_posts.sort(
        key=lambda x: x.get("views", 0) + x.get("likes", 0) * 5 + x.get("comments", 0) * 15 + x.get("clicks", 0) * 5 + x.get("replays", 0) * 3,
        reverse=True,
    )
    top_winners = unified_posts[:5]
    bottom_flops = [p for p in reversed(unified_posts) if p not in top_winners][:4]

    plat_questions = [
        q for q in (perf.get("top_customer_questions") or [])
        if (not q.get("platform") or q.get("platform") == pl or pl in ("fb", "tiktok"))
    ][:8]
    hot_threads = (perf.get("hot_threads_radar") or [])[:5] if pl == "threads" else []
    plat_skills = [
        {"id": s["id"], "name": s["name"], "core": (s.get("prompt_guide") or "")[:360], "daily_learnings": (s.get("daily_learnings") or "")[:320]}
        for s in list_platform_skills(platform_name=pl, db_path=db_path)
    ]

    voices = []
    for p in scoped_profs:
        p_chs = [
            {"id": c.get("id"), "name": c.get("name"), "persona": c.get("persona", "")}
            for c in (p.get("channels") or [])
            if c.get("active", True) and c.get("platform") == pl and (not channel_id or c.get("id") == channel_id)
        ]
        voices.append({
            "profile_id": p["id"],
            "project_name": p["name"],
            "brand_voice": p.get("brand_voice", ""),
            "channels": p_chs,
        })

    return {
        "scope_profile_id": pid_norm or "all",
        "platform": pl,
        "channel_id": channel_id or "",
        "window_days": window_days,
        "channels_summary": [
            {
                "channel_id": c.get("channel_id"),
                "name": c.get("channel_name"),
                "followers": c.get("followers", 0),
                "posted_7d": c.get("posted_7d", 0),
                "data_source": c.get("data_source", ""),
            }
            for c in chs
        ],
        "kpi_totals": {
            "followers": followers_now,
            "total_views": tot_views,
            "organic_views": org_views,
            "paid_views": paid_views,
            "non_follower_views": nonfol_views,
            "video_3s_views": vid_3s,
            "video_30s_complete": vid_30s,
            "avg_video_watch_sec": round((vid_ms / 1000.0) / vid_3s, 1) if vid_3s > 0 else 0,
            "engagements": eng,
            "page_visits": visits,
            "post_clicks": clicks,
            "link_clicks": link_clicks,
            "read_more_photo_clicks": other_clicks,
            "inbox_active_threads": inbox,
            "new_messaging_customers": new_conv,
            "net_follows": fol_new - fol_un,
            "posted_last_7d": posted_7d,
            "analyzed_posts_count": len(unified_posts),
        },
        "voices": voices,
        "top_winning_posts": top_winners,
        "underperforming_posts": bottom_flops,
        "customer_questions": [{"author": q.get("author"), "text": q.get("text"), "channel": q.get("channel_name")} for q in plat_questions],
        "question_topics": perf.get("top_question_topics") or [],
        "hot_threads_in_niche": [{"author": h.get("author_handle"), "keyword": h.get("keyword_matched"), "text": str(h.get("content") or "")[:150]} for h in hot_threads],
        "platform_skills": plat_skills,
        "paid_ads_intelligence": _build_compact_ads_evidence(
            profile_id=pid_norm,
            platform_name=pl,
            channel_id=channel_id,
            days=window_days,
            db_path=db_path,
        ),
    }


def _make_strategy_scope_key(profile_id: str, platform_name: str, channel_id: str, days: int) -> str:
    p = "all" if (not profile_id or profile_id == "all") else profile_id.strip()
    pl = (platform_name or "fb").strip().lower()
    ch = (channel_id or "").strip()
    return f"{p}|{pl}|{ch}|{int(days or 14)}"


def get_ai_platform_strategy_digests(
    profile_id: str = "",
    platform_name: str = "",
    channel_id: str = "",
    days: int = 14,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Read stored AI-authored platform strategy digests for the requested project/platform/channel scope."""
    p_norm = "all" if (not profile_id or profile_id == "all") else profile_id.strip()
    w_days = max(7, min(int(days or 14), 56))
    target_plats = [platform_name.strip().lower()] if (platform_name or "").strip() else ["fb", "threads", "tiktok"]

    digests: dict[str, Any] = {}
    with get_db(db_path) as db:
        for pl in target_plats:
            skey = _make_strategy_scope_key(p_norm, pl, channel_id if platform_name else "", w_days)
            row = db.execute("SELECT * FROM ai_strategy_digests WHERE scope_key=?", (skey,)).fetchone()
            if not row and channel_id:
                fallback_key = _make_strategy_scope_key(p_norm, pl, "", w_days)
                row = db.execute("SELECT * FROM ai_strategy_digests WHERE scope_key=?", (fallback_key,)).fetchone()
            if not row:
                # Also accept any recent digest for same (profile_id, platform) if window_days differs
                row = db.execute(
                    "SELECT * FROM ai_strategy_digests WHERE profile_id=? AND platform=? AND channel_id=? ORDER BY updated_at DESC LIMIT 1",
                    (p_norm, pl, channel_id if platform_name else ""),
                ).fetchone()
            if row:
                try:
                    d_obj = json.loads(row["digest_json"] or "{}")
                except Exception:
                    d_obj = {}
                digests[pl] = {
                    "id": row["id"],
                    "scope_key": row["scope_key"],
                    "profile_id": row["profile_id"],
                    "platform": row["platform"],
                    "channel_id": row["channel_id"],
                    "window_days": row["window_days"],
                    "model_used": row["model_used"],
                    "updated_by": row["updated_by"],
                    "updated_at": row["updated_at"],
                    "digest": d_obj,
                }
    ai_cfg = get_gemini_ai_config(db_path=db_path)
    return {
        "ok": True,
        "profile_id": p_norm,
        "window_days": w_days,
        "ai_ready": ai_cfg.get("has_key", False),
        "ai_provider": ai_cfg.get("provider", "none"),
        "ai_model": ai_cfg.get("active_model", ""),
        "digests": digests,
    }


def save_ai_platform_strategy_digest(
    profile_id: str,
    platform_name: str,
    digest: dict[str, Any],
    channel_id: str = "",
    days: int = 14,
    model_used: str = "anti_mcp",
    evidence: dict[str, Any] | None = None,
    updated_by: str = "ai",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Persist a structured AI strategy digest (from LLM API or Anti MCP agent) into `ai_strategy_digests`."""
    p_norm = "all" if (not profile_id or profile_id == "all") else profile_id.strip()
    pl = (platform_name or "fb").strip().lower()
    w_days = max(7, min(int(days or 14), 56))
    skey = _make_strategy_scope_key(p_norm, pl, channel_id, w_days)
    now = _now()
    rec_id = f"aidig_{uuid.uuid4().hex[:10]}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO ai_strategy_digests(id, scope_key, profile_id, platform, channel_id, window_days, model_used, evidence_json, digest_json, updated_by, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(scope_key) DO UPDATE SET
                model_used=excluded.model_used,
                evidence_json=excluded.evidence_json,
                digest_json=excluded.digest_json,
                updated_by=excluded.updated_by,
                updated_at=excluded.updated_at
            """,
            (
                rec_id,
                skey,
                p_norm,
                pl,
                (channel_id or "").strip(),
                w_days,
                model_used,
                json.dumps(evidence or {}, ensure_ascii=False),
                json.dumps(digest or {}, ensure_ascii=False),
                updated_by,
                now,
            ),
        )
    return get_ai_platform_strategy_digests(profile_id=p_norm, platform_name=pl, channel_id=channel_id, days=w_days, db_path=db_path)


def generate_ai_platform_strategy(
    profile_id: str = "",
    platform_name: str = "fb",
    channel_id: str = "",
    days: int = 14,
    append_to_skill: bool = False,
    updated_by: str = "ai",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Invoke a REAL LLM (DeepSeek / Gemini / OpenAI) on 100% verified platform metrics, winning/flop posts,
    real customer questions, and project Brand Voice to produce a platform-specific Content Strategy Digest.
    NEVER fabricates numbers or guesses blindly.
    """
    pl = (platform_name or "fb").strip().lower()
    p_norm = "all" if (not profile_id or profile_id == "all") else profile_id.strip()
    if p_norm != "all":
        p_norm = get_profile(p_norm, db_path=db_path)["id"]
    w_days = max(7, min(int(days or 14), 56))

    evidence = _build_platform_evidence_bundle(
        profile_id=p_norm,
        platform_name=pl,
        channel_id=channel_id,
        days=w_days,
        db_path=db_path,
    )
    plat_rules = _PLATFORM_ALGORITHM_RULES.get(pl, _PLATFORM_ALGORITHM_RULES["fb"])
    plat_label = {"fb": "Facebook Fanpage & Reels", "threads": "Threads (@account)", "tiktok": "TikTok Short Video", "ig": "Instagram"}.get(pl, pl.upper())

    sys_prompt = (
        "Bạn là Giám đốc Chiến lược Nội dung (Head of Content Strategy) thực chiến cho chuỗi Dược mỹ phẩm / Nhà thuốc / Phòng khám Da liễu tại Việt Nam.\n"
        "NGUYÊN TẮC CỐT TỬ (KHÔNG ĐOÁN MÒ):\n"
        "1. Mọi nhận định BẮT BUỘC phải trích dẫn đúng con số thật, tên bài viết thật hoặc câu hỏi thật của khách hàng có trong JSON dữ liệu đầu vào.\n"
        "2. Nếu một chỉ số trong dữ liệu bằng 0 hoặc chưa cào (ví dụ TikTok/Threads chưa có số view chi tiết từng bài), PHẢI nói thẳng là 'chưa có dữ liệu đo lường view chi tiết' và phân tích dựa trên nội dung bài đã đăng / câu hỏi khách hàng / Hot Threads thật — TUYỆT ĐỐI KHÔNG BỊA SỐ.\n"
        f"3. Phân tích ĐÚNG ĐẶC THÙ NỀN TẢNG [{plat_label}] — không bao giờ dùng chung công thức của Facebook áp sang Threads hay TikTok:\n"
        f"{plat_rules}\n"
        "4. ĐỐI CHIẾU LIÊN THÔNG HAI CHIỀU (`paid_ads_intelligence` & `fb_inbox_funnel` vs Organic): Chỉ rõ chiến dịch/bài Ads nào đang thắng (`winners`) hoặc đốt tiền (`losers`), tỷ lệ khách để lại SĐT/đặt lịch (`booked_or_phone`), lỗi rớt đơn (`closing_gap_examples`), và cảnh báo Watchdog nếu có — tuyệt đối tách bạch từng dự án/Page, không gộp lẫn.\n"
        "5. Trả về ĐÚNG 1 JSON hợp lệ (không markdown bọc ngoài nếu không cần) theo schema yêu cầu."
    )

    user_prompt = (
        f"Hãy phân tích dữ liệu thật {w_days} ngày qua của nền tảng [{plat_label}] và trả về JSON theo đúng cấu trúc sau:\n"
        "{\n"
        '  "executive_verdict": "1-2 câu chẩn đoán sắc bén nhất về tình trạng hiện tại của nền tảng này (trích dẫn số liệu thật Organic vs Ads, giữ chân, inbox hoặc nhịp đăng)",\n'
        '  "winning_formula": "Đúc kết công thức vì sao các bài Top đang thắng (hoặc đánh giá các bài/chuỗi đã đăng) gắn với đặc thù thuật toán nền tảng này",\n'
        '  "weakness_to_fix": "Điểm nghẽn lớn nhất cần chấn chỉnh ngay (bài flop, lệ thuộc Ads, kênh bỏ trống lịch, thiếu Token hoặc Hook yếu)",\n'
        '  "voice_and_format_rule": "Chỉ dẫn cụ thể về Giọng văn (Brand Voice / Persona) & Định dạng riêng cho nền tảng này (khác biệt rõ với nền tảng khác)",\n'
        '  "action_plan": [\n'
        '    "Hành động 1 cụ thể cho đội Content tuần này (kèm con số/bằng chứng)",\n'
        '    "Hành động 2 cụ thể",\n'
        '    "Hành động 3 cụ thể"\n'
        "  ],\n"
        '  "next_post_ideas": [\n'
        '    {"hook": "Câu Hook mở đầu viết sẵn đúng giọng văn & đúng chuẩn nền tảng này", "format": "Định dạng (VD: Reels 25s / Chuỗi Thread 3 tầng / Đa ảnh 4 tấm / Clip TikTok POV)", "rationale": "Lý do đề xuất (bắt từ câu hỏi khách nào hoặc nhân bản từ bài thắng nào)"}\n'
        "  ]\n"
        "}\n"
        "(Yêu cầu `next_post_ideas` có đúng 3 ý tưởng bài viết thực chiến; mỗi trường viết cực kỳ cô đọng, súc tích 1-2 câu dưới 280 ký tự, dùng dấu nháy đơn '...' thay vì ngoặc kép khi trích dẫn tên bài viết để JSON luôn sạch 100%).\n\n"
        f"DỮ LIỆU THẬT TỪ SERVER ({plat_label}):\n"
        f"{json.dumps(evidence, ensure_ascii=False)}"
    )

    raw_txt, model_tag = call_hub_llm(
        system_prompt=sys_prompt,
        user_prompt=user_prompt,
        temperature=0.3,
        max_tokens=4096,
        json_mode=True,
        db_path=db_path,
    )
    cleaned = raw_txt.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start_brace = cleaned.find("{")
    end_brace = cleaned.rfind("}")
    if start_brace >= 0 and end_brace > start_brace:
        cleaned = cleaned[start_brace : end_brace + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("AI trả về định dạng không phải JSON object.")

    saved = save_ai_platform_strategy_digest(
        profile_id=p_norm,
        platform_name=pl,
        digest=parsed,
        channel_id=channel_id,
        days=w_days,
        model_used=model_tag,
        evidence=evidence,
        updated_by=updated_by,
        db_path=db_path,
    )

    if append_to_skill:
        skills = list_platform_skills(platform_name=pl, db_path=db_path)
        if skills:
            sk = skills[0]
            bullet = f"- [{dt.date.today().isoformat()} · {model_tag}] {parsed.get('executive_verdict','')} | Công thức: {parsed.get('winning_formula','')}"
            upsert_platform_skill(
                skill_id=sk["id"],
                daily_learnings=bullet[:600],
                append_daily=True,
                overwrite_core=False,
                change_note=f"AI Strategy Digest ({plat_label})",
                updated_by=updated_by,
                db_path=db_path,
            )

    return {
        "ok": True,
        "platform": pl,
        "profile_id": p_norm,
        "model_used": model_tag,
        "digest": (saved.get("digests") or {}).get(pl),
    }


def _resolve_threads_channels_for_profile(prof: dict[str, Any]) -> list[dict[str, Any]]:
    chs = [
        c for c in (prof.get("channels") or [])
        if c.get("platform") == "threads" and c.get("active") is not False
    ]
    if not chs:
        acc_th = str((prof.get("accounts") or {}).get("threads") or "").strip()
        if acc_th:
            chs = [{
                "id": "ch_threads_main",
                "platform": "threads",
                "name": acc_th if acc_th.startswith("@") else f"@{acc_th}",
                "url": f"https://www.threads.com/{acc_th if acc_th.startswith('@') else '@' + acc_th}",
                "persona": "",
                "active": True,
            }]
    return chs


def curate_threads_reply_batch(
    profile_id: str,
    channel_id: str = "",
    batch_size: int = 4,
    force_redraft: bool = False,
    notify: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Curate a clean batch of 3–4 high-signal Hot Threads for a specific `@account` (or primary Threads account of Project):
    - Filters strictly by Project niche relevance (blocks off-topic For You posts).
    - Enforces Cross-Account Deduplication across all accounts in the Project (no 2 accounts spamming same post_url).
    - Auto-drafts replies matching the `@account` Persona BEFORE firing a single clean Batch Notification to Content!
    """
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    th_chs = _resolve_threads_channels_for_profile(prof)
    target_ch = next((c for c in th_chs if c.get("id") == channel_id), None) if channel_id else (th_chs[0] if th_chs else None)
    eff_cid = str((target_ch or {}).get("id") or channel_id or "ch_threads_default").strip()
    eff_handle = str((target_ch or {}).get("name") or "@threads").strip()
    if eff_handle and not eff_handle.startswith("@") and " " not in eff_handle:
        eff_handle = "@" + eff_handle

    target_size = min(max(int(batch_size or 4), 1), 8)
    newly_batched: list[dict[str, Any]] = []
    engine_used = "contextual_smart"

    with get_db(db_path) as db:
        # 1. Existing active batch items already assigned to this channel
        cur_rows = db.execute(
            """
            SELECT * FROM threads_hot_feed
            WHERE (profile_id = ? OR COALESCE(profile_id, '') = '')
              AND status = 'batch_ready'
              AND (assigned_channel_id = ? OR (COALESCE(assigned_channel_id, '') = '' AND LOWER(channel_handle) = LOWER(?)))
            ORDER BY scraped_at DESC
            """,
            (pid, eff_cid, eff_handle),
        ).fetchall()

        active_batch: list[dict[str, Any]] = []
        for r in cur_rows:
            d = dict(r)
            rel_sc, _ = score_thread_niche_relevance(d.get("content", ""), d.get("keyword_matched", ""), prof)
            if rel_sc <= 0 or is_follow_bio_garbage(d.get("content", "")):
                db.execute("UPDATE threads_hot_feed SET status='ignored' WHERE id=?", (d["id"],))
                continue
            if (not d.get("drafted_reply")) or force_redraft:
                draft_txt, eng = draft_ai_reply_for_hot_thread(d, prof, target_ch, db_path=db_path)
                engine_used = eng
                db.execute(
                    "UPDATE threads_hot_feed SET drafted_reply=?, assigned_channel_id=?, assigned_handle=?, profile_id=? WHERE id=?",
                    (draft_txt, eff_cid, eff_handle, pid, d["id"]),
                )
                d["drafted_reply"] = draft_txt
            active_batch.append(d)

        needed = max(0, target_size - len(active_batch))
        if needed > 0:
            # Cross-account exclusion: URLs already claimed/queued/replied by ANY channel in this project
            claimed_urls = {
                r["post_url"]
                for r in db.execute(
                    "SELECT post_url FROM threads_hot_feed WHERE status IN ('batch_ready', 'drip_queued', 'replied')"
                ).fetchall()
            }
            cand_rows = db.execute(
                """
                SELECT * FROM threads_hot_feed
                WHERE (profile_id = ? OR COALESCE(profile_id, '') = '')
                  AND status IN ('new', 'drafted')
                ORDER BY scraped_at DESC
                LIMIT 120
                """,
                (pid,),
            ).fetchall()

            scored_cands: list[tuple[int, list[str], dict[str, Any]]] = []
            for cr in cand_rows:
                cd = dict(cr)
                if cd["post_url"] in claimed_urls:
                    continue
                clean_txt, clean_tlbl, clean_age = clean_scraped_thread_text_and_age(cd.get("content", ""), cd.get("time_label", ""))
                if clean_txt != cd.get("content") or (clean_age >= 0 and cd.get("age_minutes", -1) < 0):
                    cd["content"] = clean_txt
                    cd["time_label"] = clean_tlbl
                    cd["age_minutes"] = clean_age
                if is_follow_bio_garbage(clean_txt):
                    db.execute("UPDATE threads_hot_feed SET status='ignored' WHERE id=?", (cd["id"],))
                    continue
                rel_sc, kw_hits = score_thread_niche_relevance(clean_txt, cd.get("keyword_matched", ""), prof)
                if rel_sc <= 0:
                    continue
                age_m = int(cd.get("age_minutes") if cd.get("age_minutes") is not None else -1)
                fresh_bonus = 120 if (0 <= age_m <= 180) else (45 if (180 < age_m <= 720) else 0)
                eng_bonus = min(120, int(cd.get("likes") or 0) + int(cd.get("replies") or 0) * 3)
                total_sc = rel_sc + fresh_bonus + eng_bonus
                scored_cands.append((total_sc, kw_hits, cd))

            scored_cands.sort(key=lambda x: x[0], reverse=True)
            batch_tag = f"batch_{int(time.time())}"
            for _, kw_hits, picked in scored_cands[:needed]:
                draft_txt = str(picked.get("drafted_reply") or "").strip()
                if not draft_txt or force_redraft:
                    draft_txt, eng = draft_ai_reply_for_hot_thread(picked, prof, target_ch, db_path=db_path)
                    engine_used = eng
                kw_val = picked.get("keyword_matched") or (", ".join(kw_hits[:2]) if kw_hits else "")
                db.execute(
                    """
                    UPDATE threads_hot_feed
                    SET profile_id=?,
                        assigned_channel_id=?,
                        assigned_handle=?,
                        batch_id=?,
                        status='batch_ready',
                        drafted_reply=?,
                        keyword_matched=CASE WHEN COALESCE(keyword_matched,'')='' THEN ? ELSE keyword_matched END,
                        content=?,
                        time_label=?,
                        age_minutes=?
                    WHERE id=?
                    """,
                    (
                        pid,
                        eff_cid,
                        eff_handle,
                        batch_tag,
                        draft_txt,
                        kw_val,
                        picked["content"],
                        picked.get("time_label", ""),
                        int(picked.get("age_minutes", -1)),
                        picked["id"],
                    ),
                )
                updated_item = dict(db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (picked["id"],)).fetchone())
                active_batch.append(updated_item)
                newly_batched.append(updated_item)

        notif_obj = None
        if notify and newly_batched and len(active_batch) >= 1:
            fresh_cnt = sum(1 for x in active_batch if 0 <= int(x.get("age_minutes") or -1) <= 180)
            notif_obj = _insert_hub_notification_on_conn(
                db,
                category="threads_batch_ready",
                severity="priority",
                title=f"🎯 {eff_handle}: Tìm được {len(active_batch)} Thread cần comment chờ duyệt!",
                body=f"AI đã soạn sẵn {len(active_batch)} câu comment đúng ngách ({fresh_cnt} bài mới <3h). Bấm vào kiểm tra & duyệt rải tự động.",
                profile_id=pid,
                meta={
                    "subtab": "mod_threads",
                    "threads_tab": "replies",
                    "channel_id": eff_cid,
                    "channel_handle": eff_handle,
                    "batch_count": len(active_batch),
                },
                dedupe_key=f"th_batch:{pid}:{eff_cid}",
                cooldown_sec=180,
            )

    return {
        "ok": True,
        "profile_id": pid,
        "channel_id": eff_cid,
        "channel_handle": eff_handle,
        "drafter_engine": engine_used,
        "batch_count": len(active_batch),
        "newly_added_count": len(newly_batched),
        "items": active_batch[:target_size],
        "notification": notif_obj,
    }


def swap_out_batch_hot_thread(
    hot_id: str,
    profile_id: str = "",
    channel_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Ignore an unwanted Thread in the curated batch and immediately pull + AI-draft 1 fresh replacement."""
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (hot_id.strip(),)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy Thread '{hot_id}'")
        eff_pid = profile_id or row["profile_id"]
        eff_cid = channel_id or row["assigned_channel_id"]
        db.execute("UPDATE threads_hot_feed SET status='ignored' WHERE id=?", (row["id"],))
    return curate_threads_reply_batch(profile_id=eff_pid, channel_id=eff_cid, batch_size=4, notify=False, db_path=db_path)


def approve_threads_batch_to_drip_queue(
    items: list[dict[str, Any]],
    profile_id: str,
    channel_id: str = "",
    gap_minutes: int = 0,
    actor: str = "Content",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Approve 1 or all 3–4 curated Hot Thread replies into the Spaced Drip Queue:
    - Never blasts 4 replies in 10 seconds! Spaces each reply by `min_reply_gap_min` (default 4 min + natural jitter)
      after the account's latest queued or completed reply.
    """
    if not items:
        raise ValueError("Chưa có câu reply nào được chọn để duyệt.")
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    th_chs = _resolve_threads_channels_for_profile(prof)
    target_ch = next((c for c in th_chs if c.get("id") == channel_id), None) if channel_id else (th_chs[0] if th_chs else None)
    eff_cid = str((target_ch or {}).get("id") or channel_id or "").strip()
    eff_handle = str((target_ch or {}).get("name") or "@threads").strip()

    now_dt = dt.datetime.now()
    queued_items: list[dict[str, Any]] = []

    with get_db(db_path) as db:
        ok_q, q_reason, q_info = check_account_quota_and_health_on_conn(
            db,
            profile_id=pid,
            platform_name="threads",
            channel_id=eff_cid,
            device_id=str((target_ch or {}).get("device_id") or ""),
            action_kind="reply",
            enforce_enabled=False,
            enforce_reply_gap=False,
        )
        if not ok_q:
            raise ValueError(q_reason)

        step_min = max(1, int(gap_minutes or q_info.get("min_reply_gap_min") or 4))
        max_rep_day = int(q_info.get("max_replies_day") or 30)
        already_today = int(q_info.get("replies_today") or 0)

        # Anchor drip start time after any existing drip_queued slot or last_reply_at
        latest_q_row = db.execute(
            "SELECT MAX(drip_scheduled_at) AS max_sched FROM threads_hot_feed WHERE profile_id=? AND status='drip_queued' AND (assigned_channel_id=? OR ?='')",
            (pid, eff_cid, eff_cid),
        ).fetchone()
        anchor_dt = now_dt
        for ts_candidate in (
            str((latest_q_row["max_sched"] if latest_q_row else "") or ""),
            str(q_info.get("last_reply_at") or ""),
        ):
            if ts_candidate:
                try:
                    cand_dt = dt.datetime.fromisoformat(ts_candidate) + dt.timedelta(minutes=step_min)
                    if cand_dt > anchor_dt:
                        anchor_dt = cand_dt
                except Exception:
                    pass

        for idx, entry in enumerate(items):
            if already_today + len(queued_items) >= max_rep_day:
                break
            hid = str(entry.get("id") or "").strip()
            if not hid:
                continue
            row = db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (hid,)).fetchone()
            if not row:
                continue
            rep_txt = str(entry.get("drafted_reply") or entry.get("reply_text") or row["drafted_reply"] or "").strip()
            if not rep_txt:
                continue
            jitter_sec = 0 if (idx == 0 and anchor_dt <= now_dt) else random.randint(5, 35)
            slot_dt = anchor_dt + dt.timedelta(minutes=idx * step_min, seconds=jitter_sec)
            slot_iso = slot_dt.isoformat(timespec="seconds")
            use_cid = eff_cid or str(row["assigned_channel_id"] or "")
            use_handle = eff_handle if eff_cid else (str(row["assigned_handle"] or row["channel_handle"] or eff_handle))
            db.execute(
                """
                UPDATE threads_hot_feed
                SET profile_id=?,
                    assigned_channel_id=?,
                    assigned_handle=?,
                    drafted_reply=?,
                    status='drip_queued',
                    drip_scheduled_at=?,
                    reply_error=''
                WHERE id=?
                """,
                (pid, use_cid, use_handle, rep_txt, slot_iso, hid),
            )
            queued_items.append(dict(db.execute("SELECT * FROM threads_hot_feed WHERE id=?", (hid,)).fetchone()))

        if queued_items:
            db.execute(
                "INSERT INTO activity_logs(user_id, actor_name, action, target_type, target_id, detail, created_at) VALUES('',?,?,?,?,?,?)",
                (actor, "approve_threads_drip_batch", "threads_batch", pid, f"Duyệt rải tự động {len(queued_items)} reply ({eff_handle}, cách {step_min}p/câu)", _now()),
            )

    return {
        "ok": True,
        "profile_id": pid,
        "channel_id": eff_cid,
        "channel_handle": eff_handle,
        "gap_minutes": step_min,
        "queued_count": len(queued_items),
        "items": queued_items,
    }


def claim_due_drip_replies(max_batch: int = 2, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Find approved `status='drip_queued'` Hot Thread replies whose `drip_scheduled_at <= now` and match an online Threads Chrome device."""
    now_iso = _now()
    all_devs = list_device_bindings(db_path=db_path)
    profs_map = {p["id"]: p for p in list_profiles(db_path=db_path)}
    claimed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    with get_db(db_path) as db:
        active_cmds = db.execute(
            "SELECT payload_json FROM ext_commands WHERE action='reply_comment' AND status IN ('pending','running')"
        ).fetchall()
        inflight_hids: set[str] = set()
        for cr in active_cmds:
            try:
                pld = json.loads(cr["payload_json"] or "{}")
                if pld.get("hot_thread_id"):
                    inflight_hids.add(str(pld["hot_thread_id"]))
            except Exception:
                pass

        due_rows = db.execute(
            """
            SELECT * FROM threads_hot_feed
            WHERE status = 'drip_queued'
              AND COALESCE(drip_scheduled_at, '') != ''
              AND drip_scheduled_at <= ?
            ORDER BY drip_scheduled_at ASC
            LIMIT 15
            """,
            (now_iso,),
        ).fetchall()

        used_channels_in_tick: set[str] = set()
        for r in due_rows:
            if len(claimed) >= max_batch:
                break
            item = dict(r)
            hid = item["id"]
            if hid in inflight_hids:
                continue
            pid = item.get("profile_id") or ""
            cid = item.get("assigned_channel_id") or ""
            ch_key = f"{pid}:{cid}"
            # Never dispatch 2 replies for the SAME Threads account in the exact same tick!
            if ch_key in used_channels_in_tick:
                continue
            prof = profs_map.get(pid)
            if not prof:
                skipped.append({"id": hid, "reason": "missing_profile"})
                continue

            pseudo_post = {"profile_id": pid, "platform": "threads", "channel_id": cid}
            target_dev, chk_dev = resolve_owning_device_for_channel(pseudo_post, all_devs, prof)
            if chk_dev:
                skipped.append({"id": hid, "reason": "checkpoint", "device_id": chk_dev["device_id"]})
                continue
            if not target_dev:
                skipped.append({"id": hid, "reason": "no_online_device"})
                continue

            ok_q, q_reason, _ = check_account_quota_and_health_on_conn(
                db,
                profile_id=pid,
                platform_name="threads",
                channel_id=cid,
                device_id=target_dev["device_id"],
                action_kind="reply",
                enforce_enabled=False,
                enforce_reply_gap=True,
            )
            if not ok_q:
                skipped.append({"id": hid, "reason": "quota_or_gap", "detail": q_reason})
                continue

            used_channels_in_tick.add(ch_key)
            claimed.append({
                "item": item,
                "device_id": target_dev["device_id"],
                "channel_id": cid,
                "channel_handle": item.get("assigned_handle") or item.get("channel_handle") or "",
            })

    return {"now": now_iso, "claimed": claimed, "skipped": skipped}


def create_daily_threads_wall_slots(
    profile_id: str,
    channel_id: str = "",
    date_str: str = "",
    slots: list[str] | None = None,
    owner_agent: str = "Content",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """1-click scaffold of Daily Threads Wall slots (Sáng 08:30, Trưa 12:30, Tối 20:30) for a specific `@account`."""
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    th_chs = _resolve_threads_channels_for_profile(prof)
    target_ch = next((c for c in th_chs if c.get("id") == channel_id), None) if channel_id else (th_chs[0] if th_chs else None)
    eff_cid = str((target_ch or {}).get("id") or channel_id or "").strip()
    eff_handle = str((target_ch or {}).get("name") or "@threads").strip()
    sdate = (date_str or "").strip() or dt.date.today().isoformat()
    slot_times = slots if isinstance(slots, list) and slots else ["08:30", "12:30", "20:30"]
    slot_Templates = [
        ("Bài Sáng — Quan điểm ngược / Bóc tách sai lầm", "knowledge", "Chăm sóc da"),
        ("Bài Trưa — Case thực tế / Hỏi đáp ngắn", "before_after", "Phục hồi da"),
        ("Bài Tối — Tâm sự nghề / Câu hỏi mở kéo thảo luận", "lifestyle", "Skincare khoa học"),
    ]
    existing = [
        p for p in list_posts(date_str=sdate, profile_id=pid, db_path=db_path)
        if p["platform"] == "threads" and (not eff_cid or p.get("channel_id") in (eff_cid, ""))
    ]
    existing_times = {(p.get("scheduled_time") or "")[:5] for p in existing}
    created: list[dict[str, Any]] = []
    for idx, stime in enumerate(slot_times):
        t5 = str(stime).strip()[:5]
        if t5 in existing_times:
            continue
        tpl_title, tpl_pillar, tpl_topic = slot_Templates[idx % len(slot_Templates)]
        p = upsert_post(
            profile_id=pid,
            platform_name="threads",
            channel_id=eff_cid,
            title=f"[{eff_handle} · {t5}] {tpl_title}",
            caption="",
            pillar=tpl_pillar,
            post_format="text_only",
            scheduled_date=sdate,
            scheduled_time=t5,
            status="draft",
            owner_agent=owner_agent,
            platform_meta={"topic_tag": tpl_topic, "thread_parts": [""]},
            db_path=db_path,
        )
        created.append(p)
    return {"ok": True, "profile_id": pid, "channel_id": eff_cid, "date": sdate, "created_count": len(created), "posts": created}


def get_threads_workspace_data(
    profile_id: str,
    channel_id: str = "",
    date_str: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Unified Data Loader for the 2-Tab Per-Account Threads Workspace:
    - Hierarchy: Project (`profile_id`) -> `@accounts` (`all` or specific `channel_id`) ->
      Tab 1 (`wall_plan` for `date_str` + own-post customer comments) &
      Tab 2 (`curated_batch` 3–4 items + `drip_queue` + `reply_history`).
    """
    prof = get_profile(profile_id, db_path=db_path)
    pid = prof["id"]
    sdate = (date_str or "").strip() or dt.date.today().isoformat()
    today_iso = dt.date.today().isoformat()
    th_chs = _resolve_threads_channels_for_profile(prof)
    all_devs = list_device_bindings(db_path=db_path)
    quotas = [q for q in list_account_quotas(profile_id=pid, db_path=db_path) if q.get("platform") == "threads"]

    all_th_posts = [p for p in list_posts(profile_id=pid, db_path=db_path) if p["platform"] == "threads"]
    single_channel_mode = len(th_chs) == 1

    def _post_belongs_to_ch(p: dict[str, Any], cid: str) -> bool:
        if not cid or cid == "all":
            return True
        if p.get("channel_id") == cid:
            return True
        if single_channel_mode and not p.get("channel_id") and th_chs and th_chs[0]["id"] == cid:
            return True
        return False

    with get_db(db_path) as db:
        hot_all = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM threads_hot_feed WHERE (profile_id = ? OR COALESCE(profile_id, '') = '') ORDER BY COALESCE(NULLIF(replied_at,''), NULLIF(drip_scheduled_at,''), scraped_at) DESC LIMIT 250",
                (pid,),
            ).fetchall()
        ]
        own_cmts_all = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM social_comments_inbox WHERE profile_id = ? AND platform = 'threads' ORDER BY CASE WHEN status IN ('new','ai_drafted') THEN 0 ELSE 1 END, is_priority DESC, created_at DESC LIMIT 120",
                (pid,),
            ).fetchall()
        ]

    # Build per-account summary cards for the top Account Switcher Bar
    accounts_summary: list[dict[str, Any]] = []
    for ch in th_chs:
        cid = ch["id"]
        ch_handle = str(ch.get("name") or "@threads").strip()
        q_match = next((q for q in quotas if q.get("channel_id") == cid), None) or (quotas[0] if quotas else {})
        pseudo_post = {"profile_id": pid, "platform": "threads", "channel_id": cid}
        on_dev, chk_dev = resolve_owning_device_for_channel(pseudo_post, all_devs, prof)
        ch_day_posts = [p for p in all_th_posts if p.get("scheduled_date") == sdate and _post_belongs_to_ch(p, cid)]
        ch_batch = [
            h for h in hot_all
            if h.get("status") == "batch_ready"
            and (h.get("assigned_channel_id") == cid or (single_channel_mode and not h.get("assigned_channel_id")))
        ]
        ch_drip = [
            h for h in hot_all
            if h.get("status") == "drip_queued"
            and (h.get("assigned_channel_id") == cid or (single_channel_mode and not h.get("assigned_channel_id")))
        ]
        ch_rep_today = [
            h for h in hot_all
            if h.get("status") == "replied"
            and str(h.get("replied_at") or h.get("scraped_at") or "")[:10] == today_iso
            and (h.get("assigned_channel_id") == cid or (single_channel_mode and not h.get("assigned_channel_id")))
        ]
        ch_own_pending = [
            c for c in own_cmts_all
            if c.get("status") in ("new", "ai_drafted")
            and (c.get("channel_id") == cid or (single_channel_mode and not c.get("channel_id")))
        ]
        accounts_summary.append({
            "channel_id": cid,
            "handle": ch_handle,
            "url": ch.get("url", ""),
            "persona": ch.get("persona", ""),
            "reply_mode": ch.get("reply_mode", "copilot"),
            "is_online": bool(on_dev),
            "device_id": on_dev["device_id"] if on_dev else (ch.get("device_id") or ""),
            "device_label": (on_dev.get("machine_label") or on_dev["device_id"]) if on_dev else "",
            "is_checkpoint": bool(chk_dev),
            "checkpoint_label": (chk_dev.get("machine_label") or chk_dev["device_id"]) if chk_dev else "",
            "wall_planned_day": len(ch_day_posts),
            "wall_posted_day": sum(1 for p in ch_day_posts if p["status"] == "posted"),
            "max_posts_day": int(q_match.get("max_posts_day") or 6),
            "batch_ready_count": len(ch_batch),
            "drip_queued_count": len(ch_drip),
            "replied_today_count": max(len(ch_rep_today), int(q_match.get("replies_today") or 0)),
            "max_replies_day": int(q_match.get("max_replies_day") or 30),
            "min_reply_gap_min": int(q_match.get("min_reply_gap_min") or 4),
            "own_comments_pending": len(ch_own_pending),
            "account_key": q_match.get("account_key") or resolve_account_key(pid, "threads", cid, ch.get("device_id", "")),
        })

    sel_cid = (channel_id or "").strip()
    is_all = (not sel_cid) or sel_cid == "all"

    def _hot_belongs(h: dict[str, Any]) -> bool:
        if is_all:
            return True
        if h.get("assigned_channel_id") == sel_cid:
            return True
        if single_channel_mode and not h.get("assigned_channel_id"):
            return True
        return False

    def _cmt_belongs(c: dict[str, Any]) -> bool:
        if is_all:
            return True
        if c.get("channel_id") == sel_cid:
            return True
        if single_channel_mode and not c.get("channel_id"):
            return True
        return False

    day_wall_posts = sorted(
        [p for p in all_th_posts if p.get("scheduled_date") == sdate and _post_belongs_to_ch(p, sel_cid)],
        key=lambda x: (x.get("scheduled_time") or "09:00", x.get("updated_at") or ""),
    )
    upcoming_other_days = sorted(
        [p for p in all_th_posts if p.get("scheduled_date") != sdate and p.get("status") != "posted" and _post_belongs_to_ch(p, sel_cid)],
        key=lambda x: (x.get("scheduled_date") or "", x.get("scheduled_time") or ""),
    )[:15]

    curated_batch = [h for h in hot_all if h.get("status") == "batch_ready" and _hot_belongs(h)]
    # Auto-curate initial batch of 4 if none ready yet and raw candidates exist!
    if not curated_batch and any(h.get("status") in ("new", "drafted") for h in hot_all):
        target_for_curate = ("" if is_all else sel_cid) or (th_chs[0]["id"] if th_chs else "")
        curated_res = curate_threads_reply_batch(pid, channel_id=target_for_curate, batch_size=4, notify=False, db_path=db_path)
        curated_batch = curated_res.get("items") or []

    drip_queue = sorted(
        [h for h in hot_all if h.get("status") == "drip_queued" and _hot_belongs(h)],
        key=lambda x: x.get("drip_scheduled_at") or "",
    )
    reply_history = sorted(
        [h for h in hot_all if h.get("status") == "replied" and _hot_belongs(h)],
        key=lambda x: x.get("replied_at") or x.get("scraped_at") or "",
        reverse=True,
    )
    own_comments = [c for c in own_cmts_all if c.get("status") != "ignored" and _cmt_belongs(c)]
    ai_cfg = get_gemini_ai_config(db_path=db_path)
    ai_cfg.pop("_raw_key", None)

    return {
        "ok": True,
        "profile_id": pid,
        "profile_name": prof["name"],
        "selected_channel_id": "all" if is_all else sel_cid,
        "date": sdate,
        "ai_config": ai_cfg,
        "accounts": accounts_summary,
        "wall_tab": {
            "date": sdate,
            "day_posts": day_wall_posts,
            "other_pending_posts": upcoming_other_days,
            "own_post_comments": own_comments[:30],
            "own_comments_pending_count": sum(1 for c in own_comments if c.get("status") in ("new", "ai_drafted")),
        },
        "replies_tab": {
            "curated_batch": curated_batch[:6],
            "drip_queue": drip_queue,
            "reply_history": reply_history[:80],
            "candidate_pool_remaining": sum(1 for h in hot_all if h.get("status") in ("new", "drafted")),
        },
    }


def sanitize_threads_polluted_data(profile_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    """
    Clean out previously scraped Follow-bio garbage & stranger-post comments from `social_comments_inbox`,
    and clean leading topic/time prefixes + filter off-topic posts in `threads_hot_feed`.
    """
    profs = {p["id"]: p for p in list_profiles(db_path=db_path)}
    if profile_id:
        target_prof = get_profile(profile_id, db_path=db_path)
        profs = {target_prof["id"]: target_prof}

    removed_cmts = 0
    ignored_hots = 0
    cleaned_hots = 0

    with get_db(db_path) as db:
        for pid, prof in profs.items():
            th_chs = _resolve_threads_channels_for_profile(prof)
            own_handles = {
                _extract_handle_from_name_or_url("threads", str(c.get("name") or ""), str(c.get("url") or "")).lstrip("@").lower()
                for c in th_chs
            }
            own_handles.discard("")

            c_rows = db.execute("SELECT id, comment_text, thread_url FROM social_comments_inbox WHERE profile_id=? AND platform='threads'", (pid,)).fetchall()
            for cr in c_rows:
                txt = cr["comment_text"] or ""
                turl = cr["thread_url"] or ""
                bad = is_follow_bio_garbage(txt)
                if not bad and turl and own_handles:
                    m_ow = re.search(r"threads\.(?:com|net)/@([a-zA-Z0-9._]+)/post/", turl, flags=re.IGNORECASE)
                    if m_ow and m_ow.group(1).lower() not in own_handles:
                        bad = True
                if bad:
                    db.execute("DELETE FROM social_comments_inbox WHERE id=?", (cr["id"],))
                    removed_cmts += 1

            h_rows = db.execute("SELECT * FROM threads_hot_feed WHERE profile_id=? OR COALESCE(profile_id,'')=''", (pid,)).fetchall()
            for hr in h_rows:
                hd = dict(hr)
                clean_txt, clean_tl, clean_age = clean_scraped_thread_text_and_age(hd.get("content", ""), hd.get("time_label", ""))
                if clean_txt != hd.get("content") or (clean_age >= 0 and int(hd.get("age_minutes") or -1) < 0):
                    db.execute(
                        "UPDATE threads_hot_feed SET content=?, time_label=?, age_minutes=? WHERE id=?",
                        (clean_txt, clean_tl, clean_age, hd["id"]),
                    )
                    cleaned_hots += 1
                rel_sc, _ = score_thread_niche_relevance(clean_txt, hd.get("keyword_matched", ""), prof)
                if (rel_sc <= 0 or is_follow_bio_garbage(clean_txt)) and hd.get("status") in ("new", "drafted", "batch_ready"):
                    db.execute("UPDATE threads_hot_feed SET status='ignored' WHERE id=?", (hd["id"],))
                    ignored_hots += 1

    return {
        "ok": True,
        "removed_polluted_comments": removed_cmts,
        "cleaned_hot_threads": cleaned_hots,
        "ignored_offtopic_hot_threads": ignored_hots,
    }

def get_extension_live_summary(
    device_id: str = "",
    profile_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Compact Server -> Extension live status feed so Mac Content Extension SidePanel
    always mirrors what Server Xeon did overnight / during the day + Active-Standby handoff state!
    """
    today = dt.date.today().isoformat()
    devs = list_device_bindings(db_path=db_path)
    cur_dev = next((d for d in devs if device_id and d["device_id"] == device_id.strip()), None)
    eff_pid = (profile_id or "").strip() or (cur_dev.get("profile_id") if cur_dev else "") or "khai_hoan"
    try:
        eff_pid = get_profile(eff_pid, db_path=db_path)["id"]
    except Exception:
        profs = list_profiles(db_path=db_path)
        eff_pid = profs[0]["id"] if profs else ""

    online_primary = [d for d in devs if d.get("is_online") and d.get("device_role") != "standby"]
    online_standby = [d for d in devs if d.get("is_online") and d.get("device_role") == "standby"]
    cur_role = (cur_dev.get("device_role") if cur_dev else "") or ("standby" if device_id.lower().startswith("xeon_") else "primary")

    if cur_role == "standby":
        role_mode = "standby_yielding" if online_primary else "standby_active"
    else:
        role_mode = "primary_active"

    with get_db(db_path) as db:
        p_clause = "AND profile_id = ?" if eff_pid else ""
        p_args: list[Any] = [eff_pid] if eff_pid else []

        th_posted = int(
            db.execute(
                f"SELECT COUNT(*) FROM posts WHERE COALESCE(deleted_at,'')='' {p_clause} AND platform='threads' AND scheduled_date=? AND status='posted'",
                [*p_args, today],
            ).fetchone()[0]
        )
        th_approved = int(
            db.execute(
                f"SELECT COUNT(*) FROM posts WHERE COALESCE(deleted_at,'')='' {p_clause} AND platform='threads' AND scheduled_date=? AND status='approved'",
                [*p_args, today],
            ).fetchone()[0]
        )
        fb_posted = int(
            db.execute(
                f"SELECT COUNT(*) FROM posts WHERE COALESCE(deleted_at,'')='' {p_clause} AND platform='fb' AND scheduled_date=? AND status='posted'",
                [*p_args, today],
            ).fetchone()[0]
        )
        batch_ready = int(
            db.execute(
                f"SELECT COUNT(*) FROM threads_hot_feed WHERE status='batch_ready' {p_clause}",
                p_args,
            ).fetchone()[0]
        )
        drip_queued = int(
            db.execute(
                f"SELECT COUNT(*) FROM threads_hot_feed WHERE status='drip_queued' {p_clause}",
                p_args,
            ).fetchone()[0]
        )
        th_cmt_pending = int(
            db.execute(
                f"SELECT COUNT(*) FROM social_comments_inbox WHERE platform='threads' AND status IN ('new','ai_drafted') {p_clause}",
                p_args,
            ).fetchone()[0]
        )
        fb_cmt_pending = int(
            db.execute(
                f"SELECT COUNT(*) FROM social_comments_inbox WHERE platform='fb' AND status IN ('new','ai_drafted') {p_clause}",
                p_args,
            ).fetchone()[0]
        )
        notifs = [
            dict(r)
            for r in db.execute(
                "SELECT id, category, severity, title, body, created_at FROM hub_notifications ORDER BY created_at DESC LIMIT 5"
            ).fetchall()
        ]
        next_posts = [
            dict(r)
            for r in db.execute(
                f"SELECT ref_code, platform, scheduled_date, scheduled_time, title FROM posts WHERE COALESCE(deleted_at,'')='' {p_clause} AND status='approved' AND scheduled_date >= ? ORDER BY scheduled_date ASC, scheduled_time ASC LIMIT 3",
                [*p_args, today],
            ).fetchall()
        ]

    return {
        "ok": True,
        "server_time": _now(),
        "profile_id": eff_pid,
        "device_role": cur_role,
        "role_mode": role_mode,
        "primary_online_count": len(online_primary),
        "standby_online_count": len(online_standby),
        "today_stats": {
            "threads_posted_today": th_posted,
            "threads_approved_pending": th_approved,
            "fb_posted_today": fb_posted,
            "batch_ready_count": batch_ready,
            "drip_queued_count": drip_queued,
            "threads_comments_pending": th_cmt_pending,
            "fb_comments_pending": fb_cmt_pending,
        },
        "recent_notifications": notifs,
        "next_scheduled_posts": next_posts,
    }


VALID_ANTI_TASK_STATUSES = ("pending", "claimed", "done", "failed")


def _anti_task_row_to_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    try:
        d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
    except Exception:
        d["result"] = {}
    return d


def create_anti_task(
    post_id: str = "",
    brief: str = "",
    media_type: str = "image",
    task_type: str = "attach_media",
    profile_id: str = "",
    channel_id: str = "",
    requested_by: str = "gpt",
    device_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = _now()
    ref_code = ""
    eff_pid = (post_id or "").strip()
    eff_prof = (profile_id or "").strip()
    eff_ch = (channel_id or "").strip()
    if eff_pid:
        try:
            p = get_post(eff_pid, db_path=db_path)
            eff_pid = p["id"]
            ref_code = p.get("ref_code") or ""
            eff_prof = eff_prof or p.get("profile_id") or ""
            eff_ch = eff_ch or p.get("channel_id") or ""
        except Exception:
            pass
    tid = f"atask_{int(time.time() * 1000)}_{secrets.randbelow(900) + 100}"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO anti_tasks(id, post_id, ref_code, profile_id, channel_id, requested_by, task_type, brief, media_type, status, result_json, reply_text, device_id, created_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,'pending','{}','',?,?,?)
            """,
            (
                tid, eff_pid, ref_code, eff_prof, eff_ch,
                (requested_by or "gpt").strip(),
                (task_type or "attach_media").strip(),
                (brief or "").strip(),
                (media_type or "image").strip(),
                (device_id or "").strip(),
                now, now,
            ),
        )
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (tid,)).fetchone()
    return _anti_task_row_to_dict(row)


def get_anti_task(task_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    tid = (task_id or "").strip()
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (tid,)).fetchone()
        if not row and tid:
            row = db.execute(
                "SELECT * FROM anti_tasks WHERE post_id=? OR UPPER(ref_code)=UPPER(?) ORDER BY created_at DESC LIMIT 1",
                (tid, tid.lstrip("#")),
            ).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy Anti task '{tid}'.")
    return _anti_task_row_to_dict(row)


def list_anti_tasks(status: str = "", limit: int = 30, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    lim = min(max(int(limit or 30), 1), 100)
    st = (status or "").strip().lower()
    with get_db(db_path) as db:
        if st and st != "all":
            rows = db.execute(
                "SELECT * FROM anti_tasks WHERE status=? ORDER BY created_at DESC LIMIT ?",
                (st, lim),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM anti_tasks ORDER BY created_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
    return [_anti_task_row_to_dict(r) for r in rows]


def claim_anti_task(task_id: str, device_id: str = "", db_path: Path = DB_PATH) -> dict[str, Any]:
    now = _now()
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy Anti task '{task_id}'.")
        db.execute(
            "UPDATE anti_tasks SET status='claimed', device_id=COALESCE(NULLIF(?, ''), device_id), updated_at=? WHERE id=?",
            ((device_id or "").strip(), now, task_id),
        )
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (task_id,)).fetchone()
    return _anti_task_row_to_dict(row)


def complete_anti_task(
    task_id: str,
    status: str = "done",
    result: dict[str, Any] | None = None,
    reply_text: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    st = status if status in ("done", "failed") else "done"
    now = _now()
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy Anti task '{task_id}'.")
        db.execute(
            "UPDATE anti_tasks SET status=?, result_json=?, reply_text=?, updated_at=? WHERE id=?",
            (st, json.dumps(result or {}, ensure_ascii=False), (reply_text or "").strip(), now, task_id),
        )
        row = db.execute("SELECT * FROM anti_tasks WHERE id=?", (task_id,)).fetchone()
    return _anti_task_row_to_dict(row)


# ---------------------------------------------------------------------------
# Mac Inverter (local_agent) Media Bridge & Multi-Page Media Jobs
# ---------------------------------------------------------------------------

def _media_job_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for src, dst, default in (
        ("exclude_eagle_ids_json", "exclude_eagle_ids", []),
        ("candidates_json", "candidates", []),
        ("previous_media_json", "previous_media", []),
    ):
        try:
            val = json.loads(d.pop(src, "") or json.dumps(default))
            d[dst] = val if isinstance(val, type(default)) else default
        except Exception:
            d[dst] = default
    return d


def record_local_agent_heartbeat(
    node_id: str = "mac_inverter",
    machine_name: str = "",
    eagle_mcp_ok: bool = False,
    capabilities: list[str] | None = None,
    active_suggest_count: int = 0,
    active_commit_count: int = 0,
    meta: dict[str, Any] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    nid = str(node_id or "mac_inverter").strip() or "mac_inverter"
    now = _now()
    caps = [str(c).strip() for c in (capabilities or []) if str(c).strip()]
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO local_agent_nodes(
                node_id, machine_name, eagle_mcp_ok, capabilities_json,
                active_suggest_count, active_commit_count, last_seen_at, meta_json
            )
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(node_id) DO UPDATE SET
                machine_name = CASE WHEN excluded.machine_name != '' THEN excluded.machine_name ELSE local_agent_nodes.machine_name END,
                eagle_mcp_ok = excluded.eagle_mcp_ok,
                capabilities_json = excluded.capabilities_json,
                active_suggest_count = excluded.active_suggest_count,
                active_commit_count = excluded.active_commit_count,
                last_seen_at = excluded.last_seen_at,
                meta_json = excluded.meta_json
            """,
            (
                nid,
                str(machine_name or "").strip(),
                1 if eagle_mcp_ok else 0,
                json.dumps(caps, ensure_ascii=False),
                max(0, int(active_suggest_count or 0)),
                max(0, int(active_commit_count or 0)),
                now,
                json.dumps(meta or {}, ensure_ascii=False),
            ),
        )
    return {
        "node_id": nid,
        "machine_name": str(machine_name or "").strip(),
        "eagle_mcp_ok": bool(eagle_mcp_ok),
        "capabilities": caps,
        "active_suggest_count": max(0, int(active_suggest_count or 0)),
        "active_commit_count": max(0, int(active_commit_count or 0)),
        "last_seen_at": now,
        "online": True,
    }


def get_online_local_agent_node(
    max_age_seconds: int = 45,
    node_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    cutoff = (dt.datetime.now() - dt.timedelta(seconds=max(5, int(max_age_seconds or 45)))).isoformat(timespec="seconds")
    with get_db(db_path) as db:
        if node_id:
            row = db.execute(
                "SELECT * FROM local_agent_nodes WHERE node_id=? AND last_seen_at >= ?",
                (node_id.strip(), cutoff),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM local_agent_nodes WHERE last_seen_at >= ? ORDER BY eagle_mcp_ok DESC, last_seen_at DESC LIMIT 1",
                (cutoff,),
            ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["capabilities"] = json.loads(d.pop("capabilities_json", "[]") or "[]")
    except Exception:
        d["capabilities"] = []
    try:
        d["meta"] = json.loads(d.pop("meta_json", "{}") or "{}")
    except Exception:
        d["meta"] = {}
    d["eagle_mcp_ok"] = bool(d.get("eagle_mcp_ok"))
    d["online"] = True
    return d


def collect_recent_used_eagle_ids(
    profile_id: str = "",
    days: int = 30,
    limit: int = 120,
    db_path: Path = DB_PATH,
) -> list[str]:
    cutoff = (dt.datetime.now() - dt.timedelta(days=max(1, int(days or 30)))).isoformat(timespec="seconds")
    seen: list[str] = []
    seen_set: set[str] = set()
    with get_db(db_path) as db:
        if profile_id:
            p_rows = db.execute(
                "SELECT platform_meta_json FROM posts WHERE profile_id=? AND COALESCE(deleted_at,'')='' AND updated_at >= ? ORDER BY updated_at DESC LIMIT 200",
                (profile_id, cutoff),
            ).fetchall()
            j_rows = db.execute(
                "SELECT selected_eagle_id FROM media_jobs WHERE profile_id=? AND COALESCE(selected_eagle_id,'')!='' AND updated_at >= ? ORDER BY updated_at DESC LIMIT 200",
                (profile_id, cutoff),
            ).fetchall()
        else:
            p_rows = db.execute(
                "SELECT platform_meta_json FROM posts WHERE COALESCE(deleted_at,'')='' AND updated_at >= ? ORDER BY updated_at DESC LIMIT 200",
                (cutoff,),
            ).fetchall()
            j_rows = db.execute(
                "SELECT selected_eagle_id FROM media_jobs WHERE COALESCE(selected_eagle_id,'')!='' AND updated_at >= ? ORDER BY updated_at DESC LIMIT 200",
                (cutoff,),
            ).fetchall()
    for r in p_rows:
        try:
            pm = json.loads(r["platform_meta_json"] or "{}")
        except Exception:
            pm = {}
        for eid in (pm.get("eagle_ids") or []):
            s = str(eid or "").strip()
            if s and s not in seen_set:
                seen_set.add(s)
                seen.append(s)
                if len(seen) >= limit:
                    return seen
    for r in j_rows:
        s = str(r["selected_eagle_id"] or "").strip()
        if s and s not in seen_set:
            seen_set.add(s)
            seen.append(s)
            if len(seen) >= limit:
                return seen
    return seen


def create_media_job(
    post_id: str,
    instruction: str = "",
    media_type: str = "any",
    funnel_role: str = "",
    customer_hint: str = "",
    exclude_eagle_ids: list[str] | None = None,
    mode: str = "suggest",
    eagle_folder_scope: str = "",
    created_by: str = "gemini",
    initial_status: str = "pending",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    post = get_post(post_id, db_path=db_path)
    pid = post["id"]
    prof_id = str(post.get("profile_id") or "")
    ch_id = str(post.get("channel_id") or "")
    plat = str(post.get("platform") or "")
    ref_code = str(post.get("ref_code") or "")

    scope = str(eagle_folder_scope or "").strip()
    if not scope and prof_id:
        try:
            prof = get_profile(prof_id, db_path=db_path)
            scope = str(prof.get("eagle_tag") or "").strip()
        except Exception:
            pass

    auto_excl = collect_recent_used_eagle_ids(profile_id=prof_id, days=30, limit=120, db_path=db_path)
    merged_excl: list[str] = []
    seen_e: set[str] = set()
    for eid in list(exclude_eagle_ids or []) + auto_excl:
        s = str(eid or "").strip()
        if s and s not in seen_e:
            seen_e.add(s)
            merged_excl.append(s)

    m_norm = str(mode or "suggest").strip().lower()
    if m_norm not in ("suggest", "commit"):
        m_norm = "suggest"
    mt_norm = str(media_type or "any").strip().lower()
    if mt_norm not in ("photo", "video", "any"):
        mt_norm = "any"
    st_norm = str(initial_status or "pending").strip().lower()
    if st_norm not in ("pending", "queued"):
        st_norm = "pending"

    jid = f"mjob_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    now = _now()
    prev_media = post.get("media") or []

    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO media_jobs(
                id, post_id, ref_code, profile_id, channel_id, platform, mode,
                instruction, media_type, funnel_role, customer_hint, eagle_folder_scope,
                exclude_eagle_ids_json, previous_media_json, status, created_by, created_at, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                jid,
                pid,
                ref_code,
                prof_id,
                ch_id,
                plat,
                m_norm,
                str(instruction or "").strip(),
                mt_norm,
                str(funnel_role or "").strip(),
                str(customer_hint or "").strip(),
                scope,
                json.dumps(merged_excl, ensure_ascii=False),
                json.dumps(prev_media, ensure_ascii=False),
                st_norm,
                str(created_by or "gemini").strip(),
                now,
                now,
            ),
        )
        row = db.execute("SELECT * FROM media_jobs WHERE id=?", (jid,)).fetchone()
    return _media_job_row_to_dict(row)


def get_media_job(job_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM media_jobs WHERE id=?", (str(job_id or "").strip(),)).fetchone()
    if not row:
        raise ValueError(f"Không tìm thấy media job '{job_id}'.")
    return _media_job_row_to_dict(row)


def claim_next_media_job(
    node_id: str = "mac_inverter",
    mode: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    nid = str(node_id or "mac_inverter").strip() or "mac_inverter"
    now = _now()
    with get_db(db_path) as db:
        if mode in ("suggest", "commit"):
            row = db.execute(
                """
                SELECT * FROM media_jobs
                WHERE status IN ('pending', 'queued') AND mode=?
                ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END, created_at ASC
                LIMIT 1
                """,
                (mode,),
            ).fetchone()
        else:
            row = db.execute(
                """
                SELECT * FROM media_jobs
                WHERE status IN ('pending', 'queued')
                ORDER BY CASE WHEN mode='suggest' THEN 0 ELSE 1 END,
                         CASE WHEN status='pending' THEN 0 ELSE 1 END,
                         created_at ASC
                LIMIT 1
                """
            ).fetchone()
        if not row:
            return None
        cur = db.execute(
            "UPDATE media_jobs SET status='running', target_node_id=?, updated_at=? WHERE id=? AND status IN ('pending', 'queued')",
            (nid, now, row["id"]),
        )
        if cur.rowcount == 0:
            return None
        updated = db.execute("SELECT * FROM media_jobs WHERE id=?", (row["id"],)).fetchone()
    return _media_job_row_to_dict(updated)


def save_media_job_suggestions(
    job_id: str,
    candidates: list[dict[str, Any]],
    error: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = _now()
    clean_cands: list[dict[str, Any]] = []
    for idx, c in enumerate(candidates or []):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("candidate_id") or f"cand_{idx + 1}").strip()
        clean_cands.append({
            "candidate_id": cid,
            "index": idx + 1,
            "eagle_id": str(c.get("eagle_id") or "").strip(),
            "media_type": str(c.get("media_type") or "photo").strip(),
            "thumb_url": str(c.get("thumb_url") or "").strip(),
            "title": str(c.get("title") or "").strip(),
            "tags": list(c.get("tags") or []),
            "duration_sec": c.get("duration_sec"),
            "score": c.get("score"),
            "note": str(c.get("note") or "").strip(),
        })

    new_status = "failed" if error else ("suggested" if clean_cands else "failed")
    err_msg = str(error or ("" if clean_cands else "Không tìm thấy ảnh/clip phù hợp trong Eagle.")).strip()[:300]

    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM media_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise ValueError(f"Không tìm thấy media job '{job_id}'.")
        db.execute(
            "UPDATE media_jobs SET candidates_json=?, status=?, error=?, updated_at=? WHERE id=?",
            (json.dumps(clean_cands, ensure_ascii=False), new_status, err_msg, now, job_id),
        )
        p_row = db.execute("SELECT platform_meta_json FROM posts WHERE id=?", (row["post_id"],)).fetchone()
        if p_row and clean_cands:
            try:
                pm = json.loads(p_row["platform_meta_json"] or "{}")
            except Exception:
                pm = {}
            pm["media_job_id"] = job_id
            pm["media_suggestions"] = clean_cands
            db.execute(
                "UPDATE posts SET platform_meta_json=?, updated_at=? WHERE id=?",
                (json.dumps(pm, ensure_ascii=False), now, row["post_id"]),
            )
        updated = db.execute("SELECT * FROM media_jobs WHERE id=?", (job_id,)).fetchone()
    return _media_job_row_to_dict(updated)


def request_media_job_commit(
    post_id: str,
    job_id: str = "",
    candidate_id: str = "",
    eagle_id: str = "",
    created_by: str = "gemini",
    initial_status: str = "pending",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    post = get_post(post_id, db_path=db_path)
    pid = post["id"]
    picked_cid = str(candidate_id or "").strip()
    picked_eid = str(eagle_id or "").strip()
    src_job = None

    with get_db(db_path) as db:
        if job_id:
            r = db.execute("SELECT * FROM media_jobs WHERE id=?", (job_id.strip(),)).fetchone()
            if r:
                src_job = _media_job_row_to_dict(r)
        if not src_job:
            r = db.execute(
                "SELECT * FROM media_jobs WHERE post_id=? AND status='suggested' ORDER BY updated_at DESC LIMIT 1",
                (pid,),
            ).fetchone()
            if r:
                src_job = _media_job_row_to_dict(r)

    if src_job and not picked_eid:
        cands = src_job.get("candidates") or []
        match = None
        if picked_cid:
            match = next(
                (c for c in cands if c.get("candidate_id") == picked_cid or str(c.get("index")) == picked_cid),
                None,
            )
        elif cands:
            match = cands[0]
        if match:
            picked_cid = str(match.get("candidate_id") or picked_cid)
            picked_eid = str(match.get("eagle_id") or "")

    if not picked_eid:
        raise ValueError("Thiếu eagle_id hoặc candidate_id hợp lệ để chốt media.")

    jid = f"mjob_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    now = _now()
    st_norm = "queued" if initial_status == "queued" else "pending"
    with get_db(db_path) as db:
        db.execute(
            """
            INSERT INTO media_jobs(
                id, post_id, ref_code, profile_id, channel_id, platform, mode,
                instruction, media_type, funnel_role, customer_hint, eagle_folder_scope,
                exclude_eagle_ids_json, candidate_id, selected_eagle_id, candidates_json,
                previous_media_json, status, created_by, created_at, updated_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                jid,
                pid,
                str(post.get("ref_code") or ""),
                str(post.get("profile_id") or ""),
                str(post.get("channel_id") or ""),
                str(post.get("platform") or ""),
                "commit",
                str((src_job or {}).get("instruction") or ""),
                str((src_job or {}).get("media_type") or "any"),
                str((src_job or {}).get("funnel_role") or ""),
                str((src_job or {}).get("customer_hint") or ""),
                str((src_job or {}).get("eagle_folder_scope") or ""),
                json.dumps((src_job or {}).get("exclude_eagle_ids") or [], ensure_ascii=False),
                picked_cid,
                picked_eid,
                json.dumps((src_job or {}).get("candidates") or [], ensure_ascii=False),
                json.dumps(post.get("media") or [], ensure_ascii=False),
                st_norm,
                str(created_by or "gemini").strip(),
                now,
                now,
            ),
        )
        row = db.execute("SELECT * FROM media_jobs WHERE id=?", (jid,)).fetchone()
    return _media_job_row_to_dict(row)


def complete_media_job_commit(
    job_id: str,
    media_items: list[dict[str, Any]],
    error: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = _now()
    clean_items = [m for m in (media_items or []) if isinstance(m, dict) and (m.get("url") or m.get("rel_path"))]
    ok = (not error) and bool(clean_items)
    new_status = "committed" if ok else "failed"
    err_msg = str(error or ("" if ok else "Chưa nhận được file media hợp lệ khi commit.")).strip()[:300]

    with get_db(db_path) as db:
        row = db.execute("SELECT * FROM media_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise ValueError(f"Không tìm thấy media job '{job_id}'.")
        db.execute(
            "UPDATE media_jobs SET status=?, error=?, updated_at=? WHERE id=?",
            (new_status, err_msg, now, job_id),
        )
        if ok:
            p_row = db.execute("SELECT media_json, platform_meta_json, next_actor FROM posts WHERE id=?", (row["post_id"],)).fetchone()
            if p_row:
                try:
                    pm = json.loads(p_row["platform_meta_json"] or "{}")
                except Exception:
                    pm = {}
                try:
                    prev_media = json.loads(p_row["media_json"] or "[]")
                except Exception:
                    prev_media = []
                if prev_media:
                    pm["previous_media"] = prev_media
                pm.pop("media_suggestions", None)
                pm["last_committed_job_id"] = job_id
                eids = [str(x) for x in (pm.get("eagle_ids") or []) if x]
                sel_eid = str(row["selected_eagle_id"] or "").strip()
                if sel_eid and sel_eid not in eids:
                    eids.append(sel_eid)
                pm["eagle_ids"] = eids[-20:]
                next_actor = "human" if p_row["next_actor"] == "anti" else p_row["next_actor"]
                db.execute(
                    "UPDATE posts SET media_json=?, platform_meta_json=?, next_actor=?, updated_at=? WHERE id=?",
                    (json.dumps(clean_items, ensure_ascii=False), json.dumps(pm, ensure_ascii=False), next_actor, now, row["post_id"]),
                )
        updated = db.execute("SELECT * FROM media_jobs WHERE id=?", (job_id,)).fetchone()
    return _media_job_row_to_dict(updated)


def revert_post_media(post_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    post = get_post(post_id, db_path=db_path)
    prev = None
    with get_db(db_path) as db:
        j_row = db.execute(
            "SELECT previous_media_json FROM media_jobs WHERE post_id=? AND mode='commit' AND status='committed' ORDER BY updated_at DESC LIMIT 1",
            (post["id"],),
        ).fetchone()
        if j_row and j_row["previous_media_json"]:
            try:
                parsed = json.loads(j_row["previous_media_json"])
                if isinstance(parsed, list) and parsed:
                    prev = parsed
            except Exception:
                pass
        if not prev:
            p_row = db.execute("SELECT platform_meta_json FROM posts WHERE id=?", (post["id"],)).fetchone()
            if p_row and p_row["platform_meta_json"]:
                try:
                    pm_raw = json.loads(p_row["platform_meta_json"])
                    if isinstance(pm_raw.get("previous_media"), list) and pm_raw["previous_media"]:
                        prev = pm_raw["previous_media"]
                except Exception:
                    pass
    if not prev:
        raise ValueError("Bài này chưa có bản media trước đó để khôi phục.")
    return update_post(post["id"], {"media": prev}, db_path=db_path)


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

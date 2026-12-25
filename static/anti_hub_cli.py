#!/usr/bin/env python3
"""
Khải Hoàn Content Hub — 3-Gear Adaptive Content Engine (`anti_hub_cli.py`)
==========================================================================
Unified zero-reload CLI powering 3 natural-language production scales:
  • GEAR 1 (Today / 1–2 posts, <60s)       : `brief-and-pick` / `prepare-pack --days 1` -> `publish-review`
  • GEAR 2 (1 Page × Week = 7 posts, ~2.5m): `prepare-pack --days 7` (anti-collision 7-format & 7-preset
                                             rotation + pre-reserved Eagle photos + 1 single combined
                                             `pack_visual_sheet.jpg` for 1-call Gate #0 QA) -> `publish-batch`
  • GEAR 3 (10–100 Pages Matrix Plan & Run): `plan-matrix` (staggered times, cross-page topic/format
                                             de-confliction, live `hot_threads` customer voice) -> `push-plan`
                                             -> parallel worker `publish-batch`!
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_HUB_URL = "https://hub.khaihoanderma.com"
LAN_HUB_URL = "http://192.168.1.140:8896"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

BRIDGE_DIR = Path.home() / ".contenthub_bridge"
CLIENT_CFG = BRIDGE_DIR / "anti_client.json"
BRIDGE_CFG = BRIDGE_DIR / "bridge_config.json"
EAGLE_DB = BRIDGE_DIR / "eagle_media_index.db"

MCP_CFG_MAIN = Path.home() / ".gemini" / "config" / "mcp_config.json"
MCP_CFG_LEGACY = Path.home() / ".gemini" / "antigravity" / "mcp_config.json"
SKILL_FB_DIR = Path.home() / ".gemini" / "config" / "skills" / "fb-creative-studio"

FORBIDDEN_CLAIMS = [
    "trị dứt điểm", "cam kết 100%", "khỏi 100%", "hết sạch hoàn toàn",
    "vĩnh viễn", "thần tốc", "cấp tốc 1 đêm", "bào mòn", "lột tẩy",
]

AI_MARKERS = [
    b"caBX", b"c2pa", b"C2PA", b"OpenAI", b"trainedAlgorithmicMedia",
    b"ChatGPT", b"DALL-E", b"Google AI", b"Imagen", b"Exif",
    b"Photoshop", b"http://ns.adobe.com",
]

# 7 rotating content formats & mobile photo presets so adjacent days/pages NEVER feel repetitive
ROTATING_FORMATS = [
    ("Dược sĩ soi nhãn — Giải mã hoạt chất", "knowledge", ("sanpham", "khonggian")),
    ("Chuyện thật 1 ca đứng quầy (Kể chuyện đời thường, ít bullet)", "before_after", ("dathat", "tuvan")),
    ("Hậu trường vô khuẩn & Giải phẫu quy trình Clinic", "knowledge", ("clinic", "dathat")),
    ("Bóc lầm tưởng Đúng vs Sai khi tự chăm da tại nhà", "knowledge", ("infographic", "sanpham", "dathat")),
    ("Hỏi nhanh – Đáp gọn cùng Dược sĩ Khải Hoàn", "lifestyle", ("tuvan", "khonggian", "sanpham")),
    ("Phân tích nền da thật & Nhịp phục hồi an toàn", "before_after", ("dathat", "clinic")),
    ("Checklist tối giản Routine theo thời tiết / dịp lễ", "lifestyle", ("sanpham", "infographic")),
]

ROTATING_PRESETS: list[tuple[str, int, tuple[str, ...]]] = [
    ("2A", 2, ("square", "portrait_4x5")),
    ("1V", 1, ("portrait_4x5", "portrait_tall")),
    ("3B", 3, ("portrait_tall", "portrait_4x5", "square")),
    ("1S", 1, ("square", "portrait_4x5")),
    ("2A", 2, ("portrait_4x5", "square")),
    ("4A", 4, ("square", "portrait_4x5", "landscape")),
    ("3A", 3, ("landscape", "square", "portrait_4x5")),
]

# Staggered golden posting times for up to 12+ pages so multi-page projects never blast Meta at the same minute
STAGGERED_SLOTS = [
    "08:30", "09:15", "10:30", "11:45", "13:30", "14:45",
    "16:00", "17:15", "18:30", "19:45", "20:15", "21:00",
]

KNOWN_CHANNEL_DEFAULTS: dict[str, tuple[str, str, list[str]]] = {
    "ch_fb_khsk_pt": ("08:30", "Gần gũi khách địa phương Phan Thiết, đời thường nắng gió biển, thực tế dễ áp dụng", ["dathat", "tuvan", "sanpham"]),
    "ch_fb_clinic": ("09:15", "Chuẩn y khoa Spa Clinic, soi da tầng sâu, vô khuẩn, giải phẫu quy trình & phục hồi", ["clinic", "dathat", "tuvan"]),
    "ch_fb_derma": ("17:00", "Dược sĩ chuyên sâu hoạt chất dược mỹ phẩm (Retinal, BHA, AHA, Azelaic, B5, Ceramide)", ["sanpham", "infographic", "dathat"]),
    "ch_fb_nhathuoc_pt": ("20:00", "Dược sĩ đứng quầy 01 Vạn Thuỷ Tú Phan Thiết, hỏi-đáp ngắn gọn, cảnh báo sai lầm tự bôi thuốc", ["sanpham", "khonggian", "tuvan"]),
}


def _find_local_indexer() -> Path | None:
    candidates = [
        Path(__file__).resolve().parent.parent / "local_agent" / "eagle_media_indexer.py",
        Path("/Users/macmini/.gemini/antigravity/scratch/khaihoan-content-hub/local_agent/eagle_media_indexer.py"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def _pick_fastest_runtime_url(configured_url: str) -> str:
    """Use ultra-fast 0.25s LAN Xeon direct path when on office LAN, else configured HTTPS URL."""
    if "khaihoanderma.com" in configured_url or "192.168.1." in configured_url:
        try:
            with socket.create_connection(("192.168.1.140", 8896), timeout=0.25):
                return LAN_HUB_URL
        except Exception:
            pass
    return configured_url.rstrip("/")


def _load_json(p: Path) -> dict[str, Any]:
    try:
        if p.is_file():
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
    except Exception:
        pass
    return {}


def resolve_credentials(token_arg: str = "", url_arg: str = "") -> tuple[str, str, str]:
    """Return (base_url, mcp_token, upload_pat_token)."""
    cli_cfg = _load_json(CLIENT_CFG)
    br_cfg = _load_json(BRIDGE_CFG)
    mcp_cfg = _load_json(MCP_CFG_MAIN) or _load_json(MCP_CFG_LEGACY)
    ch_entry = (mcp_cfg.get("mcpServers") or {}).get("content-hub") or {}
    mcp_hdr_tok = str((ch_entry.get("headers") or {}).get("Authorization") or "").replace("Bearer ", "").strip()

    base_url = (
        url_arg
        or str(cli_cfg.get("hub_url") or "")
        or str(ch_entry.get("url") or ch_entry.get("serverUrl") or "").replace("/mcp", "")
        or DEFAULT_HUB_URL
    ).rstrip("/")
    if "127.0.0.1:8896" in base_url:
        base_url = DEFAULT_HUB_URL

    primary_tok = (
        token_arg
        or str(cli_cfg.get("token") or "")
        or mcp_hdr_tok
        or str(br_cfg.get("api_token") or "")
    ).strip()

    pat_tok = primary_tok if primary_tok.startswith("ch_pat_") else str(br_cfg.get("api_token") or primary_tok).strip()
    return base_url, primary_tok, pat_tok


class HubMCPClient:
    """Zero-dependency Streamable HTTP MCP client that works immediately without IDE reload."""

    def __init__(self, base_url: str, token: str):
        fast_base = _pick_fastest_runtime_url(base_url)
        self.mcp_url = f"{fast_base}/mcp"
        self.base_url = fast_base
        self.token = token
        self.session_id = ""
        self._id = 0

    def _post(self, payload: dict[str, Any], timeout: float = 20.0) -> tuple[dict[str, Any], Any]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": UA,
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            headers["mcp-session-id"] = self.session_id
        req = urllib.request.Request(
            self.mcp_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            sid = resp.headers.get("mcp-session-id")
            if sid:
                self.session_id = sid
            raw = resp.read().decode("utf-8", errors="replace").strip()
            if not raw:
                return dict(resp.headers), {}
            if raw.startswith("event:") or "\ndata:" in raw:
                data_lines = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")]
                raw = data_lines[-1] if data_lines else "{}"
            return dict(resp.headers), json.loads(raw)

    def ensure_init(self) -> None:
        if self.session_id:
            return
        self._id += 1
        self._post({
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "anti-3gear-cli", "version": "3.0"},
            },
        })
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, timeout=5.0)
        except Exception:
            pass

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 25.0) -> Any:
        self.ensure_init()
        self._id += 1
        _, body = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            },
            timeout=timeout,
        )
        if "error" in body:
            raise RuntimeError(f"MCP error calling {name}: {body['error']}")
        res = body.get("result") or {}
        if res.get("isError"):
            raise RuntimeError(f"Tool {name} failed: {res}")
        for blk in (res.get("content") or []):
            if blk.get("type") == "text":
                txt = blk.get("text", "")
                try:
                    return json.loads(txt)
                except Exception:
                    return txt
        return res


def _merge_mcp_config(cfg_path: Path, base_url: str, token: str, legacy_keys: bool = False) -> None:
    cfg = _load_json(cfg_path)
    servers = cfg.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    entry: dict[str, Any] = {
        "url": f"{base_url.rstrip('/')}/mcp",
        "headers": {"Authorization": f"Bearer {token}"},
    }
    if legacy_keys:
        entry["serverUrl"] = entry["url"]
        entry["type"] = "streamable-http"
    servers["content-hub"] = entry
    cfg["mcpServers"] = servers
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _extract_token_and_url_from_any(raw_input: str, token_arg: str, url_arg: str) -> tuple[str, str]:
    tok = token_arg.strip()
    url = url_arg.strip()
    if raw_input:
        txt = Path(raw_input).read_text(encoding="utf-8") if os.path.isfile(raw_input) else raw_input
        if not tok:
            m = re.search(r"\b(ch_(?:pat|mcp|oat)_[A-Za-z0-9_\-]+)", txt)
            if m:
                tok = m.group(1)
        if not url:
            m2 = re.search(r"(https?://[A-Za-z0-9.\-:]+)/mcp", txt)
            if m2:
                url = m2.group(1)
    return (url or DEFAULT_HUB_URL).rstrip("/"), tok


def _fetch_live_customer_voice_bank(client: HubMCPClient, profile_id: str = "khai_hoan", limit: int = 8) -> dict[str, Any]:
    """Pull real Vietnamese customer pain-point language from Hot Threads + weekly [DAILY_LEARNINGS] on Hub."""
    voice_snippets: list[str] = []
    try:
        ht = client.call_tool("hub_list_hot_threads", {"status": "all", "limit": 20})
        for it in (ht.get("items") or []):
            txt = re.sub(r"\s*Translate\s*$", "", str(it.get("content") or "")).strip()
            low = txt.lower()
            # Skip competitor spam ads so only genuine Vietnamese consumer voice enters our bank!
            if not txt or len(txt) < 25 or any(ad in low for ad in ("đồng giá", "ưu đãi đặc biệt", "inbox ngay", "giảm giá", "#599k", "liên hệ")):
                continue
            voice_snippets.append(txt[:220])
            if len(voice_snippets) >= limit:
                break
    except Exception:
        pass

    daily_learnings: list[str] = []
    try:
        sk_raw = client.call_tool("hub_list_skills", {"platform": "fb"})
        sk_list = sk_raw.get("skills", sk_raw) if isinstance(sk_raw, dict) else sk_raw
        for s in (sk_list if isinstance(sk_list, list) else []):
            dl = str(s.get("daily_learnings") or "").strip()
            if dl:
                daily_learnings.append(f"[{s.get('id')}] {dl[:350]}")
    except Exception:
        pass

    return {
        "real_customer_questions_from_threads": voice_snippets,
        "weekly_trend_learnings": daily_learnings,
    }


def _collect_used_eagle_ids_by_scope(all_posts: list[dict[str, Any]], channel_id: str, days: int = 30) -> tuple[set[str], set[str]]:
    """
    Scale-ready 10..100 Page Eagle deduplication:
      - `hard_exclude`: Used on THIS EXACT channel within `days` (strictly forbidden to repeat on same page).
      - `soft_recent_global`: Used on OTHER sibling channels within 14 days (deprioritized when fresh photos exist,
        but allowed with `vary_media` crop/tone variance when scaling across 10-100 pages).
    """
    cutoff_30 = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    cutoff_14 = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    hard_same_ch: set[str] = set()
    soft_other_ch: set[str] = set()
    for p in all_posts:
        if p.get("status") == "trashed":
            continue
        sdate = str(p.get("scheduled_date") or "")
        p_ch = str(p.get("channel_id") or "")
        eids: list[str] = []
        if p.get("eagle_id"):
            eids.append(str(p["eagle_id"]))
        for m in (p.get("media") or []):
            if isinstance(m, dict) and m.get("eagle_id"):
                eids.append(str(m["eagle_id"]))
        for eid in eids:
            if not eid:
                continue
            if p_ch == channel_id and (not sdate or sdate >= cutoff_30):
                hard_same_ch.add(eid)
            elif p_ch != channel_id and (not sdate or sdate >= cutoff_14):
                soft_other_ch.add(eid)
    return hard_same_ch, soft_other_ch


def _reserve_local_eagle_for_slot(
    conn: sqlite3.Connection,
    pools: tuple[str, ...],
    preferred_aspects: tuple[str, ...],
    needed_count: int,
    hard_exclude: set[str],
    soft_deprioritize: set[str],
) -> list[dict[str, Any]]:
    """ Deterministically reserve `needed_count` sharp, hydrated real photos (preferring same session for multi-photo!) """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(eagle_photos)").fetchall()}
    ss_clause = " AND COALESCE(suspect_screenshot, 0) = 0" if "suspect_screenshot" in cols else ""
    ph = ",".join("?" * len(pools))
    rows = conn.execute(
        f"SELECT eagle_id, name, width, height, aspect_bucket, blur_score, vision_status, vision_pool, "
        f"vision_star, star, vision_summary, is_curated, session_id, full_path, thumb_path "
        f"FROM eagle_photos "
        f"WHERE hydrated_full=1 AND is_cluster_rep=1 AND quality_tier IN ('A_hero_rep','B_usable_rep') "
        f"AND COALESCE(vision_pool,'') != 'reject'{ss_clause} "
        f"ORDER BY CASE WHEN vision_pool IN ({ph}) THEN 2 WHEN vision_status='verified' THEN 1 ELSE 0 END DESC, "
        f"CASE WHEN vision_status='verified' THEN 1 ELSE 0 END DESC, "
        f"MAX(vision_star, star) DESC, is_curated DESC, blur_score DESC LIMIT 220",
        tuple(pools),
    ).fetchall()

    avail = [dict(r) for r in rows if r["eagle_id"] not in hard_exclude]
    # Sort so fresh (not in soft_deprioritize) & matching aspect surface first
    avail.sort(
        key=lambda r: (
            1 if r["eagle_id"] not in soft_deprioritize else 0,
            2 if r["vision_pool"] in pools else (1 if r["vision_status"] == "verified" else 0),
            1 if r["aspect_bucket"] in preferred_aspects else 0,
            max(int(r["vision_star"] or 0), int(r["star"] or 0)),
            float(r["blur_score"] or 0.0),
        ),
        reverse=True,
    )

    chosen: list[dict[str, Any]] = []
    if needed_count >= 2:
        # Try to pick a cohesive session group first so lighting matches across slots!
        by_sess: dict[str, list[dict[str, Any]]] = {}
        for r in avail[:80]:
            by_sess.setdefault(r["session_id"] or r["eagle_id"], []).append(r)
        for grp in by_sess.values():
            if len(grp) >= needed_count and any(x["vision_pool"] in pools for x in grp):
                chosen = grp[:needed_count]
                break
    if not chosen:
        chosen = avail[:needed_count]

    for c in chosen:
        hard_exclude.add(c["eagle_id"])
    return [
        {
            "eagle_id": c["eagle_id"],
            "dim": f"{c['width']}x{c['height']}",
            "aspect": c["aspect_bucket"],
            "pool": c["vision_pool"] or "unclassified",
            "verified": c["vision_status"] == "verified",
            "star": max(int(c["vision_star"] or 0), int(c["star"] or 0)),
            "session": c["session_id"],
            "summary": c["vision_summary"] or c["name"][:48],
            "path": c["full_path"],
            "thumb_path": c["thumb_path"],
        }
        for c in chosen
    ]


def _render_batch_visual_sheet(slot_entries: list[dict[str, Any]], out_path: Path) -> str:
    """Render 1 single numbered Contact Sheet across ALL slots in a week/multi-page pack for 1-call Gate #0 QA!"""
    try:
        from PIL import Image, ImageDraw, ImageOps  # type: ignore
    except ImportError:
        return ""
    tiles: list[tuple[str, str]] = []
    for sl in slot_entries:
        tag_prefix = f"{sl['date'][5:]} {sl['preset']}"
        for idx, ph in enumerate(sl.get("reserved_photos") or [], 1):
            src = ph.get("thumb_path") or ph.get("path") or ""
            if src and os.path.isfile(src):
                tiles.append((f"{tag_prefix}#{idx} {ph['eagle_id'][:7]}", src))
    if not tiles:
        return ""
    cols = min(5, max(2, math.ceil(math.sqrt(len(tiles)))))
    rows_n = math.ceil(len(tiles) / cols)
    tile = 280
    lbl_h = 24
    pad = 5
    W = cols * (tile + pad) + pad
    H = rows_n * (tile + lbl_h + pad) + pad
    canvas = Image.new("RGB", (W, H), (15, 18, 25))
    draw = ImageDraw.Draw(canvas)
    for i, (label, src) in enumerate(tiles):
        r, c = divmod(i, cols)
        x = pad + c * (tile + pad)
        y = pad + r * (tile + lbl_h + pad)
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                canvas.paste(ImageOps.fit(im, (tile, tile), method=Image.Resampling.LANCZOS), (x, y))
        except Exception:
            draw.rectangle([x, y, x + tile, y + tile], fill=(50, 25, 25))
        draw.rectangle([x + 3, y + 3, x + 38, y + 21], fill=(14, 165, 233))
        draw.text((x + 6, y + 6), f"T{i+1:02d}", fill=(255, 255, 255))
        draw.text((x + 3, y + tile + 5), label[:30], fill=(226, 232, 240))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, "JPEG", quality=84, optimize=True)
    return str(out_path)


def _fetch_brief_summary(client: HubMCPClient, date_str: str, profile_id: str = "khai_hoan") -> dict[str, Any]:
    profs_raw = client.call_tool("hub_list_profiles", {})
    profs = profs_raw.get("profiles", profs_raw) if isinstance(profs_raw, dict) else profs_raw
    allowed_channels = []
    target_pid = profile_id
    if isinstance(profs, list) and profs:
        if not any(p.get("id") == target_pid for p in profs):
            target_pid = profs[0].get("id", profile_id)
        for p in profs:
            for ch in (p.get("channels") or []):
                if ch.get("active", True) is not False:
                    allowed_channels.append({
                        "profile_id": p.get("id"),
                        "channel_id": ch.get("id"),
                        "platform": ch.get("platform"),
                        "name": ch.get("name"),
                        "persona": ch.get("persona", ""),
                        "has_token": bool(ch.get("has_token") or ch.get("fb_page_access_token")),
                    })

    posts_raw = client.call_tool("hub_list_posts", {"profile_id": target_pid, "date": date_str})
    today_posts = posts_raw.get("posts", posts_raw.get("items", posts_raw)) if isinstance(posts_raw, dict) else posts_raw
    if not isinstance(today_posts, list):
        today_posts = []

    covered_ch = {str(p.get("channel_id") or "") for p in today_posts if p.get("status") != "trashed"}
    missing_fb = [
        {k: v for k, v in ch.items() if k != "persona"}
        for ch in allowed_channels
        if ch["platform"] == "fb" and ch["channel_id"] not in covered_ch
    ]
    return {
        "ok": True,
        "date": date_str,
        "profile_id": target_pid,
        "allowed_channels_count": len(allowed_channels),
        "allowed_channels": [{k: v for k, v in ch.items() if k != "persona"} for ch in allowed_channels],
        "today_posts": [
            {
                "code": p.get("code") or p.get("id"),
                "channel_id": p.get("channel_id"),
                "status": p.get("status"),
                "scheduled_time": p.get("scheduled_time"),
                "title": p.get("title"),
            }
            for p in today_posts
        ],
        "missing_fb_channels_today": missing_fb,
        "local_eagle_20k_ready": EAGLE_DB.is_file(),
    }


def cmd_connect(args: argparse.Namespace) -> None:
    t0 = dt.datetime.now()
    base_url, tok = _extract_token_and_url_from_any(args.from_input, args.token, args.url)
    if not tok:
        _, tok, _ = resolve_credentials()
    if not tok:
        raise SystemExit("ERROR: Missing token (pass --token ch_pat_... or --from-input '<json or .md path>')")

    _merge_mcp_config(MCP_CFG_MAIN, base_url, tok, legacy_keys=False)
    if MCP_CFG_LEGACY.exists() or MCP_CFG_LEGACY.parent.exists():
        _merge_mcp_config(MCP_CFG_LEGACY, base_url, tok, legacy_keys=True)

    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    CLIENT_CFG.write_text(
        json.dumps({"hub_url": base_url, "token": tok, "updated_at": dt.datetime.now().isoformat()}, indent=2),
        encoding="utf-8",
    )

    client = HubMCPClient(base_url, tok)
    skill_synced = False
    skill_file = SKILL_FB_DIR / "SKILL.md"
    if not skill_file.is_file():
        try:
            sk_raw = client.call_tool("hub_list_skills", {"platform": "fb"})
            sk_list = sk_raw.get("skills", sk_raw) if isinstance(sk_raw, dict) else sk_raw
            for s in (sk_list if isinstance(sk_list, list) else []):
                if s.get("id") == "skill_fb_creative_format" and s.get("prompt_guide"):
                    SKILL_FB_DIR.mkdir(parents=True, exist_ok=True)
                    skill_file.write_text(
                        f"---\nname: fb-creative-studio\ndescription: {s.get('description', 'FB Creative Studio')}\n---\n\n{s['prompt_guide']}\n",
                        encoding="utf-8",
                    )
                    skill_synced = True
                    break
        except Exception:
            pass

    today = args.date or dt.date.today().isoformat()
    brief = _fetch_brief_summary(client, today, args.profile_id)
    brief["connected_url"] = base_url
    brief["mcp_configs_updated"] = [str(MCP_CFG_MAIN), str(MCP_CFG_LEGACY)]
    brief["skill_ready"] = skill_file.is_file() or skill_synced
    brief["runtime_endpoint"] = client.base_url
    brief["elapsed_s"] = round((dt.datetime.now() - t0).total_seconds(), 2)
    print(json.dumps(brief, ensure_ascii=False, indent=2))


def cmd_brief_and_pick(args: argparse.Namespace) -> None:
    base_url, tok, _ = resolve_credentials(args.token, args.url)
    client = HubMCPClient(base_url, tok)
    today = args.date or dt.date.today().isoformat()

    all_posts_raw = client.call_tool("hub_list_posts", {"profile_id": args.profile_id})
    all_posts = all_posts_raw.get("posts", all_posts_raw.get("items", all_posts_raw)) if isinstance(all_posts_raw, dict) else all_posts_raw
    if not isinstance(all_posts, list):
        all_posts = []
    ch_recent = [
        {
            "code": p.get("code") or p.get("id"),
            "date": p.get("scheduled_date"),
            "status": p.get("status"),
            "title": p.get("title"),
            "preset": (p.get("platform_meta") or {}).get("layout_preset", p.get("post_format")),
            "hook": " ".join((p.get("caption") or "").splitlines()[:2])[:130],
        }
        for p in all_posts
        if (not args.channel or p.get("channel_id") == args.channel) and p.get("status") != "trashed"
    ]
    ch_recent.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    voice_bank = _fetch_live_customer_voice_bank(client, args.profile_id, limit=6)

    indexer = _find_local_indexer()
    candidates: list[dict[str, Any]] = []
    media_mode = "none"
    if EAGLE_DB.is_file() and indexer:
        media_mode = "local_eagle_20k"
        hard_excl, _ = _collect_used_eagle_ids_by_scope(all_posts, args.channel, days=30)
        cmd = [sys.executable, str(indexer), "query", "--limit", str(args.limit)]
        if args.pool:
            cmd += ["--pool", args.pool]
        if args.keyword:
            cmd += ["--keyword", args.keyword]
        if args.aspect:
            cmd += ["--aspect", args.aspect]
        if hard_excl:
            cmd += ["--exclude", ",".join(sorted(hard_excl))]
        if args.same_session:
            cmd += ["--same-session"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            parsed = json.loads(proc.stdout)
            candidates = parsed.get("items") or []
    else:
        media_mode = "remote_mac_inverter"
        post_id = args.post_id
        if not post_id:
            created = client.call_tool("hub_upsert_post", {
                "profile_id": args.profile_id,
                "platform": "fb",
                "channel_id": args.channel,
                "scheduled_date": today,
                "status": "draft",
                "title": f"[Đang soạn] {args.channel or args.profile_id} ({today})",
                "next_actor": "anti",
            })
            post_id = created.get("code") or created.get("id") or ""
        if post_id:
            sug = client.call_tool("hub_request_media_change", {
                "post_id": post_id,
                "instruction": args.keyword or args.pool or "Ảnh chụp thật sắc nét tại Khải Hoàn Skincare",
                "media_type": "photo",
                "mode": "suggest",
            })
            dl_dir = Path(args.download_dir or "/tmp/ch_eagle_candidates")
            dl_dir.mkdir(parents=True, exist_ok=True)
            for c in (sug.get("candidates") or [])[: args.limit]:
                turl = str(c.get("thumb_url") or "")
                full_turl = turl if turl.startswith("http") else f"{client.base_url}{turl}"
                local_fp = ""
                if turl:
                    dest = dl_dir / f"{post_id}_{c['candidate_id']}_{c['eagle_id']}.jpg"
                    try:
                        req = urllib.request.Request(full_turl, headers={"User-Agent": UA, "Authorization": f"Bearer {tok}"})
                        with urllib.request.urlopen(req, timeout=10) as r:
                            dest.write_bytes(r.read())
                        local_fp = str(dest)
                    except Exception:
                        pass
                c["local_thumb_path"] = local_fp
                c["draft_post_id"] = post_id
                candidates.append(c)

    print(json.dumps({
        "ok": True,
        "date": today,
        "channel_id": args.channel,
        "recent_posts_on_channel": ch_recent[:6],
        "live_customer_voice": voice_bank,
        "media_mode": media_mode,
        "candidates_count": len(candidates),
        "candidates": candidates,
    }, ensure_ascii=False, indent=2))


def cmd_prepare_pack(args: argparse.Namespace) -> None:
    """
    GEAR 2 & GEAR 3B Builder:
    Prepares a complete Anti-Collision Production Pack for 1..N Pages across 1..14 Days:
      - Rotates Format Styles & Mobile Layout Presets so adjacent days/pages never repeat
      - Pre-reserves non-colliding real Eagle photos for every slot
      - Renders 1 single combined `pack_visual_sheet.jpg` for 1-call Gate #0 visual inspection
      - Bundles real Vietnamese customer questions from `hot_threads` + channel history!
    """
    t0 = dt.datetime.now()
    base_url, tok, _ = resolve_credentials(args.token, args.url)
    client = HubMCPClient(base_url, tok)
    start_d = dt.date.fromisoformat(args.start_date) if args.start_date else dt.date.today()
    days = max(1, min(int(args.days), 31))

    profs_raw = client.call_tool("hub_list_profiles", {})
    profs = profs_raw.get("profiles", profs_raw) if isinstance(profs_raw, dict) else profs_raw
    ch_meta: dict[str, dict[str, Any]] = {}
    for p in (profs if isinstance(profs, list) else []):
        if p.get("id") == args.profile_id:
            for ch in (p.get("channels") or []):
                if ch.get("platform") == "fb" and ch.get("active", True) is not False:
                    ch_meta[ch["id"]] = ch

    if args.channels and args.channels.lower() != "all":
        req_channels = [c.strip() for c in args.channels.split(",") if c.strip()]
    else:
        req_channels = [cid for cid, cm in ch_meta.items() if cm.get("has_token") or cm.get("fb_page_access_token")] or list(ch_meta.keys())

    all_posts_raw = client.call_tool("hub_list_posts", {"profile_id": args.profile_id})
    all_posts = all_posts_raw.get("posts", all_posts_raw.get("items", all_posts_raw)) if isinstance(all_posts_raw, dict) else all_posts_raw
    if not isinstance(all_posts, list):
        all_posts = []

    voice_bank = _fetch_live_customer_voice_bank(client, args.profile_id, limit=10)
    conn = sqlite3.connect(str(EAGLE_DB)) if EAGLE_DB.is_file() else None
    if conn:
        conn.row_factory = sqlite3.Row

    # Track in-flight batch reservations so NO two slots in the same pack ever share an eagle_id!
    in_flight_reserved: set[str] = set()
    slots: list[dict[str, Any]] = []
    recent_by_channel: dict[str, list[dict[str, Any]]] = {}

    for ch_idx, cid in enumerate(req_channels):
        def_time, def_persona, def_pools = KNOWN_CHANNEL_DEFAULTS.get(
            cid,
            (STAGGERED_SLOTS[ch_idx % len(STAGGERED_SLOTS)], str((ch_meta.get(cid) or {}).get("persona") or "Chuyên nghiệp, thực tế, chuẩn E-E-A-T"), ["dathat", "sanpham", "clinic"]),
        )
        ch_posts = [p for p in all_posts if p.get("channel_id") == cid and p.get("status") != "trashed"]
        ch_posts.sort(key=lambda x: str(x.get("scheduled_date") or ""), reverse=True)
        recent_by_channel[cid] = [
            {"date": p.get("scheduled_date"), "title": p.get("title"), "hook": " ".join((p.get("caption") or "").splitlines()[:2])[:110]}
            for p in ch_posts[:6]
        ]
        existing_dates = {
            str(p.get("scheduled_date") or ""): p
            for p in ch_posts
            if p.get("status") in ("review", "approved", "posted")
        }
        hard_excl, soft_other = _collect_used_eagle_ids_by_scope(all_posts, cid, days=30)
        hard_excl |= in_flight_reserved

        for d_off in range(days):
            d_iso = (start_d + dt.timedelta(days=d_off)).isoformat()
            if d_iso in existing_dates and not args.include_existing:
                continue
            # Offset format & preset by (ch_idx * 2 + d_off) so sibling pages on the same day NEVER share format or preset!
            rot_idx = (ch_idx * 2 + d_off) % len(ROTATING_FORMATS)
            pre_idx = (ch_idx * 3 + d_off) % len(ROTATING_PRESETS)
            fmt_name, pillar, fmt_pools = ROTATING_FORMATS[rot_idx]
            preset_code, photo_cnt, pref_aspects = ROTATING_PRESETS[pre_idx]
            # Merge channel-preferred pools with format pools
            merged_pools = tuple(dict.fromkeys(list(fmt_pools) + list(def_pools)))

            reserved_photos: list[dict[str, Any]] = []
            if conn is not None:
                reserved_photos = _reserve_local_eagle_for_slot(
                    conn, merged_pools, pref_aspects, photo_cnt, hard_excl, soft_other
                )
                for rp in reserved_photos:
                    in_flight_reserved.add(rp["eagle_id"])
                # Auto-downgrade preset if fewer clean photos matched!
                if len(reserved_photos) == 1 and photo_cnt > 1:
                    preset_code = "1V" if "portrait" in reserved_photos[0]["aspect"] else "1S"
                elif len(reserved_photos) == 2 and photo_cnt > 2:
                    preset_code = "2A"

            slots.append({
                "slot_index": len(slots) + 1,
                "channel_id": cid,
                "channel_name": (ch_meta.get(cid) or {}).get("name", cid),
                "persona": def_persona,
                "date": d_iso,
                "time": def_time if len(req_channels) <= 4 else STAGGERED_SLOTS[ch_idx % len(STAGGERED_SLOTS)],
                "pillar": pillar,
                "assigned_format_style": fmt_name,
                "preset": preset_code,
                "reserved_eagle_ids": [x["eagle_id"] for x in reserved_photos],
                "reserved_photos": [
                    {k: v for k, v in x.items() if k != "thumb_path"}
                    for x in reserved_photos
                ],
            })

    if conn is not None:
        conn.close()

    out_dir = Path(args.out_dir or f"/tmp/ch_pack_{start_d.isoformat()}")
    out_dir.mkdir(parents=True, exist_ok=True)
    sheet_fp = _render_batch_visual_sheet(slots, out_dir / "pack_visual_sheet.jpg") if slots else ""
    pack_json_fp = out_dir / "pack_manifest.json"

    result = {
        "ok": True,
        "profile_id": args.profile_id,
        "channels": req_channels,
        "start_date": start_d.isoformat(),
        "days": days,
        "slots_count": len(slots),
        "pack_visual_sheet": sheet_fp,
        "pack_manifest_path": str(pack_json_fp),
        "live_customer_voice": voice_bank,
        "recent_posts_by_channel": recent_by_channel,
        "slots": slots,
        "elapsed_s": round((dt.datetime.now() - t0).total_seconds(), 2),
    }
    pack_json_fp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_push_plan(args: argparse.Namespace) -> None:
    """GEAR 3A Publisher: Push 10..300 planned draft slots to Hub in chunks of 15 in ~2 seconds."""
    t0 = dt.datetime.now()
    base_url, tok, _ = resolve_credentials(args.token, args.url)
    client = HubMCPClient(base_url, tok)
    items = json.loads(Path(args.plan_json).read_text(encoding="utf-8"))
    if isinstance(items, dict):
        items = items.get("items") or items.get("slots") or []
    if not isinstance(items, list) or not items:
        raise SystemExit("ERROR: --plan-json must contain a non-empty list of plan items.")

    created_codes: list[str] = []
    for i in range(0, len(items), 15):
        chunk = items[i : i + 15]
        normalized = []
        for it in chunk:
            normalized.append({
                "profile_id": it.get("profile_id") or args.profile_id,
                "platform": it.get("platform") or "fb",
                "channel_id": it.get("channel_id") or "",
                "scheduled_date": it.get("scheduled_date") or it.get("date") or "",
                "scheduled_time": it.get("scheduled_time") or it.get("time") or "09:00",
                "pillar": it.get("pillar") or "knowledge",
                "title": it.get("title") or "",
                "caption": it.get("caption") or "",
                "first_comment": it.get("first_comment") or "",
                "photo_brief": it.get("photo_brief") or "",
                "angle_note": it.get("angle_note") or it.get("assigned_format_style") or "",
                "cluster_id": it.get("cluster_id") or "",
                "cluster_topic": it.get("cluster_topic") or "",
                "status": it.get("status") or "draft",
                "next_actor": it.get("next_actor") or "anti",
            })
        res = client.call_tool("hub_batch_create_posts", {"items": normalized})
        for p in (res.get("created") or res.get("items") or []):
            if isinstance(p, dict):
                created_codes.append(str(p.get("code") or p.get("id") or ""))

    print(json.dumps({
        "ok": True,
        "pushed_slots": len(items),
        "created_codes": created_codes,
        "elapsed_s": round((dt.datetime.now() - t0).total_seconds(), 2),
    }, ensure_ascii=False, indent=2))


def validate_eeat_caption(title: str, caption: str, first_comment: str) -> list[str]:
    errs: list[str] = []
    if len(title.strip()) > 95:
        errs.append(f"TITLE quá dài ({len(title)} ký tự > 95).")
    lines = [ln for ln in caption.strip().splitlines()]
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if len(non_empty) < 2:
        errs.append("CAPTION quá ngắn (cần tối thiểu Hook + thân bài).")
    hook_lines: list[str] = []
    for ln in lines:
        if not ln.strip():
            if hook_lines:
                break
            continue
        hook_lines.append(ln.strip())
        if len(hook_lines) == 2:
            break
    hook_txt = "\n".join(hook_lines)
    if len(hook_txt) > 125:
        errs.append(f"HOOK 2 dòng đầu dài {len(hook_txt)} ký tự (vượt giới hạn <= 125 ký tự): '{hook_txt}'")
    if re.search(r"https?://|zalo\.me/", caption, re.I):
        errs.append("CAPTION chứa URL ngoài (phải chuyển toàn bộ link xuống FIRST_COMMENT để tránh bóp reach).")
    if re.search(r"\bSLOT_[0-9]\b", caption):
        errs.append("CAPTION bị lọt mã kỹ thuật SLOT_1..N.")
    low_cap = caption.lower()
    for bad in FORBIDDEN_CLAIMS:
        if bad in low_cap:
            errs.append(f"CAPTION chứa cụm từ cấm E-E-A-T: '{bad}'.")
    hashtags = re.findall(r"#(\S+)", caption)
    for ht in hashtags:
        if not all(ord(c) < 128 for c in ht.rstrip(".,!?;:")):
            errs.append(f"Hashtag có dấu tiếng Việt không hợp lệ: #{ht} (phải dùng không dấu).")
    if not first_comment.strip():
        errs.append("Thiếu FIRST_COMMENT.")
    return errs


def _sanitize_local_image_zero_exif(src_path: Path, out_path: Path) -> Path:
    try:
        from PIL import Image, ImageOps  # type: ignore
        with Image.open(src_path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            if max(im.size) > 2048:
                im.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            clean = Image.frombytes("RGB", im.size, im.tobytes())
            out_path.parent.mkdir(parents=True, exist_ok=True)
            clean.save(out_path, format="JPEG", quality=92, optimize=True, progressive=True, subsampling=0)
        return out_path
    except ImportError:
        shutil.copyfile(src_path, out_path)
        return out_path


def _upload_single_file(base_url: str, upload_token: str, fp: Path, eagle_id: str = "") -> dict[str, Any]:
    boundary = f"----AntiExpress{uuid.uuid4().hex}"
    raw_bytes = fp.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{fp.name}"\r\n'
        f"Content-Type: image/jpeg\r\n\r\n"
    ).encode("utf-8") + raw_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    fast_base = _pick_fastest_runtime_url(base_url)
    req = urllib.request.Request(
        f"{fast_base}/api/media/upload",
        data=body,
        headers={
            "Authorization": f"Bearer {upload_token}",
            "User-Agent": UA,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=40) as resp:
        parsed = json.loads(resp.read().decode("utf-8"))
    items = parsed.get("items") or []
    if not items:
        raise RuntimeError(f"Upload returned no items for {fp}: {parsed}")
    item = dict(items[0])
    if eagle_id:
        item["eagle_id"] = eagle_id
    murl = str(item.get("url") or "")
    full_murl = murl if murl.startswith("http") else f"{fast_base}{murl}"
    vreq = urllib.request.Request(full_murl, headers={"User-Agent": UA, "Authorization": f"Bearer {upload_token}"})
    with urllib.request.urlopen(vreq, timeout=15) as vr:
        served = vr.read()
        hits = [m.decode() for m in AI_MARKERS if m in served]
        item["_verified_http"] = vr.status
        item["_verified_bytes"] = len(served)
        item["_ai_hits"] = hits
    return item


def _execute_one_post_publish(
    item_spec: dict[str, Any],
    base_url: str,
    mcp_tok: str,
    pat_tok: str,
    out_root: Path,
    skip_validate: bool = False,
) -> dict[str, Any]:
    channel_id = str(item_spec.get("channel_id") or "")
    profile_id = str(item_spec.get("profile_id") or "khai_hoan")
    sched_date = str(item_spec.get("scheduled_date") or item_spec.get("date") or dt.date.today().isoformat())
    sched_time = str(item_spec.get("scheduled_time") or item_spec.get("time") or "09:00")
    preset = str(item_spec.get("layout_preset") or item_spec.get("preset") or "1V").upper()
    format_style = str(item_spec.get("format_style") or "")
    quality_score = str(item_spec.get("quality_score") or "")
    pillar = str(item_spec.get("pillar") or "knowledge")
    title = str(item_spec.get("title") or "")
    caption = str(item_spec.get("caption") or "")
    first_comment = str(item_spec.get("first_comment") or "")
    post_id = str(item_spec.get("post_id") or "")

    if not skip_validate:
        errs = validate_eeat_caption(title, caption, first_comment)
        if errs:
            return {"ok": False, "channel_id": channel_id, "scheduled": f"{sched_date} {sched_time}", "validation_errors": errs}

    slot_dir = out_root / f"{channel_id}_{sched_date}_{uuid.uuid4().hex[:6]}"
    slot_dir.mkdir(parents=True, exist_ok=True)
    preview_path = ""
    to_upload: list[tuple[Path, str]] = []

    raw_eids = item_spec.get("eagle_ids") or item_spec.get("eagle_ids_csv") or ""
    eids = [str(x).strip() for x in (raw_eids if isinstance(raw_eids, list) else str(raw_eids).split(",")) if str(x).strip()]
    raw_files = item_spec.get("files") or ""
    local_files = [str(x).strip() for x in (raw_files if isinstance(raw_files, list) else str(raw_files).split(",")) if str(x).strip()]

    indexer = _find_local_indexer()
    if eids and EAGLE_DB.is_file() and indexer and not local_files:
        rcmd = [
            sys.executable, str(indexer), "render-post",
            "--preset", preset,
            "--ids", ",".join(eids),
            "--out-dir", str(slot_dir),
        ]
        if item_spec.get("crops_json"):
            cj = item_spec["crops_json"]
            rcmd += ["--crops-json", cj if isinstance(cj, str) else json.dumps(cj)]
        proc = subprocess.run(rcmd, capture_output=True, text=True, check=True)
        rendered = json.loads(proc.stdout)
        preview_path = rendered.get("mobile_grid_preview", "")
        for sl in (rendered.get("slots") or []):
            to_upload.append((Path(sl["out_path"]), sl["eagle_id"]))
    elif local_files:
        for idx, fp_str in enumerate(local_files, 1):
            clean_fp = slot_dir / f"clean_{idx}_{Path(fp_str).stem}.jpg"
            _sanitize_local_image_zero_exif(Path(fp_str), clean_fp)
            to_upload.append((clean_fp, eids[idx - 1] if idx - 1 < len(eids) else ""))

    media_items: list[dict[str, Any]] = []
    if to_upload:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(to_upload))) as ex:
            futs = [ex.submit(_upload_single_file, base_url, pat_tok, fp, eid) for fp, eid in to_upload]
            media_items = [f.result() for f in futs]

    clean_media_payload = [{k: v for k, v in it.items() if not k.startswith("_")} for it in media_items]
    post_format = "carousel" if len(clean_media_payload) >= 2 else "single_image"
    client = HubMCPClient(base_url, mcp_tok)
    upsert_args: dict[str, Any] = {
        "profile_id": profile_id,
        "platform": "fb",
        "channel_id": channel_id,
        "scheduled_date": sched_date,
        "scheduled_time": sched_time,
        "title": title,
        "caption": caption,
        "pillar": pillar,
        "post_format": post_format,
        "status": "review",
        "owner_agent": "anti",
        "next_actor": "human",
        "handoff_note": f"Preset {preset} ({len(clean_media_payload) or 1} ảnh sạch 0 AI/EXIF) · {format_style} · Điểm {quality_score}",
        "platform_meta": {
            "first_comment": first_comment,
            "layout_preset": preset,
            "format_style": format_style,
            "quality_score": quality_score,
        },
    }
    if post_id:
        upsert_args["post_id"] = post_id
    if clean_media_payload:
        upsert_args["media"] = clean_media_payload
        upsert_args["image_path"] = clean_media_payload[0].get("url", "")
        upsert_args["eagle_id"] = clean_media_payload[0].get("eagle_id", "")

    saved = client.call_tool("hub_upsert_post", upsert_args)
    final_code = saved.get("code") or saved.get("id") or post_id

    remote_cand = str(item_spec.get("remote_candidate") or "")
    if not to_upload and (remote_cand or (eids and not EAGLE_DB.is_file())):
        commit_args: dict[str, Any] = {"post_id": final_code}
        if remote_cand:
            commit_args["candidate_id"] = remote_cand
        elif eids:
            commit_args["eagle_id"] = eids[0]
        saved["remote_media_commit"] = client.call_tool("hub_commit_media", commit_args, timeout=45.0)

    return {
        "ok": True,
        "code": final_code,
        "post_id": saved.get("id"),
        "channel_id": channel_id,
        "scheduled": f"{sched_date} {sched_time}",
        "status": saved.get("status", "review"),
        "preset": preset,
        "media_count": len(media_items) or (1 if saved.get("remote_media_commit") else 0),
        "mobile_grid_preview": preview_path,
        "verified_media": [
            {"url": m.get("url"), "http": m.get("_verified_http"), "bytes": m.get("_verified_bytes"), "ai_hits": m.get("_ai_hits")}
            for m in media_items
        ],
    }


def cmd_publish_review(args: argparse.Namespace) -> None:
    t0 = dt.datetime.now()
    base_url, mcp_tok, pat_tok = resolve_credentials(args.token, args.url)
    spec = json.loads(Path(args.post_json).read_text(encoding="utf-8")) if args.post_json else {}
    for k, val in [
        ("post_id", args.post_id), ("profile_id", args.profile_id), ("channel_id", args.channel),
        ("scheduled_date", args.date), ("scheduled_time", args.time), ("layout_preset", args.preset),
        ("format_style", args.format_style), ("quality_score", args.quality_score), ("pillar", args.pillar),
        ("title", args.title), ("caption", args.caption), ("first_comment", args.first_comment),
        ("eagle_ids_csv", args.eagle_ids), ("files", args.files), ("crops_json", args.crops_json),
        ("remote_candidate", args.remote_candidate),
    ]:
        if val:
            spec[k] = val

    out_root = Path(args.out_dir or f"/tmp/ch_render_{int(t0.timestamp())}")
    res = _execute_one_post_publish(spec, base_url, mcp_tok, pat_tok, out_root, skip_validate=args.skip_validate)
    res["elapsed_s"] = round((dt.datetime.now() - t0).total_seconds(), 2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res.get("ok"):
        raise SystemExit(2)


def cmd_publish_batch(args: argparse.Namespace) -> None:
    """GEAR 2 & GEAR 3B Parallel Batch Publisher: validates ALL posts first, then renders & uploads 5..50 posts concurrently!"""
    t0 = dt.datetime.now()
    base_url, mcp_tok, pat_tok = resolve_credentials(args.token, args.url)
    items = json.loads(Path(args.batch_json).read_text(encoding="utf-8"))
    if isinstance(items, dict):
        items = items.get("posts") or items.get("items") or []
    if not isinstance(items, list) or not items:
        raise SystemExit("ERROR: --batch-json must contain a non-empty list of post objects.")

    # Fail-fast validation pass across ALL items before uploading anything
    if not args.skip_validate:
        all_errs = []
        for idx, it in enumerate(items, 1):
            errs = validate_eeat_caption(str(it.get("title") or ""), str(it.get("caption") or ""), str(it.get("first_comment") or ""))
            if errs:
                all_errs.append({"index": idx, "channel_id": it.get("channel_id"), "date": it.get("scheduled_date") or it.get("date"), "errors": errs})
        if all_errs:
            print(json.dumps({"ok": False, "failed_validation_count": len(all_errs), "details": all_errs}, ensure_ascii=False, indent=2))
            raise SystemExit(2)

    out_root = Path(args.out_dir or f"/tmp/ch_batch_{int(t0.timestamp())}")
    workers = min(4, len(items))
    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_execute_one_post_publish, it, base_url, mcp_tok, pat_tok, out_root, True) for it in items]
        results = [f.result() for f in futs]

    print(json.dumps({
        "ok": all(r.get("ok") for r in results),
        "published_review_count": sum(1 for r in results if r.get("ok")),
        "total": len(results),
        "posts": results,
        "elapsed_s": round((dt.datetime.now() - t0).total_seconds(), 2),
    }, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description="Khải Hoàn Content Hub — 3-Gear Adaptive Content Engine")
    ap.add_argument("--url", default="", help="Hub base URL")
    ap.add_argument("--token", default="", help="Bearer token")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_c = sub.add_parser("connect", help="1-command (<2s) setup + live queue brief")
    p_c.add_argument("--from-input", default="")
    p_c.add_argument("--profile-id", default="khai_hoan")
    p_c.add_argument("--date", default="")

    p_b = sub.add_parser("brief-and-pick", help="Gear 1: Single post channel history + live customer voice + Eagle photos")
    p_b.add_argument("--profile-id", default="khai_hoan")
    p_b.add_argument("--channel", default="")
    p_b.add_argument("--date", default="")
    p_b.add_argument("--pool", default="")
    p_b.add_argument("--keyword", default="")
    p_b.add_argument("--aspect", default="")
    p_b.add_argument("--same-session", action="store_true")
    p_b.add_argument("--post-id", default="")
    p_b.add_argument("--download-dir", default="/tmp/ch_eagle_candidates")
    p_b.add_argument("--limit", type=int, default=6)

    p_pk = sub.add_parser("prepare-pack", help="Gear 2 & 3: Anti-collision Week / Multi-Page Pack + 1-sheet Gate #0 visual preview")
    p_pk.add_argument("--profile-id", default="khai_hoan")
    p_pk.add_argument("--channels", default="all", help="Comma-separated channel_ids or 'all'")
    p_pk.add_argument("--start-date", default="", help="YYYY-MM-DD (default today)")
    p_pk.add_argument("--days", type=int, default=7, help="1 (today multi-page), 7 (week), 14, 30")
    p_pk.add_argument("--include-existing", action="store_true")
    p_pk.add_argument("--out-dir", default="")

    p_pp = sub.add_parser("push-plan", help="Gear 3A: Push 10..300 planned draft slots to Hub in ~2s")
    p_pp.add_argument("--profile-id", default="khai_hoan")
    p_pp.add_argument("--plan-json", required=True)

    p_p = sub.add_parser("publish-review", help="Gear 1: E-E-A-T check + Safe-Edge render + 0-EXIF upload + Hub review post")
    p_p.add_argument("--post-json", default="")
    p_p.add_argument("--post-id", default="")
    p_p.add_argument("--profile-id", default="khai_hoan")
    p_p.add_argument("--channel", default="")
    p_p.add_argument("--date", default="")
    p_p.add_argument("--time", default="")
    p_p.add_argument("--preset", default="")
    p_p.add_argument("--format-style", default="")
    p_p.add_argument("--quality-score", default="")
    p_p.add_argument("--pillar", default="")
    p_p.add_argument("--title", default="")
    p_p.add_argument("--caption", default="")
    p_p.add_argument("--first-comment", default="")
    p_p.add_argument("--eagle-ids", default="")
    p_p.add_argument("--files", default="")
    p_p.add_argument("--crops-json", default="")
    p_p.add_argument("--remote-candidate", default="")
    p_p.add_argument("--out-dir", default="")
    p_p.add_argument("--skip-validate", action="store_true")

    p_pb = sub.add_parser("publish-batch", help="Gear 2 & 3B: Parallel batch E-E-A-T validate + render + upload 5..50 posts")
    p_pb.add_argument("--batch-json", required=True)
    p_pb.add_argument("--out-dir", default="")
    p_pb.add_argument("--skip-validate", action="store_true")

    args = ap.parse_args()
    {
        "connect": cmd_connect,
        "brief-and-pick": cmd_brief_and_pick,
        "prepare-pack": cmd_prepare_pack,
        "push-plan": cmd_push_plan,
        "publish-review": cmd_publish_review,
        "publish-batch": cmd_publish_batch,
    }[args.cmd](args)


if __name__ == "__main__":
    main()

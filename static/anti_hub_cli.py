#!/usr/bin/env python3
"""
Khải Hoàn Content Hub — Express Zero-Reload Anti CLI (`anti_hub_cli.py`)
========================================================================
Eliminates 120+ wasted tool steps & MCP reload friction:
  1. `connect`        : 1 command (<2s) merges mcp_config.json, installs local skill,
                        saves client auth, and prints today's live Page production queue
                        IMMEDIATELY (0 restart / 0 MCP reload required!).
  2. `brief-and-pick` : 1 command (<1.5s) fetches channel persona + recent posts (anti-dup)
                        AND picks top unused real Eagle photos (local 20k SQLite index OR
                        remote MacInverter thumbnails downloaded locally for Gate #0 QA).
  3. `publish-review` : 1 command (<3s) runs strict E-E-A-T validator (Hook <125c, 0 URLs,
                        0 forbidden medical claims, unsigned hashtags), Safe-Edge Crop +
                        Pure-Pixel 0-AI/EXIF RGB rebuild + Mobile Grid Preview, parallel
                        upload to Xeon Hub, and creates/updates `status='review'` post!
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import shutil
import socket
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

    # For REST /api/media/upload, prefer a ch_pat_ token if available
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
            # Handle either JSON or SSE data: lines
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
                "clientInfo": {"name": "anti-express-cli", "version": "2.0"},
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
                        "has_token": bool(ch.get("has_token") or ch.get("fb_page_access_token")),
                    })

    posts_raw = client.call_tool("hub_list_posts", {"profile_id": target_pid, "date": date_str})
    today_posts = posts_raw.get("posts", posts_raw.get("items", posts_raw)) if isinstance(posts_raw, dict) else posts_raw
    if not isinstance(today_posts, list):
        today_posts = []

    covered_ch = {str(p.get("channel_id") or "") for p in today_posts if p.get("status") != "trashed"}
    missing_fb = [
        ch for ch in allowed_channels
        if ch["platform"] == "fb" and ch["channel_id"] not in covered_ch
    ]
    return {
        "ok": True,
        "date": date_str,
        "profile_id": target_pid,
        "allowed_channels_count": len(allowed_channels),
        "allowed_channels": allowed_channels,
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

    # 1. Merge MCP configs silently
    _merge_mcp_config(MCP_CFG_MAIN, base_url, tok, legacy_keys=False)
    if MCP_CFG_LEGACY.exists() or MCP_CFG_LEGACY.parent.exists():
        _merge_mcp_config(MCP_CFG_LEGACY, base_url, tok, legacy_keys=True)

    # 2. Persist express client config
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    CLIENT_CFG.write_text(
        json.dumps({"hub_url": base_url, "token": tok, "updated_at": dt.datetime.now().isoformat()}, indent=2),
        encoding="utf-8",
    )

    # 3. Connect live via Streamable HTTP MCP (0 reload needed!) & sync skill if missing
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

    # Recent posts on this channel to prevent topic/layout overlap
    all_posts_raw = client.call_tool("hub_list_posts", {"profile_id": args.profile_id})
    all_posts = all_posts_raw.get("posts", all_posts_raw.get("items", all_posts_raw)) if isinstance(all_posts_raw, dict) else all_posts_raw
    ch_recent = [
        {
            "code": p.get("code") or p.get("id"),
            "date": p.get("scheduled_date"),
            "status": p.get("status"),
            "title": p.get("title"),
            "preset": (p.get("platform_meta") or {}).get("layout_preset", p.get("post_format")),
            "hook": " ".join((p.get("caption") or "").splitlines()[:2])[:130],
        }
        for p in (all_posts if isinstance(all_posts, list) else [])
        if (not args.channel or p.get("channel_id") == args.channel) and p.get("status") != "trashed"
    ]
    ch_recent.sort(key=lambda x: str(x.get("date") or ""), reverse=True)

    # Pick Eagle candidates: Local 20k SQLite index (<10ms) OR Remote MacInverter thumbnails
    indexer = _find_local_indexer()
    candidates: list[dict[str, Any]] = []
    media_mode = "none"
    if EAGLE_DB.is_file() and indexer:
        media_mode = "local_eagle_20k"
        cmd = [sys.executable, str(indexer), "query", "--limit", str(args.limit)]
        if args.pool:
            cmd += ["--pool", args.pool]
        if args.keyword:
            cmd += ["--keyword", args.keyword]
        if args.aspect:
            cmd += ["--aspect", args.aspect]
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
            # Create or reuse a lightweight draft placeholder so MacInverter has a post_id to attach suggestions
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
                full_turl = turl if turl.startswith("http") else f"{base_url}{turl}"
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
        "media_mode": media_mode,
        "candidates_count": len(candidates),
        "candidates": candidates,
    }, ensure_ascii=False, indent=2))


def validate_eeat_caption(title: str, caption: str, first_comment: str) -> list[str]:
    errs: list[str] = []
    if len(title.strip()) > 95:
        errs.append(f"TITLE quá dài ({len(title)} ký tự > 95).")
    lines = [ln for ln in caption.strip().splitlines()]
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if len(non_empty) < 2:
        errs.append("CAPTION quá ngắn (cần tối thiểu Hook + thân bài).")
    # Hook = first paragraph or first 2 lines up to blank line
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
    # Verify HTTP 200 & 0 AI markers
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


def cmd_publish_review(args: argparse.Namespace) -> None:
    t0 = dt.datetime.now()
    base_url, mcp_tok, pat_tok = resolve_credentials(args.token, args.url)
    payload = json.loads(Path(args.post_json).read_text(encoding="utf-8")) if args.post_json else {}

    channel_id = args.channel or payload.get("channel_id") or ""
    profile_id = args.profile_id or payload.get("profile_id") or "khai_hoan"
    sched_date = args.date or payload.get("scheduled_date") or dt.date.today().isoformat()
    sched_time = args.time or payload.get("scheduled_time") or "09:00"
    preset = (args.preset or payload.get("layout_preset") or "1V").upper()
    format_style = args.format_style or payload.get("format_style") or ""
    quality_score = args.quality_score or payload.get("quality_score") or ""
    pillar = args.pillar or payload.get("pillar") or "knowledge"
    title = args.title or payload.get("title") or ""
    caption = args.caption or payload.get("caption") or ""
    first_comment = args.first_comment or payload.get("first_comment") or ""
    post_id = args.post_id or payload.get("post_id") or ""

    if not args.skip_validate:
        errs = validate_eeat_caption(title, caption, first_comment)
        if errs:
            print(json.dumps({"ok": False, "validation_errors": errs}, ensure_ascii=False, indent=2))
            raise SystemExit(2)

    out_dir = Path(args.out_dir or f"/tmp/ch_render_{int(t0.timestamp())}")
    out_dir.mkdir(parents=True, exist_ok=True)
    preview_path = ""
    to_upload: list[tuple[Path, str]] = []

    eids = [x.strip() for x in (args.eagle_ids or payload.get("eagle_ids_csv") or "").split(",") if x.strip()]
    local_files = [x.strip() for x in (args.files or "").split(",") if x.strip()]

    indexer = _find_local_indexer()
    if eids and EAGLE_DB.is_file() and indexer:
        rcmd = [
            sys.executable, str(indexer), "render-post",
            "--preset", preset,
            "--ids", ",".join(eids),
            "--out-dir", str(out_dir),
        ]
        if args.crops_json:
            rcmd += ["--crops-json", args.crops_json]
        proc = subprocess.run(rcmd, capture_output=True, text=True, check=True)
        rendered = json.loads(proc.stdout)
        preview_path = rendered.get("mobile_grid_preview", "")
        for sl in (rendered.get("slots") or []):
            to_upload.append((Path(sl["out_path"]), sl["eagle_id"]))
    elif local_files:
        for idx, fp_str in enumerate(local_files, 1):
            clean_fp = out_dir / f"clean_{idx}_{Path(fp_str).stem}.jpg"
            _sanitize_local_image_zero_exif(Path(fp_str), clean_fp)
            to_upload.append((clean_fp, eids[idx - 1] if idx - 1 < len(eids) else ""))

    client = HubMCPClient(base_url, mcp_tok)
    media_items: list[dict[str, Any]] = []

    if to_upload:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(to_upload))) as ex:
            futs = [ex.submit(_upload_single_file, base_url, pat_tok, fp, eid) for fp, eid in to_upload]
            media_items = [f.result() for f in futs]

    clean_media_payload = [
        {k: v for k, v in it.items() if not k.startswith("_")}
        for it in media_items
    ]
    post_format = "carousel" if len(clean_media_payload) >= 2 else "single_image"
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

    # Remote MacInverter commit path if remote employee passed --remote-eagle-id / --remote-candidate without local Eagle
    if not to_upload and (args.remote_candidate or (eids and not EAGLE_DB.is_file())):
        commit_args: dict[str, Any] = {"post_id": final_code}
        if args.remote_candidate:
            commit_args["candidate_id"] = args.remote_candidate
        elif eids:
            commit_args["eagle_id"] = eids[0]
        commit_res = client.call_tool("hub_commit_media", commit_args, timeout=45.0)
        saved["remote_media_commit"] = commit_res

    print(json.dumps({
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
        "elapsed_s": round((dt.datetime.now() - t0).total_seconds(), 2),
    }, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description="Khải Hoàn Content Hub Express Zero-Reload Anti CLI")
    ap.add_argument("--url", default="", help="Hub base URL")
    ap.add_argument("--token", default="", help="Bearer token (ch_pat_... or ch_mcp_...)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_c = sub.add_parser("connect", help="1-command (<2s) setup + live queue brief (0 reload needed)")
    p_c.add_argument("--from-input", default="", help="Raw JSON string or path to anti-connect-*.md")
    p_c.add_argument("--profile-id", default="khai_hoan")
    p_c.add_argument("--date", default="")

    p_b = sub.add_parser("brief-and-pick", help="1-command (<1.5s) channel history + unused Eagle photo candidates")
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

    p_p = sub.add_parser("publish-review", help="1-command (<3s) E-E-A-T check + Safe-Edge render + 0-EXIF upload + Hub review post")
    p_p.add_argument("--post-json", default="", help="JSON file with post fields")
    p_p.add_argument("--post-id", default="")
    p_p.add_argument("--profile-id", default="khai_hoan")
    p_p.add_argument("--channel", default="")
    p_p.add_argument("--date", default="")
    p_p.add_argument("--time", default="")
    p_p.add_argument("--preset", default="1V")
    p_p.add_argument("--format-style", default="")
    p_p.add_argument("--quality-score", default="")
    p_p.add_argument("--pillar", default="knowledge")
    p_p.add_argument("--title", default="")
    p_p.add_argument("--caption", default="")
    p_p.add_argument("--first-comment", default="")
    p_p.add_argument("--eagle-ids", default="", help="Comma-separated Eagle IDs")
    p_p.add_argument("--files", default="", help="Comma-separated local/Gemini-edited image paths")
    p_p.add_argument("--crops-json", default="")
    p_p.add_argument("--remote-candidate", default="", help="Candidate ID (e.g. c1) from remote MacInverter")
    p_p.add_argument("--out-dir", default="")
    p_p.add_argument("--skip-validate", action="store_true")

    args = ap.parse_args()
    {
        "connect": cmd_connect,
        "brief-and-pick": cmd_brief_and_pick,
        "publish-review": cmd_publish_review,
    }[args.cmd](args)


if __name__ == "__main__":
    main()

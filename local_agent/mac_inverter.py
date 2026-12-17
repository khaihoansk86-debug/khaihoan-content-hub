#!/usr/bin/env python3
"""
Mac Inverter Worker — Dual-Lane Media Engine for Xeon Content Hub Server.

Implements all 4 Xeon `/api/local-agent/*` endpoints:
  1. POST /api/local-agent/heartbeat (every 20s)
  2. GET  /api/local-agent/jobs/poll?node_id=mac_inverter&mode=suggest|commit
     (plus instant <50ms wakeup via Xeon SSE `media_job_created`)
  3. POST /api/local-agent/jobs/{job_id}/suggest
     - Fast lane (concurrent up to 3, target 2–6s): calls local gphotos-content-vision
       MCP (127.0.0.1:8898/mcp) in parallel with native Eagle Desktop API (127.0.0.1:41595),
       filters out `exclude_eagle_ids`, scores & ranks top candidates, builds crisp 480px
       JPEG thumbnails, and uploads multipart (`candidates_json` + `thumb_<candidate_id>`).
  4. POST /api/local-agent/jobs/{job_id}/commit
     - Heavy sequential lane (concurrency = 1): resolves full-res image/video for
       `selected_eagle_id`, runs Pillow Auto Image Sanitizer on images (0 byte C2PA/caBX/EXIF),
       and uploads multipart field `files` to Xeon.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import glob
import io
import json
import mimetypes
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable

import local_replica as replica

VISION_MCP_URL = "http://127.0.0.1:8898/mcp"
EAGLE_LOCAL_API = "http://127.0.0.1:41595"
DEFAULT_FALLBACK_URL = "https://hub.khaihoanderma.com"
NODE_ID = "mac_inverter"
MACHINE_NAME = "Mac Mini"

PHOTO_EXTS = {"jpg", "jpeg", "png", "webp", "heic", "heif", "gif"}
VIDEO_EXTS = {"mp4", "mov", "m4v", "webm"}

# Runtime state shared with local_bridge_8896.py status endpoint
STATE: dict[str, Any] = {
    "node_id": NODE_ID,
    "machine_name": MACHINE_NAME,
    "eagle_mcp_ok": False,
    "eagle_desktop_ok": False,
    "active_suggest_count": 0,
    "active_commit_count": 0,
    "last_heartbeat_at": "",
    "last_heartbeat_ok": False,
    "last_heartbeat_url": "",
    "last_suggest_job_id": "",
    "last_suggest_elapsed_s": 0.0,
    "last_commit_job_id": "",
    "last_commit_elapsed_s": 0.0,
    "total_suggest_done": 0,
    "total_commit_done": 0,
    "last_error": "",
}

_SUGGEST_WAKE: asyncio.Event | None = None
_COMMIT_WAKE: asyncio.Event | None = None
_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge_config.json")


def notify_media_job_event(mode: str = "") -> None:
    """Called by Xeon SSE listener when `media_job_created` arrives for instant <50ms wakeup."""
    m = (mode or "").strip().lower()
    if m == "commit":
        if _COMMIT_WAKE is not None:
            _COMMIT_WAKE.set()
    elif m == "suggest":
        if _SUGGEST_WAKE is not None:
            _SUGGEST_WAKE.set()
    else:
        if _SUGGEST_WAKE is not None:
            _SUGGEST_WAKE.set()
        if _COMMIT_WAKE is not None:
            _COMMIT_WAKE.set()


def _load_bridge_cfg() -> dict[str, Any]:
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def get_auth_token() -> str:
    """Prefer permanent ch_pat_ token from bridge_config.json, fallback to local_replica session token."""
    cfg = _load_bridge_cfg()
    tok = str(cfg.get("api_token") or cfg.get("inverter_token") or os.environ.get("CONTENT_HUB_TOKEN") or "").strip()
    if tok:
        return tok
    return replica.get_meta("auth_token", "")


def get_candidate_base_urls(get_target_fn: Callable[[], tuple[str, int]] | None = None) -> list[str]:
    cfg = _load_bridge_cfg()
    urls: list[str] = []
    if get_target_fn:
        th, tp = get_target_fn()
        if th:
            urls.append(f"http://{th}:{tp}")
    elif cfg.get("target_host"):
        urls.append(f"http://{cfg['target_host']}:{int(cfg.get('target_port') or 8896)}")
    if "http://192.168.1.140:8896" not in urls:
        urls.append("http://192.168.1.140:8896")
    fb = str(cfg.get("fallback_url") or DEFAULT_FALLBACK_URL).strip().rstrip("/")
    if fb and fb not in urls:
        urls.append(fb)
    return urls


def _is_lan_http_reachable(base_url: str, timeout: float = 1.2) -> bool:
    """Fast 1.2s TCP pre-check for private LAN targets so a blackholed LAN IP never stalls a 45s upload."""
    try:
        u = urllib.parse.urlparse(base_url)
        if u.scheme != "http" or not u.hostname:
            return True
        if not (u.hostname.startswith(("192.168.", "10.", "172.")) or u.hostname == "127.0.0.1"):
            return True
        port = u.port or 80
        with socket.create_connection((u.hostname, port), timeout=timeout):
            return True
    except Exception:
        return False


def _is_dataless_cloud_file(path: str) -> bool:
    """Instant 0.0001s check for macOS Google Drive FileProvider cloud-only (evicted) placeholders."""
    try:
        st = os.stat(path)
        return st.st_size > 0 and st.st_blocks == 0
    except Exception:
        return False


def _http_req(
    base_urls: list[str],
    method: str,
    path: str,
    token: str,
    json_body: dict[str, Any] | None = None,
    multipart_fields: list[tuple[str, str]] | None = None,
    multipart_files: list[tuple[str, str, bytes, str]] | None = None,
    timeout: float = 15.0,
) -> tuple[str, int, dict[str, Any]]:
    """Send JSON or multipart/form-data HTTP request with automatic LAN -> Public HTTPS fallback."""
    headers = {"User-Agent": "Mozilla/5.0 ContentHub-MacInverter/3.8"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    body_bytes: bytes | None = None
    if multipart_fields is not None or multipart_files is not None:
        boundary = f"----MacInverterBoundary{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for k, v in (multipart_fields or []):
            chunks.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                f"{v}\r\n".encode("utf-8")
            )
        for field_name, fname, fbytes, mime in (multipart_files or []):
            safe_fn = fname.replace('"', "'")
            chunks.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"; filename="{safe_fn}"\r\n'
                f"Content-Type: {mime}\r\n\r\n".encode("utf-8")
                + fbytes
                + b"\r\n"
            )
        chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
        body_bytes = b"".join(chunks)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        headers["Content-Length"] = str(len(body_bytes))
    elif json_body is not None:
        body_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    last_exc: Exception | None = None
    for base in base_urls:
        if not _is_lan_http_reachable(base, timeout=1.2):
            last_exc = TimeoutError(f"LAN unreachable fast-skip: {base}")
            continue
        url = f"{base.rstrip('/')}{path}"
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return base, resp.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as e:
            raw = ""
            try:
                raw = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            if e.code in (401, 403):
                replica.set_meta("auth_expired", "1")
                raise RuntimeError(f"HTTP {e.code} from {url}: {raw[:200]}") from e
            if e.code < 500:
                raise RuntimeError(f"HTTP {e.code} from {url}: {raw[:200]}") from e
            last_exc = e
        except Exception as e:
            last_exc = e
    raise RuntimeError(f"Không kết nối được Xeon Server ({base_urls}): {last_exc}")


# ---------------------------------------------------------------------------
# Eagle Local Library & Vision MCP (:8898) Helpers
# ---------------------------------------------------------------------------

def check_vision_mcp_health(timeout: float = 3.0) -> bool:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "mac_inverter", "version": "3.8"},
            },
        }
        req = urllib.request.Request(
            VISION_MCP_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ok = 200 <= r.status < 300
            STATE["eagle_mcp_ok"] = ok
            replica.set_meta("vision_mcp_online", "1" if ok else "0")
            return ok
    except Exception:
        STATE["eagle_mcp_ok"] = False
        replica.set_meta("vision_mcp_online", "0")
        return False


def _eagle_api_get(path: str, timeout: float = 3.0) -> Any:
    with urllib.request.urlopen(f"{EAGLE_LOCAL_API}{path}", timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", errors="ignore"))
    if data.get("status") != "success":
        raise RuntimeError(f"Eagle Desktop API error: {data}")
    STATE["eagle_desktop_ok"] = True
    return data.get("data")


_EAGLE_LIBS_CACHE: tuple[float, list[str]] = (0.0, [])


def _all_local_eagle_libs() -> list[str]:
    global _EAGLE_LIBS_CACHE
    now_t = time.time()
    if _EAGLE_LIBS_CACHE[1] and (now_t - _EAGLE_LIBS_CACHE[0]) < 300.0:
        return _EAGLE_LIBS_CACHE[1]
    libs: list[str] = []
    try:
        info = _eagle_api_get("/api/library/info", timeout=2.0)
        p = str((info or {}).get("library", {}).get("path") or "").strip()
        if p and os.path.isdir(p):
            libs.append(p)
    except Exception:
        pass
    for pat in (
        "/Users/*/Library/CloudStorage/GoogleDrive-*/*/*.library",
        "/Users/*/Desktop/*.library",
        "/Users/*/Desktop/*/*.library",
    ):
        for p in glob.glob(pat):
            if os.path.isdir(p) and p not in libs:
                libs.append(p)
    _EAGLE_LIBS_CACHE = (now_t, libs)
    return libs


def resolve_eagle_disk_paths(eagle_id: str) -> tuple[str, str, dict[str, Any]]:
    """Return (orig_file_path, thumb_file_path, meta_dict) for an eagle_id across active + local libraries."""
    eid = str(eagle_id or "").strip()
    if not eid:
        return "", "", {}
    for lib in _all_local_eagle_libs():
        info_dir = os.path.join(lib, "images", f"{eid}.info")
        if not os.path.isdir(info_dir):
            continue
        meta: dict[str, Any] = {}
        mf = os.path.join(info_dir, "metadata.json")
        if os.path.isfile(mf):
            try:
                meta = json.load(open(mf, "r", encoding="utf-8"))
            except Exception:
                meta = {}
        name = str(meta.get("name") or "")
        ext = str(meta.get("ext") or "").lower().lstrip(".")
        orig_path = ""
        thumb_path = ""
        if name and ext:
            cand = os.path.join(info_dir, f"{name}.{ext}")
            if os.path.isfile(cand):
                orig_path = cand
            cand_th = os.path.join(info_dir, f"{name}_thumbnail.png")
            if os.path.isfile(cand_th):
                thumb_path = cand_th
        if not orig_path or not thumb_path:
            for fn in sorted(os.listdir(info_dir)):
                if fn == "metadata.json" or fn.startswith("."):
                    continue
                fp = os.path.join(info_dir, fn)
                if not os.path.isfile(fp):
                    continue
                if "_thumbnail" in fn:
                    if not thumb_path:
                        thumb_path = fp
                elif not orig_path:
                    orig_path = fp
        if orig_path or thumb_path:
            return orig_path, thumb_path, meta
    return "", "", {}


def _extract_search_keywords(job: dict[str, Any]) -> list[str]:
    parts = [
        str(job.get("customer_hint") or ""),
        str(job.get("instruction") or ""),
        str(job.get("funnel_role") or ""),
        str(job.get("eagle_folder_scope") or ""),
    ]
    raw = " ".join(parts).lower()
    priority_terms = [
        "soi da", "dược sĩ", "lấy mụn", "phục hồi", "trị mụn", "mụn",
        "b5", "ceramide", "led", "peel", "nám", "thâm", "chống nắng", "retinol",
        "bha", "aha", "serum", "rửa mặt", "dưỡng ẩm", "cấp ẩm", "đắp nạ",
        "da nhạy cảm", "da dầu", "sẹo", "routine", "treatment", "tư vấn",
        "lấy nhân mụn", "nặn mụn", "khải hoàn", "spa", "skincare",
        "before", "after", "hook", "asmr", "clinic",
    ]
    found = [t for t in priority_terms if t in raw]
    # Also extract explicit customer name / product words
    stop_words = {
        "ảnh", "hình", "clip", "video", "chọn", "cho", "bài", "viết", "eagle",
        "anti", "gemini", "threads", "facebook", "tiktok", "cần", "thật", "không",
        "của", "với", "hoặc", "những", "cách", "khi", "sau", "trước", "tại", "nhà",
        "đăng", "lên", "kênh", "nhé", "nha", "giúp", "mình", "tìm", "đổi", "khác",
        "photo", "image", "any", "suggest", "commit",
    }
    for tok in re.findall(r"[a-zA-ZÀ-ỹ0-9]{3,}", raw):
        if tok not in stop_words and tok not in found:
            found.append(tok)
    return found[:8] or ["skincare", "mụn", "phục hồi"]


def _search_vision_mcp_8898(
    keyword: str = "",
    folder: str = "",
    tag: str = "",
    kind: str = "all",
    limit: int = 16,
    timeout: float = 6.5,
) -> list[dict[str, Any]]:
    """Single fast StreamableHTTP MCP call to local gphotos-content-vision (127.0.0.1:8898/mcp)."""
    def _post(sid: str | None, method: str, params: dict[str, Any] | None = None, req_id: int | None = 1):
        hdrs = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if sid:
            hdrs["Mcp-Session-Id"] = sid
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if req_id is not None:
            body["id"] = req_id
        if params is not None:
            body["params"] = params
        req = urllib.request.Request(VISION_MCP_URL, data=json.dumps(body).encode("utf-8"), headers=hdrs, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out_sid = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id") or sid
            raw = r.read().decode("utf-8", errors="replace")
            return out_sid, raw

    sid, _ = _post(None, "initialize", {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "mac_inverter", "version": "3.8"},
    }, req_id=1)
    _post(sid, "notifications/initialized", {}, req_id=None)
    STATE["eagle_mcp_ok"] = True

    args: dict[str, Any] = {"kind": kind, "limit": limit}
    if keyword:
        args["keyword"] = keyword
    if folder:
        args["folder"] = folder
    if tag:
        args["tag"] = tag
    _, raw = _post(sid, "tools/call", {"name": "search_eagle_items", "arguments": args}, req_id=2)
    json_line = raw
    if "data:" in raw:
        for ln in raw.splitlines():
            if ln.startswith("data:"):
                json_line = ln[5:].strip()
    obj = json.loads(json_line)
    if (obj.get("result") or {}).get("isError"):
        return []
    out: list[dict[str, Any]] = []
    for blk in ((obj.get("result") or {}).get("content") or []):
        if blk.get("type") == "text":
            parsed = json.loads(blk["text"])
            for it in (parsed.get("items") or []):
                out.append({
                    "eagle_id": str(it.get("eagle_id") or it.get("id") or "").strip(),
                    "title": str(it.get("name") or "").strip(),
                    "media_type": "video" if it.get("kind") == "video" else "photo",
                    "star": int(it.get("star") or 0),
                    "tags": list(it.get("tags") or []),
                    "folders": list(it.get("folders") or []),
                    "source_url": str(it.get("url") or "").strip(),
                    "source": "eagle_mcp_8898",
                })
    return out


def _search_eagle_desktop_api(keywords: list[str], want_kind: str = "all", limit: int = 24) -> list[dict[str, Any]]:
    """0.09s native Eagle Desktop API search across active library."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    wanted_exts = VIDEO_EXTS if want_kind == "video" else (PHOTO_EXTS if want_kind == "photo" else (PHOTO_EXTS | VIDEO_EXTS))
    queries = list(keywords[:5]) + [""]  # trailing empty query pulls recent items as safe fallback
    for kw in queries:
        if len(out) >= limit:
            break
        try:
            params: dict[str, Any] = {"limit": 30}
            if kw:
                params["keyword"] = kw
            data = _eagle_api_get(f"/api/item/list?{urllib.parse.urlencode(params)}", timeout=2.5)
            rows = data if isinstance(data, list) else []
            for it in rows:
                eid = str(it.get("id") or "").strip()
                ext = str(it.get("ext") or "").lower().lstrip(".")
                if not eid or eid in seen or (ext and ext not in wanted_exts):
                    continue
                seen.add(eid)
                is_vid = ext in VIDEO_EXTS
                out.append({
                    "eagle_id": eid,
                    "title": str(it.get("name") or "").strip(),
                    "media_type": "video" if is_vid else "photo",
                    "star": int(it.get("star") or 0),
                    "tags": list(it.get("tags") or []),
                    "folders": list(it.get("folders") or []),
                    "source_url": str(it.get("url") or "").strip(),
                    "duration_sec": it.get("duration"),
                    "matched_kw": kw or "recent",
                    "source": "eagle_desktop_api",
                })
                if len(out) >= limit:
                    break
        except Exception:
            continue
    return out


def _build_thumbnail_jpeg(orig_path: str, thumb_path: str, max_dim: int = 480) -> bytes:
    """Create a crisp, clean ~20-45KB JPEG thumbnail for fast suggest-lane preview."""
    src = thumb_path if (thumb_path and os.path.isfile(thumb_path)) else orig_path
    if not src or not os.path.isfile(src):
        return b""
    ext = os.path.splitext(src)[1].lower().lstrip(".")
    if ext in VIDEO_EXTS:
        # Video without Eagle _thumbnail.png: try macOS qlmanage quick thumbnail into temp
        return b""
    try:
        from PIL import Image, ImageOps  # type: ignore

        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            rgb = im.convert("RGB")
            clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
            buf = io.BytesIO()
            clean.save(buf, format="JPEG", quality=82, optimize=True)
            return buf.getvalue()
    except Exception:
        try:
            raw = open(src, "rb").read()
            if len(raw) <= 600_000:
                return raw
        except Exception:
            pass
    return b""


def _is_competitor_source(url: str) -> bool:
    u = (url or "").lower()
    if not u:
        return False
    if "khaihoan" in u:
        return False
    return any(dom in u for dom in ("tiktok.com/@", "douyin.com", "xiaohongshu.com", "facebook.com/reel", "instagram.com/reel"))


def _score_candidate(cand: dict[str, Any], keywords: list[str], job: dict[str, Any], has_thumb: bool) -> tuple[int, str]:
    score = 50
    reasons: list[str] = []
    hay = f"{cand.get('title', '')} {' '.join(cand.get('tags') or [])} {' '.join(str(x) for x in (cand.get('folders') or []))}".lower()

    kw_hits = [k for k in keywords if k and k in hay]
    if kw_hits:
        score += min(30, len(kw_hits) * 12)
        reasons.append(f"khớp từ khóa: {', '.join(kw_hits[:3])}")

    star = int(cand.get("star") or 0)
    if star >= 4:
        score += star * 3
        reasons.append(f"{star}★")

    if cand.get("source") == "eagle_mcp_8898":
        score += 6

    f_scope = str(job.get("eagle_folder_scope") or "").strip().lower()
    if f_scope and any(f_scope in str(fn).lower() for fn in (cand.get("folders") or [])):
        score += 15
        reasons.append("đúng thư mục")

    c_hint = str(job.get("customer_hint") or "").strip().lower()
    if c_hint and c_hint in hay:
        score += 18
        reasons.append(f"khách {job.get('customer_hint')}")

    src_url = str(cand.get("source_url") or "")
    if _is_competitor_source(src_url):
        score -= 40
        reasons.append("ảnh nguồn tham khảo ngoài")
    elif "khải hoàn" in hay or "khaihoan" in hay or "ảnh –" in hay or "img_" in hay:
        score += 8
        reasons.append("tư liệu Khải Hoàn")

    if not has_thumb:
        score -= 10

    if cand.get("is_dataless"):
        score -= 22
        reasons.append("☁️ trên Drive")
    else:
        score += 12

    score = max(1, min(99, score))
    note = " · ".join(reasons) if reasons else f"từ {cand.get('source', 'Eagle')}"
    return score, note


# ---------------------------------------------------------------------------
# Fast Lane (suggest) & Heavy Sequential Lane (commit) Executors
# ---------------------------------------------------------------------------

def execute_suggest_job_sync(job: dict[str, Any], base_urls: list[str], token: str) -> dict[str, Any]:
    t0 = time.time()
    job_id = str(job.get("id") or "")
    exclude_ids = {str(x).strip() for x in (job.get("exclude_eagle_ids") or []) if str(x).strip()}
    req_mtype = str(job.get("media_type") or "any").strip().lower()
    want_kind = "video" if req_mtype == "video" else ("photo" if req_mtype in ("image", "photo", "single_image", "carousel") else "all")
    keywords = _extract_search_keywords(job)
    folder_scope = str(job.get("eagle_folder_scope") or "").strip()
    primary_kw = keywords[0] if keywords else ""

    # Run Eagle Vision MCP (:8898) and Eagle Desktop API (:41595) in PARALLEL — keep total fast-lane time 2-4s!
    mcp_items: list[dict[str, Any]] = []
    desk_items: list[dict[str, Any]] = []
    needs_deep_mcp = bool(folder_scope or str(job.get("customer_hint") or "").strip() or str(job.get("funnel_role") or "").strip())
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        f_desk = pool.submit(_search_eagle_desktop_api, keywords, want_kind, 24)
        f_mcp = pool.submit(_search_vision_mcp_8898, primary_kw, folder_scope, "", want_kind, 16, 6.2)
        try:
            desk_items = f_desk.result(timeout=2.5)
        except Exception:
            desk_items = []
        mcp_wait = 6.0 if (needs_deep_mcp or len(desk_items) < 6) else 2.6
        try:
            mcp_items = f_mcp.result(timeout=mcp_wait)
        except Exception:
            mcp_items = []
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    merged: dict[str, dict[str, Any]] = {}
    for item in mcp_items + desk_items:
        eid = str(item.get("eagle_id") or "").strip()
        if not eid or eid in exclude_ids:
            continue
        if eid not in merged:
            merged[eid] = item
        else:
            # Merge richer tags/folders/url from MCP 8898
            if item.get("tags") and not merged[eid].get("tags"):
                merged[eid]["tags"] = item["tags"]
            if item.get("folders") and not merged[eid].get("folders"):
                merged[eid]["folders"] = item["folders"]
            if item.get("source_url") and not merged[eid].get("source_url"):
                merged[eid]["source_url"] = item["source_url"]

    # Score & rank metadata FIRST (0.01s), then build crisp Pillow thumbnails ONLY for the top 6!
    pre_ranked: list[tuple[int, dict[str, Any], str, str]] = []
    for eid, cand in merged.items():
        orig_p, thumb_p, meta = resolve_eagle_disk_paths(eid)
        if not orig_p and not thumb_p:
            continue
        if meta:
            if not cand.get("title"):
                cand["title"] = str(meta.get("name") or "")
            if not cand.get("tags"):
                cand["tags"] = list(meta.get("tags") or [])
            if not cand.get("source_url"):
                cand["source_url"] = str(meta.get("url") or "")
            if meta.get("duration") and not cand.get("duration_sec"):
                cand["duration_sec"] = meta.get("duration")
        cand["is_dataless"] = bool(orig_p and _is_dataless_cloud_file(orig_p))
        score, note = _score_candidate(cand, keywords, job, has_thumb=bool(thumb_p or orig_p))
        cand["score"] = score
        cand["note"] = note
        pre_ranked.append((score, cand, orig_p, thumb_p))

    pre_ranked.sort(key=lambda x: x[0], reverse=True)
    top = pre_ranked[:6]

    candidates_out: list[dict[str, Any]] = []
    multipart_files: list[tuple[str, str, bytes, str]] = []
    for idx, (_, cand, orig_p, thumb_p) in enumerate(top, 1):
        cid = f"c{idx}"
        tb = _build_thumbnail_jpeg(orig_p, thumb_p, max_dim=480)
        candidates_out.append({
            "candidate_id": cid,
            "eagle_id": cand["eagle_id"],
            "media_type": cand.get("media_type") or "photo",
            "title": cand.get("title") or cand["eagle_id"],
            "tags": cand.get("tags") or [],
            "duration_sec": cand.get("duration_sec"),
            "score": cand.get("score") or 50,
            "note": cand.get("note") or "",
        })
        if tb:
            multipart_files.append((f"thumb_{cid}", f"{cid}_{cand['eagle_id']}.jpg", tb, "image/jpeg"))

    err_msg = "" if candidates_out else "Không tìm thấy ảnh/clip tồn tại trên ổ đĩa Eagle khớp yêu cầu (sau khi lọc chống trùng 30 ngày)."
    _, st, resp = _http_req(
        base_urls,
        "POST",
        f"/api/local-agent/jobs/{urllib.parse.quote(job_id, safe='')}/suggest",
        token=token,
        multipart_fields=[
            ("candidates_json", json.dumps(candidates_out, ensure_ascii=False)),
            ("error", err_msg),
        ],
        multipart_files=multipart_files,
        timeout=20.0,
    )
    elapsed = round(time.time() - t0, 2)
    STATE["last_suggest_job_id"] = job_id
    STATE["last_suggest_elapsed_s"] = elapsed
    STATE["total_suggest_done"] = int(STATE.get("total_suggest_done") or 0) + 1
    print(f"[MacInverter][SUGGEST] {job_id} -> {len(candidates_out)} candidates ({len(multipart_files)} thumbs) in {elapsed}s (HTTP {st})", flush=True)
    return resp


def execute_commit_job_sync(job: dict[str, Any], base_urls: list[str], token: str) -> dict[str, Any]:
    t0 = time.time()
    job_id = str(job.get("id") or "")
    sel_eid = str(job.get("selected_eagle_id") or "").strip()
    orig_path, _, meta = resolve_eagle_disk_paths(sel_eid)

    if not orig_path or not os.path.isfile(orig_path):
        err_msg = f"Không tìm thấy file gốc trên đĩa Mac cho eagle_id='{sel_eid}'."
        _, st, resp = _http_req(
            base_urls,
            "POST",
            f"/api/local-agent/jobs/{urllib.parse.quote(job_id, safe='')}/commit",
            token=token,
            multipart_fields=[("error", err_msg)],
            multipart_files=[],
            timeout=15.0,
        )
        STATE["last_error"] = err_msg
        print(f"[MacInverter][COMMIT] {job_id} FAILED ({err_msg}) HTTP {st}", flush=True)
        return resp

    orig_base = os.path.basename(orig_path)
    orig_ext = os.path.splitext(orig_base)[1].lower().lstrip(".")
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", os.path.splitext(orig_base)[0]).strip("-")[:48] or sel_eid

    if orig_ext in VIDEO_EXTS:
        # Video: stream full original bytes intact (cloud-safe retry for macOS Google Drive FileProvider)
        file_bytes = replica._read_bytes_cloud_safe(orig_path)
        upload_name = f"{safe_stem}-{sel_eid}.{orig_ext}"
        mime = mimetypes.guess_type(upload_name)[0] or "video/mp4"
        timeout_s = 180.0
        san_tag = "video_original"
    else:
        # Image: ALWAYS run Pillow Auto Image Sanitizer (0 byte C2PA/caBX/OpenAI/EXIF + 5x smaller crisp JPEG!)
        # If Google Drive FileProvider fails hydration of orig_path with EDEADLK, fall back to high-res Eagle _thumbnail.png if available
        try:
            file_bytes, final_ext, san_info = replica.sanitize_image_to_clean_web(orig_path, max_dim=2048, jpeg_quality=92)
        except OSError as exc:
            _, thumb_fallback, _ = resolve_eagle_disk_paths(sel_eid)
            # Only fall back to Eagle thumbnail if it's high-res (>=600px); never silently upload blurry 320px thumb
            use_thumb = False
            if thumb_fallback and os.path.isfile(thumb_fallback):
                try:
                    from PIL import Image as _Img  # type: ignore
                    with _Img.open(thumb_fallback) as _im:
                        use_thumb = max(_im.size) >= 600
                except Exception:
                    use_thumb = False
            if use_thumb and thumb_fallback:
                file_bytes, final_ext, san_info = replica.sanitize_image_to_clean_web(thumb_fallback, max_dim=2048, jpeg_quality=92)
                san_info["fallback"] = "eagle_thumbnail_hd"
            else:
                raise RuntimeError(f"File gốc trên Google Drive chưa tải về máy Mac (dataless/EDEADLK: {exc}). Hãy chọn ảnh đã lưu cục bộ hoặc mở file trong Eagle để đồng bộ về máy.") from exc
        upload_name = f"{safe_stem}-{sel_eid}{final_ext}"
        mime = mimetypes.guess_type(upload_name)[0] or "image/jpeg"
        timeout_s = 45.0
        san_tag = san_info.get("method", "sanitized")

    _, st, resp = _http_req(
        base_urls,
        "POST",
        f"/api/local-agent/jobs/{urllib.parse.quote(job_id, safe='')}/commit",
        token=token,
        multipart_fields=[("error", "")],
        multipart_files=[("files", upload_name, file_bytes, mime)],
        timeout=timeout_s,
    )
    elapsed = round(time.time() - t0, 2)
    STATE["last_commit_job_id"] = job_id
    STATE["last_commit_elapsed_s"] = elapsed
    STATE["total_commit_done"] = int(STATE.get("total_commit_done") or 0) + 1
    print(
        f"[MacInverter][COMMIT] {job_id} eagle={sel_eid} ({len(file_bytes)} bytes, {san_tag}) -> HTTP {st} in {elapsed}s",
        flush=True,
    )
    return resp


# ---------------------------------------------------------------------------
# Async Background Loops (Heartbeat + Fast Suggest Lane + Sequential Commit Lane)
# ---------------------------------------------------------------------------

async def heartbeat_loop(stop: asyncio.Event, get_target_fn: Callable[[], tuple[str, int]] | None = None) -> None:
    """POST /api/local-agent/heartbeat every 20s so Xeon always knows Mac Inverter is online."""
    while not stop.is_set():
        try:
            tok = get_auth_token()
            if tok:
                base_urls = get_candidate_base_urls(get_target_fn)
                mcp_ok = await asyncio.to_thread(check_vision_mcp_health, 3.0)
                caps = ["eagle_mcp", "eagle_desktop_api", "pillow_sanitizer"] if mcp_ok else ["eagle_desktop_api", "pillow_sanitizer"]
                payload = {
                    "node_id": NODE_ID,
                    "machine_name": MACHINE_NAME,
                    "eagle_mcp_ok": bool(mcp_ok),
                    "capabilities": caps,
                    "active_suggest_count": int(STATE["active_suggest_count"]),
                    "active_commit_count": int(STATE["active_commit_count"]),
                }
                used_base, st, _ = await asyncio.to_thread(
                    _http_req, base_urls, "POST", "/api/local-agent/heartbeat", tok, payload, None, None, 15.0
                )
                STATE["last_heartbeat_at"] = replica._now()
                STATE["last_heartbeat_ok"] = 200 <= st < 300
                STATE["last_heartbeat_url"] = used_base
                STATE["last_error"] = ""
        except Exception as exc:
            STATE["last_heartbeat_ok"] = False
            STATE["last_error"] = str(exc)[:200]
            print(f"[MacInverter][HEARTBEAT ERR] {exc}", flush=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=20.0)
        except asyncio.TimeoutError:
            pass


async def suggest_lane_loop(stop: asyncio.Event, get_target_fn: Callable[[], tuple[str, int]] | None = None) -> None:
    """Fast lane: polls mode=suggest on SSE wakeup or every 2.5s; up to 3 concurrent jobs."""
    global _SUGGEST_WAKE
    _SUGGEST_WAKE = asyncio.Event()
    sem = asyncio.Semaphore(3)

    async def _run_one(job: dict[str, Any], base_urls: list[str], tok: str) -> None:
        STATE["active_suggest_count"] = int(STATE["active_suggest_count"]) + 1
        try:
            await asyncio.to_thread(execute_suggest_job_sync, job, base_urls, tok)
        except Exception as exc:
            STATE["last_error"] = str(exc)[:200]
            print(f"[MacInverter][SUGGEST ERR] {job.get('id')}: {exc}", flush=True)
            try:
                await asyncio.to_thread(
                    _http_req,
                    base_urls,
                    "POST",
                    f"/api/local-agent/jobs/{urllib.parse.quote(str(job.get('id') or ''), safe='')}/suggest",
                    tok,
                    {"candidates": [], "error": str(exc)[:240]},
                    None,
                    None,
                    10.0,
                )
            except Exception:
                pass
        finally:
            STATE["active_suggest_count"] = max(0, int(STATE["active_suggest_count"]) - 1)
            sem.release()

    while not stop.is_set():
        _SUGGEST_WAKE.clear()
        try:
            tok = get_auth_token()
            if tok and not sem.locked():
                base_urls = get_candidate_base_urls(get_target_fn)
                _, _, data = await asyncio.to_thread(
                    _http_req,
                    base_urls,
                    "GET",
                    f"/api/local-agent/jobs/poll?node_id={NODE_ID}&mode=suggest",
                    tok,
                    None,
                    None,
                    None,
                    15.0,
                )
                job = (data or {}).get("job")
                if isinstance(job, dict) and job.get("id"):
                    await sem.acquire()
                    asyncio.create_task(_run_one(job, base_urls, tok))
                    # Immediately re-check in case multiple suggest jobs are queued
                    continue
        except Exception:
            pass
        # Wait for SSE wakeup OR 2.5s safety poll
        wait_stop = asyncio.create_task(stop.wait())
        wait_wake = asyncio.create_task(_SUGGEST_WAKE.wait())
        try:
            await asyncio.wait([wait_stop, wait_wake], timeout=2.5, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (wait_stop, wait_wake):
                if not t.done():
                    t.cancel()


async def commit_lane_loop(stop: asyncio.Event, get_target_fn: Callable[[], tuple[str, int]] | None = None) -> None:
    """Heavy sequential lane: polls mode=commit on SSE wakeup or every 3.0s; strictly 1 upload at a time."""
    global _COMMIT_WAKE
    _COMMIT_WAKE = asyncio.Event()

    while not stop.is_set():
        _COMMIT_WAKE.clear()
        try:
            tok = get_auth_token()
            if tok:
                base_urls = get_candidate_base_urls(get_target_fn)
                _, _, data = await asyncio.to_thread(
                    _http_req,
                    base_urls,
                    "GET",
                    f"/api/local-agent/jobs/poll?node_id={NODE_ID}&mode=commit",
                    tok,
                    None,
                    None,
                    None,
                    15.0,
                )
                job = (data or {}).get("job")
                if isinstance(job, dict) and job.get("id"):
                    STATE["active_commit_count"] = 1
                    try:
                        await asyncio.to_thread(execute_commit_job_sync, job, base_urls, tok)
                    except Exception as exc:
                        STATE["last_error"] = str(exc)[:200]
                        print(f"[MacInverter][COMMIT ERR] {job.get('id')}: {exc}", flush=True)
                        try:
                            await asyncio.to_thread(
                                _http_req,
                                base_urls,
                                "POST",
                                f"/api/local-agent/jobs/{urllib.parse.quote(str(job.get('id') or ''), safe='')}/commit",
                                tok,
                                {"media_items": [], "error": str(exc)[:240]},
                                None,
                                None,
                                10.0,
                            )
                        except Exception:
                            pass
                    finally:
                        STATE["active_commit_count"] = 0
                    # Immediately check for next queued commit
                    continue
        except Exception:
            pass
        wait_stop = asyncio.create_task(stop.wait())
        wait_wake = asyncio.create_task(_COMMIT_WAKE.wait())
        try:
            await asyncio.wait([wait_stop, wait_wake], timeout=3.0, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (wait_stop, wait_wake):
                if not t.done():
                    t.cancel()


def get_inverter_status() -> dict[str, Any]:
    return dict(STATE)


if __name__ == "__main__":
    async def _standalone():
        stop = asyncio.Event()
        print("[MacInverter] Starting standalone Mac Inverter worker...", flush=True)
        await asyncio.gather(
            heartbeat_loop(stop),
            suggest_lane_loop(stop),
            commit_lane_loop(stop),
        )

    asyncio.run(_standalone())

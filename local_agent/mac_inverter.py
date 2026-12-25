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
import sqlite3
import subprocess
import time
import unicodedata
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
_EAGLE_INDEX_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eagle_media_index.db")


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
_EAGLE_FOLDER_MAP_CACHE: tuple[float, dict[str, str]] = (0.0, {})

_HARD_JUNK_FOLDER_TERMS = (
    "logo", "font chữ", "font chu", "màu sắc", "mau sac",
    "màu thương hiệu", "sound effect", "nguồn kiến thức",
    "clip mờ", "rác", "trash",
)
_HARD_JUNK_NAME_TERMS = (
    "logo", "watermark", "font", "bảng màu", "color palette",
)
_DESIGN_FOLDER_TERMS = (
    "thiết kế hình ảnh", "thiết kế sp", "thiet ke hinh anh", "thiet ke sp",
)
_DESIGN_REQUEST_TERMS = (
    "infographic", "thiết kế", "thiet ke", "banner", "poster",
    "đồ họa", "do hoa", "bảng giá", "bang gia", "menu", "chữ trên ảnh",
)
_REAL_PHOTO_FORCE_TERMS = (
    "ảnh thật", "anh that", "không ghép chữ", "không chữ", "khong chu",
    "tự nhiên", "tu nhien", "chụp thật", "chup that", "thực tế", "thuc te",
)
_RECENT_REAL_PHOTO_FOLDER_IDS = (
    "PHO_2026_12", "PHO_2026_11", "PHO_2026_10", "PHO_2026_09", "MWZYBBTBFRIZY",
)
_PRODUCT_FOLDER_IDS = ("MQC0IS4OEURR2",)
_EAGLE_ID_RE = re.compile(r"(?:^|[-_/])([A-Z0-9]{13})(?:\.[a-z0-9]{2,5})?$", re.IGNORECASE)


def _get_eagle_folder_map() -> dict[str, str]:
    """Return {folder_id: full_folder_path} cached for 5 minutes."""
    global _EAGLE_FOLDER_MAP_CACHE
    now_t = time.time()
    if _EAGLE_FOLDER_MAP_CACHE[1] and (now_t - _EAGLE_FOLDER_MAP_CACHE[0]) < 300.0:
        return _EAGLE_FOLDER_MAP_CACHE[1]
    fmap: dict[str, str] = {}

    def _walk(nodes: Any, prefix: str = "") -> None:
        for n in (nodes or []):
            if not isinstance(n, dict):
                continue
            fid = str(n.get("id") or "").strip()
            name = str(n.get("name") or "").strip()
            full = f"{prefix}/{name}" if (prefix and name) else (name or prefix)
            if fid and full:
                fmap[fid] = full
            _walk(n.get("children"), full)

    try:
        flist = _eagle_api_get("/api/folder/list", timeout=2.0)
        _walk(flist)
    except Exception:
        pass
    if not fmap:
        for lib in _all_local_eagle_libs():
            mf = os.path.join(lib, "metadata.json")
            if os.path.isfile(mf):
                try:
                    md = json.load(open(mf, "r", encoding="utf-8"))
                    _walk(md.get("folders"))
                    if fmap:
                        break
                except Exception:
                    pass
    _EAGLE_FOLDER_MAP_CACHE = (now_t, fmap)
    return fmap


def _resolve_folder_names(folders: Any, folder_map: dict[str, str]) -> list[str]:
    out: list[str] = []
    for f in (folders or []):
        s = str(f or "").strip()
        if not s:
            continue
        resolved = folder_map.get(s, s)
        if resolved not in out:
            out.append(resolved)
    return out


def _get_locally_used_eagle_ids() -> set[str]:
    """Collect all eagle_ids already used in local shadow DB posts so we never recycle posted assets."""
    used: set[str] = set()
    try:
        with replica.get_db() as db:
            rows = db.execute(
                "SELECT status, raw_json FROM posts WHERE status != 'idea'"
            ).fetchall()
        for row in rows:
            raw = {}
            try:
                raw = json.loads(row["raw_json"] or "{}")
            except Exception:
                continue
            if str(raw.get("deleted_at") or "").strip():
                continue
            eid = str(raw.get("eagle_id") or "").strip()
            if eid:
                used.add(eid)
            for m in (raw.get("media") or []):
                if not isinstance(m, dict):
                    continue
                meid = str(m.get("eagle_id") or "").strip()
                if meid:
                    used.add(meid)
                for key in ("filename", "name", "url", "rel_path"):
                    val = str(m.get(key) or "").strip()
                    if not val:
                        continue
                    base = os.path.basename(val)
                    mo = _EAGLE_ID_RE.search(base)
                    if mo:
                        used.add(mo.group(1).upper())
    except Exception:
        pass
    return used


def _infer_semantic_targets(job: dict[str, Any], folder_map: dict[str, str]) -> dict[str, Any]:
    """Map Vietnamese skincare brief to real Eagle semantic tags, folders, and asset-type preferences."""
    raw = " ".join([
        str(job.get("instruction") or ""),
        str(job.get("customer_hint") or ""),
        str(job.get("funnel_role") or ""),
        str(job.get("eagle_folder_scope") or ""),
    ]).lower()

    wants_logo = "logo" in raw
    f_scope_raw = str(job.get("eagle_folder_scope") or "").strip()
    f_scope_low = f_scope_raw.lower()
    wants_graphic = (
        any(t in raw for t in _DESIGN_REQUEST_TERMS)
        or any(t in f_scope_low for t in _DESIGN_FOLDER_TERMS)
    )
    if any(t in raw for t in _REAL_PHOTO_FORCE_TERMS) and not any(t in raw for t in ("infographic", "banner", "poster")):
        wants_graphic = False

    # Validate whether eagle_folder_scope matches a real Eagle folder name/ID
    valid_folder_scope = ""
    scope_folder_ids: list[str] = []
    if f_scope_raw:
        if f_scope_raw in folder_map:
            valid_folder_scope = folder_map[f_scope_raw]
            scope_folder_ids.append(f_scope_raw)
        else:
            for fid, fn in folder_map.items():
                if f_scope_low in fn.lower():
                    if not valid_folder_scope:
                        valid_folder_scope = f_scope_raw
                    scope_folder_ids.append(fid)

    target_tags: list[str] = []
    target_folder_ids: list[str] = list(scope_folder_ids[:3])
    funnel = str(job.get("funnel_role") or "").strip().lower()

    if funnel == "before_after" or any(t in raw for t in ("trước điều trị", "before", "mụn viêm", "mụn ẩn", "mụn sưng", "mụn cằm", "nốt đỏ", "hồng ban", "pie", "thâm", "nám", "sẹo", "tình trạng da")):
        target_tags.append("Giai_Đoạn_Trước_Điều_Trị")
    if funnel in ("before_after", "hero") or any(t in raw for t in ("sau kết quả", "after", "phục hồi", "cải thiện", "láng mịn", "dịu nhẹ", "b5", "ceramide", "hết mụn")):
        target_tags.append("Giai_Đoạn_Sau_Kết_Quả")
    if funnel in ("process", "asmr") or any(t in raw for t in ("quy trình", "liệu trình", "soi da", "lấy mụn", "lấy nhân mụn", "đắp nạ", "chiếu đèn", "led", "dược sĩ", "clinic", "spa", "tư vấn")):
        target_tags.append("B-Roll_Liệu_Trình")
    if funnel == "hook_3s" or any(t in raw for t in ("hook", "viral", "giữ chân")):
        target_tags.append("Hook_3s_Viral")
    if any(t in raw for t in ("sản phẩm", "kem chống nắng", "chống nắng", "sữa rửa mặt", "serum", "tuýp", "chai")):
        target_folder_ids.extend(_PRODUCT_FOLDER_IDS)

    if "Chất_Lượng_5_Sao_Hero" not in target_tags:
        target_tags.append("Chất_Lượng_5_Sao_Hero")
    for fid in _RECENT_REAL_PHOTO_FOLDER_IDS:
        if fid not in target_folder_ids:
            target_folder_ids.append(fid)

    return {
        "wants_logo": wants_logo,
        "wants_graphic": wants_graphic,
        "valid_folder_scope": valid_folder_scope,
        "target_tags": target_tags,
        "target_folder_ids": target_folder_ids,
    }


def _classify_asset(
    cand: dict[str, Any],
    folder_names: list[str],
    wants_logo: bool = False,
) -> dict[str, Any]:
    title_low = str(cand.get("title") or "").strip().lower()
    f_joined = " ".join(folder_names).lower()
    tags_set = {str(t).strip() for t in (cand.get("tags") or [])}
    media_type = str(cand.get("media_type") or "photo").lower()

    is_hard_junk = (
        not wants_logo
        and (
            any(t in f_joined for t in _HARD_JUNK_FOLDER_TERMS)
            or any(t in title_low for t in _HARD_JUNK_NAME_TERMS)
        )
    )
    is_camera_name = bool(re.match(r"^(ảnh\s*[–-]|img_|dsc|pxl_|video\s*[–-]|[0-9a-f]{8}-[0-9a-f]{4}-)", title_low))
    word_count = len(re.findall(r"[a-zA-ZÀ-ỹ0-9]+", title_low))
    is_long_graphic_title = (not is_camera_name) and word_count >= 5 and len(title_low) >= 24
    is_design_graphic = (
        any(t in f_joined for t in _DESIGN_FOLDER_TERMS)
        or title_low in ("tải xuống", "download", "content")
        or is_long_graphic_title
    )
    is_video_still_proxy = (
        media_type == "photo"
        and (
            "Footage_Google_Photos" in tags_set
            or "Video_Dọc_9:16" in tags_set
            or "kho video proxy" in f_joined
        )
    )
    is_customer_album = "album khách hàng" in f_joined or any(t.startswith("Khách_") for t in tags_set)
    is_real_photo = (
        not is_hard_junk
        and not is_design_graphic
        and not is_video_still_proxy
        and (
            "Ảnh_Google_Photos" in tags_set
            or "Chất_Lượng_5_Sao_Hero" in tags_set
            or "Giai_Đoạn_Trước_Điều_Trị" in tags_set
            or "Giai_Đoạn_Sau_Kết_Quả" in tags_set
            or "kho hình ảnh" in f_joined
            or "ảnh t12" in f_joined
            or "sản phẩm mẫu" in f_joined
            or is_customer_album
        )
    )
    if is_hard_junk:
        asset_class = "logo/rác"
    elif is_design_graphic:
        asset_class = "thiết kế đồ họa"
    elif is_video_still_proxy:
        asset_class = "khung hình proxy video"
    elif is_customer_album:
        asset_class = "ảnh ca khách hàng"
    elif is_real_photo:
        asset_class = "ảnh chụp thật"
    else:
        asset_class = "tư liệu Eagle"
    return {
        "is_hard_junk": is_hard_junk,
        "is_design_graphic": is_design_graphic,
        "is_video_still_proxy": is_video_still_proxy,
        "is_customer_album": is_customer_album,
        "is_real_photo": is_real_photo,
        "asset_class": asset_class,
    }


def _burst_bucket_key(cand: dict[str, Any]) -> str:
    """Group burst shots taken within the same ~10-minute window so top 6 show distinct scenes."""
    title = str(cand.get("title") or "").strip()
    # e.g. 'Ảnh – Dọc – 143221 4 thg 12, 2026' -> bucket by date + HH + 10-min block
    mo = re.search(r"(\d{2})(\d{2})\d{2}\s+(\d{1,2}\s+thg\s+\d{1,2},\s+\d{4})", title)
    if mo:
        hh, mm, day = mo.group(1), int(mo.group(2)) // 10, mo.group(3)
        return f"gphotos:{day}:{hh}:{mm}"
    # Fallback: bucket IMG_xxxx within blocks of 5
    mo2 = re.match(r"^(IMG|DSC)_?(\d+)$", title, re.IGNORECASE)
    if mo2:
        return f"cam:{mo2.group(1).upper()}:{int(mo2.group(2)) // 5}"
    return f"id:{cand.get('eagle_id', '')}"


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
    min_star: int = 0,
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
    if min_star > 0:
        args["min_star"] = int(min_star)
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


def _search_eagle_desktop_api(
    keywords: list[str],
    want_kind: str = "all",
    limit: int = 48,
    target_tags: list[str] | None = None,
    target_folder_ids: list[str] | None = None,
    folder_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Ultra-fast (~10ms/query) native Eagle Desktop API multi-tier retrieval (keywords + semantic tags + recent real-photo folders)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    fmap = folder_map or {}
    wanted_exts = VIDEO_EXTS if want_kind == "video" else (PHOTO_EXTS if want_kind == "photo" else (PHOTO_EXTS | VIDEO_EXTS))

    def _collect(params: dict[str, Any], matched_label: str) -> None:
        if len(out) >= limit:
            return
        try:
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
                    "folders": _resolve_folder_names(it.get("folders") or [], fmap),
                    "source_url": str(it.get("url") or "").strip(),
                    "duration_sec": it.get("duration"),
                    "width": int(it.get("width") or 0),
                    "height": int(it.get("height") or 0),
                    "matched_kw": matched_label,
                    "source": "eagle_desktop_api",
                })
                if len(out) >= limit:
                    break
        except Exception:
            return

    # Tier 1: Explicit keyword hits (fast)
    for kw in keywords[:4]:
        if kw:
            _collect({"keyword": kw, "orderBy": "-CREATEDATE", "limit": 20}, kw)

    # Tier 2: Semantic Eagle tags (single-tag newest-first, ~15ms each) -> guarantees real 4-5* clinical photos!
    for tg in (target_tags or [])[:3]:
        if tg:
            _collect({"tags": tg, "orderBy": "-CREATEDATE", "limit": 24}, f"tag:{tg}")

    # Tier 3: Recent real-photo folders (Dec/Nov/Oct 2026 + Ảnh T12 + Sản phẩm mẫu, ~7ms each)
    for fid in (target_folder_ids or [])[:4]:
        if fid:
            _collect({"folders": fid, "orderBy": "-CREATEDATE", "limit": 20}, f"folder:{fmap.get(fid, fid)}")

    return out


def _strip_vn_accents(s: str) -> str:
    s = (s or "").replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _search_eagle_sqlite_index(
    keywords: list[str],
    want_kind: str = "all",
    exclude_ids: set[str] | None = None,
    job: dict[str, Any] | None = None,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Instant (<5ms, 0-token) retrieval from local 20,918-photo eagle_media_index.db even when Eagle GUI is closed."""
    if want_kind == "video" or not os.path.isfile(_EAGLE_INDEX_DB):
        return []
    excl = exclude_ids or set()
    job = job or {}
    instr = f"{job.get('instruction', '')} {job.get('funnel_role', '')} {job.get('eagle_folder_scope', '')}".lower()
    instr_ascii = _strip_vn_accents(instr)

    inferred_pools: list[str] = []
    if any(w in instr_ascii for w in ("san pham", "duoc my pham", "hoat chat", "tuyp", "hop", "serum", "kem", "megaduo", "retinal", "b5", "srm", "chong nang")):
        inferred_pools.append("sanpham")
    if any(w in instr_ascii for w in ("lay mun", "nan mun", "clinic", "den", "dien di", "peel", "vo khuan", "lieu trinh", "mat na", "cham soc")):
        inferred_pools.append("clinic")
    if any(w in instr_ascii for w in ("tu van", "soi da", "duoc si", "dung quay")):
        inferred_pools.append("tuvan")
    if any(w in instr_ascii for w in ("truoc sau", "before", "after", "da that", "nen da", "ket qua", "mun viem", "tham")):
        inferred_pools.append("dathat")
    if any(w in instr_ascii for w in ("infographic", "routine", "so do")):
        inferred_pools.append("infographic")
    if any(w in instr_ascii for w in ("khong gian", "bang hieu", "nha thuoc", "co so", "quay")):
        inferred_pools.append("khonggian")

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        conn = sqlite3.connect(_EAGLE_INDEX_DB, timeout=2.0)
        conn.row_factory = sqlite3.Row
        cols = {r[1] for r in conn.execute("PRAGMA table_info(eagle_photos)").fetchall()}
        ss_clause = " AND COALESCE(suspect_screenshot, 0) = 0" if "suspect_screenshot" in cols else ""
        base_where = (
            "hydrated_full = 1 AND is_cluster_rep = 1 "
            "AND quality_tier IN ('A_hero_rep', 'B_usable_rep') "
            "AND COALESCE(vision_pool, '') != 'reject'" + ss_clause
        )

        def _push_rows(rows: list[sqlite3.Row], label: str) -> None:
            for r in rows:
                eid = str(r["eagle_id"] or "").strip()
                if not eid or eid in seen or eid.upper() in excl:
                    continue
                seen.add(eid)
                try:
                    tags = list(json.loads(r["tags_json"] or "[]"))
                except Exception:
                    tags = []
                try:
                    folders = list(json.loads(r["folders_json"] or "[]"))
                except Exception:
                    folders = []
                v_status = str(r["vision_status"] or "")
                v_pool = str(r["vision_pool"] or "")
                v_sum = str(r["vision_summary"] or "").strip()
                if v_status == "verified" and "AI_Vision_Verified" not in tags:
                    tags.append("AI_Vision_Verified")
                if v_pool and f"Pool_{v_pool}" not in tags:
                    tags.append(f"Pool_{v_pool}")
                title = f"{r['name']} — {v_sum}" if (v_sum and v_sum != r["name"]) else str(r["name"] or eid)
                out.append({
                    "eagle_id": eid,
                    "title": title,
                    "media_type": "photo",
                    "star": max(int(r["star"] or 0), int(r["vision_star"] or 0)),
                    "tags": tags,
                    "folders": folders,
                    "source_url": "",
                    "width": int(r["width"] or 0),
                    "height": int(r["height"] or 0),
                    "matched_kw": label,
                    "vision_verified": v_status == "verified",
                    "vision_pool": v_pool,
                    "blur_score": float(r["blur_score"] or 0.0),
                    "_full_path": str(r["full_path"] or ""),
                    "_thumb_path": str(r["thumb_path"] or ""),
                    "source": "eagle_sqlite_index",
                })
                if len(out) >= limit:
                    break

        # Pass 1 (HIGHEST PRIORITY): AI-Vision-Verified items in inferred semantic pools!
        if inferred_pools:
            ph = ",".join("?" * len(inferred_pools))
            rows = conn.execute(
                f"SELECT * FROM eagle_photos WHERE {base_where} AND vision_pool IN ({ph}) "
                "ORDER BY CASE WHEN vision_status='verified' THEN 1 ELSE 0 END DESC, "
                "MAX(vision_star, star) DESC, blur_score DESC LIMIT 24",
                tuple(inferred_pools),
            ).fetchall()
            _push_rows(rows, f"idx_pool:{','.join(inferred_pools)}")

        # Pass 2: Keyword hits (both original Vietnamese + ASCII unaccented) across AI vision_summary, name, folders, tags, customer_name
        kw_variants: list[str] = []
        for kw in keywords[:5]:
            for v in (kw, _strip_vn_accents(kw)):
                v = v.strip()
                if len(v) >= 2 and v not in kw_variants:
                    kw_variants.append(v)
        for kw in kw_variants[:8]:
            if len(out) >= limit:
                break
            pat = f"%{kw}%"
            rows = conn.execute(
                f"SELECT * FROM eagle_photos WHERE {base_where} "
                "AND (vision_summary LIKE ? OR name LIKE ? OR folders_json LIKE ? OR tags_json LIKE ? OR customer_name LIKE ?) "
                "ORDER BY CASE WHEN vision_status='verified' THEN 1 ELSE 0 END DESC, "
                "MAX(vision_star, star) DESC, is_curated DESC, blur_score DESC LIMIT 16",
                (pat, pat, pat, pat, pat),
            ).fetchall()
            _push_rows(rows, f"idx_kw:{kw}")

        # Pass 3: Fallback top curated / AI-verified sharp real photos so remote teammates never get 0 results
        if len(out) < min(12, limit):
            rows = conn.execute(
                f"SELECT * FROM eagle_photos WHERE {base_where} "
                "ORDER BY CASE WHEN vision_status='verified' THEN 1 ELSE 0 END DESC, "
                "is_curated DESC, MAX(vision_star, star) DESC, blur_score DESC LIMIT 24"
            ).fetchall()
            _push_rows(rows, "idx_curated_top")
        conn.close()
    except Exception as exc:
        print(f"[MacInverter][SQLITE_INDEX WARN] {exc}", flush=True)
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


def _score_candidate(
    cand: dict[str, Any],
    keywords: list[str],
    job: dict[str, Any],
    has_thumb: bool,
    sem: dict[str, Any] | None = None,
) -> tuple[int, str]:
    sem = sem or {}
    wants_logo = bool(sem.get("wants_logo"))
    wants_graphic = bool(sem.get("wants_graphic"))
    target_tags = list(sem.get("target_tags") or [])
    valid_folder_scope = str(sem.get("valid_folder_scope") or "").strip().lower()

    folder_names = [str(x) for x in (cand.get("folders") or []) if str(x).strip()]
    cls = _classify_asset(cand, folder_names, wants_logo=wants_logo)
    cand["asset_class"] = cls["asset_class"]
    cand["is_hard_junk"] = cls["is_hard_junk"]

    score = 40
    reasons: list[str] = [cls["asset_class"]]
    tags = [str(t) for t in (cand.get("tags") or [])]
    tags_set = set(tags)
    hay = f"{cand.get('title', '')} {' '.join(tags)} {' '.join(folder_names)}".lower()

    if cls["is_hard_junk"] or "Pool_Reject_KhongDung" in tags_set or cand.get("vision_pool") == "reject":
        return -999, "loại trừ (logo/rác/reject)"

    if cand.get("vision_verified") or "AI_Vision_Verified" in tags_set:
        score += 20
        reasons.append("AI-Verified")

    if cls["is_real_photo"]:
        score += 18
    elif cls["is_design_graphic"]:
        if wants_graphic:
            score += 14
            reasons.append("đúng yêu cầu thiết kế")
        else:
            score -= 42
            reasons.append("ưu tiên thấp (có chữ/thiết kế)")

    if cls["is_video_still_proxy"]:
        score -= 22

    # Semantic stage tags from Eagle library
    matched_sem = [tg for tg in target_tags if tg in tags_set and tg != "Chất_Lượng_5_Sao_Hero"]
    if matched_sem:
        score += 16
        stage_lbl = matched_sem[0].replace("Giai_Đoạn_", "").replace("_", " ")
        reasons.append(stage_lbl)

    kw_hits = [k for k in keywords if k and k in hay]
    if kw_hits:
        # Don't let design graphics override real-photo preference purely by filename keyword
        kw_bonus = min(28, len(kw_hits) * 11) if (wants_graphic or not cls["is_design_graphic"]) else min(12, len(kw_hits) * 5)
        score += kw_bonus
        reasons.append(f"khớp: {', '.join(kw_hits[:3])}")

    star = int(cand.get("star") or 0)
    if star >= 5 or "Chất_Lượng_5_Sao_Hero" in tags_set:
        score += 18
        reasons.append("5★ Hero")
    elif star == 4:
        score += 9
        reasons.append("4★")

    if "Năm_2026" in tags_set or "2026" in " ".join(folder_names):
        score += 10
    elif "Năm_2025" in tags_set or "2025" in " ".join(folder_names):
        score += 5

    if valid_folder_scope and any(valid_folder_scope in fn.lower() for fn in folder_names):
        score += 38
        reasons.append("đúng thư mục")

    c_hint = str(job.get("customer_hint") or "").strip().lower()
    if c_hint and c_hint in hay:
        score += 22
        reasons.append(f"khách {job.get('customer_hint')}")

    src_url = str(cand.get("source_url") or "")
    if _is_competitor_source(src_url):
        score -= 45
        reasons.append("nguồn ngoài")

    w = int(cand.get("width") or 0)
    h = int(cand.get("height") or 0)
    if w > 0 and h > 0:
        ori = "dọc" if h > w * 1.1 else ("ngang" if w > h * 1.1 else "vuông")
        cand["orientation"] = f"{ori} {w}x{h}"
        reasons.append(cand["orientation"])
    else:
        cand["orientation"] = ""

    if folder_names:
        short_f = folder_names[-1].split("/")[-1]
        # Strip customer phone numbers (PII) before exposing folder label to external AI/Hub
        short_f = re.sub(r"[-–—\s]*\b0\d{8,10}\b", "", short_f).strip(" -–—()")
        cand["folder"] = short_f
        if short_f:
            reasons.append(short_f)
    else:
        cand["folder"] = ""

    if not has_thumb:
        score -= 10

    if cand.get("is_dataless"):
        score -= 35
        reasons.append("☁️ trên Drive")
    else:
        score += 14
        reasons.append("sẵn đĩa")

    # Preserve unclamped raw_score for accurate ranking; expose clamped 1..99 score
    cand["_raw_score"] = score
    display_score = max(1, min(99, score))
    note = " · ".join(reasons) if reasons else f"từ {cand.get('source', 'Eagle')}"
    return display_score, note


def _select_diverse_top(
    pre_ranked: list[tuple[int, dict[str, Any], str, str]],
    limit: int = 6,
) -> list[tuple[int, dict[str, Any], str, str]]:
    """Pick top candidates while limiting burst duplicates from the same shoot window."""
    chosen: list[tuple[int, dict[str, Any], str, str]] = []
    overflow: list[tuple[int, dict[str, Any], str, str]] = []
    seen_buckets: set[str] = set()
    for entry in pre_ranked:
        cand = entry[1]
        bkey = _burst_bucket_key(cand)
        if bkey not in seen_buckets:
            seen_buckets.add(bkey)
            chosen.append(entry)
            if len(chosen) >= limit:
                return chosen
        else:
            overflow.append(entry)
    for entry in overflow:
        chosen.append(entry)
        if len(chosen) >= limit:
            break
    return chosen


def rank_eagle_candidates_for_job(
    job: dict[str, Any],
    limit: int = 6,
) -> list[tuple[int, dict[str, Any], str, str]]:
    """Unified smart Eagle candidate retrieval, filtering, dedup, scoring, and burst-diversification."""
    folder_map = _get_eagle_folder_map()
    exclude_ids = {str(x).strip().upper() for x in (job.get("exclude_eagle_ids") or []) if str(x).strip()}
    exclude_ids |= _get_locally_used_eagle_ids()

    req_mtype = str(job.get("media_type") or "any").strip().lower()
    want_kind = "video" if req_mtype == "video" else ("photo" if req_mtype in ("image", "photo", "single_image", "carousel") else "all")
    keywords = _extract_search_keywords(job)
    sem = _infer_semantic_targets(job, folder_map)
    valid_folder_scope = sem["valid_folder_scope"]
    primary_kw = keywords[0] if keywords else ""
    primary_tag = sem["target_tags"][0] if sem["target_tags"] else ""

    mcp_items: list[dict[str, Any]] = []
    desk_items: list[dict[str, Any]] = []
    needs_deep_mcp = bool(valid_folder_scope or str(job.get("customer_hint") or "").strip() or str(job.get("funnel_role") or "").strip())
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        f_desk = pool.submit(
            _search_eagle_desktop_api,
            keywords,
            want_kind,
            56,
            sem["target_tags"],
            sem["target_folder_ids"],
            folder_map,
        )
        # Query Vision MCP using valid folder scope OR semantic tag + min_star=4 (avoid 0-hit bogus folder like 'khaihoan')
        mcp_kw = primary_kw if (valid_folder_scope or str(job.get("customer_hint") or "").strip()) else ""
        mcp_tag = "" if (mcp_kw or valid_folder_scope) else primary_tag
        mcp_min_star = 4 if (want_kind == "photo" and not sem["wants_graphic"]) else 0
        f_mcp = pool.submit(_search_vision_mcp_8898, mcp_kw, valid_folder_scope, mcp_tag, want_kind, mcp_min_star, 20, 5.5)
        try:
            desk_items = f_desk.result(timeout=3.0)
        except Exception:
            desk_items = []
        mcp_wait = 5.5 if (needs_deep_mcp or len(desk_items) < 8) else 2.5
        try:
            mcp_items = f_mcp.result(timeout=mcp_wait)
        except Exception:
            mcp_items = []
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    sql_items = _search_eagle_sqlite_index(keywords, want_kind, exclude_ids, job, limit=40)
    merged: dict[str, dict[str, Any]] = {}
    for item in sql_items + desk_items + mcp_items:
        eid = str(item.get("eagle_id") or "").strip()
        if not eid or eid.upper() in exclude_ids:
            continue
        item["folders"] = _resolve_folder_names(item.get("folders") or [], folder_map)
        if eid not in merged:
            merged[eid] = item
        else:
            if item.get("tags") and not merged[eid].get("tags"):
                merged[eid]["tags"] = item["tags"]
            if item.get("folders") and not merged[eid].get("folders"):
                merged[eid]["folders"] = item["folders"]
            if item.get("source_url") and not merged[eid].get("source_url"):
                merged[eid]["source_url"] = item["source_url"]
            if item.get("star") and not merged[eid].get("star"):
                merged[eid]["star"] = item["star"]
            if item.get("width") and not merged[eid].get("width"):
                merged[eid]["width"] = item["width"]
                merged[eid]["height"] = item["height"]

    pre_ranked: list[tuple[int, dict[str, Any], str, str]] = []
    for eid, cand in merged.items():
        if cand.get("_full_path") and os.path.isfile(str(cand["_full_path"])):
            orig_p = str(cand["_full_path"])
            thumb_p = str(cand.get("_thumb_path") or "") if os.path.isfile(str(cand.get("_thumb_path") or "")) else ""
            meta = {}
        else:
            orig_p, thumb_p, meta = resolve_eagle_disk_paths(eid)
        if not orig_p and not thumb_p:
            continue
        if meta:
            if not cand.get("title"):
                cand["title"] = str(meta.get("name") or "")
            if not cand.get("tags"):
                cand["tags"] = list(meta.get("tags") or [])
            if not cand.get("folders") and meta.get("folders"):
                cand["folders"] = _resolve_folder_names(meta.get("folders"), folder_map)
            if not cand.get("source_url"):
                cand["source_url"] = str(meta.get("url") or "")
            if not cand.get("star") and meta.get("star"):
                cand["star"] = int(meta.get("star") or 0)
            if not cand.get("width") and meta.get("width"):
                cand["width"] = int(meta.get("width") or 0)
                cand["height"] = int(meta.get("height") or 0)
            if meta.get("duration") and not cand.get("duration_sec"):
                cand["duration_sec"] = meta.get("duration")
        cand["is_dataless"] = bool(orig_p and _is_dataless_cloud_file(orig_p))
        score, note = _score_candidate(cand, keywords, job, has_thumb=bool(thumb_p or orig_p), sem=sem)
        if cand.get("is_hard_junk") or score < 0:
            continue
        cand["score"] = score
        cand["note"] = note
        pre_ranked.append((score, cand, orig_p, thumb_p))

    # Also boost Tháng_2026-12 / newest months slightly via sort key so fresh Dec 2026 photos surface first
    def _sort_key(entry: tuple[int, dict[str, Any], str, str]) -> tuple[int, int, int, int]:
        c = entry[1]
        tags_l = c.get("tags") or []
        recency = 2 if "Tháng_2026-12" in tags_l else (1 if "Tháng_2026-11" in tags_l else 0)
        return (int(c.get("_raw_score", entry[0])), 1 if not c.get("is_dataless") else 0, recency, int(c.get("star") or 0))

    pre_ranked.sort(key=_sort_key, reverse=True)
    return _select_diverse_top(pre_ranked, limit=limit)


def suggest_eagle_candidates_local(
    brief: str,
    media_type: str = "image",
    limit: int = 8,
    exclude_ids: list[str] | None = None,
    eagle_folder_scope: str = "",
    funnel_role: str = "",
) -> list[dict[str, Any]]:
    """Shared local candidate suggester used by local_bridge_8896.py Anti inbox pre-matcher."""
    job = {
        "instruction": brief,
        "media_type": media_type,
        "exclude_eagle_ids": list(exclude_ids or []),
        "eagle_folder_scope": eagle_folder_scope,
        "funnel_role": funnel_role,
    }
    top = rank_eagle_candidates_for_job(job, limit=limit)
    out: list[dict[str, Any]] = []
    for _, cand, _, _ in top:
        eid = cand["eagle_id"]
        out.append({
            "eagle_id": eid,
            "name": str(cand.get("title") or eid),
            "tags": cand.get("tags") or [],
            "star": int(cand.get("star") or 0),
            "folder": cand.get("folder") or "",
            "asset_class": cand.get("asset_class") or "",
            "orientation": cand.get("orientation") or "",
            "score": int(cand.get("score") or 50),
            "note": str(cand.get("note") or ""),
            "local_ready": not bool(cand.get("is_dataless")),
            "source": str(cand.get("source") or "mac_inverter"),
            "thumb_url": f"http://127.0.0.1:8897/_local/eagle/thumb?id={eid}",
            "file_url": f"http://127.0.0.1:8897/_local/eagle/file?id={eid}",
        })
    return out


# ---------------------------------------------------------------------------
# Fast Lane (suggest) & Heavy Sequential Lane (commit) Executors
# ---------------------------------------------------------------------------

def execute_suggest_job_sync(job: dict[str, Any], base_urls: list[str], token: str) -> dict[str, Any]:
    t0 = time.time()
    job_id = str(job.get("id") or "")
    top = rank_eagle_candidates_for_job(job, limit=6)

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
            "folder": cand.get("folder") or "",
            "star": int(cand.get("star") or 0),
            "asset_class": cand.get("asset_class") or "",
            "orientation": cand.get("orientation") or "",
            "local_ready": not bool(cand.get("is_dataless")),
            "duration_sec": cand.get("duration_sec"),
            "score": cand.get("score") or 50,
            "note": cand.get("note") or "",
        })
        if tb:
            multipart_files.append((f"thumb_{cid}", f"{cid}_{cand['eagle_id']}.jpg", tb, "image/jpeg"))

    err_msg = "" if candidates_out else "Không tìm thấy ảnh/clip tồn tại trên ổ đĩa Eagle khớp yêu cầu (sau khi lọc chống trùng & lọc logo)."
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
                if os.path.isfile(_EAGLE_INDEX_DB):
                    caps.append("eagle_sqlite_index_20k")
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

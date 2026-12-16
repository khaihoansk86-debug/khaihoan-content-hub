#!/usr/bin/env python3
"""Lightweight TCP bridge: 127.0.0.1:8896 -> 192.168.1.92:8896 (HTTP/WS/SSE)
+ Local Mac Chrome Profile resolver at /_local/chrome-profile?device_id=...
"""
import asyncio
import concurrent.futures
import getpass
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

import local_replica as replica
import mac_inverter

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8896
LOCAL_API_PORT = 8897
VISION_MCP_URL = "http://127.0.0.1:8898/mcp"
DEFAULT_TARGET_HOST = "192.168.1.102"
DEFAULT_TARGET_PORT = 8896
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge_config.json")
CHANNELS_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profile_channels.json")
PENDING_SCANS: dict = {}


def fire_anti_beep(title: str = "Content Hub · BEEP Anti", body: str = "Gemini vừa gọi Anti chọn ảnh Eagle!") -> dict:
    """Play an instant audible macOS Beep + Desktop Notification when Gemini hands off a task to Anti."""
    now = replica._now()
    replica.set_meta("last_beep_at", now)
    sound_ok = False
    notif_ok = False
    try:
        if sys.platform == "darwin":
            if os.path.isfile("/System/Library/Sounds/Ping.aiff"):
                subprocess.Popen(
                    ["afplay", "/System/Library/Sounds/Ping.aiff"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                sound_ok = True
            safe_t = title.replace("\\", "").replace('"', "'")[:80]
            safe_b = body.replace("\\", "").replace('"', "'")[:180]
            subprocess.Popen(
                ["osascript", "-e", f'display notification "{safe_b}" with title "{safe_t}"'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            notif_ok = True
    except Exception:
        pass
    print(f"[BEEP Anti @ {now}] {title} — {body}", flush=True)
    return {"ok": True, "beeped_at": now, "sound_ok": sound_ok, "notif_ok": notif_ok}


def _extract_visual_keywords(text: str) -> list[str]:
    """Extract clean Vietnamese/English skincare visual keywords from a Gemini brief for Eagle Vision MCP search."""
    raw = (text or "").lower()
    priority_terms = [
        "soi da", "dược sĩ", "lấy nhân mụn", "nặn mụn", "phục hồi", "b5", "ceramide",
        "led", "mụn", "peel", "nám", "thâm", "kem chống nắng", "chống nắng", "retinol",
        "bha", "serum", "rửa mặt", "dưỡng ẩm", "khải hoàn", "spa", "routine", "treatment",
        "tư vấn", "cấp ẩm", "da nhạy cảm", "da dầu", "sẹo", "trị mụn", "skincare",
    ]
    found = [t for t in priority_terms if t in raw]
    if not found:
        words = [w for w in re.findall(r"[a-zA-ZÀ-ỹ0-9]{3,}", raw) if w not in ("ảnh", "hình", "chọn", "cho", "bài", "eagle", "anti", "gemini", "threads", "cần", "thật", "không")]
        found = words[:4]
    return found[:5] or ["skincare"]


def prematch_eagle_via_vision_mcp(brief: str, media_type: str = "image", limit: int = 8) -> list[dict]:
    """Query local gphotos-content-vision MCP (127.0.0.1:8898/mcp) to pre-match top Eagle candidates for Anti."""
    kind = "video" if media_type == "video" else "photo"
    keywords = _extract_visual_keywords(brief)
    candidates: list[dict] = []
    seen_ids: set[str] = set()

    # 1. Try local gphotos-content-vision MCP (:8898)
    try:
        def _mcp_post(sid, method, params=None, req_id=1):
            hdrs = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
            if sid:
                hdrs["Mcp-Session-Id"] = sid
            body = {"jsonrpc": "2.0", "method": method}
            if req_id is not None:
                body["id"] = req_id
            if params is not None:
                body["params"] = params
            req = urllib.request.Request(VISION_MCP_URL, data=json.dumps(body).encode("utf-8"), headers=hdrs, method="POST")
            with urllib.request.urlopen(req, timeout=5.0) as r:
                out_sid = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id") or sid
                raw = r.read().decode("utf-8", errors="replace")
                return out_sid, raw

        sid, _ = _mcp_post(None, "initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "mac_companion_backend", "version": "3.7.0"},
        }, req_id=1)
        _mcp_post(sid, "notifications/initialized", {}, req_id=None)
        replica.set_meta("vision_mcp_online", "1")

        for idx, kw in enumerate(keywords[:3]):
            if len(candidates) >= limit:
                break
            _, raw_res = _mcp_post(sid, "tools/call", {
                "name": "search_eagle_items",
                "arguments": {"keyword": kw, "kind": kind, "limit": limit},
            }, req_id=2 + idx)
            # Handle both JSON and SSE-wrapped JSON-RPC response
            json_line = raw_res
            if "data:" in raw_res:
                for ln in raw_res.splitlines():
                    if ln.startswith("data:"):
                        json_line = ln[5:].strip()
            obj = json.loads(json_line)
            content_blocks = ((obj.get("result") or {}).get("content") or [])
            for blk in content_blocks:
                if blk.get("type") == "text":
                    try:
                        parsed = json.loads(blk["text"])
                        items = parsed.get("items") if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                        for it in items or []:
                            eid = str(it.get("id") or it.get("eagle_id") or "")
                            if not eid or eid in seen_ids:
                                continue
                            seen_ids.add(eid)
                            candidates.append({
                                "eagle_id": eid,
                                "name": str(it.get("name") or ""),
                                "tags": it.get("tags") or [],
                                "star": it.get("star") or 0,
                                "folder": it.get("folder") or it.get("folders") or "",
                                "matched_keyword": kw,
                                "source": "vision_mcp_8898",
                                "thumb_url": f"http://127.0.0.1:8897/_local/eagle/thumb?id={eid}",
                                "file_url": f"http://127.0.0.1:8897/_local/eagle/file?id={eid}",
                            })
                            if len(candidates) >= limit:
                                break
                    except Exception:
                        pass
    except Exception:
        replica.set_meta("vision_mcp_online", "0")

    # 2. Fast native Eagle Desktop API keyword search (http://127.0.0.1:41595/api/item/list?keyword=...) -> 0.09s across 24k items!
    photo_exts = {"jpg", "jpeg", "png", "webp", "heic"}
    video_exts = {"mp4", "mov", "m4v", "webm"}
    wanted_exts = video_exts if media_type == "video" else photo_exts
    if len(candidates) < limit:
        for kw in keywords[:4]:
            if len(candidates) >= limit:
                break
            try:
                qs = urllib.parse.urlencode({"keyword": kw, "limit": 20})
                data = _eagle_local_req(f"/api/item/list?{qs}")
                rows = data if isinstance(data, list) else (data.get("data") or [] if isinstance(data, dict) else [])
                for it in rows:
                    eid = str(it.get("id") or "")
                    ext = str(it.get("ext") or "").lower().lstrip(".")
                    if not eid or eid in seen_ids or (wanted_exts and ext and ext not in wanted_exts):
                        continue
                    seen_ids.add(eid)
                    candidates.append({
                        "eagle_id": eid,
                        "name": str(it.get("name") or ""),
                        "ext": ext,
                        "tags": it.get("tags") or [],
                        "star": it.get("star") or 0,
                        "matched_keyword": kw,
                        "source": "eagle_desktop_api",
                        "thumb_url": f"http://127.0.0.1:8897/_local/eagle/thumb?id={eid}",
                        "file_url": f"http://127.0.0.1:8897/_local/eagle/file?id={eid}",
                    })
                    if len(candidates) >= limit:
                        break
            except Exception:
                pass
    return candidates[:limit]


def process_new_anti_task_trigger(task_obj: dict) -> dict:
    """Pre-match Eagle Vision candidates + fire audible macOS BEEP for a newly received Anti task."""
    tid = str(task_obj.get("id") or "")
    brief = str(task_obj.get("brief") or "").strip()
    ref = str(task_obj.get("ref_code") or task_obj.get("post_id") or "")
    mtype = str(task_obj.get("media_type") or "image")
    cands = prematch_eagle_via_vision_mcp(brief, media_type=mtype, limit=8)
    replica.mark_local_anti_task_beeped(tid, candidates=cands)
    fire_anti_beep(
        title=f"BEEP Anti · {ref}" if ref else "BEEP Anti · Có việc từ Gemini",
        body=f"{brief[:120]} ({len(cands)} ứng viên Eagle sẵn sàng)" if brief else f"Có yêu cầu gắn ảnh Eagle mới ({len(cands)} ứng viên)",
    )
    return {"task_id": tid, "candidates_count": len(cands)}

if os.name == "nt":
    CHROME_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data")
elif sys.platform == "darwin":
    CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome")
else:
    CHROME_DIR = os.path.expanduser("~/.config/google-chrome")


def profile_has_extension(profile_dir: str) -> bool:
    pref_path = os.path.join(CHROME_DIR, profile_dir, "Preferences")
    if not os.path.exists(pref_path):
        return False
    try:
        with open(pref_path, "r", encoding="utf-8") as f:
            pref = json.load(f)
        for ed in (pref.get("extensions", {}).get("settings", {}) or {}).values():
            p = str(ed.get("path") or "")
            n = str((ed.get("manifest") or {}).get("name") or "")
            if "ContentHub_Chrome_Extension" in p or "Content Hub" in n:
                return True
    except Exception:
        pass
    return False


def load_channels_cache():
    try:
        with open(CHANNELS_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_profile_channels(profile_dir: str, channels: list):
    if not profile_dir:
        return False
    cache = load_channels_cache()
    cache[profile_dir] = channels if isinstance(channels, list) else []
    with open(CHANNELS_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)
    return True


def get_target():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return str(cfg.get("target_host") or DEFAULT_TARGET_HOST), int(cfg.get("target_port") or DEFAULT_TARGET_PORT)
    except Exception:
        return DEFAULT_TARGET_HOST, DEFAULT_TARGET_PORT


def save_target(host: str, port: int = 8896) -> None:
    try:
        existing = {}
        if os.path.isfile(CONFIG_PATH):
            try:
                existing = json.load(open(CONFIG_PATH, "r", encoding="utf-8"))
                if not isinstance(existing, dict):
                    existing = {}
            except Exception:
                existing = {}
        existing["target_host"] = host
        existing["target_port"] = int(port)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(existing, f, indent=2)
    except Exception:
        pass


def discover_lan_server(port: int = 8896) -> str:
    """Scan local OS ARP table (Mac/Windows) + known Xeon IP for an active Content Hub Server (/health)."""
    try:
        cmd = ["arp", "-a"] if os.name == "nt" else ["arp", "-an"]
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=4)
    except Exception:
        out = ""
    ips = sorted(set(re.findall(r"\b(?:192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)\b", out)))
    # Exclude broadcast / gateway / loopback; always probe known Xeon IP first
    candidates = ["192.168.1.140"] + [ip for ip in ips if not ip.endswith((".0", ".1", ".255")) and ip != "192.168.1.140"]
    if not candidates:
        return ""

    def probe(ip: str):
        try:
            with urllib.request.urlopen(f"http://{ip}:{port}/health", timeout=1.5) as r:
                body = r.read().decode("utf-8", errors="ignore")
                if "content-hub-server" in body:
                    return ip
        except Exception:
            return None
        return None

    for first in ("192.168.1.140",):
        if probe(first):
            return first
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for hit in ex.map(probe, candidates[1:]):
            if hit:
                return hit
    return ""


def _sh(cmd):
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


_STATIC_HW = None


def get_machine_info():
    global _STATIC_HW
    if _STATIC_HW is None:
        hostname = socket.gethostname().replace(".local", "").strip() or ("Windows-PC" if os.name == "nt" else "Mac")
        if os.name == "nt":
            _STATIC_HW = {
                "computer_name": os.environ.get("COMPUTERNAME") or hostname,
                "hostname": hostname,
                "model": "Windows Workstation",
                "chip": os.environ.get("PROCESSOR_IDENTIFIER", ""),
                "ram_gb": 0,
                "os_version": f"Windows {sys.getwindowsversion().major}",
                "os_user": getpass.getuser(),
            }
        else:
            ram_bytes = int(_sh(["sysctl", "-n", "hw.memsize"]) or 0)
            _STATIC_HW = {
                "computer_name": _sh(["scutil", "--get", "ComputerName"]) or hostname,
                "hostname": hostname,
                "model": _sh(["sysctl", "-n", "hw.model"]),
                "chip": _sh(["sysctl", "-n", "machdep.cpu.brand_string"]),
                "ram_gb": round(ram_bytes / (1024**3)) if ram_bytes else 0,
                "os_version": f"macOS {_sh(['sw_vers', '-productVersion'])}".strip(),
                "os_user": getpass.getuser(),
            }
    if os.name == "nt":
        try:
            lan_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            lan_ip = ""
    else:
        lan_ip = _sh(["ipconfig", "getifaddr", "en0"]) or _sh(["ipconfig", "getifaddr", "en1"])
    return {**_STATIC_HW, "lan_ip": lan_ip}


def scan_profile_from_history(profile_dir: str) -> list:
    """OS-level zero-install scanner: reads Chrome Profile's History SQLite (read-only copy)
    to discover owned TikTok/Threads/IG handles & Facebook Pages without needing Extension installed."""
    hist_path = os.path.join(CHROME_DIR, profile_dir, "History")
    if not os.path.exists(hist_path):
        return []
    tmp_path = os.path.join(tempfile.gettempdir(), f"ch_hist_{re.sub(r'[^a-zA-Z0-9]', '_', profile_dir)}.db")
    try:
        shutil.copy2(hist_path, tmp_path)
        conn = sqlite3.connect(tmp_path)
        rows = conn.execute(
            """
            SELECT url, title, visit_count FROM urls
            WHERE visit_count >= 3 AND (
                url LIKE '%tiktok.com/@%' OR
                url LIKE '%threads.com/@%' OR
                url LIKE '%threads.net/@%' OR
                url LIKE '%instagram.com/%' OR
                url LIKE '%facebook.com/%'
            )
            ORDER BY visit_count DESC LIMIT 300
            """
        ).fetchall()
        conn.close()
    except Exception:
        return []
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass

    best_single = {}  # platform -> (visit_count, channel_dict)
    fb_pages = []
    seen_fb = set()
    fb_blocked = {
        "pages", "reel", "reels", "notifications", "messages", "inbox", "ads",
        "ad_center", "adsmanager", "bookmarks", "groups", "events", "marketplace",
        "watch", "gaming", "settings", "help", "privacy", "latest", "stories",
        "content", "friends", "saved", "memories", "feeds", "photo", "video",
        "videos", "post", "posts", "profile.php", "business", "meta", "login",
        "checkpoint", "recover", "professional_dashboard", "home.php", "sharer.php",
    }
    ig_blocked = {"explore", "reels", "direct", "accounts", "stories", "p", "reel", "tv"}

    for raw_url, raw_title, vc in rows:
        clean_url = str(raw_url or "").split("?")[0].split("#")[0].rstrip("/")
        title = re.sub(r"^\(\d+\)\s*", "", str(raw_title or "")).strip()

        # TikTok own profile root: https://www.tiktok.com/@handle
        m_tt = re.match(r"^https?://(?:www\.)?tiktok\.com/(@[a-zA-Z0-9._]+)$", clean_url, re.I)
        if m_tt:
            handle = m_tt.group(1)
            prev = best_single.get("tiktok")
            if not prev or vc > prev[0]:
                best_single["tiktok"] = (vc, {
                    "id": f"ch_tiktok_{re.sub(r'[^a-z0-9_]+', '_', handle.lower()).strip('_')}",
                    "platform": "tiktok",
                    "name": handle,
                    "url": f"https://www.tiktok.com/{handle}",
                    "active": True,
                    "source": "chrome_history",
                })
            continue

        # Threads own profile root: https://www.threads.com/@handle
        m_th = re.match(r"^https?://(?:www\.)?threads\.(?:com|net)/(@[a-zA-Z0-9._]+)$", clean_url, re.I)
        if m_th:
            handle = m_th.group(1)
            prev = best_single.get("threads")
            if not prev or vc > prev[0]:
                best_single["threads"] = (vc, {
                    "id": f"ch_threads_{re.sub(r'[^a-z0-9_]+', '_', handle.lower()).strip('_')}",
                    "platform": "threads",
                    "name": handle,
                    "url": f"https://www.threads.com/{handle}",
                    "active": True,
                    "source": "chrome_history",
                })
            continue

        # Instagram own profile root: https://www.instagram.com/handle
        m_ig = re.match(r"^https?://(?:www\.)?instagram\.com/([a-zA-Z0-9._]+)$", clean_url, re.I)
        if m_ig and m_ig.group(1).lower() not in ig_blocked and vc >= 5:
            handle = "@" + m_ig.group(1)
            prev = best_single.get("ig")
            if not prev or vc > prev[0]:
                best_single["ig"] = (vc, {
                    "id": f"ch_ig_{re.sub(r'[^a-z0-9_]+', '_', handle.lower()).strip('_')}",
                    "platform": "ig",
                    "name": handle,
                    "url": f"https://www.instagram.com/{m_ig.group(1)}/",
                    "active": True,
                    "source": "chrome_history",
                })
            continue

        # Facebook Page root: https://www.facebook.com/<slug> with high visit_count (>= 10)
        m_fb = re.match(r"^https?://(?:www\.)?facebook\.com/([a-zA-Z0-9._-]+)$", clean_url, re.I)
        if m_fb and vc >= 10:
            slug = m_fb.group(1)
            if slug.lower() not in fb_blocked and slug.lower() not in seen_fb:
                seen_fb.add(slug.lower())
                page_name = re.sub(r"\s*\|\s*Facebook.*$", "", title, flags=re.I).strip()
                if not page_name or page_name.lower() == "facebook":
                    page_name = slug
                fb_pages.append({
                    "id": f"ch_fb_{re.sub(r'[^a-z0-9_]+', '_', slug.lower()).strip('_')[:40]}",
                    "platform": "fb",
                    "name": page_name,
                    "url": f"https://www.facebook.com/{slug}",
                    "asset_id": slug if re.match(r"^\d{8,}$", slug) else "",
                    "active": True,
                    "source": "chrome_history",
                })

    out = fb_pages[:15]
    for plat in ("threads", "tiktok", "ig"):
        if plat in best_single:
            out.append(best_single[plat][1])
    return out


def merge_profile_channels(cached: list, from_history: list) -> list:
    by_key = {}
    for ch in from_history or []:
        key = f"{ch.get('platform')}|{str(ch.get('url') or ch.get('name')).lower().rstrip('/')}"
        by_key[key] = ch
    for ch in cached or []:
        key = f"{ch.get('platform')}|{str(ch.get('url') or ch.get('name')).lower().rstrip('/')}"
        by_key[key] = ch  # DOM-scanned data takes priority over history
    return list(by_key.values())


def read_chrome_profiles():
    ls_path = os.path.join(CHROME_DIR, "Local State")
    if not os.path.exists(ls_path):
        return []
    try:
        with open(ls_path, "r", encoding="utf-8") as f:
            ls = json.load(f)
    except Exception:
        return []
    info = ls.get("profile", {}).get("info_cache", {})
    out = []
    minfo = get_machine_info()
    host_name = minfo["computer_name"]
    ch_cache = load_channels_cache()
    for pdir, meta in info.items():
        name = (meta.get("name") or pdir).strip()
        slug = re.sub(r"[^a-z0-9]+", "_", pdir.lower()).strip("_") or "default"
        merged_ch = merge_profile_channels(ch_cache.get(pdir, []), scan_profile_from_history(pdir))
        out.append({
            "machine_name": host_name,
            "machine_info": minfo,
            "chrome_profile_dir": pdir,
            "chrome_profile_name": name,
            "gaia_name": (meta.get("gaia_name") or "").strip(),
            "email": (meta.get("user_name") or "").strip(),
            "stable_device_id": f"mac_{slug}",
            "machine_label": f"{host_name} · {name} ({pdir})",
            "channels": merged_ch,
        })
    return out


CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def open_chrome_profile(profile_dir: str, url: str = ""):
    valid_dirs = {p["chrome_profile_dir"] for p in read_chrome_profiles()}
    if profile_dir not in valid_dirs:
        return {"ok": False, "error": f"Profile không tồn tại: {profile_dir}"}
    if os.name == "nt":
        candidates = [
            os.path.join(os.environ.get("PROGRAMFILES", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
        ]
        exe = next((p for p in candidates if p and os.path.isfile(p)), "chrome")
        args = [exe, f"--profile-directory={profile_dir}"]
        if url and url.startswith(("http://", "https://")):
            args.append(url)
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif os.path.exists(CHROME_BIN):
        args = [CHROME_BIN, f"--profile-directory={profile_dir}"]
        if url and url.startswith(("http://", "https://")):
            args.append(url)
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.Popen(["osascript", "-e", 'tell application "Google Chrome" to activate'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        args = ["open", "-na", "Google Chrome", "--args", f"--profile-directory={profile_dir}"]
        if url and url.startswith(("http://", "https://")):
            args.append(url)
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "opened": profile_dir, "url": url}


def batch_sweep_all_chrome_profiles(open_extension_profiles: bool = False, hub_url: str = "", auth_token: str = "") -> dict:
    """Sweep ALL Chrome Profiles on this workstation in 1 batch (Threads/TikTok/FB/IG), ready for Server AI Routing!"""
    profiles = read_chrome_profiles()
    total_channels = 0
    woken = []
    for p in profiles:
        pdir = p["chrome_profile_dir"]
        chs = p.get("channels") or []
        if chs:
            save_profile_channels(pdir, chs)
        total_channels += len(chs)
        has_ext = profile_has_extension(pdir)
        p["has_extension"] = has_ext
        if open_extension_profiles and has_ext:
            PENDING_SCANS[pdir] = {
                "dir": pdir,
                "hub_url": hub_url or "http://127.0.0.1:8896",
                "auth_token": auth_token or "",
            }
            open_chrome_profile(pdir)
            woken.append(pdir)
    return {
        "ok": True,
        "profiles_count": len(profiles),
        "channels_count": total_channels,
        "woken_profiles": woken,
        "profiles": profiles,
    }


def resolve_chrome_profile(device_id: str):
    profiles = read_chrome_profiles()
    if not device_id:
        return {"found": False, "profiles": profiles}
    needle = device_id.encode("utf-8", errors="ignore")
    for prof in profiles:
        pdir = prof["chrome_profile_dir"]
        ext_root = os.path.join(CHROME_DIR, pdir, "Local Extension Settings")
        if not os.path.isdir(ext_root):
            continue
        for root, _, files in os.walk(ext_root):
            for fn in files:
                fp = os.path.join(root, fn)
                try:
                    with open(fp, "rb") as f:
                        if needle in f.read():
                            return {"found": True, **prof}
                except Exception:
                    pass
    return {"found": False, "device_id": device_id, "profiles": profiles}


def build_http_json(data, status="200 OK"):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    headers = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: application/json; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Access-Control-Allow-Origin: *\r\n"
        f"Access-Control-Allow-Private-Network: true\r\n"
        f"Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
        f"Access-Control-Allow-Headers: *\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("utf-8")
    return headers + body


EAGLE_LOCAL_API = "http://127.0.0.1:41595"
EAGLE_MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".m4v": "video/x-m4v",
}


def _eagle_local_req(path: str):
    with urllib.request.urlopen(f"{EAGLE_LOCAL_API}{path}", timeout=3.0) as r:
        data = json.loads(r.read().decode("utf-8", errors="ignore"))
    if data.get("status") != "success":
        raise RuntimeError(f"Eagle error: {data}")
    return data.get("data")


def _eagle_local_lib_dir() -> str:
    data = _eagle_local_req("/api/library/info") or {}
    lib = data.get("library") or {}
    return str(lib.get("path") or "")


def _eagle_resolve_paths(lib_dir: str, it: dict) -> tuple[str, str]:
    info_dir = os.path.join(lib_dir, "images", f"{it['id']}.info")
    if not os.path.isdir(info_dir):
        return "", ""
    ext = str(it.get("ext") or "").lower().lstrip(".")
    name = str(it.get("name") or "")
    main_fp = os.path.join(info_dir, f"{name}.{ext}") if ext else ""
    thumb_fp = os.path.join(info_dir, f"{name}_thumbnail.png")
    if not (main_fp and os.path.isfile(main_fp)):
        main_fp = ""
        for fn in os.listdir(info_dir):
            if fn == "metadata.json" or fn.endswith("_thumbnail.png"):
                continue
            cand = os.path.join(info_dir, fn)
            if os.path.isfile(cand) and (not ext or fn.lower().endswith(f".{ext}")):
                main_fp = cand
                break
    if not os.path.isfile(thumb_fp):
        thumb_fp = ""
        for fn in os.listdir(info_dir):
            if fn.endswith("_thumbnail.png"):
                cand = os.path.join(info_dir, fn)
                if os.path.isfile(cand):
                    thumb_fp = cand
                    break
    return main_fp, thumb_fp


def _eagle_format_local_item(lib_dir: str, it: dict) -> dict:
    ext = str(it.get("ext") or "").lower().lstrip(".")
    is_vid = ext in {"mp4", "mov", "webm", "m4v"}
    main_fp, thumb_fp = _eagle_resolve_paths(lib_dir, it)
    return {
        "eagle_id": it["id"],
        "eagle_link": f"eagle://item/{it['id']}",
        "name": it.get("name") or "",
        "ext": ext,
        "type": "video" if is_vid else "image",
        "duration": float(it.get("duration") or 0),
        "size": int(it.get("size") or (os.path.getsize(main_fp) if main_fp and os.path.isfile(main_fp) else 0)),
        "tags": it.get("tags") or [],
        "file_path": main_fp,
        "has_thumb": bool(thumb_fp or (not is_vid and main_fp)),
        "source": "eagle_local",
    }


def local_eagle_list(tag: str = "", limit: int = 40) -> dict:
    lib_dir = _eagle_local_lib_dir()
    params = {"limit": max(1, min(limit * 2, 120))}
    if tag:
        params["tags"] = tag
    items = _eagle_local_req(f"/api/item/list?{urllib.parse.urlencode(params)}") or []
    out = []
    for it in items:
        tags = it.get("tags") or []
        if "Da_Dang" in tags:
            continue
        out.append(_eagle_format_local_item(lib_dir, it))
        if len(out) >= limit:
            break
    return {"ok": True, "source": "eagle_local", "items": out}


def local_eagle_info(raw_id: str) -> dict:
    clean = (raw_id or "").strip()
    if "eagle://item/" in clean:
        clean = clean.split("eagle://item/", 1)[1].split("?")[0].split("/")[0].strip()
    lib_dir = _eagle_local_lib_dir()
    it = _eagle_local_req(f"/api/item/info?id={urllib.parse.quote(clean)}") or {}
    if not it or not it.get("id"):
        raise KeyError(f"Không tìm thấy Eagle ID '{clean}'")
    return {"ok": True, "source": "eagle_local", "item": _eagle_format_local_item(lib_dir, it)}


def local_eagle_get_path(raw_id: str, want_thumb: bool = False) -> str:
    clean = (raw_id or "").strip()
    if "eagle://item/" in clean:
        clean = clean.split("eagle://item/", 1)[1].split("?")[0].split("/")[0].strip()
    lib_dir = _eagle_local_lib_dir()
    it = _eagle_local_req(f"/api/item/info?id={urllib.parse.quote(clean)}") or {}
    if not it or not it.get("id"):
        return ""
    main_fp, thumb_fp = _eagle_resolve_paths(lib_dir, it)
    if want_thumb:
        return thumb_fp or main_fp
    return main_fp


async def stream_local_binary(client_writer: asyncio.StreamWriter, file_path: str, range_hdr: str = "") -> None:
    if not file_path or not os.path.isfile(file_path):
        client_writer.write(build_http_json({"error": "file not found"}, "404 Not Found"))
        await client_writer.drain()
        return
    ext = os.path.splitext(file_path)[1].lower()
    mime = EAGLE_MIME_MAP.get(ext, "application/octet-stream")
    total = os.path.getsize(file_path)
    start, end = 0, total - 1
    status = "200 OK"
    extra_hdr = ""
    if range_hdr and range_hdr.startswith("bytes="):
        m = re.match(r"bytes=(\d*)-(\d*)", range_hdr.strip())
        if m:
            if m.group(1):
                start = int(m.group(1))
            if m.group(2):
                end = min(total - 1, int(m.group(2)))
            if 0 <= start <= end < total:
                status = "206 Partial Content"
                extra_hdr = f"Content-Range: bytes {start}-{end}/{total}\r\n"
    length = max(0, end - start + 1)
    hdr = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: {mime}\r\n"
        f"Content-Length: {length}\r\n"
        f"Accept-Ranges: bytes\r\n"
        f"{extra_hdr}"
        f"Access-Control-Allow-Origin: *\r\n"
        f"Access-Control-Allow-Private-Network: true\r\n"
        f"Access-Control-Allow-Methods: GET, OPTIONS\r\n"
        f"Access-Control-Allow-Headers: *\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("utf-8")
    client_writer.write(hdr)
    await client_writer.drain()
    with open(file_path, "rb") as f:
        f.seek(start)
        rem = length
        while rem > 0:
            chunk = f.read(min(131072, rem))
            if not chunk:
                break
            client_writer.write(chunk)
            await client_writer.drain()
            rem -= len(chunk)


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle_client(
    client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
) -> None:
    try:
        first_chunk = await asyncio.wait_for(client_reader.read(4096), timeout=10.0)
    except Exception:
        client_writer.close()
        return

    if not first_chunk:
        client_writer.close()
        return

    # Local Mac Chrome Profile resolver endpoint
    if first_chunk.startswith((b"GET /_local/", b"OPTIONS /_local/")):
        try:
            first_line = first_chunk.split(b"\r\n", 1)[0].decode("utf-8", errors="ignore")
            parts = first_line.split(" ")
            method = parts[0] if len(parts) > 0 else "GET"
            raw_path = parts[1] if len(parts) > 1 else "/"
            if method == "OPTIONS":
                client_writer.write(build_http_json({"ok": True}))
            else:
                parsed = urllib.parse.urlparse(raw_path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path == "/_local/chrome-profile":
                    dev_id = (qs.get("device_id") or [""])[0]
                    res = resolve_chrome_profile(dev_id)
                    client_writer.write(build_http_json(res))
                elif parsed.path == "/_local/chrome-profiles":
                    client_writer.write(build_http_json({"profiles": read_chrome_profiles()}))
                elif parsed.path == "/_local/batch-scan-all":
                    open_ext = (qs.get("open_ext") or ["0"])[0] == "1"
                    res = await asyncio.to_thread(batch_sweep_all_chrome_profiles, open_ext)
                    client_writer.write(build_http_json(res))
                elif parsed.path == "/_local/open-profile":
                    pdir = (qs.get("dir") or [""])[0]
                    client_writer.write(build_http_json(open_chrome_profile(pdir)))
                elif parsed.path == "/_local/eagle/search":
                    kw = (qs.get("keyword") or [""])[0]
                    kind_q = (qs.get("kind") or ["photo"])[0]
                    lim = int((qs.get("limit") or ["12"])[0] or 12)
                    mtype = "video" if kind_q == "video" else "image"
                    cands = await asyncio.to_thread(prematch_eagle_via_vision_mcp, kw, mtype, lim)
                    client_writer.write(build_http_json({"ok": True, "keyword": kw, "items": cands}))
                elif parsed.path == "/_local/eagle/list":
                    tag = (qs.get("tag") or [""])[0]
                    lim = int((qs.get("limit") or ["40"])[0] or 40)
                    try:
                        res = await asyncio.to_thread(local_eagle_list, tag, lim)
                        client_writer.write(build_http_json(res))
                    except Exception as exc:
                        client_writer.write(build_http_json({"ok": False, "error": str(exc)}, "400 Bad Request"))
                elif parsed.path == "/_local/eagle/info":
                    eid = (qs.get("id") or [""])[0]
                    try:
                        res = await asyncio.to_thread(local_eagle_info, eid)
                        client_writer.write(build_http_json(res))
                    except Exception as exc:
                        client_writer.write(build_http_json({"ok": False, "error": str(exc)}, "404 Not Found"))
                elif parsed.path in ("/_local/eagle/thumb", "/_local/eagle/file"):
                    eid = (qs.get("id") or [""])[0]
                    range_hdr = ""
                    for hln in first_chunk.decode("utf-8", errors="ignore").split("\r\n")[1:]:
                        if hln.lower().startswith("range:"):
                            range_hdr = hln.split(":", 1)[1].strip()
                            break
                    fp = await asyncio.to_thread(local_eagle_get_path, eid, parsed.path.endswith("/thumb"))
                    await stream_local_binary(client_writer, fp, range_hdr)
                    return
                else:
                    client_writer.write(build_http_json({"error": "not found"}, "404 Not Found"))
            await client_writer.drain()
        finally:
            client_writer.close()
        return

    # Passively capture fresh Content Hub session Bearer tokens passing through proxy
    try:
        if b"ch_sess_" in first_chunk:
            m_tok = re.search(rb"Authorization:\s*Bearer\s+(ch_sess_[A-Za-z0-9_\-]+)", first_chunk, re.IGNORECASE)
            if m_tok:
                replica.save_auth_token(m_tok.group(1).decode("ascii", errors="ignore"))
                replica.set_meta("auth_expired", "0")
    except Exception:
        pass

    # Standard raw TCP forward to Content Hub Windows Server (hot-reloads bridge_config.json)
    target_host, target_port = get_target()
    try:
        remote_reader, remote_writer = await asyncio.wait_for(
            asyncio.open_connection(target_host, target_port), timeout=10.0
        )
    except Exception:
        try:
            client_writer.close()
        except Exception:
            pass
        return

    try:
        remote_writer.write(first_chunk)
        await remote_writer.drain()
    except Exception:
        client_writer.close()
        remote_writer.close()
        return

    t1 = asyncio.create_task(pipe(client_reader, remote_writer))
    t2 = asyncio.create_task(pipe(remote_reader, client_writer))
    await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
    for t in (t1, t2):
        if not t.done():
            t.cancel()
    for w in (client_writer, remote_writer):
        try:
            w.close()
        except Exception:
            pass


async def handle_local_api(
    client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
) -> None:
    try:
        raw = await asyncio.wait_for(client_reader.read(65536), timeout=5.0)
        if not raw:
            return
        head_bytes, _, body_bytes = raw.partition(b"\r\n\r\n")
        head_text = head_bytes.decode("utf-8", errors="ignore")
        lines = head_text.split("\r\n")
        parts = lines[0].split(" ") if lines else []
        method = parts[0] if len(parts) > 0 else "GET"
        raw_path = parts[1] if len(parts) > 1 else "/"

        # Read remaining body if Content-Length exceeds first chunk
        content_len = 0
        for ln in lines[1:]:
            if ln.lower().startswith("content-length:"):
                try:
                    content_len = int(ln.split(":", 1)[1].strip())
                except Exception:
                    content_len = 0
        while len(body_bytes) < content_len:
            more = await asyncio.wait_for(client_reader.read(65536), timeout=5.0)
            if not more:
                break
            body_bytes += more

        if method == "OPTIONS":
            client_writer.write(build_http_json({"ok": True}))
        else:
            parsed = urllib.parse.urlparse(raw_path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/_local/chrome-profile":
                dev_id = (qs.get("device_id") or [""])[0]
                client_writer.write(build_http_json(resolve_chrome_profile(dev_id)))
            elif parsed.path == "/_local/chrome-profiles":
                client_writer.write(build_http_json({"profiles": read_chrome_profiles()}))
            elif parsed.path == "/_local/batch-scan-all":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}") if method == "POST" else {}
                open_ext = bool(payload.get("open_extension_profiles")) or ((qs.get("open_ext") or ["0"])[0] == "1")
                res = await asyncio.to_thread(
                    batch_sweep_all_chrome_profiles,
                    open_ext,
                    str(payload.get("hub_url") or ""),
                    str(payload.get("auth_token") or ""),
                )
                client_writer.write(build_http_json(res))
            elif parsed.path == "/_local/open-profile":
                pdir = (qs.get("dir") or [""])[0]
                url = (qs.get("url") or [""])[0]
                client_writer.write(build_http_json(open_chrome_profile(pdir, url)))
            elif parsed.path == "/_local/profile-channels" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                ok = save_profile_channels(
                    str(payload.get("chrome_profile_dir") or ""),
                    payload.get("channels") or [],
                )
                client_writer.write(build_http_json({"ok": ok}))
            elif parsed.path == "/_local/profile-channels":
                client_writer.write(build_http_json({"channels_by_profile": load_channels_cache()}))
            elif parsed.path == "/_local/auto-scan" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                pdir = str(payload.get("dir") or "").strip()
                if not pdir:
                    client_writer.write(build_http_json({"ok": False, "error": "Thiếu dir"}, "400 Bad Request"))
                else:
                    # Instant OS-level scan (zero extension install required!)
                    hist_channels = scan_profile_from_history(pdir)
                    merged = merge_profile_channels(load_channels_cache().get(pdir, []), hist_channels)
                    if merged:
                        save_profile_channels(pdir, merged)
                    has_ext = profile_has_extension(pdir)
                    if has_ext:
                        PENDING_SCANS[pdir] = {
                            "dir": pdir,
                            "hub_url": str(payload.get("hub_url") or "http://127.0.0.1:8896"),
                            "auth_token": str(payload.get("auth_token") or ""),
                        }
                        open_chrome_profile(pdir)
                    client_writer.write(build_http_json({
                        "ok": True,
                        "dir": pdir,
                        "has_extension": has_ext,
                        "count": len(merged),
                        "channels": merged,
                    }))
            elif parsed.path == "/_local/pending-scan":
                pdir = (qs.get("dir") or [""])[0]
                job = PENDING_SCANS.pop(pdir, None) if pdir else None
                client_writer.write(build_http_json({"pending": bool(job), "job": job}))
            elif parsed.path == "/_local/hub/status":
                st_out = replica.get_local_status()
                st_out["inverter"] = mac_inverter.get_inverter_status()
                client_writer.write(build_http_json(st_out))
            elif parsed.path == "/_local/inverter/status":
                client_writer.write(build_http_json(mac_inverter.get_inverter_status()))
            elif parsed.path == "/_local/hub/state":
                client_writer.write(build_http_json(replica.get_local_state()))
            elif parsed.path == "/_local/hub/selectors":
                client_writer.write(build_http_json(replica.get_selectors()))
            elif parsed.path == "/_local/hub/dom-drift" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                res = replica.record_dom_drift(
                    platform=str(payload.get("platform") or ""),
                    action=str(payload.get("action") or ""),
                    missing_key=str(payload.get("missing_key") or ""),
                    url=str(payload.get("url") or ""),
                    snapshot=payload.get("snapshot") or {},
                    auth_token=str(payload.get("auth_token") or ""),
                )
                client_writer.write(build_http_json(res))
            elif parsed.path == "/_local/hub/enqueue" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                res = replica.enqueue_outbox(
                    method=str(payload.get("method") or "POST"),
                    path=str(payload.get("path") or "/api/devices/sync"),
                    payload=payload.get("payload") or {},
                    auth_token=str(payload.get("auth_token") or ""),
                    note=str(payload.get("note") or ""),
                )
                client_writer.write(build_http_json(res))
            elif parsed.path == "/_local/hub/sync-now" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                tok = str(payload.get("auth_token") or "")
                if tok:
                    replica.save_auth_token(tok)
                th, tp = get_target()
                base_url = f"http://{th}:{tp}"
                pushed = await asyncio.to_thread(replica.flush_outbox, base_url)
                pulled = await asyncio.to_thread(replica.pull_server_snapshot, base_url, tok)
                client_writer.write(build_http_json({"ok": bool(pulled.get("ok")), "pushed": pushed, "pulled": pulled, "status": replica.get_local_status()}))
            elif parsed.path == "/_local/hub/rediscover":
                _, tp = get_target()
                found_ip = await asyncio.to_thread(discover_lan_server, tp)
                if found_ip:
                    save_target(found_ip, tp)
                    replica.set_meta("server_online", "1")
                client_writer.write(build_http_json({"ok": bool(found_ip), "found_host": found_ip, "port": tp}))
            elif parsed.path == "/_local/hub/conflicts":
                only_unres = (qs.get("all") or ["0"])[0] != "1"
                client_writer.write(build_http_json({"items": replica.list_sync_conflicts(only_unres)}))
            elif parsed.path == "/_local/anti/inbox":
                st_f = (qs.get("status") or [""])[0]
                lim = int((qs.get("limit") or ["30"])[0] or 30)
                client_writer.write(build_http_json({
                    "ok": True,
                    "status": replica.get_local_status(),
                    "items": replica.list_local_anti_tasks(status=st_f, limit=lim),
                }))
            elif parsed.path == "/_local/anti/beep" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                res = await asyncio.to_thread(
                    fire_anti_beep,
                    str(payload.get("title") or "Content Hub · BEEP Anti"),
                    str(payload.get("body") or "Kiểm tra tín hiệu bộ đàm Gemini <-> Anti"),
                )
                client_writer.write(build_http_json(res))
            elif parsed.path.startswith("/_local/anti/tasks/") and parsed.path.endswith("/claim") and method == "POST":
                tid = urllib.parse.unquote(parsed.path.split("/")[4])
                claimed = replica.claim_local_anti_task(tid)
                if claimed and claimed.get("server_task_id"):
                    th, tp = get_target()
                    try:
                        await asyncio.to_thread(
                            replica._http_json,
                            f"http://{th}:{tp}",
                            "POST",
                            f"/api/anti-tasks/{claimed['server_task_id']}/claim",
                            replica.get_meta("auth_token", ""),
                            {"device_id": "mac_profile_1"},
                            5.0,
                        )
                    except Exception:
                        pass
                client_writer.write(build_http_json({"ok": bool(claimed), "task": claimed}))
            elif parsed.path.startswith("/_local/anti/tasks/") and parsed.path.endswith("/complete") and method == "POST":
                tid = urllib.parse.unquote(parsed.path.split("/")[4])
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                task_rec = replica.get_local_anti_task(tid) or {}
                eff_post_id = str(payload.get("post_id") or task_rec.get("post_id") or "")
                eid = str(payload.get("eagle_id") or "").strip()
                fpath = str(payload.get("file_path") or "").strip()
                if not fpath and eid:
                    fpath = await asyncio.to_thread(local_eagle_get_path, eid, False)
                th, tp = get_target()
                base_url = f"http://{th}:{tp}"
                if fpath and eff_post_id:
                    res = await asyncio.to_thread(
                        replica.attach_media_to_post_local_first,
                        base_url,
                        eff_post_id,
                        fpath,
                        eid,
                        str(payload.get("clean_name") or ""),
                        str(payload.get("status") or "review"),
                        str(payload.get("next_actor") or "human"),
                        str(payload.get("handoff_note") or ""),
                        str(payload.get("reply_text") or ""),
                        str(task_rec.get("server_task_id") or ""),
                        tid,
                        str(payload.get("auth_token") or ""),
                        bool(payload.get("force_offline", False)),
                    )
                    client_writer.write(build_http_json(res))
                else:
                    done_t = replica.complete_local_anti_task(
                        tid,
                        status=str(payload.get("status") or "done"),
                        reply_text=str(payload.get("reply_text") or ""),
                        result=payload.get("result") or {},
                    )
                    client_writer.write(build_http_json({"ok": bool(done_t), "task": done_t}))
            elif parsed.path == "/_local/media/attach" and method == "POST":
                payload = json.loads(body_bytes.decode("utf-8", errors="ignore") or "{}")
                eff_post_id = str(payload.get("post_id") or "").strip()
                eid = str(payload.get("eagle_id") or "").strip()
                fpath = str(payload.get("file_path") or "").strip()
                if not fpath and eid:
                    fpath = await asyncio.to_thread(local_eagle_get_path, eid, False)
                if not eff_post_id or not fpath:
                    client_writer.write(build_http_json({"ok": False, "error": "Cần post_id và eagle_id (hoặc file_path)"}, "400 Bad Request"))
                else:
                    th, tp = get_target()
                    res = await asyncio.to_thread(
                        replica.attach_media_to_post_local_first,
                        f"http://{th}:{tp}",
                        eff_post_id,
                        fpath,
                        eid,
                        str(payload.get("clean_name") or ""),
                        str(payload.get("status") or "review"),
                        str(payload.get("next_actor") or "human"),
                        str(payload.get("handoff_note") or ""),
                        str(payload.get("reply_text") or ""),
                        str(payload.get("server_task_id") or ""),
                        str(payload.get("local_task_id") or ""),
                        str(payload.get("auth_token") or ""),
                        bool(payload.get("force_offline", False)),
                    )
                    client_writer.write(build_http_json(res))
            elif parsed.path.startswith("/_local/media/cache/"):
                fname = os.path.basename(urllib.parse.unquote(parsed.path[len("/_local/media/cache/"):]))
                cpath = os.path.join(replica.MEDIA_CACHE_DIR, fname) if fname else ""
                range_hdr = ""
                for hln in lines[1:]:
                    if hln.lower().startswith("range:"):
                        range_hdr = hln.split(":", 1)[1].strip()
                        break
                await stream_local_binary(client_writer, cpath, range_hdr)
                return
            elif parsed.path == "/_local/eagle/search":
                kw = (qs.get("keyword") or [""])[0]
                kind_q = (qs.get("kind") or ["photo"])[0]
                lim = int((qs.get("limit") or ["12"])[0] or 12)
                mtype = "video" if kind_q == "video" else "image"
                cands = await asyncio.to_thread(prematch_eagle_via_vision_mcp, kw, mtype, lim)
                client_writer.write(build_http_json({"ok": True, "keyword": kw, "items": cands}))
            elif parsed.path == "/_local/eagle/list":
                tag = (qs.get("tag") or [""])[0]
                lim = int((qs.get("limit") or ["40"])[0] or 40)
                try:
                    res = await asyncio.to_thread(local_eagle_list, tag, lim)
                    client_writer.write(build_http_json(res))
                except Exception as exc:
                    client_writer.write(build_http_json({"ok": False, "error": str(exc)}, "400 Bad Request"))
            elif parsed.path == "/_local/eagle/info":
                eid = (qs.get("id") or [""])[0]
                try:
                    res = await asyncio.to_thread(local_eagle_info, eid)
                    client_writer.write(build_http_json(res))
                except Exception as exc:
                    client_writer.write(build_http_json({"ok": False, "error": str(exc)}, "404 Not Found"))
            elif parsed.path in ("/_local/eagle/thumb", "/_local/eagle/file"):
                eid = (qs.get("id") or [""])[0]
                range_hdr = ""
                for hln in lines[1:]:
                    if hln.lower().startswith("range:"):
                        range_hdr = hln.split(":", 1)[1].strip()
                        break
                fp = await asyncio.to_thread(local_eagle_get_path, eid, parsed.path.endswith("/thumb"))
                await stream_local_binary(client_writer, fp, range_hdr)
                return
            else:
                client_writer.write(build_http_json({"error": "not found"}, "404 Not Found"))
        await client_writer.drain()
    except Exception:
        pass
    finally:
        try:
            client_writer.close()
        except Exception:
            pass


async def xeon_sse_listener_loop(stop: asyncio.Event) -> None:
    """Persistent realtime SSE client connected to Xeon /api/events (<100ms wakeup when Gemini hands off to Anti)."""
    while not stop.is_set():
        th, tp = get_target()
        writer = None
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(th, tp), timeout=5.0)
            req_bytes = (
                f"GET /api/events HTTP/1.1\r\n"
                f"Host: {th}:{tp}\r\n"
                f"Accept: text/event-stream\r\n"
                f"Cache-Control: no-cache\r\n"
                f"Connection: keep-alive\r\n\r\n"
            ).encode("ascii")
            writer.write(req_bytes)
            await writer.drain()

            # Read HTTP status & headers
            status_line = await asyncio.wait_for(reader.readline(), timeout=8.0)
            if b"200" not in status_line:
                raise RuntimeError(f"SSE HTTP status: {status_line!r}")
            while True:
                hline = await asyncio.wait_for(reader.readline(), timeout=8.0)
                if not hline or hline in (b"\r\n", b"\n"):
                    break

            replica.set_meta("sse_connected", "1")
            replica.set_meta("server_online", "1")
            print(f"[SSE Companion] Connected realtime to http://{th}:{tp}/api/events", flush=True)

            cur_event = ""
            cur_data_lines: list[str] = []
            while not stop.is_set():
                try:
                    raw_line = await asyncio.wait_for(reader.readline(), timeout=35.0)
                except asyncio.TimeoutError:
                    # Heartbeat is 18s; 35s silence means stale socket -> reconnect
                    break
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="ignore").rstrip("\r\n")
                # Skip HTTP chunked-encoding hex size lines if present
                if re.fullmatch(r"[0-9a-fA-F]+", line):
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    cur_event = line[6:].strip()
                elif line.startswith("data:"):
                    cur_data_lines.append(line[5:].strip())
                elif line == "":
                    if cur_data_lines:
                        raw_payload = "\n".join(cur_data_lines)
                        ev_name = cur_event or "message"
                        cur_event = ""
                        cur_data_lines = []
                        try:
                            data = json.loads(raw_payload)
                        except Exception:
                            data = None
                        if isinstance(data, dict):
                            data = data.get("data") if isinstance(data.get("data"), dict) else data
                            if ev_name == "media_job_created":
                                mac_inverter.notify_media_job_event(str(data.get("mode") or ""))
                                print(f"[SSE -> MacInverter] Wakeup media_job_created id={data.get('job_id')} mode={data.get('mode')}", flush=True)
                            elif ev_name == "anti_task_created":
                                t_obj, is_new = replica.upsert_local_anti_task(
                                    post_id=str(data.get("post_id") or ""),
                                    brief=str(data.get("brief") or ""),
                                    ref_code=str(data.get("ref_code") or ""),
                                    profile_id=str(data.get("profile_id") or ""),
                                    channel_id=str(data.get("channel_id") or ""),
                                    media_type=str(data.get("media_type") or "image"),
                                    source="sse_task",
                                    server_task_id=str(data.get("id") or ""),
                                    trigger_sig=f"xeon_task:{data.get('id')}",
                                )
                                if is_new:
                                    asyncio.create_task(asyncio.to_thread(process_new_anti_task_trigger, t_obj))
                            elif ev_name == "posts_updated":
                                replica.upsert_local_post_mirror(data, sync_state="synced")
                                if (
                                    str(data.get("next_actor") or "").lower() == "anti"
                                    and str(data.get("status") or "").lower() in ("draft", "review")
                                    and not (data.get("media") or data.get("image_path"))
                                ):
                                    pmeta = data.get("platform_meta") or {}
                                    brief = str(data.get("handoff_note") or pmeta.get("photo_brief") or data.get("title") or "").strip()
                                    sig = f"post:{data.get('id')}:{data.get('updated_at') or ''}"
                                    t_obj, is_new = replica.upsert_local_anti_task(
                                        post_id=str(data.get("id") or ""),
                                        brief=brief,
                                        ref_code=str(data.get("ref_code") or ""),
                                        profile_id=str(data.get("profile_id") or ""),
                                        channel_id=str(data.get("channel_id") or ""),
                                        media_type="video" if data.get("post_format") == "video" else "image",
                                        source="sse_post",
                                        trigger_sig=sig,
                                    )
                                    if is_new:
                                        asyncio.create_task(asyncio.to_thread(process_new_anti_task_trigger, t_obj))
                            elif ev_name == "message_created":
                                if str(data.get("recipient") or "").lower() == "anti" and str(data.get("post_id") or "").strip():
                                    sig = f"msg:{data.get('id') or data.get('created_at')}:{data.get('post_id')}"
                                    t_obj, is_new = replica.upsert_local_anti_task(
                                        post_id=str(data.get("post_id") or ""),
                                        brief=str(data.get("content") or ""),
                                        source="sse_message",
                                        trigger_sig=sig,
                                    )
                                    if is_new:
                                        asyncio.create_task(asyncio.to_thread(process_new_anti_task_trigger, t_obj))
        except Exception:
            pass
        finally:
            replica.set_meta("sse_connected", "0")
            if writer:
                try:
                    writer.close()
                except Exception:
                    pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            pass


async def background_sync_loop(stop: asyncio.Event) -> None:
    """Every 12s: check Server -> auto-discover LAN IP if down -> flush media_outbox + outbox_queue -> pull latest snapshot + BEEP any new Anti tasks."""
    tick = 0
    offline_streak = 0
    while not stop.is_set():
        try:
            th, tp = get_target()
            base_url = f"http://{th}:{tp}"

            def _check_and_sync(do_pull: bool, allow_discover: bool):
                nonlocal base_url, th
                online = False
                try:
                    urllib.request.urlopen(f"{base_url}/health", timeout=2.5).read()
                    online = True
                except Exception:
                    if allow_discover:
                        new_ip = discover_lan_server(tp)
                        if new_ip:
                            save_target(new_ip, tp)
                            th = new_ip
                            base_url = f"http://{new_ip}:{tp}"
                            print(f"[Auto-Discovery] Switched Content Hub Server -> {base_url}", flush=True)
                            online = True

                if not online:
                    replica.set_meta("server_online", "0")
                    return False

                replica.set_meta("server_online", "1")
                replica.flush_outbox(base_url)
                if do_pull:
                    pulled = replica.pull_server_snapshot(base_url)
                    for nt in ((pulled.get("counts") or {}).get("new_anti_tasks") or []):
                        process_new_anti_task_trigger(nt)
                return True

            is_up = await asyncio.to_thread(_check_and_sync, tick % 2 == 0, offline_streak >= 1)
            offline_streak = 0 if is_up else (offline_streak + 1)
            tick += 1
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=12.0)
        except asyncio.TimeoutError:
            pass


async def main() -> None:
    server = await asyncio.start_server(
        handle_client, LISTEN_HOST, LISTEN_PORT, reuse_address=True
    )
    local_server = await asyncio.start_server(
        handle_local_api, LISTEN_HOST, LOCAL_API_PORT, reuse_address=True
    )
    th, tp = get_target()
    print(
        f"Bridge listening on {LISTEN_HOST}:{LISTEN_PORT} -> {th}:{tp} | Mac Companion Backend + Shadow DB on {LISTEN_HOST}:{LOCAL_API_PORT}",
        flush=True,
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    sync_task = asyncio.create_task(background_sync_loop(stop))
    sse_task = asyncio.create_task(xeon_sse_listener_loop(stop))
    inv_hb_task = asyncio.create_task(mac_inverter.heartbeat_loop(stop, get_target))
    inv_sug_task = asyncio.create_task(mac_inverter.suggest_lane_loop(stop, get_target))
    inv_com_task = asyncio.create_task(mac_inverter.commit_lane_loop(stop, get_target))
    async with server, local_server:
        await stop.wait()
    for t in (sync_task, sse_task, inv_hb_task, inv_sug_task, inv_com_task):
        t.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)

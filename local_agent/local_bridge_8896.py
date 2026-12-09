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

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8896
LOCAL_API_PORT = 8897
DEFAULT_TARGET_HOST = "192.168.1.102"
DEFAULT_TARGET_PORT = 8896
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge_config.json")
CHANNELS_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profile_channels.json")
PENDING_SCANS: dict = {}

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
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"target_host": host, "target_port": int(port)}, f, indent=2)
    except Exception:
        pass


def discover_lan_server(port: int = 8896) -> str:
    """Scan local OS ARP table (Mac/Windows) for an active Content Hub Server (/health)."""
    try:
        cmd = ["arp", "-a"] if os.name == "nt" else ["arp", "-an"]
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=4)
    except Exception:
        return ""
    ips = sorted(set(re.findall(r"\b(?:192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)\b", out)))
    # Exclude broadcast / gateway / loopback
    candidates = [ip for ip in ips if not ip.endswith((".0", ".1", ".255"))]
    if not candidates:
        return ""

    def probe(ip: str):
        try:
            with urllib.request.urlopen(f"http://{ip}:{port}/health", timeout=1.2) as r:
                body = r.read().decode("utf-8", errors="ignore")
                if "content-hub" in body:
                    return ip
        except Exception:
            return None
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for hit in ex.map(probe, candidates):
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
                client_writer.write(build_http_json(replica.get_local_status()))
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


async def background_sync_loop(stop: asyncio.Event) -> None:
    """Every 30s: check Server -> if unreachable 2 ticks in a row, auto-discover new LAN IP -> flush outbox -> pull latest snapshot."""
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
                    replica.pull_server_snapshot(base_url)
                return True

            is_up = await asyncio.to_thread(_check_and_sync, tick % 2 == 0, offline_streak >= 1)
            offline_streak = 0 if is_up else (offline_streak + 1)
            tick += 1
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=30.0)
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
        f"Bridge listening on {LISTEN_HOST}:{LISTEN_PORT} -> {th}:{tp} | Local API + Shadow DB on {LISTEN_HOST}:{LOCAL_API_PORT}",
        flush=True,
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    sync_task = asyncio.create_task(background_sync_loop(stop))
    async with server, local_server:
        await stop.wait()
    sync_task.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)

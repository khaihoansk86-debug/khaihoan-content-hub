#!/usr/bin/env python3
"""
Content Hub — Centralized Media Upload & Serving for Multi-User Server.
Stores uploaded images (single/carousel) and videos in uploads/YYYY-MM/.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import secrets
import struct
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "uploads"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".heif"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
ALLOWED_EXTS = IMAGE_EXTS | VIDEO_EXTS
MAX_UPLOAD_BYTES = 250 * 1024 * 1024  # 250 MB (supports Full-HD videos uploaded from Mac disk)


def _safe_filename(name: str) -> str:
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("._-") or "media"
    return f"{clean[:60]}{ext}"


def _try_convert_heic_bytes_to_jpeg(filename: str, content: bytes) -> tuple[str, bytes, bool]:
    """
    Best-effort server-side HEIC/HEIF -> JPEG conversion (Pillow + pillow-heif or macOS sips)
    so iPhone/Mac photos work seamlessly with Meta Facebook Graph API `/photos`.
    """
    ext = Path(filename).suffix.lower()
    is_heic_magic = len(content) > 16 and content[4:8] == b"ftyp" and content[8:12] in (
        b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"
    )
    if ext not in {".heic", ".heif"} and not is_heic_magic:
        return filename, content, False

    new_name = f"{Path(filename).stem or 'photo'}.jpg"
    try:
        import io
        try:
            import pillow_heif  # type: ignore
            pillow_heif.register_heif_opener()
        except Exception:
            pass
        from PIL import Image  # type: ignore

        with Image.open(io.BytesIO(content)) as im:
            rgb = im.convert("RGB")
            out = io.BytesIO()
            rgb.save(out, format="JPEG", quality=92, optimize=True)
            jpg_bytes = out.getvalue()
            if jpg_bytes:
                return new_name, jpg_bytes, True
    except Exception:
        pass
    return filename, content, False


def _strip_png_metadata_chunks(content: bytes) -> tuple[bytes, bool]:
    """Zero-dependency PNG chunk sanitizer: drops caBX (C2PA), eXIf, iTXt, tEXt, zTXt, jUMD while keeping critical pixel chunks."""
    sig = b"\x89PNG\r\n\x1a\n"
    if not content.startswith(sig):
        return content, False
    keep_types = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"bKGD"}
    out = bytearray(sig)
    pos = 8
    stripped = False
    n = len(content)
    while pos + 12 <= n:
        length, ctype = struct.unpack(">I4s", content[pos:pos + 8])
        end = pos + 12 + length
        if end > n:
            return content, False
        if ctype in keep_types:
            out.extend(content[pos:end])
        else:
            stripped = True
        pos = end
        if ctype == b"IEND":
            break
    return (bytes(out), True) if stripped and len(out) > 32 else (content, False)


def _strip_jpeg_metadata_segments(content: bytes) -> tuple[bytes, bool]:
    """Zero-dependency JPEG segment sanitizer: strips EXIF/XMP (APP1), C2PA/JUMBF (APP11), IPTC (APP13), and COM segments."""
    if not content.startswith(b"\xff\xd8"):
        return content, False
    out = bytearray(b"\xff\xd8")
    pos = 2
    n = len(content)
    stripped = False
    while pos + 2 <= n:
        if content[pos] != 0xFF:
            return content, False
        while pos < n and content[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = content[pos]
        pos += 1
        # Standalone markers (EOI, RST0..7, TEM)
        if marker == 0xD9:
            out.extend(b"\xff\xd9")
            break
        if marker == 0x01 or (0xD0 <= marker <= 0xD7):
            out.extend(bytes([0xFF, marker]))
            continue
        # Start of Scan -> copy remainder verbatim until EOF
        if marker == 0xDA:
            out.extend(b"\xff\xda")
            out.extend(content[pos:])
            break
        if pos + 2 > n:
            return content, False
        seg_len = struct.unpack(">H", content[pos:pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            return content, False
        seg_payload = content[pos + 2:pos + seg_len]
        drop = marker in (0xE1, 0xEB, 0xEC, 0xED, 0xFE)
        if marker == 0xE2 and (b"jumb" in seg_payload[:64].lower() or b"c2pa" in seg_payload[:64].lower()):
            drop = True
        if drop:
            stripped = True
        else:
            out.extend(bytes([0xFF, marker]))
            out.extend(content[pos:pos + seg_len])
        pos += seg_len
    return (bytes(out), True) if stripped and len(out) > 64 else (content, False)


def sanitize_and_optimize_image_bytes(
    filename: str,
    content: bytes,
    max_dim: int = 2048,
    jpeg_quality: int = 92,
) -> tuple[str, bytes, dict[str, Any]]:
    """
    Web Image Sanitizer & Optimizer:
      1) Primary (Pillow): applies EXIF orientation, strips ALL metadata (C2PA/caBX, IPTC, XMP, EXIF, GPS)
         by decoding pure pixels into a clean Image, caps size at max_dim, and outputs fast web JPEG (or clean PNG if alpha).
      2) Fallback (Zero-Dependency): strips PNG metadata chunks (caBX/eXIf/iTXt/tEXt) and JPEG EXIF/XMP/C2PA/IPTC segments.
    """
    ext = Path(filename).suffix.lower()
    if ext not in IMAGE_EXTS:
        return filename, content, {"sanitized": False, "method": "skip_non_image"}

    orig_size = len(content)
    # Layer 1: Pillow full pixel re-encode (cleanest & shrinks 1.8MB PNG -> ~300KB crisp JPEG)
    try:
        from PIL import Image, ImageOps  # type: ignore

        with Image.open(io.BytesIO(content)) as im:
            if getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1:
                return filename, content, {"sanitized": False, "method": "skip_animated_gif"}
            im = ImageOps.exif_transpose(im)
            if max_dim and max(im.size) > max_dim:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            has_real_alpha = False
            if im.mode in ("RGBA", "LA") or ("transparency" in im.info):
                rgba = im.convert("RGBA")
                alpha_min, _ = rgba.getchannel("A").getextrema()
                has_real_alpha = alpha_min < 250
            else:
                rgba = None

            out = io.BytesIO()
            if has_real_alpha and rgba is not None:
                clean_im = Image.frombytes("RGBA", rgba.size, rgba.tobytes())
                clean_im.save(out, format="PNG", optimize=True)
                new_name = f"{Path(filename).stem or 'image'}.png"
            else:
                rgb = im.convert("RGB")
                clean_im = Image.frombytes("RGB", rgb.size, rgb.tobytes())
                clean_im.save(out, format="JPEG", quality=jpeg_quality, subsampling=0, optimize=True)
                new_name = f"{Path(filename).stem or 'image'}.jpg"
            clean_bytes = out.getvalue()
            if clean_bytes:
                return new_name, clean_bytes, {
                    "sanitized": True,
                    "method": "pillow_pixel_reencode",
                    "orig_size": orig_size,
                    "new_size": len(clean_bytes),
                }
    except Exception:
        pass

    # Layer 2: Zero-dependency binary metadata stripper fallback
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        cleaned, did = _strip_png_metadata_chunks(content)
        return filename, cleaned, {"sanitized": did, "method": "pure_png_chunk_strip", "orig_size": orig_size, "new_size": len(cleaned)}
    if content.startswith(b"\xff\xd8"):
        cleaned, did = _strip_jpeg_metadata_segments(content)
        return filename, cleaned, {"sanitized": did, "method": "pure_jpeg_segment_strip", "orig_size": orig_size, "new_size": len(cleaned)}
    return filename, content, {"sanitized": False, "method": "passthrough"}


def save_uploaded_bytes(filename: str, content: bytes) -> dict[str, Any]:
    if not content:
        raise ValueError("File rỗng.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("File vượt quá giới hạn 250MB.")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: ảnh & video MP4/MOV/WebM.")

    filename, content, converted_heic = _try_convert_heic_bytes_to_jpeg(filename, content)
    filename, content, san_info = sanitize_and_optimize_image_bytes(filename, content)
    ext = Path(filename).suffix.lower()

    month_dir = dt.date.today().strftime("%Y-%m")
    target_dir = UPLOADS_DIR / month_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_name = _safe_filename(filename)
    unique_name = f"{secrets.token_hex(6)}_{safe_name}"
    dest = target_dir / unique_name
    dest.write_bytes(content)

    rel_path = f"{month_dir}/{unique_name}"
    media_type = "video" if ext in VIDEO_EXTS else "image"
    return {
        "filename": safe_name,
        "rel_path": rel_path,
        "path": str(dest),
        "url": f"/api/media/{rel_path}",
        "type": media_type,
        "size": len(content),
        "converted_heic": converted_heic,
        "sanitized": bool(san_info.get("sanitized")),
        "sanitize_method": san_info.get("method", ""),
    }


def resolve_uploaded_file(rel_path: str) -> Path | None:
    if not rel_path or ".." in rel_path:
        return None
    candidate = (UPLOADS_DIR / rel_path).resolve()
    try:
        candidate.relative_to(UPLOADS_DIR.resolve())
    except ValueError:
        return None
    if candidate.is_file() and candidate.suffix.lower() in ALLOWED_EXTS:
        return candidate
    return None

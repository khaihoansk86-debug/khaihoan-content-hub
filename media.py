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
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB (supports Full-HD / 4K video clips via chunked upload)
CHUNK_TEMP_DIR = UPLOADS_DIR / ".chunks"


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


def append_upload_chunk(
    upload_id: str,
    chunk_index: int,
    total_chunks: int,
    filename: str,
    chunk_bytes: bytes,
) -> dict[str, Any]:
    """
    Streamed chunked upload handler (bypasses Cloudflare 100MB single-request cap & avoids loading 500MB videos into RAM).
    Writes sequential chunks to `uploads/.chunks/<safe_id>.part` and finalizes on `chunk_index == total_chunks - 1`.
    """
    clean_id = re.sub(r"[^a-zA-Z0-9_-]+", "", str(upload_id or ""))[:64]
    if len(clean_id) < 6:
        raise ValueError("upload_id không hợp lệ.")
    if total_chunks < 1 or chunk_index < 0 or chunk_index >= total_chunks:
        raise ValueError("Chỉ số chunk không hợp lệ.")
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: ảnh & video MP4/MOV/WebM/M4V.")

    CHUNK_TEMP_DIR.mkdir(parents=True, exist_ok=True)
    part_path = CHUNK_TEMP_DIR / f"{clean_id}.part"
    if chunk_index == 0 and part_path.exists():
        part_path.unlink(missing_ok=True)

    cur_size = part_path.stat().st_size if part_path.exists() else 0
    if cur_size + len(chunk_bytes) > MAX_UPLOAD_BYTES:
        part_path.unlink(missing_ok=True)
        raise ValueError("File vượt quá giới hạn 500MB.")

    with open(part_path, "ab") as fh:
        fh.write(chunk_bytes)

    new_size = part_path.stat().st_size
    if chunk_index < total_chunks - 1:
        return {
            "done": False,
            "upload_id": clean_id,
            "chunk_index": chunk_index,
            "total_chunks": total_chunks,
            "received_bytes": new_size,
        }

    # Final chunk -> finalize into uploads/YYYY-MM/
    if ext in IMAGE_EXTS:
        raw_bytes = part_path.read_bytes()
        part_path.unlink(missing_ok=True)
        item = save_uploaded_bytes(filename, raw_bytes)
        return {"done": True, "item": item}

    # Zero-copy finalize for large video files
    month_dir = dt.date.today().strftime("%Y-%m")
    target_dir = UPLOADS_DIR / month_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_filename(filename)
    unique_name = f"{secrets.token_hex(6)}_{safe_name}"
    dest = target_dir / unique_name
    part_path.replace(dest)
    final_size = dest.stat().st_size
    rel_path = f"{month_dir}/{unique_name}"
    return {
        "done": True,
        "item": {
            "filename": safe_name,
            "rel_path": rel_path,
            "path": str(dest),
            "url": f"/api/media/{rel_path}",
            "type": "video" if ext in VIDEO_EXTS else "image",
            "size": final_size,
            "converted_heic": False,
            "sanitized": False,
            "sanitize_method": "chunked_stream",
        },
    }


def _extract_rel_path_from_media(media_item: dict[str, Any]) -> str:
    rel = str(media_item.get("rel_path") or "").strip().lstrip("/")
    if rel:
        return rel
    url = str(media_item.get("url") or "").strip()
    if "/api/media/" in url:
        return url.split("/api/media/", 1)[1].split("?", 1)[0].lstrip("/")
    return ""


def create_creative_variant(
    media_item: dict[str, Any],
    variant_index: int = 1,
    badge_text: str = "",
) -> dict[str, Any]:
    """
    Create a subtle anti-duplicate Creative Variant from an uploaded image or video:
    - Images (Pillow): asymmetric 3-6% edge crop (breaks pHash/dHash), micro-tone ±3-5%,
      optional clean badge pill in top-left corner, and fresh JPEG/PNG re-encode (0 EXIF/C2PA).
    - Videos (ffmpeg if installed): micro-trim 0.25-0.8s start + metadata strip.
    Falls back safely to a shallow copy if source file is external or missing.
    """
    if not isinstance(media_item, dict):
        return {}
    rel_path = _extract_rel_path_from_media(media_item)
    src_path = resolve_uploaded_file(rel_path) if rel_path else None
    if src_path is None or not src_path.is_file():
        return {**media_item, "variant_index": variant_index, "variant_mode": "source_missing"}

    ext = src_path.suffix.lower()
    v_idx = max(1, int(variant_index or 1))
    month_dir = dt.date.today().strftime("%Y-%m")
    target_dir = UPLOADS_DIR / month_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    orig_name = _safe_filename(str(media_item.get("filename") or src_path.name))

    if ext in IMAGE_EXTS:
        try:
            from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps  # type: ignore

            with Image.open(src_path) as im:
                if getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1:
                    return {**media_item, "variant_index": v_idx, "variant_mode": "animated_passthrough"}

                im = ImageOps.exif_transpose(im)
                w, h = im.size
                if w >= 320 and h >= 320:
                    # 4 distinct asymmetric crop patterns (3%..5.5%) to alter perceptual hash naturally
                    pct = 0.032 + ((v_idx % 3) * 0.011)
                    mode = (v_idx - 1) % 4
                    left = int(w * (pct if mode in (0, 2) else pct * 0.35))
                    right = w - int(w * (pct * 0.35 if mode in (0, 2) else pct))
                    top = int(h * (pct if mode in (0, 1) else pct * 0.35))
                    bottom = h - int(h * (pct * 0.35 if mode in (0, 1) else pct))
                    if right - left >= 240 and bottom - top >= 240:
                        im = im.crop((left, top, right, bottom))

                has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
                work = im.convert("RGBA" if has_alpha else "RGB")

                # Micro-tone adjustment (±3-5%) so visual look stays clean & faithful
                b_deltas = [1.03, 0.97, 1.04, 0.96]
                c_deltas = [1.04, 1.02, 0.97, 1.05]
                s_deltas = [1.03, 0.96, 1.05, 0.98]
                slot = (v_idx - 1) % 4
                work = ImageEnhance.Brightness(work).enhance(b_deltas[slot])
                work = ImageEnhance.Contrast(work).enhance(c_deltas[slot])
                work = ImageEnhance.Color(work).enhance(s_deltas[slot])

                clean_badge = re.sub(r"\s+", " ", str(badge_text or "")).strip()[:34]
                if clean_badge:
                    base_rgba = work.convert("RGBA")
                    overlay = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
                    draw = ImageDraw.Draw(overlay)
                    font_size = max(16, min(30, int(base_rgba.width * 0.026)))
                    font = None
                    for font_cand in (
                        "C:/Windows/Fonts/arialbd.ttf",
                        "C:/Windows/Fonts/segoeui.ttf",
                        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    ):
                        if Path(font_cand).is_file():
                            try:
                                font = ImageFont.truetype(font_cand, font_size)
                                break
                            except Exception:
                                pass
                    if font is None:
                        font = ImageFont.load_default()
                    bbox = draw.textbbox((0, 0), clean_badge, font=font)
                    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
                    pad_x, pad_y = int(font_size * 0.7), int(font_size * 0.42)
                    margin = max(14, int(base_rgba.width * 0.025))
                    rect = [margin, margin, margin + tw + pad_x * 2, margin + th + pad_y * 2]
                    draw.rounded_rectangle(rect, radius=max(8, int(font_size * 0.45)), fill=(15, 23, 42, 195), outline=(255, 255, 255, 95), width=1)
                    draw.text((margin + pad_x, margin + pad_y - bbox[1]), clean_badge, font=font, fill=(255, 255, 255, 245))
                    composed = Image.alpha_composite(base_rgba, overlay)
                    work = composed if has_alpha else composed.convert("RGB")

                out = io.BytesIO()
                if has_alpha:
                    clean_im = Image.frombytes("RGBA", work.size, work.tobytes())
                    clean_im.save(out, format="PNG", optimize=True)
                    out_ext = ".png"
                else:
                    rgb = work.convert("RGB")
                    clean_im = Image.frombytes("RGB", rgb.size, rgb.tobytes())
                    qualities = [89, 91, 93, 94]
                    clean_im.save(out, format="JPEG", quality=qualities[slot], subsampling=0, optimize=True)
                    out_ext = ".jpg"

                variant_bytes = out.getvalue()
                if variant_bytes:
                    stem = Path(orig_name).stem[:45]
                    v_safe = f"{stem}_v{v_idx}{out_ext}"
                    unique_name = f"{secrets.token_hex(6)}_{v_safe}"
                    dest = target_dir / unique_name
                    dest.write_bytes(variant_bytes)
                    v_rel = f"{month_dir}/{unique_name}"
                    return {
                        "filename": v_safe,
                        "rel_path": v_rel,
                        "path": str(dest),
                        "url": f"/api/media/{v_rel}",
                        "type": "image",
                        "size": len(variant_bytes),
                        "sanitized": True,
                        "sanitize_method": "pillow_creative_variant",
                        "variant_of": media_item.get("url") or rel_path,
                        "variant_index": v_idx,
                        "variant_mode": "pillow_badge" if clean_badge else "pillow_phash_shift",
                    }
        except Exception:
            pass
        return {**media_item, "variant_index": v_idx, "variant_mode": "image_passthrough"}

    if ext in VIDEO_EXTS:
        import shutil
        import subprocess

        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            trim_sec = min(0.85, 0.25 * v_idx)
            stem = Path(orig_name).stem[:45]
            v_safe = f"{stem}_v{v_idx}.mp4"
            unique_name = f"{secrets.token_hex(6)}_{v_safe}"
            dest = target_dir / unique_name
            try:
                proc = subprocess.run(
                    [
                        ffmpeg_bin, "-y",
                        "-ss", f"{trim_sec:.2f}",
                        "-i", str(src_path),
                        "-map_metadata", "-1",
                        "-c:v", "libx264", "-crf", "22", "-preset", "fast",
                        "-c:a", "aac", "-movflags", "+faststart",
                        str(dest),
                    ],
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
                if proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 1024:
                    v_rel = f"{month_dir}/{unique_name}"
                    return {
                        "filename": v_safe,
                        "rel_path": v_rel,
                        "path": str(dest),
                        "url": f"/api/media/{v_rel}",
                        "type": "video",
                        "size": dest.stat().st_size,
                        "sanitized": True,
                        "sanitize_method": "ffmpeg_trim_variant",
                        "variant_of": media_item.get("url") or rel_path,
                        "variant_index": v_idx,
                        "variant_mode": f"ffmpeg_trim_{trim_sec:.2f}s",
                    }
            except Exception:
                pass
        return {**media_item, "variant_index": v_idx, "variant_mode": "video_passthrough"}

    return {**media_item, "variant_index": v_idx, "variant_mode": "passthrough"}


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

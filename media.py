#!/usr/bin/env python3
"""
Content Hub — Centralized Media Upload & Serving for Multi-User Server.
Stores uploaded images (single/carousel) and videos in uploads/YYYY-MM/.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "uploads"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
ALLOWED_EXTS = IMAGE_EXTS | VIDEO_EXTS
MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB


def _safe_filename(name: str) -> str:
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("._-") or "media"
    return f"{clean[:60]}{ext}"


def save_uploaded_bytes(filename: str, content: bytes) -> dict[str, Any]:
    if not content:
        raise ValueError("File rỗng.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("File vượt quá giới hạn 100MB.")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: ảnh & video MP4/MOV/WebM.")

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

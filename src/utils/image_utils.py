from __future__ import annotations

import base64
import io

from PIL import Image


_SIGNATURES = {
    b"\x89PNG": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF8": "image/gif",
    b"WEBP": "image/webp",
}

MAX_BYTES = 5 * 1024 * 1024  # 5 MB


def detect_media_type(data: bytes) -> str:
    for sig, mime in _SIGNATURES.items():
        if data[: len(sig)] == sig:
            return mime
    if b"WEBP" in data[:12]:
        return "image/webp"
    return "image/jpeg"


def to_base64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode("utf-8")


def resize_if_large(data: bytes, max_bytes: int = MAX_BYTES) -> bytes:
    if len(data) <= max_bytes:
        return data

    img = Image.open(io.BytesIO(data))
    if img.mode == "RGBA":
        img = img.convert("RGB")

    quality = 85
    while quality >= 40:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        result = buf.getvalue()
        if len(result) <= max_bytes:
            return result
        quality -= 10

    scale = 0.75
    while scale >= 0.25:
        new_size = (int(img.width * scale), int(img.height * scale))
        resized = img.resize(new_size, Image.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=75)
        result = buf.getvalue()
        if len(result) <= max_bytes:
            return result
        scale -= 0.25

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=30)
    return buf.getvalue()


def is_valid_image(data: bytes) -> bool:
    try:
        Image.open(io.BytesIO(data)).verify()
        return True
    except Exception:
        return False

from __future__ import annotations

import io

from PIL import Image, ImageEnhance
from loguru import logger

_MAX_OUTPUT_BYTES = 4 * 1024 * 1024  # 4 MB
_UPSCALE_THRESHOLD_PX = 1200        # upscale only if narrower than this


def preprocess_for_vision(image_bytes: bytes) -> bytes:
    """Upscale small images and enhance contrast/sharpness before Claude Vision.

    Returns JPEG bytes ready for base64 encoding. Always outputs JPEG so the
    caller can hard-code media_type='image/jpeg' without detection overhead.
    """
    try:
        img = Image.open(io.BytesIO(image_bytes))
    except Exception as exc:
        logger.warning(f"Image preprocessing: could not open image ({exc}), using raw bytes")
        return image_bytes

    # Ensure RGB so JPEG save works
    if img.mode == "RGBA":
        img = img.convert("RGB")
    elif img.mode not in ("RGB",):
        img = img.convert("RGB")

    # 2x upscale for small screenshots (typical phone screenshot ≤ 1080px wide)
    if img.width < _UPSCALE_THRESHOLD_PX:
        img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)

    # Contrast + sharpness boost for clearer star detection
    img = ImageEnhance.Contrast(img).enhance(1.3)
    img = ImageEnhance.Sharpness(img).enhance(1.5)

    # Compress to stay under API limit, degrading quality only as needed
    quality = 95
    while True:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        result = buf.getvalue()
        if len(result) <= _MAX_OUTPUT_BYTES or quality <= 60:
            return result
        quality -= 10

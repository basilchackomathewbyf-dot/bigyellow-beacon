"""
Gemini Nano Banana native image generation for microlearning heroes.
Uses google-genai with response_modalities including IMAGE.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import (
    GEMINI_API_KEY,
    GEMINI_IMAGE_LOCATION,
    GEMINI_IMAGE_MODEL,
    GOOGLE_CLOUD_PROJECT,
)
from services.learning_image_prompt import build_learning_image_prompt, finalize_gemini_image_prompt
from services.learning_media_storage import save_hero_images

logger = logging.getLogger("shore.gemini_image")

_IMAGE_CLIENT = None


def gemini_image_configured() -> bool:
    return bool(GOOGLE_CLOUD_PROJECT or GEMINI_API_KEY)


def _image_client():
    global _IMAGE_CLIENT
    if _IMAGE_CLIENT is not None:
        return _IMAGE_CLIENT
    from services.gemini_client_factory import create_genai_client

    _IMAGE_CLIENT = create_genai_client(
        vertex_location=GEMINI_IMAGE_LOCATION,
        timeout_ms=120_000,
    )
    return _IMAGE_CLIENT


def _ext_for_mime(mime: Optional[str]) -> str:
    m = (mime or "").lower()
    if "jpeg" in m or "jpg" in m:
        return ".jpeg"
    if "webp" in m:
        return ".webp"
    return ".png"


def _extract_image_bytes(response) -> List[tuple[bytes, Optional[str]]]:
    found: List[tuple[bytes, Optional[str]]] = []
    if not response or not getattr(response, "candidates", None):
        return found
    for cand in response.candidates:
        content = getattr(cand, "content", None)
        if not content or not getattr(content, "parts", None):
            continue
        for part in content.parts:
            inline = getattr(part, "inline_data", None)
            if inline and inline.data:
                found.append((bytes(inline.data), getattr(inline, "mime_type", None)))
    return found


def _image_config():
    from google.genai import types

    # output_mime_type is Enterprise/Vertex-only; AI Studio rejects it on the Developer API.
    if GEMINI_API_KEY:
        return types.ImageConfig(aspect_ratio="16:9")
    return types.ImageConfig(aspect_ratio="16:9", output_mime_type="image/png")


def _generate_one_png(prompt: str) -> Optional[bytes]:
    from google.genai import types

    client = _image_client()
    response = client.models.generate_content(
        model=GEMINI_IMAGE_MODEL,
        contents=finalize_gemini_image_prompt(prompt),
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=_image_config(),
        ),
    )
    blobs = _extract_image_bytes(response)
    if not blobs:
        logger.warning("Gemini image model returned no image parts (%s)", GEMINI_IMAGE_MODEL)
        return None
    data, mime = blobs[0]
    if _ext_for_mime(mime) != ".png":
        from io import BytesIO
        from PIL import Image

        img = Image.open(BytesIO(data))
        out = BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()
    return data


def generate_png_bytes_batch(prompt: str, count: int) -> List[bytes]:
    n = max(1, min(count, 3))
    out: List[bytes] = []
    for i in range(n):
        try:
            blob = _generate_one_png(prompt if i == 0 else f"{prompt} (variant {i + 1})")
            if blob:
                out.append(blob)
        except Exception as ex:
            logger.warning("Gemini image %s failed: %s: %s", i, type(ex).__name__, ex)
    return out


def generate_learning_images(
    *,
    title: str = "",
    context: str = "",
    situation: str = "",
    tags: Optional[Dict[str, Any]] = None,
    count: int = 3,
) -> tuple[List[Dict[str, Any]], str]:
    if not gemini_image_configured():
        return [], "gemini/unconfigured"

    prompt = build_learning_image_prompt(
        title=title, context=context, situation=situation, tags=tags,
    )
    label = f"gemini/{GEMINI_IMAGE_MODEL}"
    items: List[Dict[str, Any]] = []
    n = max(1, min(count, 3))

    blobs = generate_png_bytes_batch(prompt, n)
    if blobs:
        items = save_hero_images(blobs, origin="gemini-image")

    return items, label if items else "gemini/failed"


def media_generate_metadata() -> Dict[str, Any]:
    return {
        "available": gemini_image_configured(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
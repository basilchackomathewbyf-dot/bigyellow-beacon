"""
Gemini Nano Banana native image generation for microlearning heroes.
Uses google-genai with response_modalities including IMAGE.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import GEMINI_IMAGE_LOCATION, GEMINI_IMAGE_MODEL
from services.learning_image_prompt import build_learning_image_prompt, finalize_gemini_image_prompt
from services.learning_media_storage import save_hero_images

logger = logging.getLogger("shore.gemini_image")

_LAST_IMAGE_ERROR: Optional[str] = None


def image_failure_message() -> str:
    """Short reason for the dashboard. Never includes the raw API error."""
    text = (_LAST_IMAGE_ERROR or "").lower()
    if "free_tier" in text or "quota" in text or "429" in text:
        return (
            "Gemini image quota is used up. Check the quota for this project, "
            "or save a Gemini API key in Settings, then try Regenerate."
        )
    return "Nano Banana could not generate images. Try Regenerate."


def gemini_image_configured() -> bool:
    from services.gemini_client_factory import gemini_configured

    return gemini_configured()


def _image_client():
    from services.gemini_client_factory import create_genai_client

    return create_genai_client(
        vertex_location=GEMINI_IMAGE_LOCATION,
        timeout_ms=120_000,
    )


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

    from services.gemini_client_factory import using_vertex

    # output_mime_type is Enterprise/Vertex-only; the Developer API rejects it.
    if using_vertex():
        return types.ImageConfig(aspect_ratio="16:9", output_mime_type="image/png")
    return types.ImageConfig(aspect_ratio="16:9")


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
    global _LAST_IMAGE_ERROR
    n = max(1, min(count, 3))
    out: List[bytes] = []
    for i in range(n):
        try:
            blob = _generate_one_png(prompt if i == 0 else f"{prompt} (variant {i + 1})")
            if blob:
                out.append(blob)
        except Exception as ex:
            _LAST_IMAGE_ERROR = str(ex)
            logger.warning("Gemini image %s failed: %s: %s", i, type(ex).__name__, ex)
    if out:
        _LAST_IMAGE_ERROR = None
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
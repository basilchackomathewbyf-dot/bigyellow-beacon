"""
Microlearning hero images. Settings picks Nano Banana (Gemini) or Stability.
When a choice is saved, only that provider runs.
Generated PNGs are saved to MEDIA_DIR and exposed as /media/{id}.png URLs.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import DEFAULT_IMAGE_GENERATOR, LEARNING_IMAGE_GEMINI_ENABLED, STABILITY_AI_MODEL_ID
from services.image_generators.factory import ImageGeneratorFactory
from services.image_generators.gemini_learning_generator import GeminiLearningImageGenerator
from services.image_generators.stability_ai_generator import (
    StabilityImageError,
    generate_learning_png_bytes,
    stability_configured,
)
from services.learning_image_prompt import build_learning_image_prompt
from services.learning_media_storage import save_hero_images

logger = logging.getLogger("shore.learning_image")


def _gemini_images_enabled() -> bool:
    from services.runtime_settings import stored_image_provider

    chosen = stored_image_provider()
    if chosen == "gemini":
        return True
    if chosen == "stability":
        return False
    return bool(LEARNING_IMAGE_GEMINI_ENABLED)


def image_generation_available() -> bool:
    if stability_configured():
        return True
    if _gemini_images_enabled() and GeminiLearningImageGenerator.is_configured():
        return True
    return False


def _coerce_stability_options(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not raw or not isinstance(raw, dict):
        return {}
    out: Dict[str, Any] = {}
    for key in ("width", "height", "samples", "model_id"):
        if key not in raw or raw[key] is None:
            continue
        val = raw[key]
        if key in ("width", "height", "samples"):
            try:
                out[key] = int(val)
            except (TypeError, ValueError):
                continue
        elif key == "model_id" and isinstance(val, str) and val.strip():
            out[key] = val.strip()
    return out


def _generate_with_provider(
    provider: str,
    prompt: str,
    count: int,
    *,
    stability_options: Optional[Dict[str, Any]] = None,
) -> tuple[List[bytes], str]:
    n = max(1, min(count, 3))
    if provider == "stability":
        if not stability_configured():
            return [], "stability/unconfigured"
        try:
            blobs = generate_learning_png_bytes(prompt, n, **_coerce_stability_options(stability_options))
            model_id = (stability_options or {}).get("model_id") or STABILITY_AI_MODEL_ID
            label = f"stability/{model_id}"
            return blobs[:n], label if blobs else "stability/failed"
        except (ValueError, StabilityImageError):
            raise
        except Exception as ex:
            if ex.__class__.__module__.startswith("grpc") and ex.__class__.__name__ == "RpcError":
                logger.error("Stability gRPC error: %s", ex)
            else:
                logger.warning("Stability generation failed: %s: %s", type(ex).__name__, ex)
            return [], "stability/failed"

    if provider == "gemini":
        if not _gemini_images_enabled():
            return [], "gemini/disabled"
        if not GeminiLearningImageGenerator.is_configured():
            return [], "gemini/unconfigured"
        try:
            gen = ImageGeneratorFactory().get_generator("gemini")
            blobs = gen.generate_png_bytes(prompt, image_samples=n)
            return blobs[:n], gen.model_label if blobs else "gemini/failed"
        except Exception as ex:
            logger.warning("Gemini generation failed: %s: %s", type(ex).__name__, ex)
            return [], "gemini/failed"

    return [], "unknown/failed"


def generate_learning_images(
    *,
    title: str = "",
    context: str = "",
    situation: str = "",
    tags: Optional[Dict[str, Any]] = None,
    count: int = 3,
    stability_options: Optional[Dict[str, Any]] = None,
) -> tuple[List[Dict[str, Any]], str]:
    from services.content_screen import screen_or_raise

    screen_or_raise("\n".join(part for part in (title, context, situation) if part))

    if not image_generation_available():
        return [], "learning-image/unconfigured"

    prompt = build_learning_image_prompt(
        title=title, context=context, situation=situation, tags=tags,
    )
    order = ImageGeneratorFactory.provider_order(DEFAULT_IMAGE_GENERATOR)

    items: List[Dict[str, Any]] = []
    label = "learning-image/failed"

    for provider in order:
        try:
            blobs, label = _generate_with_provider(
                provider,
                prompt,
                count,
                stability_options=stability_options,
            )
        except ValueError as ex:
            logger.warning("%s safety filter: %s", provider, ex)
            blobs = []
        if blobs:
            origin = "stability-ai" if provider == "stability" else "gemini-image"
            items = save_hero_images(blobs, origin=origin)
            break

    return items, label if items else "learning-image/failed"


def media_generate_metadata() -> Dict[str, Any]:
    return {
        "available": image_generation_available(),
        "default_provider": DEFAULT_IMAGE_GENERATOR,
        "stability": stability_configured(),
        "gemini_enabled": _gemini_images_enabled(),
        "gemini": _gemini_images_enabled() and GeminiLearningImageGenerator.is_configured(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
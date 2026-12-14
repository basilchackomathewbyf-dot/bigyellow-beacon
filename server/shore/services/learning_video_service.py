"""Six-second lesson video via Gemini Veo.

Nano Banana stays the still-image model. This path does not invent a clip
when the video model is unreachable.
"""

from __future__ import annotations

import time
from typing import Any, Dict

from config import (
    GEMINI_VIDEO_MODEL,
    GOOGLE_CLOUD_AGENT_ENGINE_PROJECT,
    GOOGLE_CLOUD_PROJECT,
    MEDIA_DIR,
)
from contract.uuid7 import uuid7_str
from services.learning_image_prompt import build_learning_image_prompt


class LearningVideoError(Exception):
    pass


def _video_client():
    """Veo runs on Vertex in us-central1. Text and still images use the Gemini location."""
    from google import genai
    from google.genai import types

    project = (GOOGLE_CLOUD_AGENT_ENGINE_PROJECT or GOOGLE_CLOUD_PROJECT or "").strip()
    if not project:
        raise LearningVideoError(
            "Video generation needs GOOGLE_CLOUD_AGENT_ENGINE_PROJECT (Vertex). "
            "The Gemini API key cannot run Veo."
        )
    return genai.Client(
        vertexai=True,
        project=project,
        location="us-central1",
        http_options=types.HttpOptions(timeout=180_000),
    )


def generate_learning_video(
    *,
    title: str,
    context: str,
    situation: str,
) -> Dict[str, Any]:
    from google.genai import types

    from services.content_screen import screen_or_raise

    screen_or_raise("\n".join(part for part in (title, context, situation) if part))

    prompt = (
        "A 6 second silent safety clip for merchant-ship crew. No text, no logos, "
        "no identifiable faces. "
        + build_learning_image_prompt(title=title, context=context, situation=situation, tags=None)
    )
    client = _video_client()
    operation = client.models.generate_videos(
        model=GEMINI_VIDEO_MODEL,
        source=types.GenerateVideosSource(prompt=prompt[:2000]),
        config=types.GenerateVideosConfig(
            number_of_videos=1,
            duration_seconds=6,
            aspect_ratio="16:9",
        ),
    )
    deadline = time.time() + 150
    while not getattr(operation, "done", False):
        if time.time() > deadline:
            raise LearningVideoError("Gemini video generation timed out.")
        time.sleep(5)
        operation = client.operations.get(operation)
    if getattr(operation, "error", None):
        raise LearningVideoError(str(operation.error))
    result = getattr(operation, "result", None) or getattr(operation, "response", None)
    videos = list(getattr(result, "generated_videos", None) or [])
    if not videos:
        raise LearningVideoError("Gemini returned no video.")
    video = getattr(videos[0], "video", None) or videos[0]
    data = getattr(video, "video_bytes", None)
    if not data:
        data = client.files.download(file=video)
    if not data:
        raise LearningVideoError("Gemini video could not be downloaded.")
    if len(data) > 20 * 1024 * 1024:
        raise LearningVideoError("Generated video is larger than 20 MB.")
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    media_id = uuid7_str()
    (MEDIA_DIR / f"{media_id}.mp4").write_bytes(data)
    return {
        "id": media_id,
        "kind": "video",
        "url": f"/media/{media_id}.mp4",
        "bytes": len(data),
        "duration_s": 6,
        "primary": True,
        "origin": f"gemini/{GEMINI_VIDEO_MODEL}",
        "model": f"gemini/{GEMINI_VIDEO_MODEL}",
        "ai_generated": True,
    }

"""Build google-genai clients. AI Studio API key wins over Vertex (no ADC required locally)."""

from __future__ import annotations

from config import GEMINI_API_KEY, GOOGLE_CLOUD_LOCATION, GOOGLE_CLOUD_PROJECT


def create_genai_client(*, vertex_location: str | None = None, timeout_ms: int = 120_000):
    from google import genai
    from google.genai import types

    http_options = types.HttpOptions(timeout=timeout_ms)
    if GEMINI_API_KEY:
        return genai.Client(api_key=GEMINI_API_KEY, http_options=http_options)
    if GOOGLE_CLOUD_PROJECT:
        return genai.Client(
            vertexai=True,
            project=GOOGLE_CLOUD_PROJECT,
            location=vertex_location or GOOGLE_CLOUD_LOCATION,
            http_options=http_options,
        )
    raise RuntimeError(
        "No Gemini credentials configured. Set GEMINI_API_KEY for AI Studio, "
        "or GOOGLE_CLOUD_PROJECT with Application Default Credentials for Vertex."
    )
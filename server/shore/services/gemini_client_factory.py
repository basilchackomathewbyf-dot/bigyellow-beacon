"""Build google-genai clients.

Vertex AI with Application Default Credentials is the default when
GOOGLE_CLOUD_PROJECT is set. A Gemini API key saved in Beacon Dashboard
Settings overrides that. The env API key is used only when no project is set.
"""

from __future__ import annotations

import hashlib

from config import GEMINI_API_KEY, GOOGLE_CLOUD_LOCATION, GOOGLE_CLOUD_PROJECT

_CLIENTS: dict[tuple, object] = {}


def _settings_api_key() -> str:
    try:
        from services.runtime_settings import stored_gemini_api_key
    except Exception:
        return ""
    return (stored_gemini_api_key() or "").strip()


def active_api_key() -> str:
    """The Developer API key to use, or empty when Vertex ADC should be used."""
    saved = _settings_api_key()
    if saved:
        return saved
    if (GOOGLE_CLOUD_PROJECT or "").strip():
        return ""
    return (GEMINI_API_KEY or "").strip()


def using_vertex() -> bool:
    return bool((GOOGLE_CLOUD_PROJECT or "").strip()) and not _settings_api_key()


def gemini_configured() -> bool:
    return bool(active_api_key() or (GOOGLE_CLOUD_PROJECT or "").strip())


def model_prefix() -> str:
    return "vertex/" if using_vertex() else "gemini/"


def auth_status() -> dict[str, str]:
    project = (GOOGLE_CLOUD_PROJECT or "").strip()
    if _settings_api_key():
        mode = "api_key"
    elif project:
        mode = "vertex"
    elif (GEMINI_API_KEY or "").strip():
        mode = "api_key"
    else:
        mode = "off"
    return {"gemini_auth": mode, "gemini_project": project}


def clear_client_cache() -> None:
    _CLIENTS.clear()


def create_genai_client(*, vertex_location: str | None = None, timeout_ms: int = 120_000):
    from google import genai
    from google.genai import types

    http_options = types.HttpOptions(timeout=timeout_ms)
    key = active_api_key()
    project = (GOOGLE_CLOUD_PROJECT or "").strip()
    location = vertex_location or GOOGLE_CLOUD_LOCATION
    if key:
        digest = hashlib.sha256(key.encode()).hexdigest()[:16]
        cache_key = ("api_key", digest, timeout_ms)
        kwargs = {"api_key": key, "http_options": http_options}
    elif project:
        cache_key = ("vertex", project, location, timeout_ms)
        kwargs = {
            "vertexai": True,
            "project": project,
            "location": location,
            "http_options": http_options,
        }
    else:
        raise RuntimeError(
            "No Gemini credentials configured. Use Vertex AI with Application "
            "Default Credentials (GOOGLE_CLOUD_PROJECT), or save a Gemini API key in Settings."
        )
    cached = _CLIENTS.get(cache_key)
    if cached is not None:
        return cached
    client = genai.Client(**kwargs)
    _CLIENTS[cache_key] = client
    return client

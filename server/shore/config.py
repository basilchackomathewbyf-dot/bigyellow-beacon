"""
Shore Server Configuration (for Cloud Run / AWS ECS)
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

PORT = int(os.getenv("SHORE_PORT", os.getenv("PORT", "8001")))
HOST = os.getenv("HOST", "0.0.0.0")
DEBUG = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")

# Database URL: PostgreSQL 16 + pgvector with SQLite fallback for test/dev
DATABASE_URL = os.getenv(
    "SHORE_DATABASE_URL",
    os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/beacon_shore")
)

# JWT Auth for Shore staff
JWT_SECRET_KEY = os.getenv("SHORE_JWT_SECRET_KEY", "beacon-shore-jwt-secret-key-salt-min32!!")
JWT_ALGORITHM = "HS256"
JWT_ACCESS_EXPIRE_HOURS = 1
JWT_REFRESH_EXPIRE_HOURS = 8

# Shore AI backend selection: "auto" (Ollama first, then cloud), "ollama", "vertex", "gemini"
SHORE_AI_BACKEND = os.getenv("SHORE_AI_BACKEND", "auto").lower()

# Local Ollama (same VM as edge; runtime sharing only)
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")
OLLAMA_STRUCTURE_MODEL = os.getenv("OLLAMA_STRUCTURE_MODEL", "gemma3n:e4b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "embeddinggemma")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60"))

# Gemini / Vertex cloud fallback
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "")
GOOGLE_CLOUD_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")

def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.lower() in ("true", "1", "yes")


# Agent sessions: Gemini proposes a shore decision + lesson, a person approves.
# All default off. SHORE_AI_BACKEND above stays the model switch.
SHORE_AGENT_ENABLED = _env_bool("SHORE_AGENT_ENABLED")
TEAMS_BOT_ENABLED = _env_bool("TEAMS_BOT_ENABLED")
WHATSAPP_BOT_ENABLED = _env_bool("WHATSAPP_BOT_ENABLED")

# Teams: incoming webhook URL for proposal cards (outbound notifications)
TEAMS_WEBHOOK_URL = os.getenv("TEAMS_WEBHOOK_URL", "")
# Azure Bot used by the Beacon Agent Demo chat. Leave empty until the bot is registered.
# The password stays in this env file, never in source control.
TEAMS_BOT_APP_ID = os.getenv("TEAMS_BOT_APP_ID", "")
TEAMS_BOT_APP_PASSWORD = os.getenv("TEAMS_BOT_APP_PASSWORD", "")
# Public https origin Teams uses to fetch proposal images. Empty keeps images in the dashboard only.
SHORE_PUBLIC_URL = os.getenv("SHORE_PUBLIC_URL", "")
# WhatsApp Cloud API (outbound notifications)
WHATSAPP_API_URL = os.getenv("WHATSAPP_API_URL", "https://graph.facebook.com/v21.0")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
# Reviewer notification target + sender-to-reviewer map:
# "+919900000001:reviewer@beacon.maritime,+919900000002:admin@beacon.maritime"
WHATSAPP_NOTIFY_NUMBERS = os.getenv("WHATSAPP_NOTIFY_NUMBERS", "")
WHATSAPP_REVIEWER_MAP = os.getenv("WHATSAPP_REVIEWER_MAP", "")

# Microlearning hero images — Stability (primary); Gemini optional via LEARNING_IMAGE_GEMINI_ENABLED
DEFAULT_IMAGE_GENERATOR = (os.getenv("DEFAULT_IMAGE_GENERATOR", "stability") or "stability").lower()
# Set LEARNING_IMAGE_GEMINI_ENABLED=true to allow Gemini as fallback / primary for hero images only.
LEARNING_IMAGE_GEMINI_ENABLED = _env_bool("LEARNING_IMAGE_GEMINI_ENABLED", False)
STABILITY_AI_API_KEY = os.getenv("STABILITY_AI_API_KEY", "") or os.getenv("STABILITY_API_KEY", "")
# Comfy key (comfyui-...) after Stability moved image routes off api.stability.ai (2026-12-10).
COMFY_API_KEY = os.getenv("COMFY_API_KEY", "")
STABILITY_AI_HOST = (os.getenv("STABILITY_AI_HOST", "grpc.stability.ai:443") or "grpc.stability.ai:443").rstrip("/")
STABILITY_AI_REST_HOST = (
    os.getenv("STABILITY_AI_REST_HOST", "https://api.stability.ai") or "https://api.stability.ai"
).rstrip("/")
STABILITY_AI_MODEL_ID = os.getenv("STABILITY_AI_MODEL_ID", "stable-diffusion-xl-1024-v1-0")
STABILITY_AI_WIDTH = int(os.getenv("STABILITY_AI_WIDTH", "1024"))
STABILITY_AI_HEIGHT = int(os.getenv("STABILITY_AI_HEIGHT", "1024"))
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-nano-banana-3")
GEMINI_IMAGE_LOCATION = os.getenv("GEMINI_IMAGE_LOCATION", "global")
# Veo clip for a microlearning. Still images stay on Nano Banana / Stability.
GEMINI_VIDEO_MODEL = os.getenv("GEMINI_VIDEO_MODEL", "veo-3.1-lite-generate-001")

# Memory Bank lives on the deployed reasoning engine. Leave the engine id
# empty to keep chat memory in process. GOOGLE_CLOUD_AGENT_ENGINE_PROJECT
# points shore-api at that engine without turning ticket analysis onto Vertex.
GOOGLE_CLOUD_AGENT_ENGINE_ID = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "")
GOOGLE_CLOUD_AGENT_ENGINE_PROJECT = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_PROJECT", "")
GOOGLE_CLOUD_AGENT_ENGINE_LOCATION = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "")
# Shared secret for the deployed agent's read-only tool calls back to shore-api.
SHORE_AGENT_TOOL_TOKEN = os.getenv("SHORE_AGENT_TOOL_TOKEN", "")
SHORE_API_URL = os.getenv("SHORE_API_URL", "")

# Reverse Proxy / Gateway subpath prefix (e.g. "/shore" if hosted behind API gateway)
ROOT_PATH = os.getenv("ROOT_PATH", os.getenv("SHORE_ROOT_PATH", ""))

# Application Logging Settings
LOG_LEVEL = os.getenv("LOG_LEVEL", "DEBUG" if DEBUG else "INFO").upper()
LOG_FILE_PATH = os.getenv("LOG_FILE_PATH", str(BASE_DIR / "logs" / "shore_app.log"))

# Learning media files served at /media/{id}.{ext}
MEDIA_DIR = Path(os.getenv("SHORE_MEDIA_DIR", str(BASE_DIR / "data" / "media")))

# Maritime RSS headlines for ticket-based microlearning (public feeds only)
MARITIME_NEWS_ENABLED = os.getenv("MARITIME_NEWS_ENABLED", "true").lower() in ("true", "1", "yes")
# Optional: "Source Name|https://feed.url,Other|https://..."
MARITIME_NEWS_RSS_URLS = os.getenv("MARITIME_NEWS_RSS_URLS", "")


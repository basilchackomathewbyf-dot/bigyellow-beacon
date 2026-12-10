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

# Agent sessions: Gemini proposes a shore decision + lesson, a person approves.
# All default off. SHORE_AI_BACKEND above stays the model switch.
def _flag(name: str) -> bool:
    return os.getenv(name, "false").lower() in ("true", "1", "yes")


SHORE_AGENT_ENABLED = _flag("SHORE_AGENT_ENABLED")
TEAMS_BOT_ENABLED = _flag("TEAMS_BOT_ENABLED")
WHATSAPP_BOT_ENABLED = _flag("WHATSAPP_BOT_ENABLED")

# Teams: incoming webhook URL for proposal cards (outbound notifications)
TEAMS_WEBHOOK_URL = os.getenv("TEAMS_WEBHOOK_URL", "")
# WhatsApp Cloud API (outbound notifications)
WHATSAPP_API_URL = os.getenv("WHATSAPP_API_URL", "https://graph.facebook.com/v21.0")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
# Reviewer notification target + sender-to-reviewer map:
# "+919900000001:reviewer@beacon.maritime,+919900000002:admin@beacon.maritime"
WHATSAPP_NOTIFY_NUMBERS = os.getenv("WHATSAPP_NOTIFY_NUMBERS", "")
WHATSAPP_REVIEWER_MAP = os.getenv("WHATSAPP_REVIEWER_MAP", "")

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


"""
Edge Server Configuration (for Shipboard Mini-PC / Jetson)
"""

import logging
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

_logger = logging.getLogger("edge.config")

# Deployment plane: drives LLM backend selection (Ollama vs Gemini/Vertex).
#   edge   = shipboard: local Ollama (Gemma) for all LLM use cases
#   gemini = demo/cloud: Gemini API only, no Ollama calls
#   vertex = demo/cloud: Vertex AI only, no Ollama calls
BEACON_PLANE = os.getenv("BEACON_PLANE", "edge").lower().strip()

PORT = int(os.getenv("EDGE_PORT", os.getenv("PORT", "8000")))
HOST = os.getenv("HOST", "0.0.0.0")
DEBUG = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")

# Vessel Identifiers & Shared Secrets
VESSEL_ID = os.getenv("VESSEL_ID", "MV-PACIFIC-STAR")
VESSEL_SECRET = os.getenv("VESSEL_SECRET", "edge-vessel-secret-key-salt-32chars!!")
VESSEL_API_KEY = os.getenv("VESSEL_API_KEY", "vessel-api-key-mv-pacific-star")

# Shore Server connection URL
SHORE_URL = os.getenv("SHORE_URL", "http://localhost:8001")

# Database URL: PostgreSQL 16 or local SQLite fallback
DATABASE_URL = os.getenv(
    "EDGE_DATABASE_URL",
    os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/beacon_edge")
)

# JWT Auth for Edge Crew & Master sessions
JWT_SECRET_KEY = os.getenv("EDGE_JWT_SECRET_KEY", "beacon-edge-jwt-secret-key-salt-min32!!")
JWT_ALGORITHM = "HS256"
SESSION_EXPIRE_HOURS = 12

# Satellite Link Override: "auto", "up", "down"
_link_default = "up" if os.getenv("LOCAL_RUN") == "1" else "auto"
BEACON_LINK_OVERRIDE = os.getenv("BEACON_LINK_OVERRIDE", _link_default)

# Local Ollama AI Gateway (shipboard GPU inference)
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")
OLLAMA_STRUCTURE_MODEL = os.getenv("OLLAMA_STRUCTURE_MODEL", "gemma3n:e4b")
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "gemma3n:e2b")
OLLAMA_VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "gemma3:4b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "embeddinggemma")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Multimodal model for photo-only hazard drafts (defaults to GEMINI_MODEL).
GEMINI_VISION_MODEL = os.getenv("GEMINI_VISION_MODEL", "") or GEMINI_MODEL
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "")
GOOGLE_CLOUD_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")

# Gemini text-to-speech (read-aloud for localized learnings)
GOOGLE_TTS_MODEL_ID = os.getenv("GOOGLE_TTS_MODEL_ID", "gemini-2.5-flash-preview-tts")
GOOGLE_TTS_VOICE = os.getenv("GOOGLE_TTS_VOICE", "Kore")
# TTS preview models need speechConfig on the Generative Language API; when only Vertex
# is configured, use global unless overridden (us-central1 often rejects speechConfig).
GOOGLE_TTS_VERTEX_LOCATION = os.getenv("GOOGLE_TTS_VERTEX_LOCATION", "global")


def _resolve_edge_ai_backend() -> str:
    explicit = (os.getenv("EDGE_AI_BACKEND") or "").strip().lower()
    if BEACON_PLANE == "gemini":
        if explicit and explicit not in ("gemini",):
            _logger.warning(
                "BEACON_PLANE=gemini ignores EDGE_AI_BACKEND=%s; all LLM use cases use Gemini",
                explicit,
            )
        return "gemini"
    if BEACON_PLANE == "vertex":
        if explicit and explicit not in ("vertex",):
            _logger.warning(
                "BEACON_PLANE=vertex ignores EDGE_AI_BACKEND=%s; all LLM use cases use Vertex",
                explicit,
            )
        return "vertex"
    if BEACON_PLANE == "edge":
        return explicit or "ollama"
    if explicit:
        return explicit
    _logger.warning("Unknown BEACON_PLANE=%s; defaulting EDGE_AI_BACKEND to ollama", BEACON_PLANE)
    return "ollama"


def _resolve_edge_vision_backend() -> str:
    explicit = (os.getenv("EDGE_VISION_BACKEND") or "").strip().lower()
    if BEACON_PLANE == "gemini":
        if explicit and explicit not in ("inherit", "", "gemini", "cloud"):
            _logger.warning(
                "BEACON_PLANE=gemini ignores EDGE_VISION_BACKEND=%s; photos use Gemini",
                explicit,
            )
        return "gemini"
    if BEACON_PLANE == "vertex":
        if explicit and explicit not in ("inherit", "", "vertex", "cloud"):
            _logger.warning(
                "BEACON_PLANE=vertex ignores EDGE_VISION_BACKEND=%s; photos use Vertex",
                explicit,
            )
        return "vertex"
    if BEACON_PLANE == "edge":
        return explicit or "inherit"
    return explicit or "inherit"


# Effective backends (BEACON_PLANE wins on gemini/vertex planes).
# On edge plane: EDGE_AI_BACKEND may be ollama | auto | gemini | vertex (advanced).
EDGE_AI_BACKEND = _resolve_edge_ai_backend()
EDGE_VISION_BACKEND = _resolve_edge_vision_backend()

# faster-whisper voice transcription (CUDA on VM GPU, CPU fallback)
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "medium")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cuda")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "float16")

# Reverse Proxy / Gateway subpath prefix (e.g. "/edge" if hosted behind gateway)
ROOT_PATH = os.getenv("ROOT_PATH", os.getenv("EDGE_ROOT_PATH", ""))

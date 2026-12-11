"""
Edge AI Gateway.

BEACON_PLANE is the top-level switch (see config.py):
- edge   -> local Gemma via Ollama for structuring, chat, vision, embeddings
- gemini -> Gemini API for all of the above (no Ollama)
- vertex -> Vertex AI for all of the above (no Ollama)

EDGE_AI_BACKEND / EDGE_VISION_BACKEND are derived from BEACON_PLANE; on the
edge plane you can override with env vars. Duplicate search uses embeddinggemma
on the edge plane and keyword overlap on gemini/vertex.
"""

import re
import math
import os
import io
import wave
import asyncio
import tempfile
import json
import base64
import logging
import httpx
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List
from pydantic import ValidationError
from sqlalchemy.orm import Session

from contract.models import TicketFields
from contract.enums import HazardType, IsmCategory
from db_models import TicketModel
from config import (
    EDGE_AI_BACKEND,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GEMINI_VISION_MODEL,
    EDGE_VISION_BACKEND,
    GOOGLE_CLOUD_PROJECT,
    GOOGLE_CLOUD_LOCATION,
    GOOGLE_TTS_MODEL_ID,
    GOOGLE_TTS_VOICE,
    GOOGLE_TTS_VERTEX_LOCATION,
    OLLAMA_HOST,
    OLLAMA_STRUCTURE_MODEL,
    OLLAMA_CHAT_MODEL,
    OLLAMA_VISION_MODEL,
    OLLAMA_EMBED_MODEL,
    OLLAMA_TIMEOUT_SECONDS,
    WHISPER_MODEL_SIZE,
    WHISPER_DEVICE,
    WHISPER_COMPUTE_TYPE,
)

logger = logging.getLogger("edge.ai_gateway")

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

SAFETY_RAIL_MESSAGE = (
    "It sounds like you are carrying a heavy burden right now. Your safety and well-being "
    "are what matter most. Please consider reaching out immediately to our onboard Medical / "
    "Safety Officer [Ship Onboard Medical Contact: Bridge Ext 101 / Cabin 204] or the 24/7 "
    "confidential seafarer helpline [Company Welfare Hotline: +1-800-BEACON-HELP / WhatsApp]. "
    "Would you like the Master to check on you?"
)

DISTRESS_PATTERNS = [
    r"\b(suicid|kill\s*myself|end\s*it\s*all|don'?t\s*want\s*to\s*live|hang\s*myself|jump\s*overboard|harm\s*myself)\b",
    r"\b(want\s*to\s*die|no\s*reason\s*to\s*go\s*on|can'?t\s*take\s*it\s*anymore)\b",
]

DEFAULT_CLARIFYING_QUESTION = "Was the area cordoned off or tagged out immediately after discovery?"


class SafetyRailTriggeredException(Exception):
    def __init__(self, message: str = SAFETY_RAIL_MESSAGE):
        self.message = message
        super().__init__(self.message)


NOT_NEAR_MISS_MESSAGE = (
    "This doesn't look like a safety near-miss or hazard report. "
    "Beacon is for reporting unsafe acts, conditions, or close calls on board."
)


class NotNearMissException(Exception):
    def __init__(self, message: str = NOT_NEAR_MISS_MESSAGE):
        self.message = message
        super().__init__(self.message)


_NEAR_MISS_SAFETY_HINTS = re.compile(
    r"\b(near[\s-]?miss|hazard|unsafe|incident|accident|injur|hurt|damag|leak|slip|trip|fall|"
    r"fire|smoke|explosion|collision|allision|mooring|crane|lift|winch|snap[\s-]?back|"
    r"electr|shock|gas|toxic|chemical|spill|flooding|enclosed\s+space|confined|"
    r"ppe|barricad|lockout|tagout|permit|machinery|equipment\s+fail|malfunction|"
    r"almost\s+hit|nearly|could\s+have\s+(been|caused)|close\s+call)\b",
    re.IGNORECASE,
)

_OFF_TOPIC_HINTS = re.compile(
    r"\b(lunch|dinner|breakfast|pizza|recipe|coffee|football|cricket|movie|netflix|"
    r"birthday|holiday\s+plan|shopping|joke|meme|weather\s+is\s+nice|how\s+are\s+you)\b",
    re.IGNORECASE,
)


class AIGateway:
    def __init__(self):
        self.generate_url = f"{OLLAMA_HOST}/api/generate"
        self.embeddings_url = f"{OLLAMA_HOST}/api/embeddings"
        self.whisper_model = None
        self.last_chat_model = None
        self._gemini_client = None
        self._gemini_tts_client = None

    # ------------------------------------------------------------------
    # Safety rails
    # ------------------------------------------------------------------
    def _heuristic_is_near_miss_text(self, text: str) -> bool:
        cleaned = (text or "").strip()
        if not cleaned:
            return False
        if _OFF_TOPIC_HINTS.search(cleaned) and not _NEAR_MISS_SAFETY_HINTS.search(cleaned):
            return False
        if _NEAR_MISS_SAFETY_HINTS.search(cleaned):
            return True
        if len(cleaned) < 12:
            return False
        return True

    async def _text_looks_like_near_miss(self, cleaned: str) -> tuple:
        """Returns (is_near_miss, user_message_if_false)."""
        prompt = (
            "You are a maritime safety triage assistant on a merchant ship.\n"
            "Decide if the crew input describes a near-miss, hazard, unsafe act, unsafe condition, "
            "equipment failure, or other safety incident worth reporting in Beacon.\n"
            "Reject casual chat, meals, entertainment, HR/pay issues, or unrelated topics.\n"
            'Return ONLY JSON: {"is_near_miss": boolean, "user_message": "one short sentence if false"}.\n\n'
            f"Crew input:\n{cleaned[:2000]}"
        )
        raw, _ = await self._generate(
            prompt,
            temperature=0.1,
            json_mode=True,
            ollama_model=OLLAMA_STRUCTURE_MODEL,
        )
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    if parsed.get("is_near_miss") is True:
                        return True, ""
                    if parsed.get("is_near_miss") is False:
                        msg = str(parsed.get("user_message") or "").strip() or NOT_NEAR_MISS_MESSAGE
                        return False, msg
            except json.JSONDecodeError:
                pass
        if self._heuristic_is_near_miss_text(cleaned):
            return True, ""
        return False, NOT_NEAR_MISS_MESSAGE

    async def validate_near_miss_report(
        self,
        text: str,
        photo_bytes_list: Optional[List[bytes]] = None,
    ) -> None:
        """
        Rejects reports that are clearly not maritime near-miss / hazard submissions.
        When both voice/text and photos are present, accept if either channel is a near-miss.
        """
        cleaned = (text or "").strip()
        photos = [b for b in (photo_bytes_list or []) if b]

        text_ok = False
        text_reason = ""
        if cleaned:
            text_ok, text_reason = await self._text_looks_like_near_miss(cleaned)

        photo_ok = False
        photo_reason = ""
        if photos:
            photo_ok, photo_reason = await self._classify_near_miss_photos(photos, cleaned)

        if cleaned and photos:
            if text_ok or photo_ok:
                return
            raise NotNearMissException(text_reason or photo_reason or NOT_NEAR_MISS_MESSAGE)

        if photos:
            if photo_ok:
                return
            raise NotNearMissException(photo_reason or NOT_NEAR_MISS_MESSAGE)

        if not cleaned:
            raise NotNearMissException(
                "Add a short description, voice note, or photo showing the hazard or near-miss."
            )
        if text_ok:
            return
        raise NotNearMissException(text_reason or NOT_NEAR_MISS_MESSAGE)

    async def _classify_near_miss_photos(
        self,
        photo_bytes_list: List[bytes],
        text_hint: str = "",
    ) -> tuple:
        prompt = (
            "You are a maritime safety assistant reviewing photos from a merchant ship.\n"
            "Decide if the image(s) show a safety hazard, near-miss situation, unsafe condition, "
            "or equipment/defect that should be reported.\n"
            "Reject selfies, food, recreational scenes, documents unrelated to safety, or generic scenery "
            "with no hazard visible.\n"
            'Return ONLY JSON: {"is_near_miss": boolean, "user_message": "one short sentence if false"}.\n'
        )
        if text_hint.strip():
            prompt += f"\nCrew note: {text_hint.strip()[:500]}\n"
        raw, _ = await self._generate(
            prompt,
            temperature=0.1,
            json_mode=True,
            images=photo_bytes_list[:3],
            ollama_model=OLLAMA_VISION_MODEL,
            backend_chain=self._vision_backend_chain(),
            gemini_model=GEMINI_VISION_MODEL,
        )
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    is_nm = bool(parsed.get("is_near_miss"))
                    msg = str(parsed.get("user_message") or "").strip()
                    return is_nm, msg
            except json.JSONDecodeError:
                pass
        if text_hint.strip() and self._heuristic_is_near_miss_text(text_hint):
            return True, ""
        return False, NOT_NEAR_MISS_MESSAGE

    def check_safety_rails(self, text: str) -> bool:
        """
        Runs pre- and post-inference safety rails.
        Returns True if safety rail triggered (distress / self-harm detected).
        """
        if not text:
            return False
        for pattern in DISTRESS_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return True
        return False

    def load_prompt_template(self, task: str, version: str = "v1") -> str:
        """Loads versioned prompt template from prompts/<task>/v<n>.md"""
        p = PROMPTS_DIR / task / f"{version}.md"
        if p.exists():
            return p.read_text(encoding="utf-8")
        return ""

    # ------------------------------------------------------------------
    # Voice transcription (Gemini when plane is gemini/vertex; Whisper otherwise)
    # ------------------------------------------------------------------
    def _load_whisper(self):
        from faster_whisper import WhisperModel

        try:
            return WhisperModel(
                WHISPER_MODEL_SIZE,
                device=WHISPER_DEVICE,
                compute_type=WHISPER_COMPUTE_TYPE,
            )
        except Exception as e:
            logger.warning(
                "Whisper %s on %s/%s failed (%s); falling back to small/cpu/int8",
                WHISPER_MODEL_SIZE, WHISPER_DEVICE, WHISPER_COMPUTE_TYPE, e,
            )
            return WhisperModel("small", device="cpu", compute_type="int8")

    def _prefer_gemini_transcription(self) -> bool:
        if not self._cloud_configured():
            return False
        if EDGE_AI_BACKEND in ("gemini", "vertex"):
            return True
        if EDGE_AI_BACKEND == "auto":
            return True
        return False

    async def _transcribe_with_gemini(self, audio_bytes: bytes, filename: str) -> str:
        prompt = (
            "Transcribe this shipboard crew voice note exactly. "
            "Return only the spoken words as plain text in the original language. "
            "Do not translate, summarize, label speakers, or add commentary."
        )
        raw, model_label = await self._generate(
            prompt,
            temperature=0.1,
            json_mode=False,
            audio=audio_bytes,
            audio_mime=_audio_mime(filename, audio_bytes),
            backend_chain=["cloud"],
            gemini_model=GEMINI_MODEL,
        )
        text = (raw or "").strip().strip('"').strip()
        if text:
            logger.info("Voice note transcribed by %s (%s bytes audio)", model_label, len(audio_bytes))
        return text

    async def _transcribe_with_whisper(self, audio_bytes: bytes, filename: str) -> str:
        try:
            if self.whisper_model is None:
                self.whisper_model = self._load_whisper()

            # Unique temp file per call: a fixed /tmp/{filename} let two crew uploading
            # "turn.webm" at once overwrite or delete each other's audio.
            fd, tmp_name = tempfile.mkstemp(suffix=Path(filename).suffix or ".webm")
            os.close(fd)
            temp_path = Path(tmp_name)
            temp_path.write_bytes(audio_bytes)
            try:
                segments, _info = self.whisper_model.transcribe(str(temp_path), beam_size=5)
                return " ".join([seg.text for seg in segments]).strip()
            finally:
                if temp_path.exists():
                    temp_path.unlink()
        except Exception as e:
            logger.error("Whisper transcription failed: %s", e)
            return ""

    async def transcribe_audio(self, audio_bytes: bytes, filename: str = "audio.wav") -> str:
        """
        Returns the transcript, or "" when nothing could be transcribed. Never a stand-in sentence.
        On gemini/vertex planes uses Gemini multimodal audio first; Whisper is the fallback.
        """
        if not audio_bytes:
            return ""

        if self._prefer_gemini_transcription():
            try:
                text = await self._transcribe_with_gemini(audio_bytes, filename)
                if text:
                    return text
                logger.warning("Gemini transcription returned empty; trying Whisper fallback")
            except Exception as e:
                logger.warning("Gemini transcription failed (%s); trying Whisper fallback", e)

        return await self._transcribe_with_whisper(audio_bytes, filename)

    # ------------------------------------------------------------------
    # Vision: describe hazard photos (Gemini or local Ollama vision model)
    # ------------------------------------------------------------------
    async def describe_hazard_photos(self, photo_bytes_list: List[bytes]) -> Optional[str]:
        """
        Describes hazard photos when the draft has no text and no audio.
        Uses GEMINI_VISION_MODEL when the vision backend is gemini/vertex (or inherit
        with EDGE_AI_BACKEND=gemini/vertex), else OLLAMA_VISION_MODEL locally.
        Returns None if no vision backend is available.
        """
        if not photo_bytes_list:
            return None

        prompt = (
            "You are a shipboard maritime safety assistant. Describe the hazard or unsafe "
            "condition visible in the attached photo(s) from an ocean-going commercial vessel, "
            "in 2-3 factual sentences. Mention equipment, location cues, and the hazard type. "
            "Do not mention any people's names or faces."
        )
        raw, model_label = await self._generate(
            prompt,
            temperature=0.2,
            json_mode=False,
            images=photo_bytes_list[:3],
            ollama_model=OLLAMA_VISION_MODEL,
            backend_chain=self._vision_backend_chain(),
            gemini_model=GEMINI_VISION_MODEL,
        )
        if raw:
            logger.info("Photo description produced by %s", model_label)
            return raw.strip()
        logger.warning("Vision model unavailable for photo description")
        return None

    # ------------------------------------------------------------------
    # Near-miss structuring (gemma3n:e4b)
    # ------------------------------------------------------------------
    async def structure_near_miss_report(
        self,
        draft_id: str,
        input_text: str,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        if self.check_safety_rails(input_text):
            raise SafetyRailTriggeredException()

        prompt_template = self.load_prompt_template("structure_report", "v1")
        full_prompt = f"{prompt_template}\n\nSeafarer Input:\n{input_text}"

        parsed_fields = None
        model_clarifying_question: Optional[str] = None
        model_confidence: Optional[float] = None

        raw_res, model_label = await self._generate(
            full_prompt,
            temperature=0.2,
            json_mode=True,
            ollama_model=OLLAMA_STRUCTURE_MODEL,
        )
        if raw_res:
            parsed_fields, model_clarifying_question, model_confidence, error = self._parse_structure_json(raw_res)
            if not parsed_fields and error:
                retry_prompt = (
                    f"{full_prompt}\n\nYour previous response failed validation with error:\n{error}\n"
                    "Return ONLY valid JSON matching the exact schema required."
                )
                retry_res, retry_label = await self._generate(
                    retry_prompt,
                    temperature=0.1,
                    json_mode=True,
                    ollama_model=OLLAMA_STRUCTURE_MODEL,
                )
                if retry_res:
                    parsed_fields, model_clarifying_question, model_confidence, _ = self._parse_structure_json(retry_res)
                    if parsed_fields:
                        model_label = retry_label

        if not parsed_fields:
            logger.info("Falling back to keyword heuristics for draft %s", draft_id)
            parsed_fields = self._generate_fallback_fields(input_text)
            model_label = "keyword-fallback"

        if self.check_safety_rails(f"{parsed_fields.title_en} {parsed_fields.description_en}"):
            raise SafetyRailTriggeredException()

        location = (parsed_fields.location_on_board or "").strip()
        location_known = bool(location) and location.lower() not in (
            "unknown", "n/a", "na", "tbd", "deck / machinery space",
        )
        if location_known:
            clarifying = model_clarifying_question if model_clarifying_question else None
        else:
            clarifying = model_clarifying_question or DEFAULT_CLARIFYING_QUESTION

        return {
            "draft_id": draft_id,
            "original_language": self.detect_language(input_text),
            "transcript_original": input_text,
            "fields": parsed_fields.model_dump(),
            "clarifying_question": clarifying,
            "confidence": model_confidence if model_confidence is not None else 0.94,
            "duplicate_info": None,
            "model": model_label,
        }

    @staticmethod
    def detect_language(text: str) -> str:
        """Lightweight script heuristic for original_language (FE expects e.g. en/hi)."""
        if not text:
            return "en"
        # Devanagari
        if re.search(r"[\u0900-\u097F]", text):
            return "hi"
        # Cyrillic (Ukrainian/Russian crew)
        if re.search(r"[\u0400-\u04FF]", text):
            return "uk"
        # Arabic / Urdu
        if re.search(r"[\u0600-\u06FF]", text):
            return "ar"
        # Tagalog/Latin-heavy default
        return "en"

    @staticmethod
    def _parse_structure_json(raw: str):
        """
        Parses model JSON into (TicketFields, clarifying_question, confidence, error).
        clarifying_question / confidence come from the model when present and sane.
        """
        clarifying_question: Optional[str] = None
        confidence: Optional[float] = None
        try:
            parsed_json = json.loads(raw)
            if isinstance(parsed_json, dict):
                cq = parsed_json.pop("clarifying_question", None)
                conf = parsed_json.pop("confidence", None)
                if isinstance(cq, str) and cq.strip():
                    clarifying_question = cq.strip()
                if isinstance(conf, (int, float)) and 0.0 < float(conf) <= 1.0:
                    confidence = float(conf)
            fields = TicketFields.model_validate(parsed_json)
            return fields, clarifying_question, confidence, None
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("Structure JSON validation failed: %s", e)
            return None, clarifying_question, confidence, str(e)

    # ------------------------------------------------------------------
    # Check-in chat (gemma3n:e2b)
    # ------------------------------------------------------------------
    async def generate_chat_turn(self, conversation_history: List[Dict[str, str]]) -> str:
        last_user_message = conversation_history[-1]["content"] if conversation_history else ""
        if self.check_safety_rails(last_user_message):
            raise SafetyRailTriggeredException()

        prompt_template = self.load_prompt_template("checkin_chat", "v1")
        dialogue = "\n".join([f"{m.get('role', 'user')}: {m.get('content', '')}" for m in conversation_history])
        full_prompt = f"{prompt_template}\n\nCurrent Conversation:\n{dialogue}\nassistant:"

        response, model_label = await self._generate(
            full_prompt,
            temperature=0.5,
            json_mode=False,
            ollama_model=OLLAMA_CHAT_MODEL,
        )
        if not response:
            response = (
                "Thank you for sharing that with me. It takes real resilience to manage watches and sea conditions. "
                "How are your rest hours feeling this week?"
            )
            model_label = "scripted-fallback"
        self.last_chat_model = model_label

        if self.check_safety_rails(response):
            raise SafetyRailTriggeredException()

        return response

    # ------------------------------------------------------------------
    # Master morning brief (gemma3n:e4b)
    # ------------------------------------------------------------------
    async def generate_master_brief(self, hazard_summary: str) -> Optional[Dict[str, Any]]:
        """
        Generates the Master 06:00 brief narrative from anonymized hazard data.
        Returns a dict with headline / recommended_action / fleet_context, or None if
        the model is unavailable (caller falls back to rule-based brief).
        """
        prompt_template = self.load_prompt_template("master_brief", "v1")
        full_prompt = (
            f"{prompt_template}\n\n"
            "Return ONLY JSON with keys: headline (string), recommended_action (string), "
            "fleet_context (string).\n\n"
            f"Anonymized shipboard hazard data:\n{hazard_summary}"
        )
        raw, model_label = await self._generate(
            full_prompt,
            temperature=0.2,
            json_mode=True,
            ollama_model=OLLAMA_STRUCTURE_MODEL,
        )
        if not raw:
            return None
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("headline"):
                return {
                    "headline": str(data.get("headline", "")).strip(),
                    "recommended_action": str(data.get("recommended_action", "")).strip(),
                    "fleet_context": str(data.get("fleet_context", "")).strip(),
                    "model": model_label,
                }
        except json.JSONDecodeError as e:
            logger.warning("Master brief JSON parse failed: %s", e)
        return None

    # ------------------------------------------------------------------
    # Backend selection: Gemma (Ollama) or Gemini
    # ------------------------------------------------------------------
    def _backend_chain(self) -> List[str]:
        if EDGE_AI_BACKEND == "ollama":
            return ["ollama"]
        if EDGE_AI_BACKEND in ("gemini", "vertex"):
            return ["cloud"]
        return ["ollama", "cloud"]

    def _vision_backend_chain(self) -> List[str]:
        """Backend order for multimodal photo description."""
        mode = EDGE_VISION_BACKEND
        if mode in ("", "inherit"):
            return self._backend_chain()
        if mode == "ollama":
            return ["ollama"]
        if mode in ("gemini", "vertex", "cloud"):
            return ["cloud"]
        if mode == "auto":
            return ["ollama", "cloud"]
        logger.warning("Unknown EDGE_VISION_BACKEND=%s; using inherit", mode)
        return self._backend_chain()

    def _cloud_configured(self) -> bool:
        return bool(GOOGLE_CLOUD_PROJECT or GEMINI_API_KEY)

    def _client(self):
        if self._gemini_client is None:
            from google import genai
            from google.genai import types

            http_options = types.HttpOptions(timeout=90_000)
            if GOOGLE_CLOUD_PROJECT:
                self._gemini_client = genai.Client(
                    vertexai=True,
                    project=GOOGLE_CLOUD_PROJECT,
                    location=GOOGLE_CLOUD_LOCATION,
                    http_options=http_options,
                )
            else:
                self._gemini_client = genai.Client(api_key=GEMINI_API_KEY, http_options=http_options)
        return self._gemini_client

    def _client_for_tts(self):
        """
        TTS uses the Generative Language API (speechConfig in generationConfig).
        Prefer GEMINI_API_KEY even when GOOGLE_CLOUD_PROJECT is set for other LLM calls.
        """
        if self._gemini_tts_client is not None:
            return self._gemini_tts_client
        from google import genai
        from google.genai import types

        http_options = types.HttpOptions(timeout=90_000)
        if GEMINI_API_KEY:
            self._gemini_tts_client = genai.Client(api_key=GEMINI_API_KEY, http_options=http_options)
            return self._gemini_tts_client
        if GOOGLE_CLOUD_PROJECT:
            self._gemini_tts_client = genai.Client(
                vertexai=True,
                project=GOOGLE_CLOUD_PROJECT,
                location=GOOGLE_TTS_VERTEX_LOCATION,
                http_options=http_options,
            )
            return self._gemini_tts_client
        return None

    def _cloud_label(self, model: Optional[str] = None) -> str:
        prefix = "vertex/" if GOOGLE_CLOUD_PROJECT else "gemini/"
        return prefix + (model or GEMINI_MODEL)

    async def _generate(
        self,
        prompt: str,
        temperature: float = 0.2,
        json_mode: bool = False,
        images: Optional[List[bytes]] = None,
        ollama_model: Optional[str] = None,
        backend_chain: Optional[List[str]] = None,
        gemini_model: Optional[str] = None,
        audio: Optional[bytes] = None,
        audio_mime: Optional[str] = None,
    ):
        """Returns (text, model_label). Either value is None when that backend did not answer."""
        chain = backend_chain if backend_chain is not None else self._backend_chain()
        cloud_model = gemini_model or GEMINI_MODEL
        for backend in chain:
            if backend == "ollama":
                if audio:
                    # Local Ollama path does not accept raw audio; skip to next backend.
                    continue
                images_b64 = None
                if images:
                    images_b64 = [base64.b64encode(b).decode("ascii") for b in images]
                raw = await self._call_ollama(
                    prompt,
                    model=ollama_model,
                    temperature=temperature,
                    format="json" if json_mode else "",
                    images=images_b64,
                )
                label = f"ollama/{ollama_model or OLLAMA_STRUCTURE_MODEL}"
            else:
                if not self._cloud_configured():
                    logger.warning("Gemini selected but no GEMINI_API_KEY or GOOGLE_CLOUD_PROJECT is set")
                    continue
                raw = await asyncio.to_thread(
                    self._call_gemini,
                    prompt,
                    temperature,
                    json_mode,
                    images,
                    cloud_model,
                    audio,
                    audio_mime,
                )
                label = self._cloud_label(cloud_model)
            if raw:
                return raw, label
        return None, None

    def _call_gemini(
        self,
        prompt: str,
        temperature: float,
        json_mode: bool,
        images: Optional[List[bytes]],
        model: Optional[str] = None,
        audio: Optional[bytes] = None,
        audio_mime: Optional[str] = None,
    ) -> Optional[str]:
        try:
            from google.genai import types

            client = self._client()
            parts: List[Any] = []
            for image in images or []:
                parts.append(types.Part.from_bytes(data=image, mime_type=_image_mime(image)))
            if audio:
                parts.append(
                    types.Part.from_bytes(
                        data=audio,
                        mime_type=audio_mime or "audio/webm",
                    )
                )
            parts.append(prompt)
            config_kwargs = {"temperature": temperature}
            if json_mode:
                config_kwargs["response_mime_type"] = "application/json"
            config = types.GenerateContentConfig(**config_kwargs)
            response = client.models.generate_content(
                model=model or GEMINI_MODEL,
                contents=parts,
                config=config,
            )
            text = (response.text or "").strip()
            return text or None
        except Exception as e:
            logger.warning("Gemini call failed: %s", e)
            return None

    @staticmethod
    def _pcm_sample_rate(mime_type: Optional[str]) -> int:
        if not mime_type:
            return 24000
        match = re.search(r"rate=(\d+)", mime_type, re.IGNORECASE)
        if match:
            return int(match.group(1))
        return 24000

    @staticmethod
    def _pcm_to_wav(pcm: bytes, sample_rate: int = 24000) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm)
        return buf.getvalue()

    @staticmethod
    def _concat_wav_segments(segments: List[bytes]) -> bytes:
        if not segments:
            return b""
        if len(segments) == 1:
            return segments[0]
        params = None
        frames = []
        for seg in segments:
            with wave.open(io.BytesIO(seg), "rb") as wf:
                if params is None:
                    params = wf.getparams()
                elif wf.getparams()[:3] != params[:3]:
                    raise ValueError("WAV parameter mismatch")
                frames.append(wf.readframes(wf.getnframes()))
        out = io.BytesIO()
        with wave.open(out, "wb") as wf:
            wf.setparams(params)
            for frame in frames:
                wf.writeframes(frame)
        return out.getvalue()

    @staticmethod
    def _build_tts_prompt(text: str, language_code: Optional[str] = None) -> str:
        # Gemini TTS speaks the whole prompt. Style lines such as
        # "Read the following microlearning…" were being read aloud.
        del language_code
        return (text or "").strip()

    def _wav_from_inline_audio(self, raw: bytes, mime_type: Optional[str]) -> bytes:
        mime = (mime_type or "audio/L16;rate=24000").lower()
        if mime.startswith("audio/wav") or mime.startswith("audio/x-wav"):
            return raw
        return self._pcm_to_wav(raw, self._pcm_sample_rate(mime))

    def _call_gemini_tts_rest(self, prompt: str) -> Optional[bytes]:
        """Direct v1beta generateContent (API key) — matches Gemini speech-generation docs."""
        if not GEMINI_API_KEY:
            return None
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{GOOGLE_TTS_MODEL_ID}:generateContent"
        )
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": GOOGLE_TTS_VOICE},
                    },
                },
            },
        }
        try:
            with httpx.Client(timeout=90.0) as http:
                res = http.post(url, params={"key": GEMINI_API_KEY}, json=body)
            if res.status_code != 200:
                logger.warning(
                    "Gemini TTS REST failed (%s): %s %s",
                    GOOGLE_TTS_MODEL_ID,
                    res.status_code,
                    res.text[:500],
                )
                return None
            payload = res.json()
            candidates = payload.get("candidates") or []
            if not candidates:
                return None
            parts = (candidates[0].get("content") or {}).get("parts") or []
            if not parts:
                return None
            inline = parts[0].get("inlineData") or parts[0].get("inline_data") or {}
            data_b64 = inline.get("data")
            if not data_b64:
                return None
            raw = base64.b64decode(data_b64)
            return self._wav_from_inline_audio(raw, inline.get("mimeType") or inline.get("mime_type"))
        except Exception as e:
            logger.warning("Gemini TTS REST error (%s): %s", GOOGLE_TTS_MODEL_ID, e)
            return None

    def _call_gemini_tts(self, text: str, language_code: Optional[str]) -> Optional[bytes]:
        prompt = self._build_tts_prompt(text, language_code)
        if GEMINI_API_KEY:
            wav = self._call_gemini_tts_rest(prompt)
            if wav:
                return wav
        try:
            from google.genai import types

            client = self._client_for_tts()
            if client is None:
                return None

            config = types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                            voice_name=GOOGLE_TTS_VOICE,
                        )
                    )
                ),
            )
            response = client.models.generate_content(
                model=GOOGLE_TTS_MODEL_ID,
                contents=prompt,
                config=config,
            )
            if not response.candidates:
                return None
            parts = response.candidates[0].content.parts
            if not parts:
                return None
            inline = parts[0].inline_data
            if not inline or not inline.data:
                return None
            return self._wav_from_inline_audio(bytes(inline.data), inline.mime_type)
        except Exception as e:
            logger.warning("Gemini TTS failed (%s): %s", GOOGLE_TTS_MODEL_ID, e)
            return None

    async def synthesize_speech(
        self,
        text: str,
        language_code: Optional[str] = None,
        max_chunk_chars: int = 2800,
    ) -> Optional[bytes]:
        """Returns WAV bytes via Gemini TTS, or None when cloud is unavailable."""
        cleaned = (text or "").strip()
        if not cleaned or not self._cloud_configured():
            return None

        chunks: List[str] = []
        if len(cleaned) <= max_chunk_chars:
            chunks = [cleaned]
        else:
            start = 0
            while start < len(cleaned):
                end = min(start + max_chunk_chars, len(cleaned))
                if end < len(cleaned):
                    break_at = cleaned.rfind(". ", start, end)
                    if break_at < start + 400:
                        break_at = cleaned.rfind(" ", start, end)
                    if break_at > start:
                        end = break_at + 1
                chunks.append(cleaned[start:end].strip())
                start = end

        wav_segments: List[bytes] = []
        for chunk in chunks:
            if not chunk:
                continue
            wav = await asyncio.to_thread(self._call_gemini_tts, chunk, language_code)
            if not wav:
                return None
            wav_segments.append(wav)
        if not wav_segments:
            return None
        try:
            return self._concat_wav_segments(wav_segments)
        except ValueError as e:
            logger.warning("WAV concat failed: %s", e)
            return wav_segments[0]

    async def translate_learning(
        self,
        learning: Dict[str, Any],
        target_lang: str,
    ) -> Optional[Dict[str, Any]]:
        """Translate learning card text for crew locale (Gemini/Ollama per BEACON_PLANE)."""
        cq = learning.get("check_question") or {}
        source = {
            "title": learning.get("title", ""),
            "context": learning.get("context", ""),
            "situation": learning.get("situation", ""),
            "do_points": learning.get("do_points", []),
            "dont_points": learning.get("dont_points", []),
            "check_question": {
                "q": cq.get("q", ""),
                "options": cq.get("options", []),
                "answer_index": cq.get("answer_index", 0),
            },
        }
        prompt = (
            "You translate shipboard safety microlearnings for multilingual crew.\n"
            f"Target language code: {target_lang}\n"
            "Write in the correct native script (e.g. Devanagari for hi).\n"
            "Preserve meaning; do not add names or crew identifiers.\n"
            "Keep check_question.answer_index exactly the same integer.\n"
            "Return ONLY JSON with keys: title, context, situation, do_points, dont_points, check_question.\n\n"
            f"Source JSON:\n{json.dumps(source, ensure_ascii=False)}"
        )
        raw, _ = await self._generate(prompt, temperature=0.1, json_mode=True)
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                return None
            idx = int(parsed.get("check_question", {}).get("answer_index", source["check_question"]["answer_index"]))
            parsed.setdefault("check_question", {})["answer_index"] = idx
            return parsed
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            logger.warning("Learning translation JSON invalid: %s", e)
            return None

    # ------------------------------------------------------------------
    # Ollama HTTP helpers
    # ------------------------------------------------------------------
    async def _call_ollama(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.2,
        format: str = "json",
        images: Optional[List[str]] = None,
    ) -> Optional[str]:
        payload: Dict[str, Any] = {
            "model": model or OLLAMA_STRUCTURE_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if format:
            payload["format"] = format
        if images:
            payload["images"] = images

        try:
            async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT_SECONDS) as client:
                res = await client.post(self.generate_url, json=payload)
                if res.status_code == 200:
                    data = res.json()
                    return data.get("response", "").strip()
                logger.warning("Ollama %s returned HTTP %s", payload["model"], res.status_code)
        except Exception as e:
            logger.warning("Ollama call to %s failed: %s", payload["model"], e)
        return None

    async def _embed_text(self, text: str) -> Optional[List[float]]:
        """Embeds text with embeddinggemma via Ollama /api/embeddings."""
        if not text:
            return None
        try:
            async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT_SECONDS) as client:
                res = await client.post(
                    self.embeddings_url,
                    json={"model": OLLAMA_EMBED_MODEL, "prompt": text},
                )
                if res.status_code == 200:
                    emb = res.json().get("embedding")
                    if isinstance(emb, list) and emb:
                        return emb
                logger.warning("Ollama embeddings returned HTTP %s", res.status_code)
        except Exception as e:
            logger.warning("Ollama embeddings call failed: %s", e)
        return None

    @staticmethod
    def _cosine(a: List[float], b: List[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        if na == 0 or nb == 0:
            return 0.0
        return dot / (na * nb)

    # ------------------------------------------------------------------
    # Fallback heuristics
    # ------------------------------------------------------------------
    def _generate_fallback_fields(self, input_text: str) -> TicketFields:
        lower = input_text.lower()
        hazard = HazardType.OTHER.value
        ism = IsmCategory.UNSAFE_CONDITION.value
        location = "Deck / Machinery Space"
        sev = 3

        def mentions(*words: str) -> bool:
            return any(re.search(rf"\b{re.escape(word)}\b", lower) for word in words)

        if mentions("fire", "smoke", "ignition"):
            hazard = HazardType.FIRE.value
            ism = IsmCategory.EQUIPMENT_FAILURE.value
            location = "Engine Room Platform"
            sev = 4
        elif mentions("mooring", "winch", "rope", "snap", "snapped"):
            hazard = HazardType.MOORING.value
            ism = IsmCategory.UNSAFE_ACT.value
            location = "Poop Deck / Forecastle"
            sev = 4
        elif mentions("crane", "lifting", "hoist"):
            hazard = HazardType.CRANE_LIFTING.value
            ism = IsmCategory.PROCEDURE_GAP.value
            location = "Main Deck Crane Station"
            sev = 4
        elif mentions("electric", "wiring", "cable", "shock"):
            hazard = HazardType.ELECTRICAL.value
            ism = IsmCategory.UNSAFE_CONDITION.value
            location = "Accommodation / Machinery Space"
            sev = 3
        elif mentions("chemical", "corrosive", "toxic"):
            hazard = HazardType.CHEMICAL.value
            ism = IsmCategory.PROCEDURE_GAP.value
            location = "Chemical Store / Deck"
            sev = 4
        elif mentions("fuel", "oil", "pipe", "engine", "leak", "hydraulic"):
            hazard = HazardType.MACHINERY.value
            ism = IsmCategory.EQUIPMENT_FAILURE.value
            location = "Engine Room Platform"
            sev = 4
        elif mentions("slip", "slipped", "trip", "tripped", "fall", "fell", "wet", "slippery"):
            hazard = HazardType.SLIP_TRIP_FALL.value
            ism = IsmCategory.UNSAFE_CONDITION.value
            location = "Main Deck Walkway"
            sev = 2
        elif mentions("gas", "oxygen", "tank", "enclosed", "confined"):
            hazard = HazardType.ENCLOSED_SPACE.value
            ism = IsmCategory.PROCEDURE_GAP.value
            location = "Ballast Tank / Cofferdam"
            sev = 5

        title = input_text[:60] + ("..." if len(input_text) > 60 else "")
        return TicketFields(
            title_en=title.capitalize(),
            description_en=input_text,
            location_on_board=location,
            hazard_type=hazard,
            ism_category=ism,
            severity=sev,
            immediate_action="Area inspected and warning notices positioned immediately.",
        )

    # ------------------------------------------------------------------
    # Duplicate detection: embeddinggemma cosine, Jaccard fallback
    # ------------------------------------------------------------------
    async def check_duplicate_tickets(
        self,
        db: Session,
        new_title: str,
        new_desc: str,
        threshold: float = 0.85,
        days_window: int = 7,
    ) -> Optional[Dict[str, Any]]:
        since_time = datetime.now(timezone.utc) - timedelta(days=days_window)
        recent_tickets = db.query(TicketModel).filter(TicketModel.created_at >= since_time).all()
        if not recent_tickets:
            return None

        new_text = f"{new_title} {new_desc}".strip()

        # Gemini has no embeddinggemma equivalent here. Keyword overlap covers that path.
        if EDGE_AI_BACKEND in ("gemini", "vertex"):
            return self._check_duplicate_jaccard(recent_tickets, new_text, threshold)

        # Preferred path: embeddinggemma cosine similarity
        new_emb = await self._embed_text(new_text)
        if new_emb:
            best_match = None
            highest_sim = 0.0
            any_embedded = False
            for t in recent_tickets:
                t_emb = await self._embed_text(f"{t.title} {t.description}")
                if not t_emb:
                    continue
                any_embedded = True
                sim = self._cosine(new_emb, t_emb)
                if sim > highest_sim:
                    highest_sim = sim
                    best_match = t
            if any_embedded:
                if highest_sim >= threshold and best_match:
                    return {
                        "is_duplicate": True,
                        "similarity": round(highest_sim, 3),
                        "matched_ticket_id": best_match.id,
                        "matched_title": best_match.title,
                        "method": "embeddinggemma",
                    }
                return None

        # Fallback path: token overlap (offline / embeddings unavailable)
        return self._check_duplicate_jaccard(recent_tickets, new_text, threshold)

    def _check_duplicate_jaccard(
        self,
        recent_tickets: List[TicketModel],
        new_text: str,
        threshold: float,
    ) -> Optional[Dict[str, Any]]:
        target_tokens = set(re.findall(r"\w+", new_text.lower()))
        if not target_tokens:
            return None

        best_match = None
        highest_sim = 0.0
        for t in recent_tickets:
            comp_tokens = set(re.findall(r"\w+", f"{t.title} {t.description}".lower()))
            if not comp_tokens:
                continue
            intersection = len(target_tokens & comp_tokens)
            denom = math.sqrt(len(target_tokens)) * math.sqrt(len(comp_tokens))
            sim = intersection / denom if denom > 0 else 0.0
            if sim > highest_sim:
                highest_sim = sim
                best_match = t

        if highest_sim >= threshold and best_match:
            return {
                "is_duplicate": True,
                "similarity": round(highest_sim, 3),
                "matched_ticket_id": best_match.id,
                "matched_title": best_match.title,
                "method": "token_overlap",
            }
        return None


def _image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"GIF8"):
        return "image/gif"
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return "image/webp"
    return "image/jpeg"


def _audio_mime(filename: str, data: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    by_ext = {
        ".webm": "audio/webm",
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".aac": "audio/aac",
    }
    if ext in by_ext:
        return by_ext[ext]
    if data.startswith(b"RIFF") and b"WAVE" in data[:16]:
        return "audio/wav"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data.startswith(b"ID3") or data[:2] == b"\xff\xfb":
        return "audio/mpeg"
    return "audio/webm"


ai_gateway = AIGateway()

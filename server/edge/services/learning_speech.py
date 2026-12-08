"""Build narration text + cached Gemini TTS for learnings."""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Tuple

from config import GOOGLE_TTS_MODEL_ID
from services.ai_gateway import ai_gateway

_TTS_CACHE: Dict[str, bytes] = {}
_TTS_CACHE_MAX = 48


def build_learning_narration(learning: Dict[str, Any], mode: str = "full") -> str:
    lines: List[str] = []
    title = (learning.get("title") or "").strip()
    context = (learning.get("context") or "").strip()
    if title:
        lines.append(title)
    if context:
        lines.append(context)
    if mode == "summary":
        return "\n".join(lines)

    situation = (learning.get("situation") or "").strip()
    if situation:
        lines.append(situation)
    for point in learning.get("do_points") or []:
        p = str(point).strip()
        if p:
            lines.append(p)
    for point in learning.get("dont_points") or []:
        p = str(point).strip()
        if p:
            lines.append(p)
    q = (learning.get("check_question") or {}).get("q")
    if isinstance(q, str) and q.strip():
        lines.append(q.strip())
    return "\n".join(lines)


def _cache_key(learning_id: str, lang: str, mode: str, text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"{learning_id}:{lang}:{mode}:{digest}"


async def synthesize_learning_wav(
    learning_id: str,
    learning: Dict[str, Any],
    lang: str,
    mode: str = "full",
) -> Tuple[Optional[bytes], str]:
    """
    Returns (wav_bytes, model_label). wav_bytes is None if TTS unavailable.
    """
    text = build_learning_narration(learning, mode=mode)
    if not text.strip():
        return None, ""

    key = _cache_key(learning_id, lang, mode, text)
    if key in _TTS_CACHE:
        return _TTS_CACHE[key], f"gemini/{GOOGLE_TTS_MODEL_ID}"

    wav = await ai_gateway.synthesize_speech(text, language_code=lang)
    if not wav:
        return None, ""
    if len(_TTS_CACHE) >= _TTS_CACHE_MAX:
        _TTS_CACHE.pop(next(iter(_TTS_CACHE)))
    _TTS_CACHE[key] = wav
    return wav, f"gemini/{GOOGLE_TTS_MODEL_ID}"
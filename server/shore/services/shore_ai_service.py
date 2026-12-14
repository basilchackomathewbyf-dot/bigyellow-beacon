"""
Shore AI Service (provider-aware copilot intelligence)

Backend resolution (SHORE_AI_BACKEND):
- "auto"   -> local Ollama first; Vertex/Gemini cloud if configured; deterministic fallback last
- "ollama" -> local Ollama only (gemma3n:e4b on the VM); deterministic fallback
- "vertex" -> Vertex AI Gemini only (GOOGLE_CLOUD_PROJECT + ADC); deterministic fallback on ticket analysis only
- "gemini" -> Google AI Studio API key only; no Ollama fallback when this backend is selected

Rules:
- NEVER send reporter_ref or crew identifiers in prompts.
- Label all AI output with the model name and timestamp.
- Nothing is auto-applied to official fields (human-in-the-loop).
"""

import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

import httpx
from pydantic import BaseModel, Field, ValidationError

from config import (
    SHORE_AI_BACKEND,
    OLLAMA_HOST,
    OLLAMA_STRUCTURE_MODEL,
    OLLAMA_EMBED_MODEL,
    OLLAMA_TIMEOUT_SECONDS,
    GEMINI_MODEL,
)

logger = logging.getLogger("shore.ai_service")


class TicketAnalysisSchema(BaseModel):
    withhold: bool = Field(False, description="True when the text must not be analysed")
    summary: str = Field(..., description="Executive summary of the near-miss incident")
    root_cause_analysis: str = Field(..., description="Likely organizational, environmental, or human factors")
    ism_mlc_relevance: str = Field(..., description="Relevant ISM Code or MLC 2006 compliance considerations")
    fleet_risk_level: str = Field(..., description="LOW, MEDIUM, HIGH, or CRITICAL fleet-wide risk")
    recommended_shore_actions: list[str] = Field(..., description="Recommended actions for shore safety superintendent")
    suggested_daily_anchor: Optional[str] = Field(None, description="Suggested micro-learning theme for Daily Anchor")


class LearningCheckQuestionSchema(BaseModel):
    q: str
    options: list[str] = Field(min_length=3, max_length=4)
    answer_index: int = Field(ge=0)


class LearningCheckQuizSchema(BaseModel):
    questions: list[LearningCheckQuestionSchema] = Field(min_length=3, max_length=3)


class LearningRelevanceSchema(BaseModel):
    relevant: bool
    reason: str = Field(..., description="Short explanation for shore reviewers")


class LearningDraftSchema(BaseModel):
    title: str = Field(..., description="Concise learning campaign title specific to this near-miss")
    summary: str = Field(..., description="One short headline for the lesson")
    context_points: list[str] = Field(
        ...,
        description="2–3 bullet points: why it matters / fleet risk (no paragraphs)",
        min_length=2,
        max_length=4,
    )
    situation_points: list[str] = Field(
        ...,
        description="2–4 bullet points: what happened pattern, hazard cues, what to watch for",
        min_length=2,
        max_length=5,
    )
    do_points: list[str] = Field(
        ...,
        description="Exactly 3 Do actions for THIS near-miss",
        min_length=3,
        max_length=3,
    )
    dont_points: list[str] = Field(
        ...,
        description="Exactly 3 Don't actions for THIS near-miss",
        min_length=3,
        max_length=3,
    )
    tag_tool: str = Field(..., description="Equipment or system involved")
    tag_area: str = Field(..., description="On-board location or zone")
    tag_situation: str = Field(..., description="Operational situation")
    check_questions: list[LearningCheckQuestionSchema] = Field(
        ...,
        description="Exactly 3 comprehension questions about THIS lesson",
        min_length=3,
        max_length=3,
    )


class LearningDraftUnavailableError(RuntimeError):
    """Raised when no AI backend can draft a microlearning (never invent canned copy)."""

    def __init__(self, message: str, *, cause: Optional[str] = None):
        self.cause = cause
        super().__init__(message)


class AnchorWeekSchema(BaseModel):
    cards: list[Dict[str, str]] = Field(..., description="7 cards, each with 'topic' and 'prompt'")


# ---------------------------------------------------------------------------
# Low-level backends
# ---------------------------------------------------------------------------

def _ollama_generate_json(prompt: str, temperature: float = 0.2) -> Optional[str]:
    """Calls local Ollama /api/generate with format=json. Returns raw JSON text or None."""
    try:
        with httpx.Client(timeout=OLLAMA_TIMEOUT_SECONDS) as client:
            res = client.post(
                f"{OLLAMA_HOST}/api/generate",
                json={
                    "model": OLLAMA_STRUCTURE_MODEL,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": temperature},
                },
            )
            if res.status_code == 200:
                return res.json().get("response", "").strip() or None
            logger.warning("Ollama %s returned HTTP %s", OLLAMA_STRUCTURE_MODEL, res.status_code)
    except Exception as e:
        logger.warning("Ollama call failed: %s", e)
    return None


def embed_text(text: str) -> Optional[List[float]]:
    """Embeds text with embeddinggemma via local Ollama. Returns vector or None."""
    if not text:
        return None
    try:
        with httpx.Client(timeout=OLLAMA_TIMEOUT_SECONDS) as client:
            res = client.post(
                f"{OLLAMA_HOST}/api/embeddings",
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


def _gemini_client():
    """Vertex ADC, or a Settings API key when one is saved."""
    from services.gemini_client_factory import create_genai_client

    return create_genai_client(timeout_ms=90_000)


_LAST_CLOUD_ERROR: Optional[str] = None


def _gemini_generate_json(prompt: str, schema, temperature: float = 0.2) -> Optional[str]:
    """Calls Gemini (Vertex or AI Studio) with a JSON response schema. Returns raw JSON text or None."""
    global _LAST_CLOUD_ERROR
    try:
        from google.genai import types

        client = _gemini_client()
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=temperature,
            ),
        )
        text = response.text
        if not (text and str(text).strip()):
            finish = None
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                finish = getattr(candidates[0], "finish_reason", None)
            _LAST_CLOUD_ERROR = f"Gemini returned no text ({finish or 'empty'})"
            logger.error("Gemini/Vertex call failed: %s", _LAST_CLOUD_ERROR)
            return None
        _LAST_CLOUD_ERROR = None
        return text
    except Exception as e:
        _LAST_CLOUD_ERROR = str(e)
        logger.error("Gemini/Vertex call failed: %s", e)
        return None


def _cloud_configured() -> bool:
    from services.gemini_client_factory import gemini_configured

    return gemini_configured()


def _backend_chain() -> List[str]:
    """Ordered AI backends for structured JSON generation."""
    if SHORE_AI_BACKEND == "ollama":
        return ["ollama"]
    if SHORE_AI_BACKEND in ("vertex", "gemini"):
        return ["cloud"]
    return ["ollama", "cloud"]


def _generate_structured(
    prompt: str,
    schema,
    temperature: float = 0.2,
):
    """
    Runs the prompt through the configured backend chain.
    Returns (validated_schema_instance, model_label, last_error) — last two may be None.
    """
    last_error: Optional[str] = None
    for backend in _backend_chain():
        if backend == "ollama":
            raw = _ollama_generate_json(prompt, temperature=temperature)
            model_label = f"ollama/{OLLAMA_STRUCTURE_MODEL}"
            if not raw:
                last_error = last_error or f"Ollama ({OLLAMA_STRUCTURE_MODEL}) unavailable"
        else:
            if not _cloud_configured():
                last_error = last_error or "Gemini/Vertex not configured"
                continue
            raw = _gemini_generate_json(prompt, schema, temperature=temperature)
            from services.gemini_client_factory import model_prefix

            model_label = model_prefix() + GEMINI_MODEL
            if not raw:
                last_error = _LAST_CLOUD_ERROR or last_error or "Gemini/Vertex call failed"
        if not raw:
            continue
        try:
            parsed = schema.model_validate(json.loads(raw))
            return parsed, model_label, None
        except (json.JSONDecodeError, ValidationError) as e:
            last_error = f"{model_label} invalid JSON: {e}"
            logger.warning("%s returned invalid JSON for %s: %s", model_label, schema.__name__, e)
            continue

    return None, None, last_error


# ---------------------------------------------------------------------------
# Ticket analysis
# ---------------------------------------------------------------------------

def generate_ticket_analysis(ticket_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Runs the shore copilot on an anonymized near-miss report.
    Strips reporter_ref, vessel_id, crew IDs, and any identifying metadata before sending.
    """
    schema_hint = json.dumps(
        {
            "summary": "string",
            "root_cause_analysis": "string",
            "ism_mlc_relevance": "string",
            "fleet_risk_level": "LOW | MEDIUM | HIGH | CRITICAL",
            "recommended_shore_actions": ["string"],
            "suggested_daily_anchor": "string",
        }
    )
    from services.content_screen import PROMPT_RULE, screen_report

    screened = screen_report("\n".join(
        str(ticket_dict.get(key) or "")
        for key in ("title", "description", "immediate_action", "hazard_type", "location_on_board")
    ))
    if screened.blocked:
        return {
            "withheld": True,
            "category": screened.category,
            "model": None,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "auto_applied": False,
            "analysis": {},
        }

    sanitized_prompt = f"""
You are the BigYellow Beacon Shore Safety Copilot analyzing an incoming shipboard near-miss incident.
{PROMPT_RULE}
If you must withhold, set withhold to true and leave the other fields empty.

Incident Title: {ticket_dict.get('title', 'N/A')}
Hazard Type: {ticket_dict.get('hazard_type', 'N/A')}
ISM Category: {ticket_dict.get('ism_category', 'N/A')}
Location on Board: {ticket_dict.get('location_on_board', 'N/A')}
Severity Rating (1-5): {ticket_dict.get('severity', 'N/A')}
Incident Description: {ticket_dict.get('description', 'N/A')}
Immediate Action Taken on Board: {ticket_dict.get('immediate_action', 'N/A')}

Analyze this incident under IMO / ISM Code standards and MLC 2006 guidelines. Provide structured root-cause assessment and actionable fleet safety superintendent recommendations.

Return ONLY valid JSON matching this schema exactly:
{schema_hint}
"""

    now_iso = datetime.now(timezone.utc).isoformat()
    parsed, model_label, _err = _generate_structured(sanitized_prompt, TicketAnalysisSchema, temperature=0.2)
    if parsed and parsed.withhold:
        return {
            "withheld": True,
            "category": "not_safety",
            "model": model_label,
            "generated_at": now_iso,
            "auto_applied": False,
            "analysis": {},
        }
    if parsed:
        return {
            "model": model_label,
            "generated_at": now_iso,
            "auto_applied": False,
            "analysis": parsed.model_dump(),
        }

    logger.info("All AI backends unavailable for ticket analysis; using deterministic fallback")
    return _fallback_ticket_analysis(ticket_dict, now_iso)


def _fallback_ticket_analysis(ticket_dict: Dict[str, Any], now_iso: str) -> Dict[str, Any]:
    """High-fidelity deterministic copilot analysis fallback."""
    sev = int(ticket_dict.get("severity") or 3)
    hazard = ticket_dict.get("hazard_type", "General Maritime Hazard")
    ism = ticket_dict.get("ism_category", "ISM 6 - Resources and Personnel")

    risk_level = "CRITICAL" if sev >= 5 else "HIGH" if sev >= 4 else "MEDIUM" if sev >= 3 else "LOW"

    analysis_result = {
        "summary": f"Near-miss involving {hazard} in {ticket_dict.get('location_on_board', 'shipboard space')} with severity {sev}/5.",
        "root_cause_analysis": f"Potential procedural drift, environmental hazards, or equipment fatigue identified under {ism}. Immediate action mitigated immediate escalation, but systemic review is warranted.",
        "ism_mlc_relevance": "Cross-referenced with ISM Code Section 9 (Reports and analysis of non-conformities, accidents, and hazardous occurrences) and MLC 2006 Regulation 4.3 (Health and safety protection and accident prevention).",
        "fleet_risk_level": risk_level,
        "recommended_shore_actions": [
            f"Review planned maintenance schedule for equipment in {ticket_dict.get('location_on_board', 'compartment')}.",
            "Issue technical safety bulletin across sister vessels in the fleet.",
            "Verify onboard toolbox talk compliance prior to similar operations.",
        ],
        "suggested_daily_anchor": f"Operational Vigilance: Addressing precursor warnings in {hazard}.",
    }

    return {
        "model": "deterministic-fallback",
        "generated_at": now_iso,
        "auto_applied": False,
        "analysis": analysis_result,
    }


# ---------------------------------------------------------------------------
# Learning draft
# ---------------------------------------------------------------------------

def generate_learning_draft(
    topic: Optional[str],
    incident_context: str,
    key_safety_action: str,
    industry_news: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Drafts a concise 1-page maritime micro-learning from the near-miss only.
    Never sends reporter_ref or personal crew identifiers.
    Never returns canned/hardcoded lesson copy — raises LearningDraftUnavailableError if AI fails.
    """
    schema_hint = json.dumps(
        {
            "title": "string",
            "summary": "string",
            "context_points": ["string", "string"],
            "situation_points": ["string", "string", "string"],
            "do_points": ["string", "string", "string"],
            "dont_points": ["string", "string", "string"],
            "tag_tool": "string",
            "tag_area": "string",
            "tag_situation": "string",
            "check_questions": [
                {"q": "string", "options": ["a", "b", "c"], "answer_index": 1},
                {"q": "string", "options": ["a", "b", "c"], "answer_index": 0},
                {"q": "string", "options": ["a", "b", "c"], "answer_index": 2},
            ],
        }
    )
    news_block = ""
    if industry_news:
        lines = []
        for n in industry_news[:2]:
            src = n.get("source_name") or "Maritime news"
            headline = n.get("title") or ""
            summary = (n.get("summary") or "")[:180]
            lines.append(f"- [{src}] {headline}: {summary}")
        if lines:
            news_block = f"""
Ship-relevant industry headlines (shown separately to crew — do not copy verbatim into bullets):
{chr(10).join(lines)}
"""

    from services.content_screen import PROMPT_RULE, screen_or_raise

    screen_or_raise("\n".join(part for part in (topic or "", incident_context, key_safety_action) if part))

    prompt = f"""
You are the BigYellow Beacon fleet safety campaign writer. Create a brand-new microlearning
lesson for merchant-ship crew from THIS near-miss only. Write every field from scratch.
{PROMPT_RULE}

NEAR-MISS FACTS (anonymized — use these; do not invent a different incident):
{incident_context}

Hazard / topic hint: {topic or "derive from the facts"}
Immediate action already taken (if any): {key_safety_action or "none recorded"}
{news_block}

Write crew-facing lesson content (not a restatement of form fields):
- title: short, action-oriented, specific to what nearly went wrong (never a bare hazard code like "mooring").
- summary: one headline ≤120 characters.
- context_points: 2–3 bullets — why this matters / fleet risk. Plain sentences. Do NOT start with "Hazard:" or "Location:".
- situation_points: 2–4 bullets — what happened / cues to watch. Paraphrase the near-miss; do not paste the raw facts block.
- do_points: exactly 3 imperative safe actions for THIS hazard.
- dont_points: exactly 3 unsafe choices to avoid for THIS hazard.
- tag_tool / tag_area / tag_situation: short labels from the facts (equipment, place, situation).
- check_questions: exactly 3 multiple-choice questions about THIS lesson; each has 3 options and answer_index 0–2.
- Never include crew names, ranks, vessel names, or personal identifiers.
- Never reuse hydraulic-leak, crane, or other unrelated boilerplate.

Return ONLY valid JSON matching this schema exactly:
{schema_hint}
"""

    now_iso = datetime.now(timezone.utc).isoformat()
    parsed, model_label, last_error = _generate_structured(
        prompt,
        LearningDraftSchema,
        temperature=0.35,
    )
    if not parsed:
        detail = last_error or "No AI backend returned a valid learning draft"
        raise LearningDraftUnavailableError(
            "Could not draft microlearning with AI. "
            "Check GEMINI_API_KEY, GEMINI_MODEL, and API quota or retry later. "
            f"Detail: {detail}",
            cause=detail,
        )

    result = parsed.model_dump()
    result["model"] = model_label
    result["generated_at"] = now_iso
    return result


def assess_learning_relevance(
    incident_context: str,
    title: str,
    context: str,
    situation: str,
) -> Dict[str, Any]:
    """Checks whether an AI draft still matches the source incident / topic."""
    schema_hint = json.dumps({"relevant": True, "reason": "string"})
    prompt = f"""
You are a fleet safety superintendent reviewing a microlearning draft before publish.

Source incident context (anonymized):
{incident_context[:1200]}

Draft title: {title}
Draft context bullets:
{context[:800]}
Draft situation bullets:
{situation[:800]}

Decide if the draft is on-topic and would teach the right lesson for that incident.
Flag relevant=false when the draft is generic filler, unrelated, or contradicts the incident.

Return ONLY JSON matching:
{schema_hint}
"""
    parsed, model_label, _err = _generate_structured(prompt, LearningRelevanceSchema, temperature=0.2)
    if parsed:
        return {
            "relevant": bool(parsed.relevant),
            "reason": parsed.reason,
            "model": model_label,
        }
    return {
        "relevant": True,
        "reason": "Relevance check skipped — AI unavailable; review the draft before publishing.",
        "model": "unavailable",
    }


def normalize_draft_check_questions(raw: Any) -> List[Dict[str, Any]]:
    """Validate AI check_questions; empty list if unusable (caller must not invent replacements)."""
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw[:3]:
        if not isinstance(item, dict):
            continue
        q = str(item.get("q") or "").strip()
        opts = [str(o).strip() for o in (item.get("options") or []) if str(o).strip()][:3]
        if not q or len(opts) < 3:
            continue
        try:
            idx = int(item.get("answer_index", 0))
        except (TypeError, ValueError):
            idx = 0
        idx = max(0, min(idx, len(opts) - 1))
        out.append({"q": q, "options": opts, "answer_index": idx})
    return out if len(out) >= 3 else []


# ---------------------------------------------------------------------------
# Daily Anchor week drafting
# ---------------------------------------------------------------------------

FALLBACK_ANCHOR_TOPICS = [
    "Situational Focus",
    "Line of Fire",
    "Fatigue Checking",
    "Clear Communication",
    "Hydraulic Awareness",
    "Weather Readiness",
    "Gratitude",
]


def generate_anchor_week() -> List[Dict[str, Any]]:
    """
    Drafts a week (7 cards) of Daily Anchor micro-reflections.
    Returns a list of {topic, prompt, day_offset, generated_by_model}.
    """
    schema_hint = json.dumps({"cards": [{"topic": "string", "prompt": "string"}]})
    prompt = f"""
You are the BigYellow Beacon fleet safety campaign writer. Draft exactly 7 Daily Anchor cards -
one per day for a week - for seafarers on ocean-going commercial vessels.

Each card needs:
- topic: a 2-4 word safety or wellbeing theme (e.g. "Line of Fire", "Fatigue Checking").
- prompt: 1-2 sentences of practical micro-reflection a crew member reads before their watch.

Rules: plain English, no names, no vessel identifiers, maritime-relevant, positive tone.

Return ONLY valid JSON matching this schema exactly (cards must contain exactly 7 entries):
{schema_hint}
"""

    parsed, model_label, _err = _generate_structured(prompt, AnchorWeekSchema, temperature=0.5)
    if parsed and len(parsed.cards) >= 7:
        return [
            {
                "topic": card.get("topic", f"Day {i + 1} Reflection"),
                "prompt": card.get("prompt", ""),
                "day_offset": i + 1,
                "generated_by_model": model_label,
            }
            for i, card in enumerate(parsed.cards[:7])
        ]

    logger.info("All AI backends unavailable for anchor week; using deterministic fallback")
    return [
        {
            "topic": t,
            "prompt": f"Daily Anchor for {t}: Pause before operating machinery. Verify isolating valves.",
            "day_offset": i + 1,
            "generated_by_model": "deterministic-fallback",
        }
        for i, t in enumerate(FALLBACK_ANCHOR_TOPICS)
    ]

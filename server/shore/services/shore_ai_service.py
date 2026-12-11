"""
Shore AI Service (provider-aware copilot intelligence)

Backend resolution (SHORE_AI_BACKEND):
- "auto"   -> local Ollama first; Vertex/Gemini cloud if configured; deterministic fallback last
- "ollama" -> local Ollama only (gemma3n:e4b on the VM); deterministic fallback
- "vertex" -> Vertex AI Gemini via google-genai (GOOGLE_CLOUD_PROJECT + ADC); deterministic fallback
- "gemini" -> Google AI Studio API key via google-genai; deterministic fallback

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
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GOOGLE_CLOUD_PROJECT,
    GOOGLE_CLOUD_LOCATION,
)

logger = logging.getLogger("shore.ai_service")


class TicketAnalysisSchema(BaseModel):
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
    title: str = Field(..., description="Concise learning campaign title")
    summary: str = Field(..., description="One short headline for the lesson")
    context_points: list[str] = Field(
        ...,
        description="2–3 bullet points: why this matters, fleet pattern, or risk (no paragraphs)",
        min_length=2,
        max_length=4,
    )
    situation_points: list[str] = Field(
        ...,
        description="2–4 bullet points: what happened pattern, hazard, and what crew should notice",
        min_length=2,
        max_length=5,
    )
    suggested_topics: list[str] = Field(default_factory=list, description="3 related topic tags for tool/area/situation")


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


_gemini_client_cached = None


def _gemini_client():
    """Builds a google-genai client for Vertex (project) or AI Studio (API key)."""
    global _gemini_client_cached
    if _gemini_client_cached is not None:
        return _gemini_client_cached
    from services.gemini_client_factory import create_genai_client

    _gemini_client_cached = create_genai_client(timeout_ms=20_000)
    return _gemini_client_cached


def _gemini_generate_json(prompt: str, schema, temperature: float = 0.2) -> Optional[str]:
    """Calls Gemini (Vertex or AI Studio) with a JSON response schema. Returns raw JSON text or None."""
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
        return response.text
    except Exception as e:
        logger.error("Gemini/Vertex call failed: %s", e)
        return None


def _cloud_configured() -> bool:
    return bool(GOOGLE_CLOUD_PROJECT or GEMINI_API_KEY)


def _generate_structured(prompt: str, schema, temperature: float = 0.2):
    """
    Runs the prompt through the configured backend chain.
    Returns (validated_schema_instance, model_label) or (None, None).
    """
    backends: List[str]
    if SHORE_AI_BACKEND == "ollama":
        backends = ["ollama"]
    elif SHORE_AI_BACKEND in ("vertex", "gemini"):
        backends = ["cloud"]
    else:  # auto
        backends = ["ollama", "cloud"]

    for backend in backends:
        if backend == "ollama":
            raw = _ollama_generate_json(prompt, temperature=temperature)
            model_label = f"ollama/{OLLAMA_STRUCTURE_MODEL}"
        else:
            if not _cloud_configured():
                continue
            raw = _gemini_generate_json(prompt, schema, temperature=temperature)
            model_label = ("gemini/" if GEMINI_API_KEY else "vertex/") + GEMINI_MODEL
        if not raw:
            continue
        try:
            parsed = schema.model_validate(json.loads(raw))
            return parsed, model_label
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("%s returned invalid JSON for %s: %s", model_label, schema.__name__, e)
            continue

    return None, None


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
    sanitized_prompt = f"""
You are the BigYellow Beacon Shore Safety Copilot analyzing an incoming shipboard near-miss incident.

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
    parsed, model_label = _generate_structured(sanitized_prompt, TicketAnalysisSchema, temperature=0.2)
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
    Drafts a concise 1-page maritime micro-learning.
    Never sends reporter_ref or personal crew identifiers.
    Returns {title, summary, body, suggested_topics, model, generated_at}.
    """
    schema_hint = json.dumps(
        {
            "title": "string",
            "summary": "string",
            "context_points": ["string", "string", "string"],
            "situation_points": ["string", "string", "string", "string"],
            "suggested_topics": ["string", "string", "string"],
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
Ship-relevant industry headlines (shown separately to crew as 1–2 line cards — do not copy verbatim):
{chr(10).join(lines)}
If useful, weave at most one short sentence in the body tying the lesson to current fleet focus. Do not add a news section in the body.
"""

    prompt = f"""
You are the BigYellow Beacon fleet safety campaign writer. Draft a concise 1-page maritime
micro-learning for seafarers, written in plain English suitable for a multinational crew.

Topic: {topic or 'derive a suitable topic from the incident context'}
Incident Context (anonymized fleet near-miss): {incident_context}
Key Safety Action: {key_safety_action}
{news_block}
Requirements:
- Title: short and action-oriented.
- Summary: one short headline (max 120 chars).
- context_points: 2–3 concise bullets (why it matters / fleet risk). No paragraphs; each bullet max ~20 words.
- situation_points: 2–4 concise bullets (what happened pattern, hazard cues, what to watch for). No paragraphs.
- suggested_topics: 3 short tags for tool, area, situation.
- Never include crew names, ranks, vessel names, or personal identifiers.

Return ONLY valid JSON matching this schema exactly:
{schema_hint}
"""

    now_iso = datetime.now(timezone.utc).isoformat()
    parsed, model_label = _generate_structured(prompt, LearningDraftSchema, temperature=0.4)
    if parsed:
        result = parsed.model_dump()
        result["model"] = model_label
        result["generated_at"] = now_iso
        return result

    logger.info("All AI backends unavailable for learning draft; using deterministic fallback")
    industry_note = ""
    if industry_news:
        n0 = industry_news[0]
        industry_note = (
            f"\n\nFleet focus: {n0.get('title', '')} — {((n0.get('summary') or '')[:120])}"
        )
    return {
        "title": topic or "Hydraulic Line Pre-Operation Lockout Protocol",
        "summary": "Isolate hydraulics before you open a pressurised line.",
        "context_points": [
            "Pressurised fluid can inject through skin with little visible warning.",
            "Similar near-misses often start with a small weep at a fitting.",
            f"Fleet focus: {key_safety_action[:80]}" if key_safety_action else "Routine inspections catch leaks early.",
        ][:3],
        "situation_points": [
            incident_context[:100] if incident_context else "Crew found leakage during routine rounds.",
            "Work continued briefly instead of stopping to isolate the circuit.",
            "Secondary barrier sleeves or guards were missing or loose.",
            (industry_note.replace("\n", " ").strip()[:100] if industry_note else "Treat any weep as stop-work until verified safe."),
        ][:4],
        "suggested_topics": ["Hydraulics", "Lockout/Tagout", "Deck Safety"],
        "model": "deterministic-fallback",
        "generated_at": now_iso,
    }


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
    parsed, model_label = _generate_structured(prompt, LearningRelevanceSchema, temperature=0.2)
    if parsed:
        return {
            "relevant": bool(parsed.relevant),
            "reason": parsed.reason,
            "model": model_label,
        }
    lower_ctx = incident_context.lower()
    title_l = title.lower()
    if title_l and any(w in title_l for w in lower_ctx.split()[:8] if len(w) > 4):
        return {"relevant": True, "reason": "Title overlaps incident keywords.", "model": "heuristic"}
    return {
        "relevant": True,
        "reason": "Could not verify automatically — review the draft before publishing.",
        "model": "heuristic",
    }


def generate_learning_check_questions(
    title: str,
    context: str,
    situation: str,
    do_points: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Three multiple-choice checks tied to the lesson body."""
    dos = "\n".join(f"- {d}" for d in (do_points or [])[:4])
    schema_hint = json.dumps(
        {
            "questions": [
                {"q": "string", "options": ["a", "b", "c"], "answer_index": 1},
            ]
        }
    )
    prompt = f"""
Write exactly 3 multiple-choice comprehension questions for this shipboard microlearning.
Each question must have exactly 3 answer options and one correct answer_index (0-based).
Questions must test understanding of the lesson — not trivia unrelated to safety actions.

Title: {title}
Context:
{context[:600]}
Situation:
{situation[:600]}
Do points:
{dos}

Return ONLY JSON matching:
{schema_hint}
"""
    parsed, model_label = _generate_structured(prompt, LearningCheckQuizSchema, temperature=0.35)
    if parsed:
        out: List[Dict[str, Any]] = []
        for q in parsed.questions[:3]:
            opts = [str(o).strip() for o in q.options if str(o).strip()][:3]
            if len(opts) < 3 or not q.q.strip():
                continue
            idx = max(0, min(int(q.answer_index), len(opts) - 1))
            out.append({"q": q.q.strip(), "options": opts, "answer_index": idx})
        if len(out) >= 3:
            return out[:3]
        del model_label

    base_q = title or "this lesson"
    return [
        {
            "q": f"What is the main hazard focus of “{base_q[:80]}”?",
            "options": ["Routine housekeeping", "The hazard described in the lesson", "Passenger services"],
            "answer_index": 1,
        },
        {
            "q": "Before you act, what should you verify first?",
            "options": ["Speed of the job", "Isolation / controls / supervisor awareness", "Meal break timing"],
            "answer_index": 1,
        },
        {
            "q": "When unsure during similar work, what is the safest choice?",
            "options": ["Keep going and report later", "Stop work and make the area safe", "Ask a friend to guess"],
            "answer_index": 1,
        },
    ]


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

    parsed, model_label = _generate_structured(prompt, AnchorWeekSchema, temperature=0.5)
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

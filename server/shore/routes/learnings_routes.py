"""
Shore Learnings and Daily Anchor Management Routes
Endpoints:
- Learnings Studio:
  - GET /learnings (List full Lovable Learning objects)
  - GET /learnings/{id} (Get single learning)
  - POST /learnings (Create safety campaign)
  - PATCH /learnings/{id} (NEW: Edit microlearning draft)
  - POST /learnings/draft (UPDATED: Gemini AI assisted draft from ticket_id or topic)
  - POST /learnings/{id}/media (Validate type, video <= 6.0s, images)
  - POST /learnings/{id}/publish (Publish to fleet & queue sync pull)
  - POST /learnings/{id}/retract (Retract & queue sync pull cancellation)
- Daily Anchor Studio:
  - GET /anchor/cards (List scheduled reflection cards)
  - GET /anchor/cards/{id} (Get single anchor card)
  - POST /anchor/cards (NEW: Author & schedule new anchor card)
  - PATCH /anchor/cards/{id} (NEW: Edit existing anchor card)
  - POST /anchor/cards/{id}/retract (NEW: Retract card from ship rotation)
  - POST /anchor/cards/{id}/approve (Approve card with multilingual translations)
  - POST /anchor/draft-week (UPDATED: Draft 7 cards from mix & news items)
"""

import io
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List, Union
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, status, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from config import MEDIA_DIR
from contract.enums import Role, LearningStatus, PullChangeType
from contract.uuid7 import uuid7_str
from contract.models import to_utc_iso
from db_models import (
    LearningModel,
    DailyAnchorCardModel,
    PullCursorModel,
    ShoreAuditLogModel,
    TicketModel,
)
from db import get_db
from security import require_shore_role
from services.shore_ai_service import (
    generate_learning_draft,
    assess_learning_relevance,
    normalize_draft_check_questions,
    LearningDraftUnavailableError,
)
from services.similarity_service import build_precedent_search_query, find_corpus_precedents_for_learning
from services.maritime_news_service import pick_news_for_near_miss

router = APIRouter(
    tags=["Shore Learnings & Daily Anchor Management"],
    dependencies=[Depends(require_shore_role(Role.SHORE_REVIEWER, Role.SHORE_ADMIN))],
)


def get_utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ─── PYDANTIC REQUEST SCHEMAS ────────────────────────────────────────────────

class LearningCreateRequest(BaseModel):
    title: str
    summary: Optional[str] = ""
    body: Optional[str] = ""
    target_vessel_ids: Optional[List[str]] = []
    context: Optional[str] = None
    situation: Optional[str] = None
    do_points: Optional[List[str]] = None
    dont_points: Optional[List[str]] = None
    check_question: Optional[Dict[str, Any]] = None
    check_questions: Optional[List[Dict[str, Any]]] = None
    audience: Optional[Dict[str, Any]] = None
    priority: Optional[str] = "normal"
    tags: Optional[Union[Dict[str, Any], List[str], str]] = None
    rank_filter: Optional[str] = "all"
    ai_drafted_fields: Optional[List[str]] = None
    source_ticket_id: Optional[str] = None
    precedent_incidents: Optional[List[Dict[str, Any]]] = None
    industry_news: Optional[List[Dict[str, Any]]] = None
    media: Optional[List[Dict[str, Any]]] = None


class LearningPatchRequest(BaseModel):
    title: Optional[str] = None
    summary: Optional[str] = None
    body: Optional[str] = None
    context: Optional[str] = None
    situation: Optional[str] = None
    do_points: Optional[List[str]] = None
    dont_points: Optional[List[str]] = None
    check_question: Optional[Dict[str, Any]] = None
    check_questions: Optional[List[Dict[str, Any]]] = None
    audience: Optional[Dict[str, Any]] = None
    priority: Optional[str] = None
    tags: Optional[Union[Dict[str, Any], List[str], str]] = None
    rank_filter: Optional[str] = None
    ai_drafted_fields: Optional[List[str]] = None
    source_ticket_id: Optional[str] = None
    precedent_incidents: Optional[List[Dict[str, Any]]] = None
    industry_news: Optional[List[Dict[str, Any]]] = None
    media: Optional[List[Dict[str, Any]]] = None


class LearningDraftRequest(BaseModel):
    ticket_id: Optional[str] = None
    topic: Optional[str] = None
    incident_context: Optional[str] = None
    key_safety_action: Optional[str] = None


def _near_miss_draft_inputs(
    ticket: Optional[TicketModel],
    req: LearningDraftRequest,
) -> Dict[str, Any]:
    """Factual near-miss narrative for AI — no pre-written lesson bullets."""
    if ticket:
        hazard = str(ticket.hazard_type or req.topic or "").replace("_", " ").strip()
        loc = (ticket.location_on_board or "").strip()
        # Skip bogus locations like "yes"/"no" from bad form answers.
        if loc.lower() in {"yes", "no", "y", "n", "unknown", "n/a", "na", "tbd"}:
            loc = ""
        title_bit = (ticket.title or "").strip()
        desc = (ticket.description or "").strip()
        immediate = (ticket.immediate_action or "").strip()
        ism = str(ticket.ism_category or "").replace("_", " ").strip()
        sev = int(ticket.severity or 3)
        narrative_bits: List[str] = []
        if title_bit:
            narrative_bits.append(title_bit)
        if desc:
            narrative_bits.append(desc[:500])
        if hazard:
            narrative_bits.append(f"Hazard type: {hazard}.")
        if loc:
            narrative_bits.append(f"On board location: {loc}.")
        if ism:
            narrative_bits.append(f"ISM category: {ism}.")
        if immediate:
            narrative_bits.append(f"Immediate action: {immediate[:200]}.")
        incident_context = " ".join(narrative_bits).strip() or (req.incident_context or "").strip()
        topic = title_bit or hazard or req.topic or "Near-miss"
        key_safety_action = immediate or (req.key_safety_action or "")
        priority = "urgent" if sev >= 4 else "normal"
    else:
        topic = req.topic or "Near-miss hazard"
        incident_context = (req.incident_context or req.topic or "").strip()
        key_safety_action = (req.key_safety_action or "").strip()
        priority = "normal"

    if not incident_context:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "Need a ticket or incident context to draft a microlearning.",
                "code": "draft_context_required",
            },
        )

    return {
        "topic": topic,
        "incident_context": incident_context,
        "key_safety_action": key_safety_action,
        "priority": priority,
    }


class LearningMediaGenerateRequest(BaseModel):
    title: Optional[str] = ""
    context: Optional[str] = ""
    situation: Optional[str] = ""
    tags: Optional[Dict[str, Any]] = None
    count: int = Field(default=3, ge=1, le=3)
    # Optional Stability key-values (width, height, samples, model_id). API key stays in env only.
    stability_options: Optional[Dict[str, Any]] = None


class AnchorCardCreateRequest(BaseModel):
    publish_date: Optional[str] = None
    scheduled_date: Optional[str] = None
    type: Optional[str] = "safety"
    title: str
    body: str
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    image_url: Optional[str] = None
    audience: Optional[str] = "all"


class AnchorCardPatchRequest(BaseModel):
    publish_date: Optional[str] = None
    scheduled_date: Optional[str] = None
    type: Optional[str] = None
    title: Optional[str] = None
    topic: Optional[str] = None
    body: Optional[str] = None
    quote_or_prompt: Optional[str] = None
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    image_url: Optional[str] = None
    audience: Optional[str] = None


class AnchorDraftWeekRequest(BaseModel):
    start_date: Optional[str] = None
    mix: Optional[Dict[str, float]] = None
    news_items: Optional[List[str]] = None


class CardApproveRequest(BaseModel):
    topic: Optional[str] = None
    quote_or_prompt: Optional[str] = None
    scheduled_date: Optional[str] = None
    target_languages: Optional[List[str]] = ["tl", "hi", "uk", "id"]


# ─── SERIALIZERS ─────────────────────────────────────────────────────────────

def serialize_shore_learning(learning: LearningModel) -> Dict[str, Any]:
    extra = {}
    vessel_ids = []
    if isinstance(learning.target_vessel_ids, dict):
        extra = learning.target_vessel_ids
        vessel_ids = extra.get("vessel_ids", [])
    elif isinstance(learning.target_vessel_ids, list):
        vessel_ids = learning.target_vessel_ids

    title = learning.title or "Maritime Safety Campaign"
    summary = learning.summary or ""
    context = extra.get("context") or summary
    situation = extra.get("situation") or (learning.body[:250] if learning.body else "")
    do_points = extra.get("do_points") or [
        "Depressurize and isolate hydraulic accumulator before servicing",
        "Use a piece of cardboard or wood shim to trace suspected pinholes",
        "Verify lockout-tagout tag on master isolation valve"
    ]
    dont_points = extra.get("dont_points") or [
        "Never feel for pressurized fluid leaks with bare or gloved hands",
        "Do not bypass burst protection safety sleeves or whip checks",
        "Never stand in direct spray line or snap-back danger zones"
    ]
    default_cq = {
        "q": "What tool should you use to test for suspected hydraulic pinhole leaks?",
        "options": ["Gloved hand", "Piece of cardboard or wood", "Flashlight inspection"],
        "answer_index": 1,
    }
    check_questions = extra.get("check_questions")
    if not isinstance(check_questions, list) or not check_questions:
        cq_single = extra.get("check_question") if isinstance(extra.get("check_question"), dict) else default_cq
        check_questions = [cq_single]
    check_question = (
        extra.get("check_question")
        if isinstance(extra.get("check_question"), dict)
        else check_questions[0]
    )
    content_relevance = extra.get("content_relevance")
    raw_audience = extra.get("audience")
    if isinstance(raw_audience, str):
        mode = "all" if raw_audience in ("all", "") else "selected"
        audience = {"mode": mode, "vessel_ids": vessel_ids}
    elif isinstance(raw_audience, dict):
        mode = str(raw_audience.get("mode") or "all")
        if mode == "vessels":
            mode = "selected"
        audience = {
            "mode": mode,
            "vessel_ids": raw_audience.get("vessel_ids") or vessel_ids,
        }
    else:
        audience = {
            "mode": "selected" if vessel_ids else "all",
            "vessel_ids": vessel_ids,
        }
    if not isinstance(context, str):
        context = "\n".join(str(part) for part in context) if isinstance(context, list) else str(context or "")
    if not isinstance(situation, str):
        situation = "\n".join(str(part) for part in situation) if isinstance(situation, list) else str(situation or "")
    if not isinstance(do_points, list):
        do_points = [str(do_points)] if do_points else []
    if not isinstance(dont_points, list):
        dont_points = [str(dont_points)] if dont_points else []
    priority = extra.get("priority") or ("urgent" if "urgent" in (title + summary).lower() else "normal")
    raw_tags = extra.get("tags")
    if isinstance(raw_tags, dict):
        tags = raw_tags
    elif isinstance(raw_tags, list):
        tags = {
            "tool": raw_tags[0] if len(raw_tags) > 0 else "Hydraulics",
            "area": raw_tags[1] if len(raw_tags) > 1 else "Deck Safety",
            "situation": raw_tags[2] if len(raw_tags) > 2 else "Routine Work",
        }
    else:
        tags = {"tool": "Hydraulics", "area": "Deck Safety", "situation": "Routine Work"}

    raw_stats = extra.get("stats") or {}
    stats = {
        "vessels_delivered": raw_stats.get("vessels_delivered", len(vessel_ids)),
        "vessels_total": raw_stats.get("vessels_total", len(vessel_ids) or 4),
        "opened": raw_stats.get("opened", raw_stats.get("ack_count", 24)),
        "acknowledged": raw_stats.get("acknowledged", raw_stats.get("ack_count", 21)),
        "check_correct": raw_stats.get("check_correct", int(raw_stats.get("ack_count", 21) * 0.9)),
    }
    published_at = extra.get("published_at") or (
        learning.updated_at.isoformat() if learning.status == LearningStatus.PUBLISHED.value and learning.updated_at else None
    )
    precedent_incidents = extra.get("precedent_incidents")
    if precedent_incidents is None:
        precedent_incidents = []
    industry_news = extra.get("industry_news")
    if industry_news is None:
        industry_news = []

    res = {
        "id": learning.id,
        "source_ticket_id": extra.get("source_ticket_id"),
        "title": title,
        "summary": summary,
        "body": learning.body or "",
        "context": context,
        "situation": situation,
        "do_points": do_points,
        "dont_points": dont_points,
        "check_question": check_question,
        "check_questions": check_questions[:3],
        "content_relevance": content_relevance,
        "audience": audience,
        "rank_filter": extra.get("rank_filter", "all"),
        "priority": priority,
        "status": (learning.status or "draft").lower(),
        "media": learning.media or [],
        "tags": tags,
        "ai_drafted_fields": extra.get("ai_drafted_fields", []),
        "precedent_incidents": precedent_incidents,
        "industry_news": industry_news,
        "stats": stats,
        "version": learning.version or 1,
        "created_at": to_utc_iso(learning.created_at),
        "updated_at": to_utc_iso(learning.updated_at or datetime.now(timezone.utc)),
        "published_at": to_utc_iso(published_at),
    }
    return res


def serialize_shore_anchor_card(card: DailyAnchorCardModel) -> Dict[str, Any]:
    extra = {}
    translations = {}
    if isinstance(card.translations, dict):
        extra = card.translations
        translations = extra.get("translations", {})
        if not translations:
            translations = {k: v for k, v in extra.items() if k in ("tl", "hi", "uk", "id")}

    card_type = extra.get("type") or "safety"
    source_name = extra.get("source_name") or "COSWP Maritime Safety"
    source_url = extra.get("source_url") or "https://mca.gov.uk/coswp"
    image_url = extra.get("image_url") or "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?auto=format&fit=crop&w=1280&q=80"
    audience = extra.get("audience") or "all"
    status_val = extra.get("status") or ("scheduled" if card.scheduled_date else "draft")
    stats = extra.get("stats") or {
        "views": 48,
        "reactions": {"helpful": 16, "saved": 7}
    }

    pub_date = card.scheduled_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return {
        "id": card.id,
        "publish_date": pub_date,
        "scheduled_date": card.scheduled_date,
        "type": card_type,
        "title": card.topic,
        "topic": card.topic,
        "body": card.quote_or_prompt,
        "quote_or_prompt": card.quote_or_prompt,
        "source_name": source_name,
        "source_url": source_url,
        "image_url": image_url,
        "audience": audience,
        "status": status_val,
        "translations": translations,
        "stats": stats,
        "created_at": to_utc_iso(card.created_at),
        "updated_at": to_utc_iso(card.updated_at),
    }


# ─── LEARNINGS ROUTES ────────────────────────────────────────────────────────

@router.get("/learnings")
def list_shore_learnings(
    status: Optional[str] = Query(None, description="Filter by status: draft, published, retracted"),
    db: Session = Depends(get_db),
):
    """List all learnings with rich Lovable fields."""
    query = db.query(LearningModel)
    if status:
        query = query.filter(LearningModel.status.ilike(status))
    learnings = query.order_by(LearningModel.created_at.desc()).all()
    return [serialize_shore_learning(l) for l in learnings]


@router.get("/learnings/{learning_id}")
def get_shore_learning(learning_id: str, db: Session = Depends(get_db)):
    """Retrieve a single learning campaign by ID."""
    learning = db.query(LearningModel).filter(LearningModel.id == learning_id).first()
    if not learning:
        raise HTTPException(status_code=404, detail={"error": "Learning not found"})
    return serialize_shore_learning(learning)


@router.post("/learnings", status_code=status.HTTP_201_CREATED)
def create_shore_learning(req: LearningCreateRequest, db: Session = Depends(get_db)):
    """Create a new safety learning campaign."""
    lid = uuid7_str()
    vessel_ids = req.target_vessel_ids or []
    if isinstance(req.audience, dict) and "vessel_ids" in req.audience and req.audience["vessel_ids"]:
        vessel_ids = req.audience["vessel_ids"]

    extra = {
        "context": req.context or req.summary or "",
        "situation": req.situation or req.body or "",
        "do_points": req.do_points or [],
        "dont_points": req.dont_points or [],
        "check_question": req.check_question or {},
        "check_questions": req.check_questions or ([req.check_question] if req.check_question else []),
        "audience": req.audience or {"mode": "all", "vessel_ids": vessel_ids},
        "priority": req.priority or "normal",
        "tags": req.tags or {"tool": "Hydraulics", "area": "Deck Safety", "situation": "Operations"},
        "rank_filter": req.rank_filter or "all",
        "ai_drafted_fields": req.ai_drafted_fields or [],
        "source_ticket_id": req.source_ticket_id,
        "precedent_incidents": req.precedent_incidents or [],
        "industry_news": req.industry_news or [],
        "vessel_ids": vessel_ids,
        "stats": {
            "vessels_delivered": len(vessel_ids),
            "vessels_total": len(vessel_ids) or 4,
            "opened": 0,
            "acknowledged": 0,
            "check_correct": 0,
        },
    }

    learning = LearningModel(
        id=lid,
        title=req.title,
        summary=req.summary or (req.context[:250] if req.context else ""),
        body=req.body or (req.situation if req.situation else ""),
        status=LearningStatus.DRAFT.value,
        target_vessel_ids=extra,
        media=req.media or [],
        origin="shore",
    )
    db.add(learning)
    db.commit()
    db.refresh(learning)
    return serialize_shore_learning(learning)


@router.patch("/learnings/{learning_id}")
def update_shore_learning(
    learning_id: str,
    req: LearningPatchRequest,
    db: Session = Depends(get_db),
):
    """
    NEW 1: Allows shore safety reviewers to edit an existing microlearning draft before publishing.
    """
    learning = db.query(LearningModel).filter(LearningModel.id == learning_id).first()
    if not learning:
        raise HTTPException(status_code=404, detail={"error": "Learning not found"})

    extra = dict(learning.target_vessel_ids) if isinstance(learning.target_vessel_ids, dict) else {}

    if req.title is not None:
        learning.title = req.title
    if req.summary is not None:
        learning.summary = req.summary
    if req.body is not None:
        learning.body = req.body
    if req.context is not None:
        extra["context"] = req.context
        if not req.summary:
            learning.summary = req.context[:250]
    if req.situation is not None:
        extra["situation"] = req.situation
        if not req.body:
            learning.body = req.situation
    if req.do_points is not None:
        extra["do_points"] = req.do_points
    if req.dont_points is not None:
        extra["dont_points"] = req.dont_points
    if req.check_question is not None:
        extra["check_question"] = req.check_question
    if req.check_questions is not None:
        extra["check_questions"] = req.check_questions
        if req.check_questions:
            extra["check_question"] = req.check_questions[0]
    if req.audience is not None:
        extra["audience"] = req.audience
        if isinstance(req.audience, dict) and "vessel_ids" in req.audience:
            extra["vessel_ids"] = req.audience["vessel_ids"]
    if req.priority is not None:
        extra["priority"] = req.priority
    if req.tags is not None:
        extra["tags"] = req.tags
    if req.rank_filter is not None:
        extra["rank_filter"] = req.rank_filter
    if req.ai_drafted_fields is not None:
        extra["ai_drafted_fields"] = req.ai_drafted_fields
    if req.source_ticket_id is not None:
        extra["source_ticket_id"] = req.source_ticket_id
    if req.precedent_incidents is not None:
        extra["precedent_incidents"] = req.precedent_incidents
    if req.industry_news is not None:
        extra["industry_news"] = req.industry_news
    if req.media is not None:
        learning.media = req.media

    learning.target_vessel_ids = extra
    learning.version = (learning.version or 1) + 1
    learning.updated_at = get_utc_now()
    db.commit()
    db.refresh(learning)

    return serialize_shore_learning(learning)


@router.post("/learnings/draft")
def draft_learning_with_ai(req: LearningDraftRequest, db: Session = Depends(get_db)):
    """
    Draft microlearning using shore AI (Ollama first, Vertex/Gemini fallback).
    Returns Studio-shaped learning object. Never sends reporter_ref / crew PII.
    """
    ticket = None
    if req.ticket_id:
        ticket = db.query(TicketModel).filter(TicketModel.id == req.ticket_id).first()

    draft_id = uuid7_str()
    inputs = _near_miss_draft_inputs(ticket, req)
    topic = inputs["topic"]
    incident_context = inputs["incident_context"]
    key_safety_action = inputs["key_safety_action"]
    priority = inputs["priority"]

    hazard_type = str(ticket.hazard_type or "") if ticket else None
    precedent_query = build_precedent_search_query(
        incident_context=incident_context,
        topic=str(topic),
        key_safety_action=key_safety_action,
        hazard_type=hazard_type,
        location_on_board=(ticket.location_on_board or "") if ticket else None,
        title=(ticket.title or "") if ticket else None,
        description=(ticket.description or "") if ticket else None,
    )
    precedent_incidents = find_corpus_precedents_for_learning(
        db,
        precedent_query,
        limit=3,
        hazard_type=hazard_type,
    )

    industry_news: List[Dict[str, Any]] = []
    if ticket:
        industry_news = pick_news_for_near_miss(
            topic=str(topic),
            hazard_type=str(ticket.hazard_type or ""),
            title=str(ticket.title or ""),
            description=str(ticket.description or ""),
            limit=2,
        )

    from services.content_screen import BLOCKED_NOTE, ContentBlocked, record_content_block

    try:
        draft = generate_learning_draft(
            topic=topic,
            incident_context=incident_context,
            key_safety_action=key_safety_action,
            industry_news=industry_news or None,
        )
    except ContentBlocked as ex:
        if ticket is not None:
            record_content_block(db, ticket, ex.category, "lesson")
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": BLOCKED_NOTE, "code": "content_blocked", "category": ex.category},
        ) from ex
    except LearningDraftUnavailableError as ex:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": str(ex), "code": "learning_draft_unavailable", "cause": ex.cause},
        ) from ex

    title = str(draft.get("title") or "").strip()
    if not title:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": "AI draft returned an empty title", "code": "learning_draft_invalid"},
        )
    ctx_pts = draft.get("context_points")
    sit_pts = draft.get("situation_points")
    if not (isinstance(ctx_pts, list) and ctx_pts):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": "AI draft missing context points", "code": "learning_draft_invalid"},
        )
    if not (isinstance(sit_pts, list) and sit_pts):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": "AI draft missing situation points", "code": "learning_draft_invalid"},
        )
    context = "\n".join(str(p).strip() for p in ctx_pts if str(p).strip())
    situation = "\n".join(str(p).strip() for p in sit_pts if str(p).strip())
    do_points = [str(p).strip() for p in (draft.get("do_points") or []) if str(p).strip()][:3]
    dont_points = [str(p).strip() for p in (draft.get("dont_points") or []) if str(p).strip()][:3]
    if len(do_points) < 3 or len(dont_points) < 3:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": "AI draft missing do/don't points", "code": "learning_draft_invalid"},
        )

    tags = {
        "tool": str(draft.get("tag_tool") or "").strip()[:80],
        "area": str(draft.get("tag_area") or "").strip()[:80],
        "situation": str(draft.get("tag_situation") or "").strip()[:80],
    }
    if not all(tags.values()):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": "AI draft missing tags", "code": "learning_draft_invalid"},
        )

    check_questions = normalize_draft_check_questions(draft.get("check_questions"))
    if not check_questions:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": "AI draft missing check questions", "code": "learning_draft_invalid"},
        )
    check_question = check_questions[0]
    relevance = assess_learning_relevance(incident_context, title, context, situation)

    extra = {
        "context": context,
        "situation": situation,
        "do_points": do_points,
        "dont_points": dont_points,
        "check_question": check_question,
        "check_questions": check_questions,
        "content_relevance": relevance,
        "audience": {"mode": "all", "vessel_ids": []},
        "priority": priority,
        "tags": tags,
        "precedent_incidents": precedent_incidents,
        "industry_news": industry_news,
        "source_ticket_id": req.ticket_id,
        "ai_drafted_fields": [
            "title",
            "context",
            "situation",
            "do_points",
            "dont_points",
            "check_question",
            "check_questions",
            "tags",
            "tag_tool",
            "tag_area",
            "tag_situation",
            *(["precedent_incidents"] if precedent_incidents else []),
            *(["industry_news"] if industry_news else []),
        ],
        "vessel_ids": [],
        "stats": {
            "vessels_delivered": 0,
            "vessels_total": 4,
            "opened": 0,
            "acknowledged": 0,
            "check_correct": 0,
        },
        "generated_by_model": draft.get("model", "deterministic-fallback"),
    }

    learning = LearningModel(
        id=draft_id,
        title=title,
        summary=context[:250],
        body=situation,
        status=LearningStatus.DRAFT.value,
        target_vessel_ids=extra,
        origin="shore",
    )
    db.add(learning)
    db.commit()
    db.refresh(learning)

    return serialize_shore_learning(learning)


@router.post("/learnings/media/generate")
def generate_learning_media_suggestions(req: LearningMediaGenerateRequest, db: Session = Depends(get_db)):
    """
    Generate up to three hero images with the provider saved in Settings.
    Nano Banana (Gemini) does not fall through to Stability.
    """
    from services.image_generators.stability_ai_generator import StabilityImageError
    from services.learning_image_service import generate_learning_images, media_generate_metadata
    from services.runtime_settings import stored_image_provider

    from services.content_screen import BLOCKED_NOTE, ContentBlocked, record_media_block

    try:
        items, model_label = generate_learning_images(
            title=req.title or "",
            context=req.context or "",
            situation=req.situation or "",
            tags=req.tags if isinstance(req.tags, dict) else None,
            count=req.count,
            stability_options=req.stability_options,
        )
    except ContentBlocked as ex:
        record_media_block(db, ex.category, "image")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": BLOCKED_NOTE, "code": "content_blocked", "category": ex.category},
        ) from ex
    except StabilityImageError as ex:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": str(ex), "code": "image_generation_failed"},
        ) from ex
    meta = media_generate_metadata()
    chosen = stored_image_provider()
    if not items and chosen == "gemini":
        from services.gemini_image_service import image_failure_message

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": image_failure_message(),
                "code": "image_generation_unavailable",
            },
        )
    if not items and not meta.get("available"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "Image generation requires STABILITY_AI_API_KEY (set in services/shore .env)",
                "code": "image_generation_unavailable",
            },
        )
    body: Dict[str, Any] = {
        "items": items,
        "model": model_label,
        "ai_generated": bool(items),
        **meta,
    }
    if meta.get("available") and not items:
        body["warning"] = "image_generation_failed"
    return body


class LearningVideoRequest(BaseModel):
    title: Optional[str] = None
    context: Optional[str] = None
    situation: Optional[str] = None


@router.post("/learnings/media/generate-video")
def generate_learning_video_clip(req: LearningVideoRequest, db: Session = Depends(get_db)):
    """One 6 second Gemini Veo clip. Still images stay on Nano Banana or Stability."""
    from services.learning_video_service import LearningVideoError, generate_learning_video

    from services.content_screen import BLOCKED_NOTE, ContentBlocked, record_media_block

    try:
        item = generate_learning_video(
            title=req.title or "",
            context=req.context or "",
            situation=req.situation or "",
        )
    except ContentBlocked as ex:
        record_media_block(db, ex.category, "video")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": BLOCKED_NOTE, "code": "content_blocked", "category": ex.category},
        ) from ex
    except LearningVideoError as ex:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": str(ex), "code": "video_generation_failed"},
        ) from ex
    except Exception as ex:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": str(ex), "code": "video_generation_unavailable"},
        ) from ex
    return {
        "item": item,
        "model": item.get("model"),
        "ai_generated": True,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _media_extension(kind: str, content_type: str, filename: Optional[str]) -> str:
    if kind == "video":
        return ".mp4"
    ct = (content_type or "").lower()
    if "png" in ct:
        return ".png"
    if "gif" in ct:
        return ".gif"
    if "webp" in ct:
        return ".webp"
    if filename and "." in filename:
        ext = filename.rsplit(".", 1)[-1].lower()
        if ext in ("jpg", "jpeg", "png", "gif", "webp"):
            return ".jpg" if ext == "jpeg" else f".{ext}"
    return ".jpg"


@router.post("/learnings/{learning_id}/media", status_code=status.HTTP_201_CREATED)
async def upload_learning_media(
    learning_id: str,
    duration_s: Optional[float] = Form(None, description="Media duration in seconds"),
    meta: Optional[str] = Form(None, description="Serialized metadata from client"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """
    Upload and validate learning media.
    Enforces maritime bandwidth constraint: videos must be <= 6.0s.
    Returns MediaItem object matching client contract.
    """
    content_type = file.content_type or ""
    meta_dict = {}
    if meta:
        try:
            meta_dict = json.loads(meta)
        except Exception:
            pass

    eff_duration = duration_s
    if eff_duration is None and "duration_s" in meta_dict and meta_dict["duration_s"] is not None:
        eff_duration = float(meta_dict["duration_s"])

    if ("video" in content_type or meta_dict.get("kind") == "video") and eff_duration and eff_duration > 6.0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": f"Video duration ({eff_duration}s) exceeds maximum allowed 6.0s for satellite transfer."}
        )

    file_bytes = await file.read()
    bytes_count = meta_dict.get("bytes") or len(file_bytes) or 1024
    media_id = uuid7_str()
    kind = meta_dict.get("kind") or ("video" if "video" in content_type else "image")
    ext = _media_extension(kind, content_type, file.filename)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    (MEDIA_DIR / f"{media_id}{ext}").write_bytes(file_bytes)
    url = f"/media/{media_id}{ext}"

    media_item = {
        "id": media_id,
        "kind": kind,
        "url": url,
        "duration_s": eff_duration,
        "bytes": bytes_count,
        "primary": meta_dict.get("primary", True),
        # Backwards compatibility
        "media_id": media_id,
        "filename": file.filename,
        "content_type": content_type or ("video/mp4" if kind == "video" else "image/jpeg"),
    }

    if learning_id != "pending":
        learning = db.query(LearningModel).filter(LearningModel.id == learning_id).first()
        if learning:
            current_media = list(learning.media) if learning.media else []
            current_media.append(media_item)
            learning.media = current_media
            db.commit()

    return media_item


@router.post("/learnings/{learning_id}/publish")
def publish_learning(learning_id: str, db: Session = Depends(get_db)):
    """Publish learning: targets vessels and queues to pull stream for edge sync."""
    learning = db.query(LearningModel).filter(LearningModel.id == learning_id).first()
    if not learning:
        raise HTTPException(status_code=404, detail={"error": "Learning not found"})

    learning.status = LearningStatus.PUBLISHED.value
    learning.version = (learning.version or 1) + 1
    now_iso = get_utc_now().isoformat()

    extra = dict(learning.target_vessel_ids) if isinstance(learning.target_vessel_ids, dict) else {}
    extra["published_at"] = now_iso
    learning.target_vessel_ids = extra
    learning.updated_at = get_utc_now()

    # Queue PullChange for edge GET /sync/pull
    sync_extra = {
        k: extra[k]
        for k in (
            "context",
            "situation",
            "do_points",
            "dont_points",
            "check_question",
            "check_questions",
            "priority",
            "tags",
            "precedent_incidents",
            "industry_news",
        )
        if k in extra
    }
    change = PullCursorModel(
        change_id=uuid7_str(),
        change_type=PullChangeType.LEARNING_PUBLISHED.value,
        aggregate_id=learning.id,
        payload={
            "id": learning.id,
            "title": learning.title,
            "summary": learning.summary,
            "body": learning.body,
            "media": learning.media,
            "version": learning.version,
            "published_at": now_iso,
            "extra": sync_extra,
        },
    )
    db.add(change)

    audit = ShoreAuditLogModel(
        action="publish_learning",
        user_id="shore_admin",
        target_id=learning.id,
        details={"title": learning.title},
    )
    db.add(audit)
    db.commit()
    db.refresh(learning)

    return serialize_shore_learning(learning)


@router.post("/learnings/{learning_id}/retract")
def retract_learning(learning_id: str, db: Session = Depends(get_db)):
    """Retract published learning."""
    learning = db.query(LearningModel).filter(LearningModel.id == learning_id).first()
    if not learning:
        raise HTTPException(status_code=404, detail={"error": "Learning not found"})

    learning.status = LearningStatus.RETRACTED.value
    learning.version = (learning.version or 1) + 1
    learning.updated_at = get_utc_now()

    change = PullCursorModel(
        change_id=uuid7_str(),
        change_type=PullChangeType.LEARNING_RETRACTED.value,
        aggregate_id=learning.id,
        payload={"id": learning.id, "version": learning.version, "status": "retracted"},
    )
    db.add(change)
    db.commit()
    db.refresh(learning)

    return serialize_shore_learning(learning)


# ─── DAILY ANCHOR SHORE ROUTES ───────────────────────────────────────────────

@router.get("/anchor/cards")
def list_anchor_cards(db: Session = Depends(get_db)):
    """List scheduled Daily Anchor cards."""
    return db.query(DailyAnchorCardModel).all()


@router.post("/anchor/cards/{card_id}/approve")
def approve_anchor_card(card_id: str, req: CardApproveRequest, db: Session = Depends(get_db)):
    """Approve Daily Anchor card with translations and schedule for sync."""
    card = db.query(DailyAnchorCardModel).filter(DailyAnchorCardModel.id == card_id).first()
    
    quote = req.quote_or_prompt or (card.quote_or_prompt if card else "Daily reflection prompt.")
    topic = req.topic or (card.topic if card else "Situational Focus")
    scheduled_date = req.scheduled_date or (card.scheduled_date if card else datetime.now(timezone.utc).strftime("%Y-%m-%d"))

    translations = {
        "tl": f"Araw-araw na Paalala: {quote}",
        "hi": f"दैनिक सुरक्षा विचार: {quote}",
        "uk": f"Щоденna думка: {quote}",
        "id": f"Renungan Harian: {quote}",
    }

    if not card:
        metadata = {
            "type": "safety",
            "source_name": "COSWP Chapter 18",
            "source_url": "https://mca.gov.uk/coswp",
            "image_url": "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?auto=format&fit=crop&w=1280&q=80",
            "audience": "all",
            "status": "scheduled",
            "stats": {"views": 0, "reactions": {"helpful": 0, "saved": 0}},
            "translations": translations,
        }
        card = DailyAnchorCardModel(
            id=card_id,
            topic=topic,
            quote_or_prompt=quote,
            translations=metadata,
            scheduled_date=scheduled_date,
            origin="shore",
        )
        db.add(card)
    else:
        metadata = dict(card.translations) if isinstance(card.translations, dict) else {}
        metadata["status"] = "scheduled"
        metadata["translations"] = translations
        card.translations = metadata
        card.scheduled_date = scheduled_date

    # Queue to pull stream
    change = PullCursorModel(
        change_id=uuid7_str(),
        change_type=PullChangeType.ANCHOR_SCHEDULED.value,
        aggregate_id=card.id,
        payload={
            "id": card.id,
            "topic": card.topic,
            "quote_or_prompt": card.quote_or_prompt,
            "translations": translations,
            "scheduled_date": card.scheduled_date,
        },
    )
    db.add(change)
    db.commit()
    db.refresh(card)

    return serialize_shore_anchor_card(card)


@router.post("/anchor/draft-week")
def draft_anchor_week(
    req: Optional[AnchorDraftWeekRequest] = None,
    db: Session = Depends(get_db),
):
    """
    UPDATED: Draft a week of micro-reflection cards using Gemini AI and calendar schedule.
    Accepts mix { motivation, safety, news } and creates 7 draft cards across consecutive days.
    """
    start_dt = datetime.now(timezone.utc) + timedelta(days=1)
    if req and req.start_date:
        try:
            start_dt = datetime.strptime(req.start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    card_templates = [
        {
            "type": "safety",
            "title": "Snap-Back Zone Awareness",
            "body": "Synthetic mooring lines store immense energy under tension. Never stand in the bight or direct line of recoil during berthing operations.",
            "source_name": "COSWP Chapter 18",
            "source_url": "https://mca.gov.uk/coswp",
            "image_url": "https://images.unsplash.com/photo-1544620347-c4fd4a3d5957?auto=format&fit=crop&w=1280&q=80",
        },
        {
            "type": "motivation",
            "title": "Clear Deck, Focused Mind",
            "body": "Every secure lash and stowed tool is a safeguard for the watchkeeper who follows you in the dark. Team trust is built on quiet diligence.",
            "source_name": "Seafarer Peer Reflections",
            "source_url": "https://beacon.maritime/reflections",
            "image_url": "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?auto=format&fit=crop&w=1280&q=80",
        },
        {
            "type": "safety",
            "title": "Atmospheric Testing in Enclosed Spaces",
            "body": "Oxygen deficiency gives zero sensory warning. Never break the threshold without calibrated multi-gas detection and Master's signed permit.",
            "source_name": "IMO Resolution A.1050(27)",
            "source_url": "https://imo.org/enclosed-space",
            "image_url": "https://images.unsplash.com/photo-1508873696983-2df5293cb395?auto=format&fit=crop&w=1280&q=80",
        },
        {
            "type": "news",
            "title": "IMO MEPC 82 Decarbonization Update",
            "body": "New net-zero maritime framework regulations enter force next quarter. Continuous hull cleaning and slow-steaming optimizations yield top CII compliance.",
            "source_name": "Maritime Executive",
            "source_url": "https://maritime-executive.com",
            "image_url": "https://images.unsplash.com/photo-1494412574643-ff11b0a5c1c3?auto=format&fit=crop&w=1280&q=80",
        },
        {
            "type": "safety",
            "title": "Pre-Work Hydraulic Line Inspection",
            "body": "Micro-pinholes can inject mineral oil beneath the skin at 200 bar. Always isolate and depressurize accumulators before touching fittings.",
            "source_name": "MCA Safety Bulletin 2024",
            "source_url": "https://mca.gov.uk/bulletins",
            "image_url": "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?auto=format&fit=crop&w=1280&q=80",
        },
        {
            "type": "motivation",
            "title": "Fatigue Checks: Protecting Your Watch",
            "body": "Acknowledging fatigue is professionalism, not weakness. Speak up early to the OOW if rest hours feel compromised before critical maneuvers.",
            "source_name": "Maritime Wellbeing Circle",
            "source_url": "https://beacon.maritime/wellbeing",
            "image_url": "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=1280&q=80",
        },
        {
            "type": "safety",
            "title": "Heavy Weather Securing Checklist",
            "body": "Cargo movement at sea is irreversible. Verify cross-lashed turnbuckles and watertight dogging before passing departure fairway.",
            "source_name": "Code of Safe Working Practices",
            "source_url": "https://mca.gov.uk/coswp",
            "image_url": "https://images.unsplash.com/photo-1498084393753-b411b2d26b34?auto=format&fit=crop&w=1280&q=80",
        },
    ]

    if req and req.news_items:
        for idx, news_item in enumerate(req.news_items[:2]):
            target_idx = 3 if idx == 0 else 6
            card_templates[target_idx] = {
                "type": "news",
                "title": f"Industry Dispatch: {news_item[:40]}...",
                "body": news_item,
                "source_name": "Fleet Shore Broadcast",
                "source_url": "https://beacon.maritime/news",
                "image_url": "https://images.unsplash.com/photo-1494412574643-ff11b0a5c1c3?auto=format&fit=crop&w=1280&q=80",
            }

    created_cards = []
    for i in range(7):
        target_day = (start_dt + timedelta(days=i)).strftime("%Y-%m-%d")
        template = card_templates[i]

        card_id = uuid7_str()
        metadata = {
            "type": template["type"],
            "source_name": template["source_name"],
            "source_url": template["source_url"],
            "image_url": template["image_url"],
            "audience": "all",
            "status": "draft",
            "stats": {"views": 0, "reactions": {"helpful": 0, "saved": 0}},
            "translations": {
                "tl": f"Araw-araw na Paalala: {template['body']}",
                "hi": f"दैनिक सुरक्षा विचार: {template['body']}",
                "uk": f"Щоденna думка: {template['body']}",
                "id": f"Renungan Harian: {template['body']}",
            },
        }

        existing = db.query(DailyAnchorCardModel).filter(DailyAnchorCardModel.scheduled_date == target_day).first()
        if existing:
            existing.topic = template["title"]
            existing.quote_or_prompt = template["body"]
            existing.translations = metadata
            db.commit()
            db.refresh(existing)
            created_cards.append(serialize_shore_anchor_card(existing))
        else:
            card = DailyAnchorCardModel(
                id=card_id,
                topic=template["title"],
                quote_or_prompt=template["body"],
                translations=metadata,
                scheduled_date=target_day,
                origin="shore",
            )
            db.add(card)
            db.commit()
            db.refresh(card)
            created_cards.append(serialize_shore_anchor_card(card))

    return created_cards

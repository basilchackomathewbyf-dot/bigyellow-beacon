"""
Shore Agent Sessions
One session per near-miss ticket. The agent writes a proposal (accept/reject,
field suggestions, an anonymous reply, an audience, and a lesson draft) and
then waits. Only a shore reviewer can agree, disagree, ask for a redo, or
publish. The agent has no tool that writes.

Privacy: the prompt never receives reporter_ref, crew names, or vessel
identity beyond what the reviewer already sees on the ticket.

No deterministic fallback here: if Gemini/Vertex is unreachable the session is
stored as FAILED and the reviewer is told. A canned "accept and publish" is
worse than no proposal.
"""

import json
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

import config as app_config
from contract.uuid7 import uuid7_str
from db_models import (
    AccidentCorpusModel,
    AgentMessageModel,
    AgentSessionModel,
    TicketModel,
    VesselModel,
)
from logging_config import logger
from services.audit_service import log_shore_action
from services.shore_ai_service import _cloud_configured, _gemini_generate_json
from config import GEMINI_MODEL, GOOGLE_CLOUD_PROJECT


class AgentUnavailableError(RuntimeError):
    """Raised when the agent is enabled but no cloud model answered."""


# ---------------------------------------------------------------------------
# Proposal schema (Gemini structured output)
# ---------------------------------------------------------------------------

class FieldSuggestion(BaseModel):
    suggested: str = Field(..., description="Suggested value")
    reason: str = Field(..., description="One-sentence reason")


class LessonDraft(BaseModel):
    title: str
    context: str = Field(..., description="One anonymous line on why this lesson exists")
    situation: str = Field(..., description="Short paragraph describing the hazard pattern")
    do_points: List[str] = Field(..., description="3 short Do points")
    dont_points: List[str] = Field(..., description="3 short Don't points")
    check_question: str = Field(..., description="One check question")
    check_options: List[str] = Field(..., description="3 answer options")
    check_answer_index: int = Field(..., description="Index of the correct option")
    priority: str = Field(..., description="normal or urgent")


class AgentProposalSchema(BaseModel):
    decision: str = Field(..., description="accept or reject")
    decision_reason: str = Field(..., description="Why, in plain language")
    reject_reason_code: Optional[str] = Field(
        None, description="If reject: duplicate, out_of_scope, or insufficient_info"
    )
    severity_suggestion: FieldSuggestion
    ism_suggestion: FieldSuggestion
    reply: str = Field(..., description="Anonymous reply the reporter can see")
    audience_mode: str = Field(..., description="none, all, or vessels")
    audience_vessel_ids: List[str] = Field(default_factory=list)
    audience_reason: str = Field(..., description="Why this audience")
    rank_filter: str = Field(..., description="all, deck, engine, or ratings")
    lesson: LessonDraft


# ---------------------------------------------------------------------------
# Prompt building (sanitized reads only)
# ---------------------------------------------------------------------------

def _sanitized_ticket(ticket: TicketModel) -> Dict[str, Any]:
    """Only the fields a reviewer already sees. Never reporter_ref or crew names."""
    return {
        "title": ticket.title,
        "hazard_type": ticket.hazard_type,
        "ism_category": ticket.ism_category,
        "location_on_board": ticket.location_on_board,
        "severity": ticket.severity,
        "description": ticket.description,
        "immediate_action": ticket.immediate_action,
    }


def _similar_tickets(db: Session, ticket: TicketModel, limit: int = 3) -> List[Dict[str, Any]]:
    rows = (
        db.query(TicketModel)
        .filter(TicketModel.id != ticket.id)
        .filter(TicketModel.hazard_type == ticket.hazard_type)
        .limit(limit)
        .all()
    )
    return [
        {
            "vessel_id": t.vessel_id,
            "title": t.title,
            "severity": t.severity,
            "shore_status": t.shore_status,
        }
        for t in rows
    ]


def _corpus_matches(db: Session, ticket: TicketModel, limit: int = 2) -> List[Dict[str, Any]]:
    hazard = (ticket.hazard_type or "").split("_")[0]
    query = db.query(AccidentCorpusModel)
    if hazard:
        query = query.filter(AccidentCorpusModel.hazard_domain.ilike(f"%{hazard}%"))
    rows = query.limit(limit).all()
    return [
        {
            "source": c.source,
            "title": c.title,
            "precursor_pattern": c.precursor_pattern,
            "key_safety_action": c.key_safety_action,
        }
        for c in rows
    ]


def _build_prompt(
    ticket_dict: Dict[str, Any],
    similar: List[Dict[str, Any]],
    corpus: List[Dict[str, Any]],
    reviewer_note: Optional[str] = None,
    previous_payload: Optional[Dict[str, Any]] = None,
) -> str:
    schema_hint = json.dumps(AgentProposalSchema.model_json_schema())
    parts = [
        "You are the BigYellow Beacon shore decision agent. You PROPOSE; a human",
        "shore reviewer decides. Never claim an action was taken.",
        "",
        f"Near-miss report (anonymized): {json.dumps(ticket_dict)}",
        f"Similar fleet tickets: {json.dumps(similar)}",
        f"Past accident investigations: {json.dumps(corpus)}",
        "",
        "Propose, as one JSON object:",
        "- decision: accept (fleet-relevant, actionable) or reject, with decision_reason.",
        "  If reject, reject_reason_code must be duplicate, out_of_scope, or insufficient_info.",
        "- severity_suggestion / ism_suggestion: keep the reported value unless the",
        "  description clearly supports a change; give a one-sentence reason either way.",
        "- reply: a short anonymous reply to the reporter. No names, no promises.",
        "- audience: none (ship-specific), all, or vessels (list ids), with a reason,",
        "  and rank_filter (all, deck, engine, ratings).",
        "- lesson: a two-minute microlearning. Plain English for a multinational crew.",
        "  3 Do points, 3 Don't points, one check question with 3 options.",
        "  priority urgent only for severity 4-5 patterns.",
        "- Never include crew names, ranks of individuals, reporter identity, or",
        "  anything that could identify who reported.",
        "- If a field cannot be derived from the report, say so in its reason;",
        "  do not invent facts.",
    ]
    if previous_payload is not None:
        parts += [
            "",
            f"Your previous proposal (version under review): {json.dumps(previous_payload)}",
        ]
    if reviewer_note:
        parts += [
            "",
            f"The shore reviewer sent that proposal back with this note: {reviewer_note!r}",
            "Change ONLY what the note asks for. Keep everything else as it was.",
        ]
    parts += ["", "Return ONLY valid JSON matching this schema exactly:", schema_hint]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Generation (cloud only; no canned fallback for decisions)
# ---------------------------------------------------------------------------

def _generate_proposal(prompt: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Returns (payload, model_label) or (None, None). Tests monkeypatch this."""
    if not _cloud_configured():
        return None, None
    raw = _gemini_generate_json(prompt, AgentProposalSchema, temperature=0.3)
    if not raw:
        return None, None
    try:
        parsed = AgentProposalSchema.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as e:
        logger.warning("Agent proposal failed validation: %s", e)
        return None, None
    model_label = ("vertex/" if GOOGLE_CLOUD_PROJECT else "gemini/") + GEMINI_MODEL
    return parsed.model_dump(), model_label


def _next_version(db: Session, session_id: str) -> int:
    last = (
        db.query(AgentMessageModel)
        .filter(AgentMessageModel.session_id == session_id, AgentMessageModel.kind == "proposal")
        .order_by(AgentMessageModel.version.desc())
        .first()
    )
    return (last.version + 1) if last else 1


def latest_proposal(db: Session, session_id: str) -> Optional[AgentMessageModel]:
    return (
        db.query(AgentMessageModel)
        .filter(AgentMessageModel.session_id == session_id, AgentMessageModel.kind == "proposal")
        .order_by(AgentMessageModel.version.desc())
        .first()
    )


MAX_PROPOSAL_VERSIONS = 3


def run_proposal(
    db: Session,
    session: AgentSessionModel,
    ticket: TicketModel,
    reviewer_note: Optional[str] = None,
) -> AgentMessageModel:
    """
    Generates one proposal version and appends it to the session thread.
    Raises AgentUnavailableError when no cloud model answered.
    """
    version = _next_version(db, session.id)
    if version > MAX_PROPOSAL_VERSIONS:
        raise AgentUnavailableError(
            f"Stopping after {MAX_PROPOSAL_VERSIONS} versions. Decide this one in the studio."
        )

    previous = latest_proposal(db, session.id)
    prompt = _build_prompt(
        _sanitized_ticket(ticket),
        _similar_tickets(db, ticket),
        _corpus_matches(db, ticket),
        reviewer_note=reviewer_note,
        previous_payload=previous.payload if previous else None,
    )
    payload, model_label = _generate_proposal(prompt)
    if payload is None:
        raise AgentUnavailableError("The agent model is unreachable. No proposal was made.")

    msg = AgentMessageModel(
        id=uuid7_str(),
        session_id=session.id,
        role="agent",
        kind="proposal",
        body=payload.get("decision_reason", ""),
        payload=payload,
        version=version,
        model=model_label,
    )
    db.add(msg)
    session.status = "WAITING"
    db.flush()
    return msg


def start_session_for_ticket(db: Session, ticket_id: str) -> Optional[AgentSessionModel]:
    """
    Opens the session for a newly synced ticket and drafts the first proposal.
    A failed draft leaves the ticket in the queue and the session as FAILED.
    """
    if not app_config.SHORE_AGENT_ENABLED:
        return None

    ticket = db.query(TicketModel).filter(TicketModel.id == ticket_id).first()
    if not ticket:
        return None

    existing = db.query(AgentSessionModel).filter(AgentSessionModel.ticket_id == ticket_id).first()
    if existing:
        return existing

    session = AgentSessionModel(id=uuid7_str(), ticket_id=ticket_id, status="WAITING")
    db.add(session)
    db.flush()

    try:
        msg = run_proposal(db, session, ticket)
        log_shore_action(
            db,
            action="agent_proposed",
            user_id="agent",
            target_id=ticket_id,
            details={"session_id": session.id, "version": msg.version, "model": msg.model},
        )
    except AgentUnavailableError as e:
        session.status = "FAILED"
        db.add(AgentMessageModel(
            id=uuid7_str(),
            session_id=session.id,
            role="system",
            kind="status",
            body=str(e),
        ))
        db.commit()
        logger.warning("Agent session %s failed for ticket %s: %s", session.id, ticket_id, e)
        return session

    db.commit()
    _notify_channels(db, session, ticket)
    return session


def start_sessions_for_tickets(ticket_ids: List[str]) -> None:
    """Background entry point after /sync/push commits. Owns its DB session."""
    if not app_config.SHORE_AGENT_ENABLED or not ticket_ids:
        return
    from db import SessionLocal

    with SessionLocal() as db:
        for tid in ticket_ids:
            try:
                start_session_for_ticket(db, tid)
            except Exception as e:  # never break other tickets
                logger.error("Agent session start failed for %s: %s", tid, e, exc_info=True)
                db.rollback()


# ---------------------------------------------------------------------------
# Reviewer actions (every write goes through existing shore routes)
# ---------------------------------------------------------------------------

def _get_session(db: Session, session_id: str) -> AgentSessionModel:
    from fastapi import HTTPException

    session = db.query(AgentSessionModel).filter(AgentSessionModel.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail={"error": "Agent session not found"})
    return session


def _reviewer_msg(db: Session, session_id: str, kind: str, body: str = "") -> None:
    db.add(AgentMessageModel(
        id=uuid7_str(), session_id=session_id, role="reviewer", kind=kind, body=body,
    ))


def agree_session(db: Session, session_id: str, user: Any, keep_lesson: bool = True) -> AgentSessionModel:
    """
    Applies the proposed decision through the existing accept/reject routes and,
    if kept, saves the lesson as DRAFT. Does NOT publish.
    """
    from fastapi import HTTPException
    from routes.tickets_routes import accept_ticket, reject_ticket, RejectPayload
    from routes.learnings_routes import create_shore_learning, LearningCreateRequest

    session = _get_session(db, session_id)
    if session.status != "WAITING":
        raise HTTPException(status_code=409, detail={"error": f"Session is {session.status}, not WAITING"})
    proposal = latest_proposal(db, session_id)
    if not proposal or not proposal.payload:
        raise HTTPException(status_code=409, detail={"error": "No proposal to agree with"})

    payload = proposal.payload
    decision = payload.get("decision", "accept")

    if decision == "reject":
        reject_ticket(
            ticket_id=session.ticket_id,
            payload=RejectPayload(
                reason=payload.get("reject_reason_code") or "out_of_scope",
                note=payload.get("decision_reason", ""),
            ),
            user=user,
            db=db,
        )
    else:
        accept_ticket(ticket_id=session.ticket_id, user=user, db=db)

    if keep_lesson and decision != "reject" and payload.get("lesson"):
        lesson = payload["lesson"]
        learning = create_shore_learning(
            req=LearningCreateRequest(
                title=lesson.get("title", "Fleet safety lesson"),
                context=lesson.get("context", ""),
                situation=lesson.get("situation", ""),
                do_points=lesson.get("do_points") or [],
                dont_points=lesson.get("dont_points") or [],
                check_question={
                    "q": lesson.get("check_question", ""),
                    "options": lesson.get("check_options") or [],
                    "answer_index": int(lesson.get("check_answer_index") or 0),
                },
                audience={
                    "mode": payload.get("audience_mode", "all"),
                    "vessel_ids": payload.get("audience_vessel_ids") or [],
                },
                rank_filter=payload.get("rank_filter", "all"),
                priority=lesson.get("priority", "normal"),
                ai_drafted_fields=[
                    "title", "context", "situation", "do_points",
                    "dont_points", "check_question",
                ],
                source_ticket_id=session.ticket_id,
            ),
            db=db,
        )
        session.learning_id = learning["id"]

    session.status = "AGREED"
    _reviewer_msg(db, session_id, "agree", f"Agreed with proposal v{proposal.version}")
    log_shore_action(
        db,
        action="agent_agreed",
        user_id=_user_id(user),
        target_id=session.ticket_id,
        details={"session_id": session_id, "version": proposal.version, "decision": decision},
    )
    db.commit()
    db.refresh(session)
    return session


def disagree_session(db: Session, session_id: str, user: Any, note: str = "") -> AgentSessionModel:
    """Drops the proposal. The ticket is untouched and stays where it was."""
    session = _get_session(db, session_id)
    session.status = "DISMISSED"
    _reviewer_msg(db, session_id, "disagree", note or "Reviewer will decide without the agent.")
    log_shore_action(
        db,
        action="agent_disagreed",
        user_id=_user_id(user),
        target_id=session.ticket_id,
        details={"session_id": session_id, "note": note},
    )
    db.commit()
    db.refresh(session)
    return session


def redo_session(
    db: Session, session_id: str, user: Any, note: Optional[str]
) -> AgentSessionModel:
    """Suggest (with note) or regenerate (without). Appends a new proposal version."""
    from fastapi import HTTPException

    session = _get_session(db, session_id)
    if session.status in ("AGREED", "DISMISSED"):
        raise HTTPException(status_code=409, detail={"error": f"Session is {session.status}"})
    ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail={"error": "Ticket not found"})

    kind = "suggest" if note else "regenerate"
    _reviewer_msg(db, session_id, kind, note or "Generate a fresh draft.")
    session.status = "CHANGES_REQUESTED"
    db.flush()

    try:
        msg = run_proposal(db, session, ticket, reviewer_note=note)
    except AgentUnavailableError as e:
        db.add(AgentMessageModel(
            id=uuid7_str(), session_id=session_id, role="system", kind="status", body=str(e),
        ))
        db.commit()
        raise HTTPException(status_code=503, detail={"error": str(e), "code": "agent_unavailable"})

    log_shore_action(
        db,
        action="agent_redo",
        user_id=_user_id(user),
        target_id=session.ticket_id,
        details={"session_id": session_id, "version": msg.version, "note": note},
    )
    db.commit()
    db.refresh(session)
    return session


def publish_session_learning(db: Session, session_id: str, user: Any) -> Dict[str, Any]:
    """Second confirm. Only works after Agree, and uses the existing publish path."""
    from fastapi import HTTPException
    from routes.learnings_routes import publish_learning

    session = _get_session(db, session_id)
    if session.status != "AGREED" or not session.learning_id:
        raise HTTPException(
            status_code=409,
            detail={"error": "Publish needs an agreed session with a saved lesson draft"},
        )
    result = publish_learning(learning_id=session.learning_id, db=db)
    log_shore_action(
        db,
        action="agent_published",
        user_id=_user_id(user),
        target_id=session.learning_id,
        details={"session_id": session_id, "ticket_id": session.ticket_id},
    )
    db.commit()
    return result


def ask_session(db: Session, session_id: str, user: Any, text: str) -> AgentMessageModel:
    """
    Free-text request inside a session.
    Status questions answer immediately; assessment and new-lesson requests do
    the work and then wait for Agree.
    """
    from fastapi import HTTPException

    session = _get_session(db, session_id)
    ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail={"error": "Ticket not found"})

    _reviewer_msg(db, session_id, "status", text)
    lowered = text.lower()

    if any(k in lowered for k in ("lesson", "learning", "content", "draft")):
        session.status = "CHANGES_REQUESTED"
        db.flush()
        try:
            msg = run_proposal(db, session, ticket, reviewer_note=text)
        except AgentUnavailableError as e:
            db.commit()
            raise HTTPException(status_code=503, detail={"error": str(e), "code": "agent_unavailable"})
        db.commit()
        return msg

    if any(k in lowered for k in ("assess", "analysis", "analyse", "analyze")):
        from services.shore_ai_service import generate_ticket_analysis

        result = generate_ticket_analysis(_sanitized_ticket(ticket))
        analysis = result.get("analysis", {})
        msg = AgentMessageModel(
            id=uuid7_str(),
            session_id=session_id,
            role="agent",
            kind="assessment",
            body=str(analysis.get("summary", "")),
            payload=analysis,
            model=result.get("model"),
        )
        db.add(msg)
        db.commit()
        return msg

    # Read-only status answer, computed from the database.
    vessel = db.query(VesselModel).filter(VesselModel.id == ticket.vessel_id).first()
    open_new = db.query(TicketModel).filter(TicketModel.shore_status == "NEW").count()
    in_review = db.query(TicketModel).filter(TicketModel.shore_status == "IN_REVIEW").count()
    vessel_open = (
        db.query(TicketModel)
        .filter(TicketModel.vessel_id == ticket.vessel_id, TicketModel.shore_status == "NEW")
        .count()
    )
    body = (
        f"This ticket is {ticket.shore_status} on shore and {ticket.onboard_status} on board. "
        f"Fleet queue: {open_new} new, {in_review} in review. "
        f"{(vessel.name if vessel else ticket.vessel_id)} has {vessel_open} new ticket(s). "
        "I can also run a new assessment or draft a new lesson."
    )
    msg = AgentMessageModel(
        id=uuid7_str(), session_id=session_id, role="agent", kind="status", body=body,
    )
    db.add(msg)
    db.commit()
    return msg


def _user_id(user: Any) -> str:
    if hasattr(user, "id"):
        return str(user.id)
    if isinstance(user, dict):
        return str(user.get("sub") or user.get("id") or "shore_reviewer")
    return str(user)


# ---------------------------------------------------------------------------
# Serialization + channel notify
# ---------------------------------------------------------------------------

def serialize_session(db: Session, session: AgentSessionModel, with_messages: bool = True) -> Dict[str, Any]:
    ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
    ticket_no = None
    vessel_name = None
    ticket_title = None
    if ticket:
        num_part = "".join(filter(str.isdigit, ticket.id))[:4] or "0042"
        v_prefix = (ticket.vessel_id.replace("v-", "").replace("MV-", "").replace("-", "")[:4]).upper() or "CORA"
        ticket_no = f"BCN-{v_prefix}-{num_part.zfill(4)}"
        vessel = db.query(VesselModel).filter(VesselModel.id == ticket.vessel_id).first()
        vessel_name = vessel.name if vessel else ticket.vessel_id
        ticket_title = ticket.title

    proposal = latest_proposal(db, session.id)
    result: Dict[str, Any] = {
        "id": session.id,
        "ticket_id": session.ticket_id,
        "ticket_no": ticket_no,
        "ticket_title": ticket_title,
        "vessel_name": vessel_name,
        "status": session.status,
        "learning_id": session.learning_id,
        "proposal_version": proposal.version if proposal else None,
        "model": proposal.model if proposal else None,
        "proposal": proposal.payload if proposal else None,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "updated_at": session.updated_at.isoformat() if session.updated_at else None,
    }
    if with_messages:
        messages = (
            db.query(AgentMessageModel)
            .filter(AgentMessageModel.session_id == session.id)
            .order_by(AgentMessageModel.created_at.asc())
            .all()
        )
        result["messages"] = [
            {
                "id": m.id,
                "role": m.role,
                "kind": m.kind,
                "body": m.body,
                "payload": m.payload,
                "version": m.version,
                "model": m.model,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in messages
        ]
    return result


def _notify_channels(db: Session, session: AgentSessionModel, ticket: TicketModel) -> None:
    """Best-effort proposal cards to Teams/WhatsApp. Never blocks the session."""
    try:
        from services.notify import notify_proposal

        notify_proposal(serialize_session(db, session, with_messages=False))
    except Exception as e:
        logger.warning("Channel notification failed for session %s: %s", session.id, e)

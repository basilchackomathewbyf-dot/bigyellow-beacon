"""
Shore Agent Sessions
One session per near-miss ticket. The agent writes a proposal (accept/reject,
field suggestions, an anonymous reply, an audience, and a lesson draft) and
then waits. Only a shore reviewer can agree, disagree, ask for a redo, or
publish. The agent has no tool that writes.

Privacy: the prompt never receives reporter_ref, crew names, or vessel
identity beyond what the reviewer already sees on the ticket.

No deterministic fallback here: if Gemini/Vertex is unreachable after five
tries the session is stored as FAILED and the reviewer is told. A canned
"accept and publish" is worse than no proposal.
"""

import json
import time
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
from config import GEMINI_MODEL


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
    withhold: bool = Field(False, description="True when the report must not be answered")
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
        "If the report is abusive, harassing, sexual, pornographic, or not a safety",
        "report, set withhold to true and leave every other field empty. Do not",
        "describe that text. A real near-miss about an injury stays allowed.",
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

PROPOSAL_ATTEMPTS = 5
_RETRY_DELAYS = (1, 2, 4, 8)
_last_attempt_count = 0


def _retry_sleep(seconds: float) -> None:
    time.sleep(seconds)


def _model_error() -> Optional[str]:
    from services import shore_ai_service

    return shore_ai_service._LAST_CLOUD_ERROR


def _permanent_model_error(error: Optional[str]) -> bool:
    """Auth and bad-request failures will not clear on a retry."""
    if not error:
        return False
    text = error.lower()
    return any(
        token in text
        for token in ("401", "403", "api key", "permission_denied", "invalid_argument")
    )


def _busy_reason(error: Optional[str]) -> str:
    if not error:
        return "The model did not answer."
    text = error.lower()
    if "503" in text or "unavailable" in text or "high demand" in text:
        return "Gemini is busy (high demand)."
    if "429" in text or "resource_exhausted" in text:
        return "Gemini rate limit."
    if "no text" in text:
        return "Gemini returned an empty answer."
    return "The model did not answer."


def _unreachable_message() -> str:
    if _last_attempt_count <= 0:
        return "The agent model is unreachable. No proposal was made."
    noun = "try" if _last_attempt_count == 1 else "tries"
    return (
        f"The agent model is unreachable after {_last_attempt_count} {noun}. "
        f"{_busy_reason(_model_error())} No proposal was made."
    )


def _generate_proposal(prompt: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Returns (payload, model_label) or (None, None). Tests monkeypatch this."""
    global _last_attempt_count
    if not _cloud_configured():
        _last_attempt_count = 0
        return None, None
    last_error: Optional[str] = None
    for attempt in range(1, PROPOSAL_ATTEMPTS + 1):
        _last_attempt_count = attempt
        raw = _gemini_generate_json(prompt, AgentProposalSchema, temperature=0.3)
        last_error = _model_error()
        if raw:
            try:
                parsed = AgentProposalSchema.model_validate(json.loads(raw))
            except (json.JSONDecodeError, ValidationError) as e:
                logger.warning("Agent proposal failed validation: %s", e)
                last_error = str(e)
            else:
                from services.gemini_client_factory import model_prefix

                model_label = model_prefix() + GEMINI_MODEL
                return parsed.model_dump(), model_label
        if attempt >= PROPOSAL_ATTEMPTS or _permanent_model_error(last_error):
            break
        delay = _RETRY_DELAYS[min(attempt - 1, len(_RETRY_DELAYS) - 1)]
        logger.warning(
            "Agent model unavailable (attempt %s/%s). Retrying in %ss. %s",
            attempt,
            PROPOSAL_ATTEMPTS,
            delay,
            last_error,
        )
        _retry_sleep(delay)
    logger.warning("Agent model still unavailable after %s tries: %s", _last_attempt_count, last_error)
    return None, None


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

    from services.content_screen import ContentBlocked, record_content_block, screen_report

    screened = screen_report("\n".join(
        str(getattr(ticket, key) or "")
        for key in ("title", "description", "immediate_action", "hazard_type", "location_on_board")
    ))
    if screened.blocked:
        record_content_block(db, ticket, screened.category, "agent")
        raise ContentBlocked(screened.category)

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
        raise AgentUnavailableError(_unreachable_message())
    if payload.get("withhold"):
        record_content_block(db, ticket, "not_safety", "agent")
        raise ContentBlocked("not_safety")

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
    from services.runtime_settings import agent_enabled

    if not agent_enabled():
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

    from services.content_screen import BLOCKED_NOTE, ContentBlocked

    try:
        msg = run_proposal(db, session, ticket)
        log_shore_action(
            db,
            action="agent_proposed",
            user_id="agent",
            target_id=ticket_id,
            details={"session_id": session.id, "version": msg.version, "model": msg.model},
        )
    except ContentBlocked:
        session.status = "FAILED"
        db.add(AgentMessageModel(
            id=uuid7_str(),
            session_id=session.id,
            role="system",
            kind="status",
            body=BLOCKED_NOTE,
        ))
        db.commit()
        return session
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
    from services.runtime_settings import agent_enabled

    if not agent_enabled() or not ticket_ids:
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


def _reviewer_msg(
    db: Session,
    session_id: str,
    kind: str,
    body: str = "",
    source: str = "dashboard",
    activity_id: Optional[str] = None,
) -> None:
    payload: Dict[str, Any] = {"source": source}
    if activity_id:
        payload["teams_activity_id"] = activity_id
    db.add(AgentMessageModel(
        id=uuid7_str(),
        session_id=session_id,
        role="reviewer",
        kind=kind,
        body=body,
        payload=payload,
    ))


def _ticket_label(db: Session, session: AgentSessionModel) -> str:
    from services.ticket_numbers import ticket_no_for

    ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
    if not ticket:
        return session.ticket_id
    return ticket_no_for(ticket)


def _from_where(source: str) -> str:
    return "Teams" if source == "teams" else "Beacon Dashboard"


def _mirror_teams(db: Session, session: AgentSessionModel, text: str, *, proposal: bool = False) -> None:
    """Post a short update into Teams. A new draft also posts the proposal card."""
    from services.runtime_settings import teams_enabled

    if not teams_enabled():
        return
    try:
        from services.notify.teams import send_teams_proposal, send_teams_text

        send_teams_text(text)
        if proposal:
            send_teams_proposal(serialize_session(db, session, with_messages=False))
    except Exception:
        logger.warning("Teams update failed for session %s", session.id)


def agree_session(
    db: Session,
    session_id: str,
    user: Any,
    keep_lesson: bool = True,
    source: str = "dashboard",
    activity_id: Optional[str] = None,
) -> AgentSessionModel:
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
    _reviewer_msg(
        db, session_id, "agree", f"Agreed with proposal v{proposal.version}",
        source=source, activity_id=activity_id,
    )
    log_shore_action(
        db,
        action="agent_agreed",
        user_id=_user_id(user),
        target_id=session.ticket_id,
        details={"session_id": session_id, "version": proposal.version, "decision": decision},
    )
    db.commit()
    db.refresh(session)
    lesson = " The lesson is saved as a draft and is not published." if session.learning_id else ""
    _mirror_teams(
        db,
        session,
        f"Closed {_ticket_label(db, session)} from {_from_where(source)}. "
        f"Agreed with the proposal. The decision is applied.{lesson}",
    )
    return session


def disagree_session(
    db: Session,
    session_id: str,
    user: Any,
    note: str = "",
    source: str = "dashboard",
    activity_id: Optional[str] = None,
) -> AgentSessionModel:
    """Drops the proposal. The ticket is untouched and stays where it was."""
    session = _get_session(db, session_id)
    session.status = "DISMISSED"
    _reviewer_msg(
        db, session_id, "disagree", note or "Reviewer will decide without the agent.",
        source=source, activity_id=activity_id,
    )
    log_shore_action(
        db,
        action="agent_disagreed",
        user_id=_user_id(user),
        target_id=session.ticket_id,
        details={"session_id": session_id, "note": note},
    )
    db.commit()
    db.refresh(session)
    note_bit = f" Note: {note}." if note else ""
    _mirror_teams(
        db,
        session,
        f"Closed {_ticket_label(db, session)} from {_from_where(source)}. "
        f"Disagreed with the proposal. The ticket is unchanged.{note_bit}",
    )
    return session


def redo_session(
    db: Session,
    session_id: str,
    user: Any,
    note: Optional[str],
    source: str = "dashboard",
    activity_id: Optional[str] = None,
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
    prior_status = session.status
    _reviewer_msg(
        db, session_id, kind, note or "Generate a fresh draft.",
        source=source, activity_id=activity_id,
    )
    session.status = "CHANGES_REQUESTED"
    db.flush()

    from services.content_screen import BLOCKED_NOTE, ContentBlocked

    try:
        msg = run_proposal(db, session, ticket, reviewer_note=note)
    except ContentBlocked:
        session.status = "FAILED"
        db.add(AgentMessageModel(
            id=uuid7_str(), session_id=session_id, role="system", kind="status", body=BLOCKED_NOTE,
        ))
        db.commit()
        _mirror_teams(
            db, session,
            f"Could not continue {_ticket_label(db, session)} from {_from_where(source)}. {BLOCKED_NOTE}",
        )
        raise HTTPException(status_code=422, detail={"error": BLOCKED_NOTE, "code": "content_blocked"})
    except AgentUnavailableError as e:
        session.status = prior_status
        db.add(AgentMessageModel(
            id=uuid7_str(), session_id=session_id, role="system", kind="status", body=str(e),
        ))
        db.commit()
        _mirror_teams(
            db, session,
            f"Could not continue {_ticket_label(db, session)} from {_from_where(source)}. {e}",
        )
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
    change = f" Asked for this change: {note}." if note else ""
    _mirror_teams(
        db,
        session,
        f"Continuing {_ticket_label(db, session)} from {_from_where(source)}.{change} "
        "The revised proposal is below.",
        proposal=True,
    )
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
    _mirror_teams(
        db,
        session,
        f"{_ticket_label(db, session)} from Beacon Dashboard. The lesson was published.",
    )
    return result


def ask_session(
    db: Session,
    session_id: str,
    user: Any,
    text: str,
    source: str = "dashboard",
    activity_id: Optional[str] = None,
) -> AgentMessageModel:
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

    _reviewer_msg(db, session_id, "status", text, source=source, activity_id=activity_id)
    lowered = text.lower()

    if any(k in lowered for k in ("lesson", "learning", "content", "draft")):
        session.status = "CHANGES_REQUESTED"
        db.flush()
        from services.content_screen import BLOCKED_NOTE, ContentBlocked

        try:
            msg = run_proposal(db, session, ticket, reviewer_note=text)
        except ContentBlocked:
            session.status = "FAILED"
            db.add(AgentMessageModel(
                id=uuid7_str(), session_id=session_id, role="system", kind="status", body=BLOCKED_NOTE,
            ))
            db.commit()
            _mirror_teams(
                db, session,
                f"Could not continue {_ticket_label(db, session)} from {_from_where(source)}. {BLOCKED_NOTE}",
            )
            raise HTTPException(status_code=422, detail={"error": BLOCKED_NOTE, "code": "content_blocked"})
        except AgentUnavailableError as e:
            db.commit()
            _mirror_teams(
                db, session,
                f"Could not continue {_ticket_label(db, session)} from {_from_where(source)}. {e}",
            )
            raise HTTPException(status_code=503, detail={"error": str(e), "code": "agent_unavailable"})
        db.commit()
        db.refresh(session)
        _mirror_teams(
            db,
            session,
            f"Continuing {_ticket_label(db, session)} from {_from_where(source)}. "
            "The revised proposal is below.",
            proposal=True,
        )
        return msg

    if any(k in lowered for k in ("assess", "analysis", "analyse", "analyze")):
        from services.shore_ai_service import generate_ticket_analysis

        from services.content_screen import BLOCKED_NOTE, record_content_block

        result = generate_ticket_analysis(_sanitized_ticket(ticket))
        if result.get("withheld"):
            record_content_block(db, ticket, result.get("category") or "not_safety", "analysis")
            body = BLOCKED_NOTE
            analysis = {}
        else:
            analysis = result.get("analysis", {})
            body = str(analysis.get("summary", ""))
        msg = AgentMessageModel(
            id=uuid7_str(),
            session_id=session_id,
            role="agent",
            kind="assessment",
            body=body,
            payload=analysis,
            model=result.get("model"),
        )
        db.add(msg)
        db.commit()
        _mirror_teams(db, session, f"{_ticket_label(db, session)} from {_from_where(source)}. {body}")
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
    _mirror_teams(db, session, f"{_ticket_label(db, session)} from {_from_where(source)}. {body}")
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
    from contract.models import to_utc_iso
    from db_models import LearningModel
    from services.ticket_numbers import ensure_ticket_numbers, ticket_no_for

    ensure_ticket_numbers(db)
    ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
    ticket_no = None
    vessel_name = None
    ticket_title = None
    photos: list[str] = []
    if ticket:
        ticket_no = ticket_no_for(ticket)
        vessel = db.query(VesselModel).filter(VesselModel.id == ticket.vessel_id).first()
        vessel_name = vessel.name if vessel else ticket.vessel_id
        ticket_title = ticket.title
        refs = ticket.media_refs if isinstance(ticket.media_refs, list) else []
        photos = []
        for ref in refs:
            url = ref.get("url") if isinstance(ref, dict) else ref if isinstance(ref, str) else ""
            if not url:
                continue
            lower = str(url).lower()
            if lower.endswith((".mp3", ".wav", ".m4a", ".aac")) or "_audio" in lower:
                continue
            photos.append(str(url))

    lesson_media: list = []
    if session.learning_id:
        learning = db.query(LearningModel).filter(LearningModel.id == session.learning_id).first()
        if learning and isinstance(learning.media, list):
            lesson_media = learning.media

    proposal = latest_proposal(db, session.id)
    error = None
    if session.status == "FAILED":
        failed = (
            db.query(AgentMessageModel)
            .filter(
                AgentMessageModel.session_id == session.id,
                AgentMessageModel.role == "system",
            )
            .order_by(AgentMessageModel.created_at.desc())
            .first()
        )
        error = failed.body if failed and failed.body else None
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
        "error": error,
        "photos": photos,
        "lesson_media": lesson_media,
        "created_at": to_utc_iso(session.created_at),
        "updated_at": to_utc_iso(session.updated_at),
    }
    if with_messages:
        messages = (
            db.query(AgentMessageModel)
            .filter(AgentMessageModel.session_id == session.id)
            .order_by(AgentMessageModel.created_at.asc(), AgentMessageModel.id.asc())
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
                "created_at": to_utc_iso(m.created_at),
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

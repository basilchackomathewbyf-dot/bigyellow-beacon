"""
Shore Agent Session Routes
One session per near-miss ticket. The agent proposes; a shore reviewer decides.

- GET  /agent/status                     (no auth: just the on/off flags)
- GET  /agent/sessions                   (list)
- GET  /agent/sessions/{id}              (thread with messages)
- POST /agent/sessions/{id}/agree        (apply decision + save lesson as DRAFT)
- POST /agent/sessions/{id}/disagree     (dismiss; ticket untouched)
- POST /agent/sessions/{id}/suggest      (redo with a required note)
- POST /agent/sessions/{id}/regenerate   (redo without a note)
- POST /agent/sessions/{id}/publish      (second confirm; sends lesson to ships)
- POST /agent/sessions/{id}/ask          (status question, assessment, or new lesson)
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

import config as app_config
from contract.enums import Role
from db import get_db
from db_models import AgentSessionModel
from security import require_shore_role
from services import agent_chat_service, agent_service

router = APIRouter(prefix="/agent", tags=["Shore Agent Sessions"])

_reviewer = require_shore_role(Role.SHORE_REVIEWER, Role.SHORE_ADMIN)


def _require_enabled() -> None:
    from services.runtime_settings import agent_enabled

    if not agent_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "Agent sessions are disabled (SHORE_AGENT_ENABLED=false)",
                "code": "agent_disabled",
            },
        )


class SuggestPayload(BaseModel):
    note: str


class DisagreePayload(BaseModel):
    note: Optional[str] = ""


class AgreePayload(BaseModel):
    keep_lesson: Optional[bool] = True


class AskPayload(BaseModel):
    text: str


class ChatPayload(BaseModel):
    message: str
    session_id: Optional[str] = None


def _require_tool_token(request: Request) -> None:
    expected = app_config.SHORE_AGENT_TOOL_TOKEN
    if not expected or request.headers.get("X-Agent-Tool-Token") != expected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "Not found"})


@router.get("/status")
def agent_status():
    """Lightweight flags for clients. No ticket data, no auth needed."""
    from services.runtime_settings import agent_enabled, teams_enabled, whatsapp_enabled

    return {
        "agent": "on" if agent_enabled() else "off",
        "teams": "on" if teams_enabled() else "off",
        "whatsapp": "on" if whatsapp_enabled() else "off",
    }


@router.get("/sessions")
def list_sessions(
    session_status: Optional[str] = Query(None, alias="status"),
    user: Any = Depends(_reviewer),
    db: Session = Depends(get_db),
):
    _require_enabled()
    query = db.query(AgentSessionModel)
    if session_status:
        query = query.filter(AgentSessionModel.status == session_status.upper())
    sessions = query.order_by(AgentSessionModel.created_at.desc()).all()
    return [agent_service.serialize_session(db, s, with_messages=False) for s in sessions]


@router.get("/sessions/{session_id}")
def get_session(session_id: str, user: Any = Depends(_reviewer), db: Session = Depends(get_db)):
    _require_enabled()
    session = agent_service._get_session(db, session_id)
    return agent_service.serialize_session(db, session, with_messages=True)


@router.post("/sessions/{session_id}/agree")
def agree(
    session_id: str,
    payload: Optional[AgreePayload] = None,
    user: Any = Depends(_reviewer),
    db: Session = Depends(get_db),
):
    """Applies the proposed decision via the existing accept/reject routes and
    saves the lesson as DRAFT. Publishing stays a separate confirm."""
    _require_enabled()
    keep = payload.keep_lesson if payload and payload.keep_lesson is not None else True
    session = agent_service.agree_session(db, session_id, user, keep_lesson=keep)
    return agent_service.serialize_session(db, session, with_messages=True)


@router.post("/sessions/{session_id}/disagree")
def disagree(
    session_id: str,
    payload: Optional[DisagreePayload] = None,
    user: Any = Depends(_reviewer),
    db: Session = Depends(get_db),
):
    _require_enabled()
    session = agent_service.disagree_session(db, session_id, user, note=(payload.note if payload else ""))
    return agent_service.serialize_session(db, session, with_messages=True)


@router.post("/sessions/{session_id}/suggest")
def suggest(
    session_id: str,
    payload: SuggestPayload,
    user: Any = Depends(_reviewer),
    db: Session = Depends(get_db),
):
    """Send the proposal back with a note. The ticket does not change."""
    _require_enabled()
    if not payload.note or not payload.note.strip():
        raise HTTPException(status_code=422, detail={"error": "A note describing what to change is required"})
    session = agent_service.redo_session(db, session_id, user, note=payload.note.strip())
    return agent_service.serialize_session(db, session, with_messages=True)


@router.post("/sessions/{session_id}/regenerate")
def regenerate(session_id: str, user: Any = Depends(_reviewer), db: Session = Depends(get_db)):
    """A fresh draft with no reviewer note."""
    _require_enabled()
    session = agent_service.redo_session(db, session_id, user, note=None)
    return agent_service.serialize_session(db, session, with_messages=True)


@router.post("/sessions/{session_id}/publish")
def publish(session_id: str, user: Any = Depends(_reviewer), db: Session = Depends(get_db)):
    """Second confirm: the only step that queues the lesson for other vessels."""
    _require_enabled()
    return agent_service.publish_session_learning(db, session_id, user)


@router.post("/sessions/{session_id}/ask")
def ask(
    session_id: str,
    payload: AskPayload,
    user: Any = Depends(_reviewer),
    db: Session = Depends(get_db),
):
    """Status questions answer immediately; assessment and new-lesson requests
    do the work, then wait for Agree."""
    _require_enabled()
    if not payload.text or not payload.text.strip():
        raise HTTPException(status_code=422, detail={"error": "Text is required"})
    msg = agent_service.ask_session(db, session_id, user, payload.text.strip())
    session = agent_service._get_session(db, session_id)
    result: Dict[str, Any] = agent_service.serialize_session(db, session, with_messages=True)
    result["reply_message_id"] = msg.id
    return result


@router.post("/chat")
async def chat(
    payload: ChatPayload,
    user: Any = Depends(_reviewer),
    db: Session = Depends(get_db),
):
    """Common dashboard chatbot. One root agent, memory stored after each turn."""
    _require_enabled()
    if not payload.message or not payload.message.strip():
        raise HTTPException(status_code=422, detail={"error": "Message is required"})
    user_id = agent_service._user_id(user)
    try:
        return await agent_chat_service.run_chat_turn(
            user_id=user_id,
            message=payload.message.strip(),
            session_id=payload.session_id,
            db=db,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": str(exc), "code": "agent_unavailable"},
        ) from exc


@router.get("/tools/queue")
def tool_queue(request: Request, db: Session = Depends(get_db)):
    _require_tool_token(request)
    from app.tools import bind_shore_db, fleet_queue_status, reset_shore_db

    token = bind_shore_db(db)
    try:
        return fleet_queue_status()
    finally:
        reset_shore_db(token)


@router.get("/tools/ticket")
def tool_ticket(request: Request, q: str = Query(""), db: Session = Depends(get_db)):
    _require_tool_token(request)
    from app.tools import bind_shore_db, reset_shore_db, ticket_brief

    token = bind_shore_db(db)
    try:
        return ticket_brief(q)
    finally:
        reset_shore_db(token)


@router.get("/tools/similar")
def tool_similar(request: Request, hazard: str = Query(""), db: Session = Depends(get_db)):
    _require_tool_token(request)
    from app.tools import bind_shore_db, reset_shore_db, similar_reports

    token = bind_shore_db(db)
    try:
        return similar_reports(hazard)
    finally:
        reset_shore_db(token)

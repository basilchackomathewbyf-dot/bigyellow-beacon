"""Apply a Teams card click or typed reply through the dashboard review path."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from db_models import AgentMessageModel, AgentSessionModel, ShoreUserModel, TicketModel
from logging_config import logger
from services import agent_service
from services.notify.teams_text import parse_teams_text, strip_mentions
from services.ticket_numbers import ticket_no_for


def sender_email(activity: Dict[str, Any]) -> str:
    sender = activity.get("from") or {}
    return str(sender.get("email") or sender.get("userPrincipalName") or "").strip()


def reviewer_for_email(db: Session, email: str) -> Optional[ShoreUserModel]:
    if not email:
        return None
    return (
        db.query(ShoreUserModel)
        .filter(ShoreUserModel.email == email)
        .filter(ShoreUserModel.role.in_(["shore_reviewer", "shore_admin"]))
        .first()
    )


def find_duplicate(db: Session, activity_id: str) -> Optional[AgentMessageModel]:
    if not activity_id:
        return None
    rows = (
        db.query(AgentMessageModel)
        .filter(AgentMessageModel.role == "reviewer")
        .order_by(AgentMessageModel.created_at.desc())
        .limit(200)
        .all()
    )
    for row in rows:
        payload = row.payload if isinstance(row.payload, dict) else {}
        if payload.get("teams_activity_id") == activity_id:
            return row
    return None


def _open_sessions(db: Session) -> List[AgentSessionModel]:
    return (
        db.query(AgentSessionModel)
        .filter(AgentSessionModel.status.in_(("WAITING", "CHANGES_REQUESTED")))
        .order_by(AgentSessionModel.created_at.desc())
        .all()
    )


def resolve_sessions(db: Session, ref: str) -> List[AgentSessionModel]:
    """Match a typed ticket number, sequence, or session id to open proposals."""
    ref = (ref or "").strip()
    open_rows = _open_sessions(db)
    if not ref:
        return open_rows
    exact = db.query(AgentSessionModel).filter(AgentSessionModel.id == ref).first()
    if exact:
        return [exact]
    wanted = ref.upper()
    digits = ref.lstrip("0") or "0"
    matched: List[AgentSessionModel] = []
    for session in open_rows:
        ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
        if not ticket:
            continue
        number = ticket_no_for(ticket)
        seq = number.rsplit("-", 1)[-1]
        if number.upper() == wanted or seq == ref or seq.lstrip("0") == digits:
            matched.append(session)
    return matched


def _activity_parts(activity: Dict[str, Any]) -> Dict[str, str]:
    value = activity.get("value") if isinstance(activity.get("value"), dict) else {}
    if value.get("action"):
        return {
            "action": str(value.get("action") or "").lower(),
            "ref": str(value.get("session_id") or ""),
            "note": str(value.get("note") or "").strip(),
        }
    parsed = parse_teams_text(str(activity.get("text") or ""))
    return {"action": parsed["action"], "ref": parsed["ref"], "note": parsed["note"]}


def _clarify(reason: str) -> Dict[str, Any]:
    from services.notify.teams import send_teams_text

    send_teams_text(reason)
    return {"result": reason, "applied": False}


def apply_signed_action(db: Session, token: str, note: str = "") -> Optional[Dict[str, Any]]:
    """
    Apply a button from a Workflow card. The signed token is the permission:
    Teams does not send the clicker's email for a webhook card. The action
    still runs as a shore reviewer, and the same token is applied once.
    """
    from services.notify.teams_links import action_activity_id, read_action_token

    parsed = read_action_token(token)
    if not parsed:
        return None
    activity_id = action_activity_id(token, note if parsed["action"] == "suggest" else "")
    if find_duplicate(db, activity_id):
        return {
            "result": "Already applied. No second change was made.",
            "applied": False,
            "duplicate": True,
        }
    user = (
        db.query(ShoreUserModel)
        .filter(ShoreUserModel.role == "shore_reviewer")
        .first()
        or db.query(ShoreUserModel).filter(ShoreUserModel.role == "shore_admin").first()
    )
    if not user:
        return {"result": "Beacon has no shore reviewer account.", "applied": False}
    activity = {
        "id": activity_id,
        "type": "message",
        "from": {"email": user.email},
        "value": {
            "action": parsed["action"],
            "session_id": parsed["session_id"],
            "note": note.strip(),
        },
    }
    return handle_teams_activity(db, activity)


def handle_teams_activity(db: Session, activity: Dict[str, Any]) -> Dict[str, Any]:
    """
    Run one Teams review action. Posts the confirmation back to Teams.
    The same activity id is applied once.
    """
    from services.notify.teams import remember_conversation, send_teams_text

    if activity.get("type") in ("conversationUpdate", "installationUpdate"):
        remember_conversation(activity)
        return {"result": "Beacon is in this chat.", "applied": False}
    remember_conversation(activity)

    activity_id = str(activity.get("id") or "")
    prior = find_duplicate(db, activity_id)
    if prior:
        result = "Already applied. No second change was made."
        send_teams_text(result)
        return {"result": result, "applied": False, "duplicate": True}

    email = sender_email(activity)
    user = reviewer_for_email(db, email)
    if not user:
        return _clarify(
            "Beacon did not apply that. The sender is not a shore reviewer."
            if email else
            "Beacon did not apply that. This Teams account has no reviewer email."
        )

    parts = _activity_parts(activity)
    action, ref, note = parts["action"], parts["ref"], parts["note"]
    if not action:
        question = strip_mentions(str(activity.get("text") or ""))
        if not question:
            return _clarify(
                "Which action? Reply with agree, disagree, something else, or generate again, "
                "and the ticket number. Example: regenerate BCN-PACI-0035 with a shorter lesson."
            )
        matches = resolve_sessions(db, ref) if ref else _open_sessions(db)
        if len(matches) != 1:
            if not matches:
                return _clarify(
                    "Beacon has no open proposal to continue. "
                    "Reply with a ticket number, for example BCN-PACI-0035."
                )
            numbers = []
            for open_session in matches[:5]:
                ticket = db.query(TicketModel).filter(TicketModel.id == open_session.ticket_id).first()
                numbers.append(ticket_no_for(ticket) if ticket else open_session.id)
            return _clarify("Which proposal should I continue? " + ", ".join(numbers) + ".")
        try:
            agent_service.ask_session(
                db, matches[0].id, user, question, source="teams", activity_id=activity_id,
            )
        except HTTPException as exc:
            detail = exc.detail.get("error") if isinstance(exc.detail, dict) else str(exc.detail)
            if exc.status_code == 409:
                send_teams_text(f"Already decided. No second change was made. {detail}")
            return {"result": detail, "applied": False}
        return {"result": "Answered in Teams.", "applied": True, "session_id": matches[0].id}
    if action == "suggest" and not note:
        return _clarify("What should change? Reply with the ticket number and the change you want.")

    matches = resolve_sessions(db, ref)
    if len(matches) != 1:
        if not matches:
            return _clarify(
                f"Beacon could not find an open proposal for {ref or 'that message'}. "
                "Reply with the ticket number, for example BCN-PACI-0035."
            )
        numbers = []
        for session in matches[:5]:
            ticket = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
            numbers.append(ticket_no_for(ticket) if ticket else session.id)
        return _clarify(
            "Which proposal? More than one is waiting: " + ", ".join(numbers) + "."
        )

    session = matches[0]
    try:
        if action == "agree":
            agent_service.agree_session(db, session.id, user, source="teams", activity_id=activity_id)
            result = "Agreed in Teams. The decision is applied and the lesson is a draft. It is not published."
        elif action == "disagree":
            agent_service.disagree_session(db, session.id, user, note=note, source="teams", activity_id=activity_id)
            result = "Disagreed in Teams. The ticket is unchanged."
        elif action in ("suggest", "regenerate"):
            agent_service.redo_session(
                db, session.id, user, note or None, source="teams", activity_id=activity_id,
            )
            result = "Generating again. The revised proposal is below."
        else:
            return _clarify("Beacon did not recognise that action. Use agree, disagree, something else, or generate again.")
    except HTTPException as exc:
        detail = exc.detail.get("error") if isinstance(exc.detail, dict) else str(exc.detail)
        if exc.status_code == 409:
            result = f"Already decided. No second change was made. {detail}"
            send_teams_text(result)
            return {"result": result, "applied": False}
        return {"result": detail, "applied": False}

    logger.info("Teams action %s on session %s", action, session.id)
    return {"result": result, "applied": True, "session_id": session.id}

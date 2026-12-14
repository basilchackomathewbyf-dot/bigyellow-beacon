"""
Inbound chat-channel webhooks for agent sessions.

- POST /channels/teams     Adaptive Card submit or "agree <id>" style text
- GET  /channels/whatsapp  Cloud API verification handshake
- POST /channels/whatsapp  Cloud API message webhook

Every action requires the sender to map to a shore reviewer or admin account.
Unknown senders get no action. The handlers call the same agent_service
functions the dashboard uses; nothing here writes directly.
"""

from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

import config as app_config
from db import get_db
from db_models import AgentSessionModel, ShoreUserModel
from logging_config import logger
from services import agent_service

router = APIRouter(prefix="/channels", tags=["Agent Chat Channels"])

ACTIONS = ("agree", "disagree", "suggest", "regenerate", "publish", "ask")


def _require(flag: bool, name: str) -> None:
    if not flag:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": f"{name} channel is disabled", "code": "channel_disabled"},
        )
    from services.runtime_settings import agent_enabled

    if not agent_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Agent sessions are disabled (SHORE_AGENT_ENABLED=false)", "code": "agent_disabled"},
        )


def _reviewer_by_email(db: Session, email: str) -> ShoreUserModel:
    user = (
        db.query(ShoreUserModel)
        .filter(ShoreUserModel.email == email)
        .filter(ShoreUserModel.role.in_(["shore_reviewer", "shore_admin"]))
        .first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Sender is not a shore reviewer. No action taken."},
        )
    return user


def _parse_text_command(text: str) -> Tuple[str, Optional[str], str]:
    """'agree <session_id> [note]' -> (action, session_id, note)."""
    parts = text.strip().split(None, 2)
    if parts and parts[0].lower() in ACTIONS:
        action = parts[0].lower()
        session_id = parts[1] if len(parts) > 1 else None
        note = parts[2] if len(parts) > 2 else ""
        return action, session_id, note
    return "", None, text.strip()


def _latest_waiting_session(db: Session) -> Optional[AgentSessionModel]:
    return (
        db.query(AgentSessionModel)
        .filter(AgentSessionModel.status == "WAITING")
        .order_by(AgentSessionModel.created_at.desc())
        .first()
    )


def _run_action(
    db: Session, user: ShoreUserModel, action: str, session_id: str, note: str
) -> Dict[str, Any]:
    if action == "agree":
        session = agent_service.agree_session(db, session_id, user)
        return {"result": f"Agreed. Ticket decision applied; lesson saved as DRAFT ({session.learning_id or 'none'}). Not published."}
    if action == "disagree":
        agent_service.disagree_session(db, session_id, user, note=note)
        return {"result": "Dismissed. The ticket is unchanged; decide it in the dashboard."}
    if action == "suggest":
        if not note:
            raise HTTPException(status_code=422, detail={"error": "suggest needs a note: suggest <session_id> <what to change>"})
        agent_service.redo_session(db, session_id, user, note=note)
        return {"result": "Sent back. A new draft is ready for review."}
    if action == "regenerate":
        agent_service.redo_session(db, session_id, user, note=None)
        return {"result": "A fresh draft is ready for review."}
    if action == "publish":
        agent_service.publish_session_learning(db, session_id, user)
        return {"result": "Published. The lesson is queued for the targeted vessels."}
    if action == "ask":
        msg = agent_service.ask_session(db, session_id, user, note or "status")
        return {"result": msg.body or "Done."}
    raise HTTPException(status_code=422, detail={"error": f"Unknown action '{action}'"})


# ─── TEAMS ───────────────────────────────────────────────────────────────────

@router.post("/teams")
@router.post("/teams/bot")
async def teams_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Teams bot messaging endpoint and Adaptive Card submit.
    Card clicks and typed replies use the same review actions as the dashboard.
    """
    from services.runtime_settings import teams_enabled
    from services.notify.teams_review import handle_teams_activity

    _require(teams_enabled(), "Teams")
    activity = await request.json()
    if not isinstance(activity, dict):
        raise HTTPException(status_code=422, detail={"error": "Teams activity must be an object"})
    return handle_teams_activity(db, activity)


@router.get("/teams/act", response_class=HTMLResponse)
def teams_card_action(token: str = "", db: Session = Depends(get_db)):
    """Open a signed button from a Workflow card and post the result back to Teams."""
    from services.runtime_settings import teams_enabled
    from services.notify.teams_links import read_action_token, result_page, suggest_page
    from services.notify.teams_review import apply_signed_action
    from services.ticket_numbers import ticket_no_for

    _require(teams_enabled(), "Teams")
    parsed = read_action_token(token)
    if not parsed:
        raise HTTPException(status_code=403, detail={"error": "This Teams link is not valid."})
    if parsed["action"] == "suggest":
        from db_models import TicketModel

        label = parsed["session_id"]
        session = db.query(AgentSessionModel).filter(AgentSessionModel.id == parsed["session_id"]).first()
        if session:
            row = db.query(TicketModel).filter(TicketModel.id == session.ticket_id).first()
            if row:
                label = ticket_no_for(row)
        return HTMLResponse(suggest_page(token, label))
    result = apply_signed_action(db, token, "")
    if result is None:
        raise HTTPException(status_code=403, detail={"error": "This Teams link is not valid."})
    return HTMLResponse(result_page("Beacon", str(result.get("result") or "Done.")))


@router.post("/teams/act", response_class=HTMLResponse)
def teams_card_action_note(
    token: str = Form(""),
    note: str = Form(""),
    db: Session = Depends(get_db),
):
    from services.runtime_settings import teams_enabled
    from services.notify.teams_links import result_page
    from services.notify.teams_review import apply_signed_action

    _require(teams_enabled(), "Teams")
    if not note.strip():
        return HTMLResponse(result_page("Beacon", "What should change? Go back and add a note."), status_code=422)
    result = apply_signed_action(db, token, note)
    if result is None:
        raise HTTPException(status_code=403, detail={"error": "This Teams link is not valid."})
    return HTMLResponse(result_page("Beacon", str(result.get("result") or "Done.")))


@router.get("/teams/media/{token}")
def teams_card_media(token: str):
    """Serve a ship photo to Teams. The token only allows a local upload path."""
    import httpx

    from services.notify.teams_links import read_media_token

    url = read_media_token(token)
    if not url:
        raise HTTPException(status_code=404, detail={"error": "Media link is not valid."})
    try:
        with httpx.Client(timeout=15, follow_redirects=False) as client:
            res = client.get(url)
    except Exception:
        raise HTTPException(status_code=404, detail={"error": "Media is not available."})
    if res.status_code != 200 or not res.content:
        raise HTTPException(status_code=404, detail={"error": "Media is not available."})
    media_type = res.headers.get("content-type", "application/octet-stream").split(";")[0]
    if not media_type.startswith("image/") and not media_type.startswith("video/"):
        raise HTTPException(status_code=404, detail={"error": "Media is not available."})
    return Response(content=res.content, media_type=media_type)


# ─── WHATSAPP ────────────────────────────────────────────────────────────────

@router.get("/whatsapp")
def whatsapp_verify(
    hub_mode: str = Query("", alias="hub.mode"),
    hub_challenge: str = Query("", alias="hub.challenge"),
    hub_verify_token: str = Query("", alias="hub.verify_token"),
):
    """Meta webhook verification handshake."""
    from services.runtime_settings import whatsapp_enabled, whatsapp_verify_token

    _require(whatsapp_enabled(), "WhatsApp")
    if hub_mode == "subscribe" and hub_verify_token == whatsapp_verify_token():
        return int(hub_challenge) if hub_challenge.isdigit() else hub_challenge
    raise HTTPException(status_code=403, detail={"error": "Verification token mismatch"})


@router.post("/whatsapp")
async def whatsapp_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Meta Cloud API message webhook. Commands:
      agree <session_id> | disagree <session_id> | suggest <session_id> <note>
      regenerate <session_id> | publish <session_id> | ask <session_id> <text>
    A plain text reply is treated as Suggest on the newest waiting session.
    """
    from services.runtime_settings import whatsapp_enabled

    _require(whatsapp_enabled(), "WhatsApp")
    payload = await request.json()

    # Standard Cloud API envelope
    try:
        messages = payload["entry"][0]["changes"][0]["value"].get("messages") or []
    except (KeyError, IndexError, TypeError):
        messages = []
    if not messages:
        return {"status": "ignored"}

    from services.notify.whatsapp import reviewer_email_for_number, send_whatsapp_text

    msg = messages[0]
    sender_number = msg.get("from") or ""
    text = (msg.get("text") or {}).get("body") or ""

    email = reviewer_email_for_number(sender_number)
    if not email:
        logger.warning("WhatsApp message from unmapped number ignored")
        return {"status": "ignored"}
    user = _reviewer_by_email(db, email)

    action, session_id, note = _parse_text_command(text)
    if not action:
        session = _latest_waiting_session(db)
        if not session:
            send_whatsapp_text(sender_number, "No agent session is waiting. Nothing to apply this to.")
            return {"status": "ok"}
        action, session_id = "suggest", session.id
        note = text.strip()

    if not session_id:
        send_whatsapp_text(sender_number, "Which session? Use: agree <session_id>")
        return {"status": "ok"}

    try:
        result = _run_action(db, user, action, session_id, note)
        send_whatsapp_text(sender_number, result["result"])
    except HTTPException as e:
        detail = e.detail.get("error") if isinstance(e.detail, dict) else str(e.detail)
        send_whatsapp_text(sender_number, f"Could not do that: {detail}")
    return {"status": "ok"}

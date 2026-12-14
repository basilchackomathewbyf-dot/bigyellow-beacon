"""Tools for the Beacon shore agent.

Read-only. A tool never accepts, rejects, or publishes. Reporter identity
is never read or returned. When the agent runs inside shore-api, tools use
the request database. On Agent Runtime they call shore-api over HTTP.
"""

from __future__ import annotations

import os
from contextvars import ContextVar
from typing import Any, Optional

import httpx

_db: ContextVar[Any] = ContextVar("beacon_agent_db", default=None)


def bind_shore_db(db: Any):
    """Use this database for tool reads during one agent turn."""
    return _db.set(db)


def reset_shore_db(token) -> None:
    _db.reset(token)


def _shore_url() -> str:
    return os.getenv("SHORE_API_URL", "").rstrip("/")


def _tool_headers() -> dict:
    token = os.getenv("SHORE_AGENT_TOOL_TOKEN", "")
    return {"X-Agent-Tool-Token": token} if token else {}


def _remote_get(path: str, params: Optional[dict] = None) -> dict:
    base = _shore_url()
    if not base or not os.getenv("SHORE_AGENT_TOOL_TOKEN"):
        return {
            "status": "error",
            "message": "Shore data is not connected. Set SHORE_API_URL and SHORE_AGENT_TOOL_TOKEN.",
        }
    try:
        response = httpx.get(f"{base}{path}", params=params, headers=_tool_headers(), timeout=20)
    except httpx.HTTPError as exc:
        return {"status": "error", "message": f"Shore API is unreachable: {exc}"}
    if response.status_code >= 400:
        return {"status": "error", "message": f"Shore API returned {response.status_code}."}
    return response.json()


def _ticket_no(ticket, vessel_id: str) -> str:
    _ = vessel_id
    from services.ticket_numbers import ticket_no_for

    return ticket_no_for(ticket)


def _public_ticket(ticket) -> dict:
    action = ticket.assigned_action if isinstance(ticket.assigned_action, dict) else {}
    if action.get("content_blocks"):
        return {
            "ticket_no": _ticket_no(ticket, ticket.vessel_id),
            "status": "withheld",
            "message": "This report was recorded. No analysis, reply, lesson, or image was generated.",
        }
    return {
        "ticket_no": _ticket_no(ticket, ticket.vessel_id),
        "title": ticket.title,
        "hazard_type": ticket.hazard_type,
        "ism_category": ticket.ism_category,
        "location_on_board": ticket.location_on_board,
        "severity": ticket.severity,
        "description": ticket.description,
        "immediate_action": ticket.immediate_action,
        "shore_status": ticket.shore_status,
        "onboard_status": ticket.onboard_status,
        "vessel_id": ticket.vessel_id,
    }


def fleet_queue_status() -> dict:
    """Count near-miss tickets waiting on shore. No vessel names of reporters."""
    db = _db.get()
    if db is None:
        return _remote_get("/agent/tools/queue")
    from db_models import TicketModel

    new_count = db.query(TicketModel).filter(TicketModel.shore_status == "NEW").count()
    in_review = db.query(TicketModel).filter(TicketModel.shore_status == "IN_REVIEW").count()
    return {"status": "success", "new": new_count, "in_review": in_review}


def ticket_brief(query: str) -> dict:
    """Look up one near-miss by ticket number, id, or title words. Sanitized fields only."""
    query = (query or "").strip()
    if not query:
        return {"status": "error", "message": "The query is empty: ask which ticket to look up."}
    db = _db.get()
    if db is None:
        return _remote_get("/agent/tools/ticket", {"q": query})
    from db_models import TicketModel

    rows = db.query(TicketModel).all()
    needle = query.lower()
    matches = [
        row
        for row in rows
        if needle in (row.id or "").lower()
        or needle in (row.title or "").lower()
        or needle in _ticket_no(row, row.vessel_id).lower()
    ]
    if not matches:
        return {"status": "error", "message": f"No ticket matched {query!r}."}
    return {"status": "success", "tickets": [_public_ticket(row) for row in matches[:5]]}


def similar_reports(hazard_type: str) -> dict:
    """List other fleet tickets with the same hazard type. Sanitized fields only."""
    hazard_type = (hazard_type or "").strip()
    if not hazard_type:
        return {"status": "error", "message": "hazard_type is empty."}
    db = _db.get()
    if db is None:
        return _remote_get("/agent/tools/similar", {"hazard": hazard_type})
    from db_models import TicketModel

    rows = (
        db.query(TicketModel)
        .filter(TicketModel.hazard_type == hazard_type)
        .limit(5)
        .all()
    )
    if not rows:
        return {"status": "error", "message": f"No tickets with hazard {hazard_type!r}."}
    return {"status": "success", "tickets": [_public_ticket(row) for row in rows]}

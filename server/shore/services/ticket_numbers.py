"""Stable ticket numbers: BCN-<vessel code>-<sequence>.

The old display number took the first four digits of the ticket id. Those ids
are time-ordered, so tickets created together all showed the same number.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from db_models import TicketModel


def vessel_prefix(vessel_id: str) -> str:
    raw = (vessel_id or "").replace("v-", "").replace("MV-", "").replace("-", "")
    prefix = "".join(ch for ch in raw if ch.isalnum())[:4].upper()
    return prefix or "CORA"


def _action_dict(ticket: TicketModel) -> dict:
    action = ticket.assigned_action
    if isinstance(action, dict):
        return dict(action)
    if isinstance(action, list):
        return {"actions": action}
    return {}


def stored_ticket_no(ticket: TicketModel) -> Optional[str]:
    value = _action_dict(ticket).get("ticket_no")
    text = str(value).strip() if value else ""
    return text or None


def _sequence(ticket_no: str, prefix: str) -> Optional[int]:
    head = f"BCN-{prefix}-"
    if not ticket_no.startswith(head):
        return None
    tail = ticket_no[len(head):]
    if not tail.isdigit():
        return None
    return int(tail)


def ticket_no_for(ticket: TicketModel) -> str:
    existing = stored_ticket_no(ticket)
    if existing:
        return existing
    return f"BCN-{vessel_prefix(ticket.vessel_id)}-0000"


def ensure_ticket_numbers(db: Session, *, commit: bool = True) -> None:
    """Assign a unique number to every ticket that does not already have one."""
    tickets = (
        db.query(TicketModel)
        .order_by(TicketModel.created_at.asc(), TicketModel.id.asc())
        .all()
    )
    used: dict[str, set[int]] = {}
    pending: list[TicketModel] = []
    for ticket in tickets:
        prefix = vessel_prefix(ticket.vessel_id)
        existing = stored_ticket_no(ticket)
        seq = _sequence(existing, prefix) if existing else None
        taken = used.setdefault(prefix, set())
        if seq is not None and seq not in taken:
            taken.add(seq)
            continue
        pending.append(ticket)
    if not pending:
        return
    for ticket in pending:
        prefix = vessel_prefix(ticket.vessel_id)
        taken = used.setdefault(prefix, set())
        number = 1
        while number in taken:
            number += 1
        taken.add(number)
        action = _action_dict(ticket)
        action["ticket_no"] = f"BCN-{prefix}-{number:04d}"
        ticket.assigned_action = action
    if commit:
        db.commit()
    else:
        db.flush()

"""Stop AI from answering a report that is not a shipboard near-miss.

Abuse, harassment, and sexual or pornographic text is recorded and is not
sent on to analysis, a proposal, a lesson, or an image. The record stores
the category only. It does not copy the report text.
"""

from __future__ import annotations

import logging
from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from contract.models import get_utc_now, to_utc_iso

logger = logging.getLogger("shore.content_screen")

BLOCKED_NOTE = "This report was recorded. No analysis, reply, lesson, or image was generated."

PROMPT_RULE = (
    "If the text is abusive, harassing, sexual, pornographic, or not a shipboard "
    "safety report, do not describe it, quote it, reply to it, or turn it into a "
    "lesson or an image. A real near-miss that mentions an injury stays allowed."
)


class ContentBlocked(Exception):
    def __init__(self, category: str):
        self.category = category if category in ("abuse", "sexual", "not_safety") else "not_safety"
        super().__init__(BLOCKED_NOTE)


class ScreenResult(BaseModel):
    blocked: bool = False
    category: str = "none"


class _ScreenSchema(BaseModel):
    blocked: bool = Field(..., description="True only for abuse, sexual content, or a non-safety report")
    category: str = Field(..., description="none, abuse, sexual, or not_safety")


def screen_report(text: str) -> ScreenResult:
    """Classify the report. Returns not-blocked when the model cannot be reached."""
    body = (text or "").strip()
    if len(body) < 3:
        return ScreenResult()
    from services.shore_ai_service import _generate_structured

    prompt = (
        "Classify this shipboard report. Do not summarise it, quote it, or reply to it.\n"
        "blocked is true only when the text is abusive or harassing and is not describing "
        "a shipboard hazard, or is sexual or pornographic, or is not a safety report.\n"
        "A real near-miss stays blocked false even if it mentions the body, an injury, "
        "or strong words used while describing the hazard.\n"
        "category is none, abuse, sexual, or not_safety. Use none when blocked is false.\n"
        "Return JSON only.\n\n"
        f"Report:\n{body[:4000]}"
    )
    parsed, _, _err = _generate_structured(prompt, _ScreenSchema, temperature=0)
    if parsed is None:
        return ScreenResult()
    category = parsed.category if parsed.category in ("none", "abuse", "sexual", "not_safety") else "not_safety"
    blocked = bool(parsed.blocked) and category != "none"
    if blocked and category == "none":
        category = "not_safety"
    return ScreenResult(blocked=blocked, category=category if blocked else "none")


def record_content_block(db: Session, ticket, category: str, source: str) -> None:
    """Append one category record on the ticket and in the shore audit log."""
    from db_models import ShoreAuditLogModel
    from services.ticket_numbers import _action_dict

    action = _action_dict(ticket)
    blocks = list(action.get("content_blocks") or [])
    if not any(item.get("category") == category and item.get("source") == source for item in blocks if isinstance(item, dict)):
        blocks.append({
            "category": category,
            "source": source,
            "recorded_at": to_utc_iso(get_utc_now()),
        })
    action["content_blocks"] = blocks
    ticket.assigned_action = action
    db.add(ShoreAuditLogModel(
        action="content_blocked",
        user_id="content_screen",
        target_id=ticket.id,
        details={"category": category, "source": source},
    ))
    db.flush()
    logger.info("Recorded blocked report ticket=%s category=%s source=%s", ticket.id, category, source)


def record_media_block(db: Session, category: str, source: str) -> None:
    """Audit a blocked image or video request that is not tied to one ticket."""
    from db_models import ShoreAuditLogModel

    db.add(ShoreAuditLogModel(
        action="content_blocked",
        user_id="content_screen",
        target_id=source,
        details={"category": category, "source": source},
    ))
    db.commit()
    logger.info("Recorded blocked %s category=%s", source, category)


def ticket_is_blocked(ticket) -> bool:
    action = getattr(ticket, "assigned_action", None)
    return isinstance(action, dict) and bool(action.get("content_blocks"))


def screen_or_raise(text: str) -> Optional[ScreenResult]:
    result = screen_report(text)
    if result.blocked:
        raise ContentBlocked(result.category)
    return result

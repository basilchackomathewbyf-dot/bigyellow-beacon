"""
Channel adapters for agent sessions (Teams, WhatsApp).
Outbound: post the proposal card. Inbound is handled by routes/channel_routes.py,
which turns a button or reply into the same agent session actions.

Outbound content is the lesson text and lesson image URL only — never a ship
photo, never reporter_ref, never a crew name.
"""

from typing import Any, Dict

from logging_config import logger


def proposal_text(session: Dict[str, Any]) -> str:
    """One plain-text proposal summary shared by both channels."""
    proposal = session.get("proposal") or {}
    lesson = proposal.get("lesson") or {}
    lines = [
        f"Beacon agent proposal v{session.get('proposal_version') or 1} "
        f"for {session.get('ticket_no') or session.get('ticket_id')}",
        f"Vessel: {session.get('vessel_name') or '-'}",
        f"Report: {session.get('ticket_title') or '-'}",
        "",
        f"Decision: {proposal.get('decision', '-')} - {proposal.get('decision_reason', '')}",
        f"Audience: {proposal.get('audience_mode', '-')} ({proposal.get('rank_filter', 'all')})",
        f"Lesson: {lesson.get('title', '-')}",
    ]
    do_points = lesson.get("do_points") or []
    dont_points = lesson.get("dont_points") or []
    if do_points:
        lines.append("Do: " + "; ".join(do_points[:3]))
    if dont_points:
        lines.append("Don't: " + "; ".join(dont_points[:3]))
    lines += [
        "",
        f"AI generated - {session.get('model') or 'model unknown'}. Nothing is applied or",
        "published until a shore reviewer confirms.",
        f"Reply: agree {session['id']} | disagree {session['id']} | suggest {session['id']} <note> | regenerate {session['id']}",
    ]
    return "\n".join(lines)


def notify_proposal(session: Dict[str, Any]) -> None:
    """Best-effort fan-out to every enabled channel."""
    from services.runtime_settings import teams_enabled, whatsapp_enabled

    if teams_enabled():
        try:
            from services.notify.teams import send_teams_proposal

            send_teams_proposal(session)
        except Exception as e:
            logger.warning("Teams notify failed for session %s: %s", session.get("id"), e)
    if whatsapp_enabled():
        try:
            from services.notify.whatsapp import send_whatsapp_proposal

            send_whatsapp_proposal(session)
        except Exception as e:
            logger.warning("WhatsApp notify failed for session %s: %s", session.get("id"), e)

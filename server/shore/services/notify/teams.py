"""
Teams adapter: posts the agent proposal as an Adaptive Card to an incoming
webhook. Button submits come back through POST /channels/teams.
"""

from typing import Any, Dict

import httpx

import config as app_config
from logging_config import logger
from services.notify import proposal_text


def _card(session: Dict[str, Any]) -> Dict[str, Any]:
    proposal = session.get("proposal") or {}
    lesson = proposal.get("lesson") or {}
    sid = session["id"]
    body = [
        {
            "type": "TextBlock",
            "text": f"Beacon agent proposal - {session.get('ticket_no') or session.get('ticket_id')}",
            "weight": "Bolder",
            "size": "Medium",
        },
        {"type": "TextBlock", "text": proposal_text(session), "wrap": True},
    ]
    # Lesson image only (never a ship photo)
    media = lesson.get("image_url")
    if media:
        body.insert(1, {"type": "Image", "url": media, "altText": lesson.get("title", "Lesson image")})

    actions = [
        {"type": "Action.Submit", "title": "Agree", "data": {"action": "agree", "session_id": sid}},
        {"type": "Action.Submit", "title": "Disagree", "data": {"action": "disagree", "session_id": sid}},
        {"type": "Action.Submit", "title": "Send back with a note", "data": {"action": "suggest", "session_id": sid}},
        {"type": "Action.Submit", "title": "Generate again", "data": {"action": "regenerate", "session_id": sid}},
    ]
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": body,
                    "actions": actions,
                },
            }
        ],
    }


def send_teams_proposal(session: Dict[str, Any]) -> None:
    if not app_config.TEAMS_WEBHOOK_URL:
        logger.info("TEAMS_BOT_ENABLED but TEAMS_WEBHOOK_URL is empty; skipping card")
        return
    with httpx.Client(timeout=10) as client:
        res = client.post(app_config.TEAMS_WEBHOOK_URL, json=_card(session))
        if res.status_code >= 300:
            logger.warning("Teams webhook returned HTTP %s", res.status_code)


def send_teams_text(text: str) -> None:
    if not app_config.TEAMS_WEBHOOK_URL:
        return
    with httpx.Client(timeout=10) as client:
        client.post(app_config.TEAMS_WEBHOOK_URL, json={"text": text})

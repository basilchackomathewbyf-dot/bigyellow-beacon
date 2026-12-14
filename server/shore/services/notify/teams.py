"""
Teams adapter.

Outbound proposals go to the Workflow webhook saved in Settings, and to the
bot conversation when the bot has seen Beacon Agent Demo. Card actions and
typed replies come back through POST /channels/teams/bot.
"""

import os
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

import httpx

from logging_config import logger

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _public_base() -> str:
    """Https origin Teams can open. Env wins, then the teams_public settings row."""
    from config import SHORE_PUBLIC_URL

    raw = (os.getenv("SHORE_PUBLIC_URL") or SHORE_PUBLIC_URL or "").strip().rstrip("/")
    if not raw.startswith("https://"):
        raw = _stored_public_base()
    return raw if raw.startswith("https://") else ""


def _stored_public_base() -> str:
    try:
        from db import SessionLocal
        from db_models import ShoreSettingModel

        with SessionLocal() as db:
            row = db.query(ShoreSettingModel).filter(ShoreSettingModel.key == "teams_public").first()
            value = row.value if row and isinstance(row.value, dict) else {}
            return str(value.get("url") or "").strip().rstrip("/")
    except Exception:
        return ""


def absolute_media_url(url: str) -> str:
    """Turn a stored media path into an absolute URL. Teams may still be unable to fetch it."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if raw.startswith("https://") or raw.startswith("http://"):
        return raw
    base = _public_base()
    if base and raw.startswith("/"):
        return urljoin(base + "/", raw.lstrip("/"))
    return ""


def teams_can_fetch(url: str) -> bool:
    """Teams downloads images from the cloud, so localhost and plain http never render."""
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return False
    if host in _LOCAL_HOSTS or host.endswith(".local") or host.endswith(".localhost"):
        return False
    if host.startswith("10.") or host.startswith("192.168.") or host.startswith("172."):
        return False
    return True


def _local_media(url: str) -> bool:
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host not in {"localhost", "127.0.0.1"}:
        return False
    if parsed.port not in (None, 8000, 8001):
        return False
    return path.startswith("/uploads/") or path.startswith("/media/")


def card_media_url(url: str) -> str:
    """Public https URL, or a signed shore link when the file is only on this machine."""
    absolute = absolute_media_url(url)
    if teams_can_fetch(absolute):
        return absolute
    base = _public_base()
    if absolute and _local_media(absolute) and base:
        from services.notify.teams_links import media_token

        return f"{base}/api/v1/channels/teams/media/{media_token(absolute)}"
    return ""


def _media_urls(session: Dict[str, Any]) -> tuple[List[str], List[str], bool]:
    images: List[str] = []
    videos: List[str] = []
    hidden = False
    for url in session.get("photos") or []:
        absolute = card_media_url(str(url))
        if absolute:
            images.append(absolute)
        elif str(url).strip():
            hidden = True
    for item in session.get("lesson_media") or []:
        if not isinstance(item, dict):
            continue
        absolute = card_media_url(str(item.get("url") or ""))
        if not absolute:
            if item.get("url"):
                hidden = True
            continue
        if item.get("kind") == "video":
            videos.append(absolute)
        else:
            images.append(absolute)
    return images[:3], videos[:1], hidden


def _bullets(points: List[Any]) -> str:
    lines = [str(point).strip() for point in points if str(point).strip()]
    return "\n".join(f"• {line}" for line in lines[:4])


def _audience(proposal: Dict[str, Any]) -> str:
    mode = str(proposal.get("audience_mode") or "all")
    rank = str(proposal.get("rank_filter") or "all")
    mode_label = {
        "all": "All vessels",
        "none": "This vessel",
        "vessels": "Selected vessels",
    }.get(mode, mode.replace("_", " "))
    rank_label = "all ranks" if rank in ("", "all") else rank.replace("_", " ")
    return f"{mode_label} · {rank_label}"


def _decision_label(proposal: Dict[str, Any]) -> str:
    decision = str(proposal.get("decision") or "review").replace("_", " ")
    return decision[:1].upper() + decision[1:] if decision else "Review"


def _actions(session_id: str) -> List[Dict[str, Any]]:
    """Workflow cards cannot receive Action.Submit. A public https host gets a signed link."""
    base = _public_base()
    if not base:
        return [
            {"type": "Action.Submit", "title": "Agree", "data": {"action": "agree", "session_id": session_id}},
            {"type": "Action.Submit", "title": "Disagree", "data": {"action": "disagree", "session_id": session_id}},
            {
                "type": "Action.ShowCard",
                "title": "Something else",
                "card": {
                    "type": "AdaptiveCard",
                    "body": [{
                        "type": "Input.Text",
                        "id": "note",
                        "placeholder": "What should change?",
                        "isMultiline": True,
                    }],
                    "actions": [{
                        "type": "Action.Submit",
                        "title": "Send",
                        "data": {"action": "suggest", "session_id": session_id},
                    }],
                },
            },
            {"type": "Action.Submit", "title": "Generate again", "data": {"action": "regenerate", "session_id": session_id}},
        ]
    from services.notify.teams_links import make_action_token

    def link(action: str) -> str:
        return f"{base}/api/v1/channels/teams/act?token={make_action_token(session_id, action)}"

    return [
        {"type": "Action.OpenUrl", "title": "Agree", "url": link("agree")},
        {"type": "Action.OpenUrl", "title": "Disagree", "url": link("disagree")},
        {"type": "Action.OpenUrl", "title": "Something else", "url": link("suggest")},
        {"type": "Action.OpenUrl", "title": "Generate again", "url": link("regenerate")},
    ]


def proposal_card(session: Dict[str, Any]) -> Dict[str, Any]:
    proposal = session.get("proposal") or {}
    lesson = proposal.get("lesson") if isinstance(proposal.get("lesson"), dict) else {}
    sid = session["id"]
    ticket = session.get("ticket_no") or session.get("ticket_id") or sid
    version = session.get("proposal_version") or 1
    body: List[Dict[str, Any]] = [
        {
            "type": "TextBlock",
            "text": f"Beacon proposal · {ticket}",
            "weight": "Bolder",
            "size": "Medium",
            "wrap": True,
        },
        {
            "type": "TextBlock",
            "text": f"Proposal v{version}",
            "isSubtle": True,
            "spacing": "None",
            "size": "Small",
        },
    ]
    images, videos, hidden_media = _media_urls(session)
    for url in images:
        body.append({
            "type": "Image",
            "url": url,
            "altText": "Report photo",
            "size": "Stretch",
        })
    for url in videos:
        body.append({
            "type": "TextBlock",
            "text": f"[Watch the lesson video]({url})",
            "wrap": True,
        })
    if hidden_media and not images and not videos:
        body.append({
            "type": "TextBlock",
            "text": "The photo is on the agent session in Beacon Dashboard.",
            "wrap": True,
            "isSubtle": True,
            "size": "Small",
        })
    body.append({
        "type": "FactSet",
        "facts": [
            {"title": "Vessel", "value": str(session.get("vessel_name") or "—")},
            {"title": "Report", "value": str(session.get("ticket_title") or "—")},
            {"title": "Decision", "value": _decision_label(proposal)},
            {"title": "Audience", "value": _audience(proposal)},
        ],
    })
    reason = str(proposal.get("decision_reason") or "").strip()
    if reason:
        body.append({"type": "TextBlock", "text": reason, "wrap": True})
    title = str(lesson.get("title") or "").strip()
    if title:
        body.append({
            "type": "TextBlock",
            "text": title,
            "weight": "Bolder",
            "wrap": True,
            "spacing": "Medium",
        })
    situation = str(lesson.get("situation") or lesson.get("context") or "").strip()
    if situation:
        body.append({"type": "TextBlock", "text": situation, "wrap": True, "spacing": "None"})
    do_text = _bullets(lesson.get("do_points") or [])
    dont_text = _bullets(lesson.get("dont_points") or [])
    columns = []
    if do_text:
        columns.append({
            "type": "Column",
            "width": "stretch",
            "items": [
                {"type": "TextBlock", "text": "Do", "weight": "Bolder", "color": "Good"},
                {"type": "TextBlock", "text": do_text, "wrap": True},
            ],
        })
    if dont_text:
        columns.append({
            "type": "Column",
            "width": "stretch",
            "items": [
                {"type": "TextBlock", "text": "Don't", "weight": "Bolder", "color": "Attention"},
                {"type": "TextBlock", "text": dont_text, "wrap": True},
            ],
        })
    if columns:
        body.append({"type": "ColumnSet", "columns": columns, "spacing": "Medium"})
    model = str(session.get("model") or "model unknown")
    body.append({
        "type": "TextBlock",
        "text": f"AI generated · {model}. Nothing is applied or published until you confirm.",
        "wrap": True,
        "isSubtle": True,
        "size": "Small",
        "spacing": "Medium",
    })
    return _envelope(body, _actions(sid))


def message_card(text: str) -> Dict[str, Any]:
    """A short Adaptive Card. The Workflow posts this shape and drops a plain text body."""
    body = [
        {"type": "TextBlock", "text": "Beacon", "weight": "Bolder"},
        {"type": "TextBlock", "text": (text or "").strip()[:3500], "wrap": True},
    ]
    return _envelope(body, [])


def _envelope(body: List[Dict[str, Any]], actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    content: Dict[str, Any] = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
    }
    if actions:
        content["actions"] = actions
    return {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": content,
        }],
    }


def _post_webhook(payload: Dict[str, Any]) -> None:
    from services.runtime_settings import teams_webhook_url

    webhook = teams_webhook_url()
    if not webhook:
        logger.info("Teams webhook URL is empty; card was not posted")
        return
    try:
        with httpx.Client(timeout=15) as client:
            res = client.post(webhook, json=payload)
        if res.status_code >= 300:
            logger.warning("Teams webhook returned HTTP %s", res.status_code)
        else:
            logger.info("Teams card posted")
    except Exception:
        logger.warning("Teams webhook post failed")


def send_teams_proposal(session: Dict[str, Any]) -> None:
    card = proposal_card(session)
    _post_webhook(card)
    _post_bot(card)


def send_teams_text(text: str) -> None:
    card = message_card(text)
    _post_webhook(card)
    _post_bot(card)


def remember_conversation(activity: Dict[str, Any]) -> None:
    """Keep the Beacon Agent Demo conversation so the bot can reply later."""
    conversation = activity.get("conversation") or {}
    service_url = str(activity.get("serviceUrl") or "").strip()
    conversation_id = str(conversation.get("id") or "").strip()
    if not (service_url and conversation_id):
        return
    from contract.models import get_utc_now
    from db import SessionLocal
    from db_models import ShoreSettingModel

    stored = {
        "service_url": service_url.rstrip("/"),
        "conversation_id": conversation_id,
        "tenant_id": str((activity.get("channelData") or {}).get("tenant", {}).get("id") or ""),
    }
    with SessionLocal() as db:
        row = db.query(ShoreSettingModel).filter(ShoreSettingModel.key == "teams_bot").first()
        if row is None:
            db.add(ShoreSettingModel(key="teams_bot", value=stored, updated_at=get_utc_now()))
        else:
            row.value = stored
            row.updated_at = get_utc_now()
        db.commit()


def _bot_conversation() -> Optional[Dict[str, str]]:
    from db import SessionLocal
    from db_models import ShoreSettingModel

    with SessionLocal() as db:
        row = db.query(ShoreSettingModel).filter(ShoreSettingModel.key == "teams_bot").first()
        value = row.value if row and isinstance(row.value, dict) else None
    if not value:
        return None
    if not (value.get("service_url") and value.get("conversation_id")):
        return None
    return value


def _bot_token() -> str:
    from config import TEAMS_BOT_APP_ID, TEAMS_BOT_APP_PASSWORD

    app_id = (TEAMS_BOT_APP_ID or "").strip()
    password = (TEAMS_BOT_APP_PASSWORD or "").strip()
    if not (app_id and password):
        return ""
    with httpx.Client(timeout=15) as client:
        res = client.post(
            "https://login.microsoftonline.com/botframework.com/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": app_id,
                "client_secret": password,
                "scope": "https://api.botframework.com/.default",
            },
        )
        if res.status_code >= 300:
            logger.warning("Teams bot token request returned HTTP %s", res.status_code)
            return ""
        return str(res.json().get("access_token") or "")


def _post_bot(payload: Dict[str, Any]) -> None:
    conversation = _bot_conversation()
    token = _bot_token() if conversation else ""
    if not (conversation and token):
        return
    url = f"{conversation['service_url']}/v3/conversations/{conversation['conversation_id']}/activities"
    with httpx.Client(timeout=15) as client:
        res = client.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
        if res.status_code >= 300:
            logger.warning("Teams bot reply returned HTTP %s", res.status_code)

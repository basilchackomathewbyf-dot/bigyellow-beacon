"""Signed links for Teams workflow cards.

A Workflow webhook can post a card, but it does not send button clicks back.
When shore has a public https address, each button opens a signed link. The
link is checked, the reviewer action runs, and the result is posted into the
same chat as another card.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from html import escape
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from logging_config import logger

_TOKEN_TTL_SECONDS = 7 * 24 * 60 * 60
_ACTIONS = {"agree", "disagree", "suggest", "regenerate"}


def link_secret() -> str:
    """Secret stays in shore_settings. It is never written to git or returned by Settings."""
    import secrets

    from contract.models import get_utc_now
    from db import SessionLocal
    from db_models import ShoreSettingModel

    with SessionLocal() as db:
        row = db.query(ShoreSettingModel).filter(ShoreSettingModel.key == "teams_link_secret").first()
        value = row.value if row and isinstance(row.value, dict) else {}
        secret = str(value.get("secret") or "")
        if secret:
            return secret
        secret = secrets.token_urlsafe(32)
        stored = {"secret": secret}
        if row is None:
            db.add(ShoreSettingModel(key="teams_link_secret", value=stored, updated_at=get_utc_now()))
        else:
            row.value = stored
            row.updated_at = get_utc_now()
        db.commit()
        return secret


def _sign(payload: str) -> str:
    return hmac.new(link_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()


def _encode(data: Dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(token: str) -> Optional[Dict[str, Any]]:
    padded = token + "=" * (-len(token) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def make_action_token(session_id: str, action: str) -> str:
    exp = int(time.time()) + _TOKEN_TTL_SECONDS
    body = f"{session_id}|{action}|{exp}"
    return _encode({"s": session_id, "a": action, "e": exp, "sig": _sign(body)})


def read_action_token(token: str) -> Optional[Dict[str, str]]:
    data = _decode(token or "")
    if not data:
        return None
    session_id = str(data.get("s") or "")
    action = str(data.get("a") or "")
    try:
        exp = int(data.get("e") or 0)
    except (TypeError, ValueError):
        return None
    if action not in _ACTIONS or not session_id or exp < int(time.time()):
        return None
    expected = _sign(f"{session_id}|{action}|{exp}")
    if not hmac.compare_digest(expected, str(data.get("sig") or "")):
        return None
    return {"session_id": session_id, "action": action}


def media_token(url: str) -> str:
    exp = int(time.time()) + _TOKEN_TTL_SECONDS
    body = f"{url}|{exp}"
    return _encode({"u": url, "e": exp, "sig": _sign(body)})


def read_media_token(token: str) -> str:
    data = _decode(token or "")
    if not data:
        return ""
    url = str(data.get("u") or "")
    try:
        exp = int(data.get("e") or 0)
    except (TypeError, ValueError):
        return ""
    if exp < int(time.time()) or not _local_media_url(url):
        return ""
    expected = _sign(f"{url}|{exp}")
    if not hmac.compare_digest(expected, str(data.get("sig") or "")):
        return ""
    return url


def _local_media_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host not in {"localhost", "127.0.0.1"}:
        return False
    if parsed.port not in (None, 8000, 8001):
        return False
    return path.startswith("/uploads/") or path.startswith("/media/")


def action_activity_id(token: str, note: str = "") -> str:
    digest = hashlib.sha256(f"{token}|{note.strip()}".encode()).hexdigest()
    return f"card-{digest[:24]}"


def result_page(title: str, message: str) -> str:
    return _page(title, f"<p>{escape(message)}</p>")


def suggest_page(token: str, ticket: str) -> str:
    form = (
        f"<p>Proposal {escape(ticket)}. What should change?</p>"
        f"<form method=\"post\" action=\"/api/v1/channels/teams/act\">"
        f"<input type=\"hidden\" name=\"token\" value=\"{escape(token)}\">"
        f"<textarea name=\"note\" required placeholder=\"A shorter lesson\"></textarea>"
        f"<p><button type=\"submit\">Send to Beacon</button></p>"
        f"</form>"
    )
    return _page(f"Something else · {ticket}", form)


def _page(title: str, body: str) -> str:
    return (
        "<!doctype html><html><head>"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{escape(title)}</title>"
        "<style>"
        "body{font:16px/1.45 system-ui,sans-serif;margin:2rem auto;max-width:34rem;color:#14202b;padding:0 1rem}"
        "button{background:#0e7c66;color:#fff;border:0;border-radius:8px;padding:.7rem 1rem;font:inherit}"
        "textarea{width:100%;min-height:7rem;font:inherit;padding:.6rem}"
        "</style></head><body>"
        f"<h1>{escape(title)}</h1>{body}"
        "<p>You can close this tab. The reply is posted in Beacon Agent Demo.</p>"
        "</body></html>"
    )


def log_rejected_link() -> None:
    logger.info("Teams card link was rejected")

"""Live check that Teams or WhatsApp can be reached with the given credentials.

Teams posts one short message to the incoming webhook. WhatsApp reads the
phone number from the Cloud API and does not send a message.
"""

from __future__ import annotations

from typing import Any, Dict

import httpx


def check_connection(
    channel: str,
    *,
    webhook: str = "",
    phone_id: str = "",
    access_token: str = "",
) -> Dict[str, Any]:
    if channel == "teams":
        return _check_teams(webhook)
    if channel == "whatsapp":
        return _check_whatsapp(phone_id, access_token)
    return {"connected": False, "detail": "Choose Teams or WhatsApp first."}


def _check_teams(webhook: str) -> Dict[str, Any]:
    url = (webhook or "").strip()
    if not url.startswith("https://"):
        return {"connected": False, "detail": "Add an https Teams webhook URL."}
    try:
        with httpx.Client(timeout=10) as client:
            res = client.post(
                url,
                json={"text": "Beacon connection check. This channel can receive agent proposals."},
            )
    except httpx.HTTPError:
        return {"connected": False, "detail": "The Teams webhook could not be reached."}
    if res.status_code < 300:
        return {"connected": True, "detail": "Teams is connected. A short check message was posted."}
    return {"connected": False, "detail": f"Teams rejected the check (HTTP {res.status_code})."}


def _check_whatsapp(phone_id: str, token: str) -> Dict[str, Any]:
    phone_id = (phone_id or "").strip()
    token = (token or "").strip()
    if not phone_id or not token:
        return {"connected": False, "detail": "Add the phone number id and access token."}
    from services.runtime_settings import whatsapp_api_url

    url = f"{whatsapp_api_url().rstrip('/')}/{phone_id}"
    try:
        with httpx.Client(timeout=10) as client:
            res = client.get(
                url,
                params={"fields": "display_phone_number,verified_name"},
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError:
        return {"connected": False, "detail": "WhatsApp could not be reached."}
    if res.status_code == 200:
        body: Dict[str, Any] = {}
        try:
            parsed = res.json()
            if isinstance(parsed, dict):
                body = parsed
        except ValueError:
            body = {}
        name = str(body.get("verified_name") or "").strip()
        number = str(body.get("display_phone_number") or "").strip()
        if name and number:
            return {"connected": True, "detail": f"WhatsApp is connected as {name} ({number})."}
        return {"connected": True, "detail": "WhatsApp is connected."}
    if res.status_code in (401, 403):
        return {"connected": False, "detail": "WhatsApp rejected the access token."}
    return {"connected": False, "detail": f"WhatsApp rejected the check (HTTP {res.status_code})."}

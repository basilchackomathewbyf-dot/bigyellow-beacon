"""
WhatsApp Cloud API adapter: sends the proposal text to the configured reviewer
numbers. Replies come back through POST /channels/whatsapp.
"""

from typing import Any, Dict, List

import httpx

from logging_config import logger
from services.notify import proposal_text


def _notify_numbers() -> List[str]:
    from services.runtime_settings import whatsapp_notify_numbers

    return [n.strip() for n in whatsapp_notify_numbers().split(",") if n.strip()]


def reviewer_email_for_number(number: str) -> str:
    """Maps a WhatsApp sender to a shore reviewer email. Empty when unknown."""
    from services.runtime_settings import whatsapp_reviewer_map

    for pair in whatsapp_reviewer_map().split(","):
        if ":" not in pair:
            continue
        phone, email = pair.split(":", 1)
        if phone.strip().lstrip("+") == number.strip().lstrip("+"):
            return email.strip()
    return ""


def send_whatsapp_text(to_number: str, text: str) -> None:
    from services.runtime_settings import (
        whatsapp_access_token,
        whatsapp_api_url,
        whatsapp_phone_number_id,
    )

    phone_id = whatsapp_phone_number_id()
    token = whatsapp_access_token()
    if not (phone_id and token):
        logger.info("WhatsApp is on but Cloud API credentials are empty; skipping send")
        return
    url = f"{whatsapp_api_url()}/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": text[:4000]},
    }
    with httpx.Client(timeout=10) as client:
        res = client.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
        )
        if res.status_code >= 300:
            logger.warning("WhatsApp send returned HTTP %s: %s", res.status_code, res.text[:200])


def send_whatsapp_proposal(session: Dict[str, Any]) -> None:
    text = proposal_text(session)
    for number in _notify_numbers():
        send_whatsapp_text(number, text)

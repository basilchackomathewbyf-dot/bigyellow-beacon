"""
WhatsApp Cloud API adapter: sends the proposal text to the configured reviewer
numbers. Replies come back through POST /channels/whatsapp.
"""

from typing import Any, Dict, List

import httpx

import config as app_config
from logging_config import logger
from services.notify import proposal_text


def _notify_numbers() -> List[str]:
    return [n.strip() for n in app_config.WHATSAPP_NOTIFY_NUMBERS.split(",") if n.strip()]


def reviewer_email_for_number(number: str) -> str:
    """Maps a WhatsApp sender to a shore reviewer email. Empty when unknown."""
    for pair in app_config.WHATSAPP_REVIEWER_MAP.split(","):
        if ":" not in pair:
            continue
        phone, email = pair.split(":", 1)
        if phone.strip().lstrip("+") == number.strip().lstrip("+"):
            return email.strip()
    return ""


def send_whatsapp_text(to_number: str, text: str) -> None:
    if not (app_config.WHATSAPP_PHONE_NUMBER_ID and app_config.WHATSAPP_ACCESS_TOKEN):
        logger.info("WHATSAPP_BOT_ENABLED but Cloud API credentials are empty; skipping send")
        return
    url = f"{app_config.WHATSAPP_API_URL}/{app_config.WHATSAPP_PHONE_NUMBER_ID}/messages"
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
            headers={"Authorization": f"Bearer {app_config.WHATSAPP_ACCESS_TOKEN}"},
        )
        if res.status_code >= 300:
            logger.warning("WhatsApp send returned HTTP %s: %s", res.status_code, res.text[:200])


def send_whatsapp_proposal(session: Dict[str, Any]) -> None:
    text = proposal_text(session)
    for number in _notify_numbers():
        send_whatsapp_text(number, text)

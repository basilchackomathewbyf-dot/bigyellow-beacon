"""Dashboard settings for the agent and notification channels."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from contract.enums import Role
from security import require_shore_role
from services.channel_check import check_connection
from services.runtime_settings import public_settings, save_settings, whatsapp_access_token

router = APIRouter(prefix="/settings", tags=["Shore Settings"])

_reviewer = require_shore_role(Role.SHORE_REVIEWER, Role.SHORE_ADMIN)


class ContactPayload(BaseModel):
    number: str = ""
    email: str = ""


class ChannelSettingsPayload(BaseModel):
    agent_enabled: bool = False
    channel: str = "off"
    teams_webhook_url: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: Optional[str] = None
    whatsapp_verify_token: Optional[str] = None
    contacts: List[ContactPayload] = []
    image_provider: str = "stability"
    maritime_news_enabled: bool = True
    gemini_api_key: Optional[str] = None


@router.get("/channels")
def get_channel_settings(user: Any = Depends(_reviewer)):
    return public_settings()


@router.put("/channels")
def put_channel_settings(payload: ChannelSettingsPayload, user: Any = Depends(_reviewer)):
    body: Dict[str, Any] = payload.model_dump()
    return save_settings(body)


class ChannelCheckPayload(BaseModel):
    channel: str = "off"
    teams_webhook_url: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: Optional[str] = None


@router.post("/channels/check")
def check_channel_settings(payload: ChannelCheckPayload, user: Any = Depends(_reviewer)):
    """Ask Teams or WhatsApp whether these credentials work. Does not save them."""
    token = payload.whatsapp_access_token
    if not (isinstance(token, str) and token.strip()):
        token = whatsapp_access_token()
    return check_connection(
        str(payload.channel or "off").lower(),
        webhook=payload.teams_webhook_url,
        phone_id=payload.whatsapp_phone_number_id,
        access_token=token or "",
    )

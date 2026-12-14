"""Agent and channel switches.

Environment variables are the default. A row in shore_settings overrides them
so the Beacon Dashboard can change them without a restart.
"""

from __future__ import annotations

from typing import Any, Dict, List

import config as app_config
from contract.models import get_utc_now
from db import SessionLocal
from db_models import ShoreSettingModel

_KEY = "channels"
_table_ready = False


def _ensure_table() -> None:
    global _table_ready
    if _table_ready:
        return
    from db import engine

    ShoreSettingModel.__table__.create(bind=engine, checkfirst=True)
    _table_ready = True


def _defaults() -> Dict[str, Any]:
    return {
        "agent_enabled": bool(app_config.SHORE_AGENT_ENABLED),
        "teams_enabled": bool(app_config.TEAMS_BOT_ENABLED),
        "whatsapp_enabled": bool(app_config.WHATSAPP_BOT_ENABLED),
        "teams_webhook_url": app_config.TEAMS_WEBHOOK_URL or "",
        "whatsapp_api_url": app_config.WHATSAPP_API_URL or "https://graph.facebook.com/v21.0",
        "whatsapp_phone_number_id": app_config.WHATSAPP_PHONE_NUMBER_ID or "",
        "whatsapp_access_token": app_config.WHATSAPP_ACCESS_TOKEN or "",
        "whatsapp_verify_token": app_config.WHATSAPP_VERIFY_TOKEN or "",
        "whatsapp_notify_numbers": app_config.WHATSAPP_NOTIFY_NUMBERS or "",
        "whatsapp_reviewer_map": app_config.WHATSAPP_REVIEWER_MAP or "",
    }


def _stored() -> Dict[str, Any]:
    _ensure_table()
    with SessionLocal() as db:
        row = db.query(ShoreSettingModel).filter(ShoreSettingModel.key == _KEY).first()
        if row and isinstance(row.value, dict):
            return dict(row.value)
    return {}


def _merged() -> Dict[str, Any]:
    data = _defaults()
    data.update({k: v for k, v in _stored().items() if v is not None})
    # One notification channel at a time.
    if data.get("whatsapp_enabled"):
        data["teams_enabled"] = False
    elif data.get("teams_enabled"):
        data["whatsapp_enabled"] = False
    return data


def agent_enabled() -> bool:
    return bool(_merged()["agent_enabled"])


def teams_enabled() -> bool:
    return bool(_merged()["teams_enabled"])


def whatsapp_enabled() -> bool:
    return bool(_merged()["whatsapp_enabled"])


def teams_webhook_url() -> str:
    return str(_merged().get("teams_webhook_url") or "")


def whatsapp_api_url() -> str:
    return str(_merged().get("whatsapp_api_url") or "https://graph.facebook.com/v21.0")


def whatsapp_phone_number_id() -> str:
    return str(_merged().get("whatsapp_phone_number_id") or "")


def whatsapp_access_token() -> str:
    return str(_merged().get("whatsapp_access_token") or "")


def whatsapp_verify_token() -> str:
    return str(_merged().get("whatsapp_verify_token") or "")


def whatsapp_notify_numbers() -> str:
    return str(_merged().get("whatsapp_notify_numbers") or "")


def whatsapp_reviewer_map() -> str:
    return str(_merged().get("whatsapp_reviewer_map") or "")


def stored_gemini_api_key() -> str:
    """Optional Developer API key saved in Settings. Empty means use Vertex ADC."""
    return str(_stored().get("gemini_api_key") or "")


def _gemini_auth() -> Dict[str, str]:
    from services.gemini_client_factory import auth_status

    return auth_status()


def stored_image_provider() -> str | None:
    """Saved lesson-image choice, or None when the dashboard has not set one."""
    value = str(_stored().get("image_provider") or "").lower()
    if value in ("stability", "gemini"):
        return value
    return None


def stored_maritime_news() -> bool | None:
    stored = _stored()
    if "maritime_news_enabled" not in stored:
        return None
    return bool(stored.get("maritime_news_enabled"))


def _image_provider(data: Dict[str, Any]) -> str:
    value = str(data.get("image_provider") or "").lower()
    if value in ("stability", "gemini"):
        return value
    if app_config.DEFAULT_IMAGE_GENERATOR == "gemini" and app_config.LEARNING_IMAGE_GEMINI_ENABLED:
        return "gemini"
    return "stability"


def _maritime_news(data: Dict[str, Any]) -> bool:
    if "maritime_news_enabled" in data:
        return bool(data.get("maritime_news_enabled"))
    return bool(app_config.MARITIME_NEWS_ENABLED)


def _contacts(numbers: str, reviewer_map: str) -> List[Dict[str, str]]:
    emails: Dict[str, str] = {}
    for pair in reviewer_map.split(","):
        if ":" not in pair:
            continue
        phone, email = pair.split(":", 1)
        emails[phone.strip()] = email.strip()
    contacts = []
    seen = set()
    for raw in numbers.split(","):
        number = raw.strip()
        if not number or number in seen:
            continue
        seen.add(number)
        contacts.append({"number": number, "email": emails.get(number, "")})
    for number, email in emails.items():
        if number not in seen:
            contacts.append({"number": number, "email": email})
    return contacts


def _mask(secret: str) -> bool:
    return bool(secret)


def public_settings() -> Dict[str, Any]:
    data = _merged()
    channel = "off"
    if data["whatsapp_enabled"]:
        channel = "whatsapp"
    elif data["teams_enabled"]:
        channel = "teams"
    return {
        "agent_enabled": bool(data["agent_enabled"]),
        "channel": channel,
        "teams_webhook_url": data["teams_webhook_url"],
        "whatsapp_phone_number_id": data["whatsapp_phone_number_id"],
        "whatsapp_access_token_set": _mask(data["whatsapp_access_token"]),
        "whatsapp_verify_token_set": _mask(data["whatsapp_verify_token"]),
        "contacts": _contacts(data["whatsapp_notify_numbers"], data["whatsapp_reviewer_map"]),
        "image_provider": _image_provider(data),
        "maritime_news_enabled": _maritime_news(data),
        "gemini_api_key_set": _mask(str(data.get("gemini_api_key") or "")),
        **_gemini_auth(),
    }


def save_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    current = _merged()
    channel = str(payload.get("channel") or "off").lower()
    if channel not in ("off", "teams", "whatsapp"):
        channel = "off"
    contacts = payload.get("contacts") if isinstance(payload.get("contacts"), list) else []
    numbers: List[str] = []
    pairs: List[str] = []
    for item in contacts:
        if not isinstance(item, dict):
            continue
        number = str(item.get("number") or "").strip()
        email = str(item.get("email") or "").strip()
        if not number:
            continue
        numbers.append(number)
        if email:
            pairs.append(f"{number}:{email}")
    token = payload.get("whatsapp_access_token")
    verify = payload.get("whatsapp_verify_token")
    gemini_key = payload.get("gemini_api_key")
    if gemini_key is None:
        gemini_api_key = str(current.get("gemini_api_key") or "")
    elif isinstance(gemini_key, str) and gemini_key.strip():
        gemini_api_key = gemini_key.strip()
    else:
        gemini_api_key = ""
    image_provider = str(payload.get("image_provider") or "").lower()
    if image_provider not in ("stability", "gemini"):
        image_provider = _image_provider(current)
    if "maritime_news_enabled" in payload:
        maritime_news = bool(payload.get("maritime_news_enabled"))
    else:
        maritime_news = _maritime_news(current)
    stored = {
        "agent_enabled": bool(payload.get("agent_enabled")),
        "teams_enabled": channel == "teams",
        "whatsapp_enabled": channel == "whatsapp",
        "teams_webhook_url": str(payload.get("teams_webhook_url") or "").strip(),
        "whatsapp_api_url": current.get("whatsapp_api_url") or "https://graph.facebook.com/v21.0",
        "whatsapp_phone_number_id": str(payload.get("whatsapp_phone_number_id") or "").strip(),
        "whatsapp_access_token": (
            str(token).strip() if isinstance(token, str) and token.strip() else current.get("whatsapp_access_token") or ""
        ),
        "whatsapp_verify_token": (
            str(verify).strip() if isinstance(verify, str) and verify.strip() else current.get("whatsapp_verify_token") or ""
        ),
        "whatsapp_notify_numbers": ",".join(numbers),
        "whatsapp_reviewer_map": ",".join(pairs),
        "image_provider": image_provider,
        "maritime_news_enabled": maritime_news,
        "gemini_api_key": gemini_api_key,
    }
    with SessionLocal() as db:
        row = db.query(ShoreSettingModel).filter(ShoreSettingModel.key == _KEY).first()
        if row is None:
            row = ShoreSettingModel(key=_KEY, value=stored, updated_at=get_utc_now())
            db.add(row)
        else:
            row.value = stored
            row.updated_at = get_utc_now()
        db.commit()
    return public_settings()

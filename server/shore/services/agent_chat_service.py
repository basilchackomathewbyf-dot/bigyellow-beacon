"""One shared chatbot for the Beacon Dashboard.

Runs the `agents` root agent. Each completed turn hits the root
after_agent_callback, which stores the session in Memory Bank.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Optional

from google.genai import types

_AGENT_ROOT = Path(__file__).resolve().parents[1] / "beacon_agents"
if str(_AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(_AGENT_ROOT))

_runner = None


def _runner_instance():
    global _runner
    if _runner is None:
        from google.adk.runners import Runner

        from app.agent import app as adk_app
        from app.app_utils import services

        _runner = Runner(
            app=adk_app,
            session_service=services.get_session_service(),
            memory_service=services.get_memory_service(),
            auto_create_session=True,
        )
    return _runner


def _event_text(event: Any) -> str:
    content = getattr(event, "content", None)
    parts = getattr(content, "parts", None) or []
    return "\n".join(
        text for part in parts if (text := getattr(part, "text", None))
    ).strip()


async def run_chat_turn(
    *,
    user_id: str,
    message: str,
    session_id: Optional[str],
    db: Any,
) -> dict:
    from app.agent import app as adk_app
    from app.tools import bind_shore_db, reset_shore_db

    runner = _runner_instance()
    if not session_id:
        created = await runner.session_service.create_session(
            app_name=adk_app.name,
            user_id=user_id,
        )
        session_id = created.id

    token = bind_shore_db(db)
    reply = ""
    try:
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=types.Content(role="user", parts=[types.Part(text=message)]),
        ):
            text = _event_text(event)
            is_final = getattr(event, "is_final_response", None)
            if text and (is_final() if callable(is_final) else True):
                reply = text
    finally:
        reset_shore_db(token)

    if not reply:
        raise RuntimeError("The agent returned no reply.")
    return {"session_id": session_id, "reply": reply, "model": "agents"}

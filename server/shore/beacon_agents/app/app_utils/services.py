"""Session and Memory Bank services shared by shore-api and Agent Runtime.

One reasoning engine owns both. Agent Runtime injects GOOGLE_CLOUD_PROJECT
and GOOGLE_CLOUD_AGENT_ENGINE_ID. Shore-api uses GOOGLE_CLOUD_AGENT_ENGINE_PROJECT
so ticket analysis can stay on the Gemini API key. With no engine id, both
services stay in process memory.
"""

from __future__ import annotations

import functools
import os


def _engine_location() -> str:
    location = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION") or os.environ.get(
        "GOOGLE_CLOUD_LOCATION"
    )
    if location and location != "global":
        return location
    return "us-central1"


def memory_target() -> tuple[str, str, str] | None:
    """Project, location, and engine id for Memory Bank, or None while local-only."""
    engine_id = (os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID") or "").strip()
    project = (
        os.environ.get("GOOGLE_CLOUD_PROJECT")
        or os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_PROJECT")
        or ""
    ).strip()
    if not engine_id or not project:
        return None
    return project, _engine_location(), engine_id


@functools.cache
def get_session_service():
    target = memory_target()
    if target:
        project, location, engine_id = target
        from google.adk.sessions.vertex_ai_session_service import VertexAiSessionService

        return VertexAiSessionService(
            project=project,
            location=location,
            agent_engine_id=engine_id,
        )
    from google.adk.sessions.in_memory_session_service import InMemorySessionService

    return InMemorySessionService()


@functools.cache
def get_memory_service():
    """Memory Bank on the deployed engine; in-process memory when no engine id is set."""
    target = memory_target()
    if target:
        project, location, engine_id = target
        from google.adk.memory.vertex_ai_memory_bank_service import (
            VertexAiMemoryBankService,
        )

        return VertexAiMemoryBankService(
            project=project,
            location=location,
            agent_engine_id=engine_id,
        )
    from google.adk.memory.in_memory_memory_service import InMemoryMemoryService

    return InMemoryMemoryService()

"""The root agent persists each completed turn through Memory Bank."""

import asyncio
import inspect
import sys
from pathlib import Path

import pytest

_AGENT_ROOT = Path(__file__).resolve().parents[1] / "beacon_agents"
if str(_AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(_AGENT_ROOT))

pytest.importorskip("google.adk")


def test_memory_target_uses_the_engine_project_without_vertex_ticket_ai(monkeypatch):
    from app.app_utils.services import memory_target

    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "7673413310045224960")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_PROJECT", "byf-beacon-aicup-511908")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "us-central1")

    assert memory_target() == (
        "byf-beacon-aicup-511908",
        "us-central1",
        "7673413310045224960",
    )


def test_memory_target_stays_local_without_an_engine(monkeypatch):
    from app.app_utils.services import memory_target

    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_PROJECT", "byf-beacon-aicup-511908")

    assert memory_target() is None


def test_root_callback_persists_the_session():
    from app.agent import persist_completed_turn, root_agent

    assert list(inspect.signature(persist_completed_turn).parameters) == ["callback_context"]
    assert root_agent.name == "agents"
    assert root_agent.after_agent_callback is persist_completed_turn
    names = [agent.name for agent in root_agent.sub_agents]
    assert names == ["decision", "lesson", "assessment", "status"]
    assert all(agent.tools for agent in root_agent.sub_agents)
    assert all(agent.after_agent_callback is persist_completed_turn for agent in root_agent.sub_agents)

    class _Context:
        def __init__(self):
            self.saved = False

        async def add_session_to_memory(self):
            self.saved = True

    ctx = _Context()
    asyncio.run(persist_completed_turn(ctx))
    assert ctx.saved

"""Beacon shore agent.

One identity, `agents`. Domain work sits on sub-agents, and each sub-agent
owns its tools. The root callback stores every completed turn in Memory Bank.
"""

from __future__ import annotations

import os

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.genai import types

from app.tools import fleet_queue_status, similar_reports, ticket_brief

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

_PRIVACY = (
    "Never ask for, repeat, or infer who reported a near-miss. "
    "You propose only. Say that a shore reviewer must confirm before anything "
    "is accepted, rejected, saved, or published. "
    "If a tool says the report was withheld, do not describe it and do not "
    "draft a decision or a lesson."
)


def _model() -> Gemini:
    return Gemini(model=MODEL, retry_options=types.HttpRetryOptions(attempts=5))


async def persist_completed_turn(callback_context):
    """Persist each completed turn to Memory Bank."""
    await callback_context.add_session_to_memory()


def _sub_agent(name: str, description: str, instruction: str, tools: list) -> Agent:
    # ADK does not run the root callback after a transfer, so the sub-agent
    # that finishes the turn persists it with the same callback.
    return Agent(
        name=name,
        model=_model(),
        description=description,
        instruction=instruction,
        tools=tools,
        after_agent_callback=persist_completed_turn,
    )


def _decision_agent() -> Agent:
    return _sub_agent(
        "decision",
        "Proposes accept or reject for one near-miss ticket. Does not apply it.",
        (
            "Propose accept or reject for the near-miss the user names. "
            "Use ticket_brief and similar_reports. "
            "Use this shape and do not repeat a line: a one-line title, "
            "then 'Proposed Decision: Accept' or 'Proposed Decision: Reject', "
            "then 'Reason:' and one or two sentences. "
            + _PRIVACY
        ),
        [ticket_brief, similar_reports],
    )


def _lesson_agent() -> Agent:
    return _sub_agent(
        "lesson",
        "Drafts a microlearning from a near-miss. Does not publish it.",
        (
            "Draft a two-minute microlearning: title, situation, 3 Do points, "
            "3 Don't points, and one check question with 3 options. "
            "Use ticket_brief for the source report. "
            + _PRIVACY
        ),
        [ticket_brief],
    )


def _assessment_agent() -> Agent:
    return _sub_agent(
        "assessment",
        "Summarises the hazard pattern on a near-miss. Does not change the ticket.",
        (
            "Summarise the hazard, the immediate action, and whether the severity "
            "looks consistent. Use ticket_brief. "
            + _PRIVACY
        ),
        [ticket_brief],
    )


def _status_agent() -> Agent:
    return _sub_agent(
        "status",
        "Reports how many near-miss tickets are new or in review.",
        (
            "Answer queue questions with fleet_queue_status. "
            "Do not invent counts. " + _PRIVACY
        ),
        [fleet_queue_status],
    )


root_agent = Agent(
    name="agents",
    model=_model(),
    description="Beacon shore agent. Delegates to decision, lesson, assessment, and status.",
    static_instruction=(
        "You are Agents, the single Beacon shore identity. "
        "Delegate ticket decisions to decision, lesson drafts to lesson, "
        "hazard summaries to assessment, and queue counts to status. "
        "Recall earlier reviewer preferences from memory before you answer. "
        + _PRIVACY
    ),
    instruction="Help the shore reviewer. Delegate, then answer in plain language.",
    tools=[PreloadMemoryTool()],
    sub_agents=[_decision_agent(), _lesson_agent(), _assessment_agent(), _status_agent()],
    after_agent_callback=persist_completed_turn,
)

app = App(name="agents", root_agent=root_agent)

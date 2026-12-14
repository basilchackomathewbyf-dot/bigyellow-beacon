"""Parse a Teams message into a review action.

Card clicks arrive with a value. Typed replies look like
"@Beacon regenerate proposal 104 with a shorter lesson".
"""

from __future__ import annotations

import re
from typing import Optional

_MENTION = re.compile(r"</?at[^>]*>", re.IGNORECASE)
_BEACON = re.compile(r"@beacon\b", re.IGNORECASE)
_TICKET = re.compile(r"\bBCN-[A-Z0-9]+-\d+\b", re.IGNORECASE)
_WITH = re.compile(r"\bwith\b", re.IGNORECASE)

# Longer phrases first so "generate again" is not read as something else.
_ACTIONS = (
    ("generate again", "regenerate"),
    ("generate a new", "regenerate"),
    ("something else", "suggest"),
    ("send back", "suggest"),
    ("regenerate", "regenerate"),
    ("disagree", "disagree"),
    ("reject", "disagree"),
    ("agree", "agree"),
    ("accept", "agree"),
    ("suggest", "suggest"),
)


def strip_mentions(text: str) -> str:
    cleaned = _MENTION.sub(" ", text or "")
    cleaned = _BEACON.sub(" ", cleaned)
    return " ".join(cleaned.split())


def parse_teams_text(text: str) -> dict:
    """
    Returns action, ref, note.
    action is empty when the sentence does not name a review action.
    A regenerate that includes "with ..." keeps that clause as the note,
    so the next draft follows it.
    """
    raw = strip_mentions(text)
    lowered = raw.lower()
    action = ""
    rest = raw
    for phrase, name in _ACTIONS:
        at = lowered.find(phrase)
        if at == -1:
            continue
        action = name
        rest = (raw[:at] + " " + raw[at + len(phrase):]).strip()
        break

    note = ""
    with_at = _WITH.search(rest)
    if with_at:
        note = rest[with_at.end():].strip(" .")
        rest = rest[:with_at.start()].strip()

    ticket = _TICKET.search(rest)
    ref = ticket.group(0).upper() if ticket else ""
    if not ref:
        digits = re.search(r"\b(\d{2,})\b", rest)
        if digits:
            ref = digits.group(1)
    if action == "regenerate" and note:
        action = "suggest"
    return {"action": action, "ref": ref, "note": note}

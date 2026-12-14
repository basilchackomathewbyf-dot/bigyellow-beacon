"""Teams card clicks and typed replies use the dashboard review actions."""

import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import importlib.util

from services import agent_service
from services.notify.teams import message_card, proposal_card
from services.notify.teams_text import parse_teams_text
from db import SessionLocal
from db_models import AgentMessageModel, AgentSessionModel

_spec = importlib.util.spec_from_file_location(
    "test_agent_sessions",
    Path(__file__).resolve().parent / "test_agent_sessions.py",
)
_sessions = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sessions)
client = _sessions.client
fake_generate = _sessions.fake_generate
push_new_ticket = _sessions.push_new_ticket
session_for_ticket = _sessions.session_for_ticket


def test_typed_regenerate_keeps_the_note():
    parsed = parse_teams_text("@Beacon regenerate proposal 104 with a shorter lesson")
    assert parsed["action"] == "suggest"
    assert parsed["ref"] == "104"
    assert parsed["note"] == "a shorter lesson"


def test_card_has_review_actions_and_media():
    card = proposal_card({
        "id": "session-1",
        "ticket_no": "BCN-PACI-0104",
        "proposal": {
            "decision": "accept",
            "decision_reason": "Fleet relevant.",
            "audience_mode": "none",
            "rank_filter": "all",
            "lesson": {"title": "Snap-back", "do_points": ["Mark the zone"], "dont_points": ["Stand in the zone"]},
        },
        "photos": ["https://cdn.example/hazard.png"],
        "lesson_media": [{"kind": "video", "url": "https://cdn.example/clip.mp4"}],
    })
    content = card["attachments"][0]["content"]
    titles = [action["title"] for action in content["actions"]]
    assert titles == ["Agree", "Disagree", "Something else", "Generate again"]
    body = content["body"]
    rendered = str(body)
    assert "Reply:" not in rendered
    assert "session-1" not in rendered
    assert "• Mark the zone" in rendered
    assert "• Stand in the zone" in rendered
    assert any(block.get("url") == "https://cdn.example/hazard.png" for block in body)
    assert any("clip.mp4" in str(block.get("text") or "") for block in body)


def test_local_photo_is_left_off_the_card():
    card = proposal_card({
        "id": "session-1",
        "ticket_no": "BCN-PACI-0038",
        "proposal": {"decision": "accept", "lesson": {"title": "Securing Gear on Deck"}},
        "photos": ["http://localhost:8000/uploads/drum.png"],
    })
    body = card["attachments"][0]["content"]["body"]
    assert not any(block.get("type") == "Image" for block in body)
    assert any("Beacon Dashboard" in str(block.get("text") or "") for block in body)


def test_reply_is_an_adaptive_card():
    card = message_card("Agreed in Teams. The lesson is a draft.")
    content = card["attachments"][0]["content"]
    assert content["type"] == "AdaptiveCard"
    assert any(block.get("text") == "Beacon" for block in content["body"])
    assert "text" not in card or card.get("text") is None


def test_same_teams_click_is_applied_once(monkeypatch):
    monkeypatch.setattr("services.runtime_settings.teams_enabled", lambda: True)
    monkeypatch.setattr("services.runtime_settings.agent_enabled", lambda: True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)
    posted = []
    monkeypatch.setattr("services.notify.teams.send_teams_text", lambda text: posted.append(text))
    monkeypatch.setattr("services.notify.teams.send_teams_proposal", lambda session: posted.append(session["id"]))

    tid = f"TCK-TEAMS-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    session = session_for_ticket(tid)
    assert session is not None
    activity = {
        "id": f"activity-{tid}",
        "type": "message",
        "from": {"email": "reviewer@beacon.maritime", "name": "Anita Rao"},
        "value": {"action": "suggest", "session_id": session.id, "note": "a shorter lesson"},
    }

    first = client.post("/channels/teams/bot", json=activity)
    assert first.status_code == 200
    assert first.json()["applied"] is True

    second = client.post("/channels/teams/bot", json=activity)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True

    with SessionLocal() as db:
        rows = (
            db.query(AgentMessageModel)
            .filter(AgentMessageModel.session_id == session.id, AgentMessageModel.kind == "suggest")
            .all()
        )
        assert len(rows) == 1
    assert rows[0].payload["source"] == "teams"
    assert rows[0].payload["teams_activity_id"] == activity["id"]
    assert any(item.startswith("Continuing") and "from Teams" in item for item in posted)
    assert session.id in posted


def test_dashboard_agree_is_posted_to_teams(monkeypatch):
    monkeypatch.setattr("services.runtime_settings.teams_enabled", lambda: True)
    monkeypatch.setattr("services.runtime_settings.agent_enabled", lambda: True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)
    posted = []
    monkeypatch.setattr("services.notify.teams.send_teams_text", lambda text: posted.append(text))
    monkeypatch.setattr("services.notify.teams.send_teams_proposal", lambda session: posted.append(session["id"]))

    tid = f"TCK-DASH-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    session = session_for_ticket(tid)
    res = client.post(f"/agent/sessions/{session.id}/agree", headers=_sessions.auth_headers())
    assert res.status_code == 200
    assert any(item.startswith("Closed") and "Beacon Dashboard" in item for item in posted)


def test_unknown_teams_sender_changes_nothing(monkeypatch):
    monkeypatch.setattr("services.runtime_settings.teams_enabled", lambda: True)
    monkeypatch.setattr("services.runtime_settings.agent_enabled", lambda: True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)
    monkeypatch.setattr("services.notify.teams.send_teams_text", lambda text: None)

    tid = f"TCK-TEAMS-NO-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    session = session_for_ticket(tid)
    res = client.post("/channels/teams/bot", json={
        "id": f"nope-{tid}",
        "type": "message",
        "from": {"email": "stranger@example.com"},
        "value": {"action": "agree", "session_id": session.id},
    })
    assert res.status_code == 200
    assert res.json()["applied"] is False
    with SessionLocal() as db:
        fresh = db.query(AgentSessionModel).filter_by(id=session.id).first()
        assert fresh.status == "WAITING"

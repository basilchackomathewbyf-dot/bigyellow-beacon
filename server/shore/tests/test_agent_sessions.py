"""
Agent session tests:
- agent off: no session is opened by sync, routes answer 503
- agent on: a new synced ticket opens a session with a proposal
- Agree accepts the ticket and saves a DRAFT lesson, but does not publish
- Disagree leaves shore_status NEW
- Suggest stores a new proposal version
"""

import sys
from pathlib import Path
import time
import hmac
import hashlib
import json
import pytest
from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from contract.enums import Role
from main import app
from db import init_shore_db, SessionLocal
from security import create_shore_access_token, hash_password
from db_models import (
    AgentMessageModel,
    AgentSessionModel,
    LearningModel,
    ShoreUserModel,
    TicketModel,
    VesselModel,
)
import config as app_config
from services import agent_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def _keep_tests_off_teams(monkeypatch):
    monkeypatch.setattr("services.notify.teams.send_teams_text", lambda text: None)
    monkeypatch.setattr("services.notify.teams.send_teams_proposal", lambda session: None)

VESSEL_ID = "MV-PACIFIC-STAR"
API_KEY = "vessel-api-key-mv-pacific-star"


@pytest.fixture(autouse=True)
def setup_db():
    init_shore_db()
    with SessionLocal() as db:
        if not db.query(ShoreUserModel).filter(ShoreUserModel.email == "reviewer@beacon.maritime").first():
            db.add(ShoreUserModel(
                email="reviewer@beacon.maritime",
                name="Anita Rao",
                hashed_password=hash_password("ShoreReviewer2026!"),
                role=Role.SHORE_REVIEWER.value,
            ))
        if not db.query(VesselModel).filter(VesselModel.id == VESSEL_ID).first():
            db.add(VesselModel(
                id=VESSEL_ID,
                name="MV Pacific Star",
                imo_number="9481234",
                api_key=API_KEY,
                connection_status="ONLINE",
            ))
        db.commit()


def auth_headers() -> dict:
    with SessionLocal() as db:
        user = db.query(ShoreUserModel).filter(ShoreUserModel.email == "reviewer@beacon.maritime").first()
        token = create_shore_access_token(user.id, user.email, user.role)
    return {"Authorization": f"Bearer {token}"}


FAKE_PROPOSAL = {
    "decision": "accept",
    "decision_reason": "Severity 4 hydraulic pattern is fleet-relevant.",
    "reject_reason_code": None,
    "severity_suggestion": {"suggested": "4", "reason": "Reported severity matches."},
    "ism_suggestion": {"suggested": "unsafe_condition", "reason": "Matches the factors."},
    "reply": "Thank you for reporting. We are reviewing this.",
    "audience_mode": "all",
    "audience_vessel_ids": [],
    "audience_reason": "Same cranes across the fleet.",
    "rank_filter": "all",
    "lesson": {
        "title": "Hydraulic leaks on deck cranes",
        "context": "A sister vessel reported a hydraulic near-miss this week.",
        "situation": "A pinhole leak sprayed fluid near the crane pedestal.",
        "do_points": ["Isolate pressure first", "Trace leaks with cardboard", "Confirm permit to work"],
        "dont_points": ["Never feel for leaks by hand", "Do not bypass relief valves", "Never stand in the spray line"],
        "check_question": "What must be verified before work near hydraulics?",
        "check_options": ["Begin immediately", "Isolation and permit", "Skip briefing"],
        "check_answer_index": 1,
        "priority": "urgent",
    },
}


def fake_generate(prompt: str):
    return dict(FAKE_PROPOSAL), "vertex/test-model"


def push_new_ticket(ticket_id: str) -> dict:
    now_ts = str(int(time.time()))
    payload = {
        "vessel_id": VESSEL_ID,
        "events": [
            {
                "event_id": f"EVT-{ticket_id}",
                "event_type": "ticket.new",
                "aggregate_type": "ticket",
                "aggregate_id": ticket_id,
                "severity": 4,
                "payload": {
                    "title": "Mooring winch hydraulic pressure drop",
                    "hazard_type": "Hydraulics",
                    "ism_category": "unsafe_condition",
                    "location_on_board": "Aft Mooring Station",
                    "severity": 4,
                    "immediate_action": "Isolated line",
                    "onboard_status": "NEW",
                },
            }
        ],
    }
    body_bytes = json.dumps(payload).encode("utf-8")
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    signing_input = f"POST/sync/push{now_ts}{body_hash}".encode("utf-8")
    sig = hmac.new(API_KEY.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    res = client.post(
        "/sync/push",
        content=body_bytes,
        headers={
            "X-Vessel-Id": VESSEL_ID,
            "X-Timestamp": now_ts,
            "X-Signature": sig,
            "Content-Type": "application/json",
        },
    )
    assert res.status_code == 200
    return res.json()


def session_for_ticket(ticket_id: str):
    with SessionLocal() as db:
        return db.query(AgentSessionModel).filter(AgentSessionModel.ticket_id == ticket_id).first()


# ---------------------------------------------------------------------------


def test_agent_off_no_session_and_routes_disabled(monkeypatch):
    monkeypatch.setattr(app_config, "SHORE_AGENT_ENABLED", False)
    monkeypatch.setattr("services.runtime_settings.agent_enabled", lambda: False)
    tid = f"TCK-OFF-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    assert session_for_ticket(tid) is None

    res = client.get("/agent/sessions", headers=auth_headers())
    assert res.status_code == 503
    assert res.json()["code"] == "agent_disabled"

    status = client.get("/agent/status").json()
    assert status["agent"] == "off"

    health = client.get("/healthz").json()
    assert health["agent"] == "off"


def test_new_ticket_opens_session_with_proposal(monkeypatch):
    monkeypatch.setattr(app_config, "SHORE_AGENT_ENABLED", True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)

    tid = f"TCK-ON-{int(time.time() * 1000)}"
    push_new_ticket(tid)

    session = session_for_ticket(tid)
    assert session is not None
    assert session.status == "WAITING"

    res = client.get(f"/agent/sessions/{session.id}", headers=auth_headers())
    assert res.status_code == 200
    data = res.json()
    assert data["proposal"]["decision"] == "accept"
    assert data["proposal_version"] == 1
    assert data["model"] == "vertex/test-model"


def test_agree_accepts_and_saves_draft_without_publishing(monkeypatch):
    monkeypatch.setattr(app_config, "SHORE_AGENT_ENABLED", True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)

    tid = f"TCK-AGREE-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    session = session_for_ticket(tid)

    res = client.post(f"/agent/sessions/{session.id}/agree", headers=auth_headers())
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "AGREED"
    assert data["learning_id"]

    with SessionLocal() as db:
        ticket = db.query(TicketModel).filter(TicketModel.id == tid).first()
        assert ticket.shore_status == "IN_REVIEW"
        learning = db.query(LearningModel).filter(LearningModel.id == data["learning_id"]).first()
        assert learning is not None
        assert learning.status == "DRAFT"  # agree never publishes

    # Publish is the separate second confirm
    res2 = client.post(f"/agent/sessions/{session.id}/publish", headers=auth_headers())
    assert res2.status_code == 200
    with SessionLocal() as db:
        learning = db.query(LearningModel).filter(LearningModel.id == data["learning_id"]).first()
        assert learning.status == "PUBLISHED"


def test_disagree_leaves_ticket_new(monkeypatch):
    monkeypatch.setattr(app_config, "SHORE_AGENT_ENABLED", True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)

    tid = f"TCK-DIS-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    session = session_for_ticket(tid)

    res = client.post(
        f"/agent/sessions/{session.id}/disagree",
        json={"note": "I will decide this one myself."},
        headers=auth_headers(),
    )
    assert res.status_code == 200
    assert res.json()["status"] == "DISMISSED"

    with SessionLocal() as db:
        ticket = db.query(TicketModel).filter(TicketModel.id == tid).first()
        assert ticket.shore_status == "NEW"


def test_suggest_stores_new_version(monkeypatch):
    monkeypatch.setattr(app_config, "SHORE_AGENT_ENABLED", True)
    monkeypatch.setattr(agent_service, "_generate_proposal", fake_generate)

    tid = f"TCK-REDO-{int(time.time() * 1000)}"
    push_new_ticket(tid)
    session = session_for_ticket(tid)

    res = client.post(
        f"/agent/sessions/{session.id}/suggest",
        json={"note": "Target deck ratings only. Do not name the crane model."},
        headers=auth_headers(),
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "WAITING"
    assert data["proposal_version"] == 2

    with SessionLocal() as db:
        proposals = (
            db.query(AgentMessageModel)
            .filter(AgentMessageModel.session_id == session.id, AgentMessageModel.kind == "proposal")
            .order_by(AgentMessageModel.version.asc())
            .all()
        )
        assert [p.version for p in proposals] == [1, 2]  # redo appends, never overwrites

    # Suggest without a note is rejected
    res_bad = client.post(
        f"/agent/sessions/{session.id}/suggest", json={"note": "  "}, headers=auth_headers()
    )
    assert res_bad.status_code == 422


def test_agent_unreachable_marks_session_failed(monkeypatch):
    monkeypatch.setattr(app_config, "SHORE_AGENT_ENABLED", True)
    monkeypatch.setattr(agent_service, "_generate_proposal", lambda prompt: (None, None))

    tid = f"TCK-FAIL-{int(time.time() * 1000)}"
    push_new_ticket(tid)

    session = session_for_ticket(tid)
    assert session is not None
    assert session.status == "FAILED"  # no canned fallback for decisions

    with SessionLocal() as db:
        ticket = db.query(TicketModel).filter(TicketModel.id == tid).first()
        assert ticket.shore_status == "NEW"  # ticket stays in the queue


def _sample_proposal() -> dict:
    return {
        "withhold": False,
        "decision": "accept",
        "decision_reason": "Fleet relevant.",
        "reject_reason_code": None,
        "severity_suggestion": {"suggested": "4", "reason": "Matches the report."},
        "ism_suggestion": {"suggested": "unsafe_condition", "reason": "Matches the report."},
        "reply": "Thank you for the report.",
        "audience_mode": "none",
        "audience_vessel_ids": [],
        "audience_reason": "Ship specific.",
        "rank_filter": "all",
        "lesson": {
            "title": "Snap-back zones",
            "context": "A mooring line parted.",
            "situation": "The snap-back zone was not marked.",
            "do_points": ["Mark the zone", "Clear the deck", "Stop the operation"],
            "dont_points": ["Stand in the zone", "Keep tension", "Ignore the line"],
            "check_question": "Where do you stand?",
            "check_options": ["Outside the zone", "On the line", "Under the drum"],
            "check_answer_index": 0,
            "priority": "urgent",
        },
    }


def test_proposal_retries_until_the_model_answers(monkeypatch):
    calls = {"n": 0}

    def fake(prompt, schema, temperature=0.3):
        calls["n"] += 1
        from services import shore_ai_service

        if calls["n"] < 3:
            shore_ai_service._LAST_CLOUD_ERROR = "503 UNAVAILABLE. high demand"
            return None
        shore_ai_service._LAST_CLOUD_ERROR = None
        return json.dumps(_sample_proposal())

    monkeypatch.setattr(agent_service, "_gemini_generate_json", fake)
    monkeypatch.setattr(agent_service, "_retry_sleep", lambda _seconds: None)
    monkeypatch.setattr(agent_service, "_cloud_configured", lambda: True)

    payload, label = agent_service._generate_proposal("prompt")
    assert calls["n"] == 3
    assert payload["decision"] == "accept"
    assert label.endswith(app_config.GEMINI_MODEL)


def test_proposal_stops_after_five_tries(monkeypatch):
    calls = {"n": 0}

    def fake(prompt, schema, temperature=0.3):
        calls["n"] += 1
        from services import shore_ai_service

        shore_ai_service._LAST_CLOUD_ERROR = (
            "503 UNAVAILABLE. This model is currently experiencing high demand."
        )
        return None

    monkeypatch.setattr(agent_service, "_gemini_generate_json", fake)
    monkeypatch.setattr(agent_service, "_retry_sleep", lambda _seconds: None)
    monkeypatch.setattr(agent_service, "_cloud_configured", lambda: True)

    payload, _label = agent_service._generate_proposal("prompt")
    assert payload is None
    assert calls["n"] == 5
    message = agent_service._unreachable_message()
    assert "5 tries" in message
    assert "high demand" in message

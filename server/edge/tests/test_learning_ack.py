"""Learning acknowledgement: opened must not count as understood."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

EDGE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EDGE_DIR))

from main import app
from contract.enums import Role
from db import init_edge_db
from security import create_edge_session_token

client = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def _db():
    init_edge_db()


def _crew_headers():
    master_token = create_edge_session_token(
        crew_id="MASTER-ACK",
        role=Role.MASTER,
        vessel_id="MV-TEST",
    )
    code = client.post("/auth/pairing-codes", headers={"Authorization": f"Bearer {master_token}"}).json()["code"]
    device_token = client.post(
        "/auth/pair",
        json={"pairing_code": code, "department": "Deck", "crew_name": "Ack Test"},
    ).json()["device_token"]
    session = client.post("/auth/login", json={"device_token": device_token, "pin": "1234"}).json()
    return {"Authorization": f"Bearer {session['access_token']}"}


def test_opened_does_not_ack():
    crew_headers = _crew_headers()
    learn_res = client.get("/learnings", headers=crew_headers)
    assert learn_res.status_code == 200
    items = learn_res.json()
    assert items
    lid = items[0]["id"]

    opened = client.post(f"/learnings/{lid}/ack", json={"opened": True}, headers=crew_headers)
    assert opened.status_code == 200
    assert opened.json().get("acked") is False

    list_after = client.get("/learnings", headers=crew_headers).json()
    row = next(x for x in list_after if x["id"] == lid)
    assert row["acked"] is False

    acked = client.post(
        f"/learnings/{lid}/ack",
        json={"acked": True, "check_answers": [1, 1, 1]},
        headers=crew_headers,
    )
    assert acked.status_code == 200
    assert acked.json().get("acked") is True
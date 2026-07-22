from fastapi.testclient import TestClient

from main import app
from services.triage_repository import _save_record, get_record
from services.triage_timeline import get_due_events


def test_llm_reply_merges_into_latest_timeline_without_rollback(monkeypatch):
    async def llm_that_finishes_after_timeline_progress(case, llm_snapshot, student_message, draft):
        latest = get_record(llm_snapshot["id"])
        get_due_events(latest, 30, case)
        _save_record(latest)
        return {
            **draft,
            "content": "护士，我现在右下腹还是很疼，也有点担心。",
            "reply_mode": "grounded_llm_api",
            "llm_called": True,
        }

    monkeypatch.setattr(
        "services.triage_patient_dialogue.require_llm_patient_reply",
        llm_that_finishes_after_timeline_progress,
    )

    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "student1", "password": "123456"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        started = client.post(
            "/api/triage/training/start",
            json={"case_external_id": "TRIAGE-DYN-RLQ-001", "mode": "practice"},
            headers=headers,
        )
        assert started.status_code == 200, started.text
        record_id = started.json()["record_id"]

        reply = client.post(
            f"/api/triage/training/{record_id}/message",
            json={"content": "你现在感觉怎么样？"},
            headers=headers,
        )
        assert reply.status_code == 200, reply.text
        detail = client.get(f"/api/triage/training/records/{record_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        record = detail.json()["record"]

    assert record["timeline_state"]["current_simulated_minute"] == 30
    exchange = record["messages"][-2:]
    assert [message["role"] for message in exchange] == ["student", "patient"]
    assert all(message.get("simulation_minute") == 0 for message in exchange)

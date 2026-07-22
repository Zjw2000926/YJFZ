# -*- coding: utf-8 -*-
import pytest
from fastapi.testclient import TestClient

from main import app
from services.triage_repository import get_record


def _student_headers(client: TestClient) -> dict:
    response = client.post("/api/auth/login", json={"username": "student1", "password": "123456"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _start(client: TestClient, headers: dict, mode: str = "exam") -> str:
    response = client.post(
        "/api/triage/training/start",
        json={"case_external_id": "TRIAGE-002", "mode": mode},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["record_id"]


def test_start_training_only_returns_progress_total_in_practice_mode():
    with TestClient(app) as client:
        headers = _student_headers(client)
        practice = client.post(
            "/api/triage/training/start",
            json={"case_external_id": "TRIAGE-002", "mode": "practice"},
            headers=headers,
        )
        exam = client.post(
            "/api/triage/training/start",
            json={"case_external_id": "TRIAGE-002", "mode": "exam"},
            headers=headers,
        )
        osce = client.post(
            "/api/triage/training/start",
            json={"case_external_id": "TRIAGE-002", "mode": "osce"},
            headers=headers,
        )

    assert practice.status_code == 200, practice.text
    assert exam.status_code == 200, exam.text
    assert osce.status_code == 200, osce.text
    assert isinstance(practice.json().get("total_required_slots"), int)
    assert "total_required_slots" not in exam.json()
    assert "total_required_slots" not in osce.json()


def test_student_case_detail_does_not_expose_dialogue_answers_or_scoring_internals():
    with TestClient(app) as client:
        headers = _student_headers(client)
        response = client.get("/api/triage/cases/TRIAGE-002", headers=headers)
        assert response.status_code == 200, response.text
        case = response.json()["case"]

    forbidden = {
        "required_questions",
        "required_measurements",
        "dialogue_state_machine",
        "dialogue_slots",
        "patient_variants",
        "standard_answer",
        "scoring_rubric",
        "dynamic_scoring_rubric",
        "severe_errors",
        "critical_errors",
        "red_flags",
    }
    assert not (forbidden & set(case.keys()))
    assert "measurement_options" in case
    assert all("value" not in item for item in case["measurement_options"])


@pytest.mark.parametrize("assessment_mode", ["exam", "osce"])
def test_assessment_message_response_hides_slot_progress_but_keeps_internal_record_for_scoring(monkeypatch, assessment_mode):
    async def fake_call_llm(messages, **kwargs):
        assert kwargs.get("purpose") == "triage_patient_required"
        return "是上楼那会儿开始的，歇了好一阵还是没完全缓过来。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)

    with TestClient(app) as client:
        headers = _student_headers(client)
        record_id = _start(client, headers, mode=assessment_mode)
        response = client.post(
            f"/api/triage/training/{record_id}/message",
            json={"content": "什么时候开始胸痛的？"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()

        state_response = client.get(f"/api/triage/training/{record_id}/state", headers=headers)
        assert state_response.status_code == 200, state_response.text
        state = state_response.json()

    assert data == {"reply": "是上楼那会儿开始的，歇了好一阵还是没完全缓过来。"}
    for key in ("reply_mode", "llm_called", "matched", "matched_intents", "disclosed_slots", "asked_count", "total_questions"):
        assert key not in data
        assert key not in state

    record = get_record(record_id)
    assert record is not None
    assert record.get("disclosed_slots"), "Backend must still retain slot evidence for scoring."


def test_practice_message_response_can_show_learning_progress(monkeypatch):
    async def fake_call_llm(messages, **kwargs):
        assert kwargs.get("purpose") == "triage_patient_required"
        return "是上楼那会儿开始的，歇了好一阵还是没完全缓过来。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)

    with TestClient(app) as client:
        headers = _student_headers(client)
        record_id = _start(client, headers, mode="practice")
        response = client.post(
            f"/api/triage/training/{record_id}/message",
            json={"content": "什么时候开始胸痛的？"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()

    assert data["reply"]
    assert data["llm_called"] is True
    assert data["reply_mode"].endswith("_llm_api")
    assert isinstance(data.get("disclosed_slots"), list)
    assert isinstance(data.get("asked_count"), int)
    assert isinstance(data.get("total_questions"), int)

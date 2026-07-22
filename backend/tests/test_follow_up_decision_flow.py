from fastapi.testclient import TestClient

from main import app
from services.triage_follow_up import record_follow_up_decision, score_follow_up_decisions


L2 = "\u2161\u7ea7"
YELLOW = "\u9ec4\u533a"


def _headers(client: TestClient):
    response = client.post("/api/auth/login", json={"username": "student1", "password": "123456"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _start(client: TestClient, headers: dict, case_id: str = "TRIAGE-002") -> str:
    response = client.post(
        "/api/triage/training/start",
        json={"case_external_id": case_id, "mode": "practice"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["record_id"]


def test_follow_up_decision_required_case_complete_without_reassessment_is_serious():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers)
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": L2, "zone": "\u4e13\u75c5\u7eff\u8272\u901a\u9053"},
            headers=headers,
        )
        decision = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "complete_no_reassessment"},
            headers=headers,
        )
        assert decision.status_code == 200, decision.text
        assert decision.json()["decision"]["whether_correct"] is False

        submitted = client.post(
            f"/api/triage/training/{record_id}/submit",
            json={"level": L2, "zone": "\u4e13\u75c5\u7eff\u8272\u901a\u9053", "disposition": []},
            headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        score = submitted.json()["score"]
        assert score["serious_error_triggered"] is True
        assert "MISSED_REQUIRED_FOLLOW_UP" in score["serious_error_codes"]


def test_follow_up_reassessment_choice_advances_backend_state_only_after_student_decision():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers)
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": L2, "zone": "\u4e13\u75c5\u7eff\u8272\u901a\u9053"},
            headers=headers,
        )
        response = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_10"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
    assert data["decision"]["whether_correct"] is True
    assert data["state_update"]
    assert data["state_update"]["title"] == "\u6a21\u62df\u7b2c10\u5206\u949f\u60a3\u8005\u72b6\u6001"
    assert data["state_update"]["simulation_minute"] == 10
    assert data["state_update"]["expression"]
    assert data["state_update"]["current_stage"] == "REASSESSMENT_DUE"
    assert "HR 112" not in str(data["state_update"])
    assert "HR 112" not in str(data.get("visible_events", []))
    assert data["show_decision_panel"] is True


def test_repeated_relative_reassessment_choice_advances_from_current_minute_to_next_event():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, case_id="TRIAGE-DYN-RLQ-001")
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": "Ⅲ级", "zone": "黄区"},
            headers=headers,
        )

        first = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"},
            headers=headers,
        )
        assert first.status_code == 200, first.text
        first_data = first.json()
        assert first_data["state_update"]["simulation_minute"] == 15
        assert first_data["decision"]["selected_interval_minutes"] == 15
        assert first_data["decision"]["scheduled_reassessment_minute"] == 15

        second = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"},
            headers=headers,
        )
        assert second.status_code == 200, second.text
        second_data = second.json()
        assert second_data["state_update"]["simulation_minute"] == 30
        assert second_data["decision"]["selected_interval_minutes"] == 15
        assert second_data["decision"]["scheduled_reassessment_minute"] == 30
        assert second_data["state_update"]["state_name"] != first_data["state_update"]["state_name"]

        detail = client.get(f"/api/triage/training/records/{record_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        stored_updates = detail.json()["record"]["state_updates"]
        assert [item["simulation_minute"] for item in stored_updates[-2:]] == [15, 30]
        assert all(item.get("created_at") for item in stored_updates[-2:])

        measured = client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "blood_pressure", "pain_score"]},
            headers=headers,
        )
        assert measured.status_code == 200, measured.text
        by_id = {item["id"]: item for item in measured.json()["measurements"]}
        assert by_id["heart_rate"]["value"] == 122
        assert by_id["pain_score"]["value"] == 8


def test_recorded_continuous_monitor_updates_connected_channels_without_counting_as_reassessment():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, case_id="TRIAGE-DYN-RLQ-001")
        measured = client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "respiratory_rate", "spo2", "blood_pressure"]},
            headers=headers,
        )
        assert measured.status_code == 200, measured.text
        initial = client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": "Ⅲ级", "zone": "黄区", "disposition": ["心电监护"]},
            headers=headers,
        )
        assert initial.status_code == 200, initial.text

        advanced = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"},
            headers=headers,
        )
        assert advanced.status_code == 200, advanced.text
        snapshot = advanced.json()["monitor_snapshot"]
        assert snapshot["simulation_minute"] == 15
        by_id = {item["id"]: item for item in snapshot["measurements"]}
        assert by_id["heart_rate"]["value"] == 108
        assert by_id["respiratory_rate"]["value"] == 22
        assert by_id["spo2"]["value"] == 98
        assert by_id["blood_pressure"]["value"] == "108/68"
        assert all("interpretation" not in item for item in snapshot["measurements"])

        detail = client.get(f"/api/triage/training/records/{record_id}", headers=headers)
        record = detail.json()["record"]
        assert [item["simulation_minute"] for item in record["vital_measurement_log"]] == [0]
        assert record["continuous_monitor_log"][-1]["simulation_minute"] == 15
        assert not (record.get("timeline_state") or {}).get("reassessment_completed", False)


def test_final_submit_does_not_fabricate_reassessment_without_post_change_evidence():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, case_id="TRIAGE-DYN-RLQ-001")
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": "Ⅲ级", "zone": "黄区", "reassessment_minutes": 15},
            headers=headers,
        )
        for _ in range(2):
            response = client.post(
                f"/api/triage/training/{record_id}/follow-up-decision",
                json={"selected_option": "reassess_15"},
                headers=headers,
            )
            assert response.status_code == 200, response.text

        submitted = client.post(
            f"/api/triage/training/{record_id}/submit",
            json={"level": "Ⅱ级", "zone": "红区", "disposition": ["通知医生"]},
            headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        score = submitted.json()["score"]
        record = submitted.json()["record"]

    assert "NO_REASSESS_AFTER_WORSENING" in score["serious_error_codes"]
    assert score["serious_error_triggered"] is True
    assert not (record.get("timeline_state") or {}).get("reassessment_completed", False)
    assert any(
        action.get("action_type") == "retriage_without_reassessment_evidence"
        for action in record.get("student_actions") or []
    )


def test_reassessment_must_follow_latest_change_not_only_earlier_timeline_node():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, case_id="TRIAGE-DYN-RLQ-001")
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": "Ⅲ级", "zone": "黄区", "reassessment_minutes": 15},
            headers=headers,
        )
        first = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"},
            headers=headers,
        )
        assert first.json()["state_update"]["simulation_minute"] == 15
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "blood_pressure", "pain_score"]},
            headers=headers,
        )
        second = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"},
            headers=headers,
        )
        assert second.json()["state_update"]["simulation_minute"] == 30

        submitted = client.post(
            f"/api/triage/training/{record_id}/submit",
            json={"level": "Ⅱ级", "zone": "红区", "disposition": ["通知医生"]},
            headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        codes = submitted.json()["score"]["serious_error_codes"]

    assert "NO_REASSESS_AFTER_WORSENING" in codes
    assert "T30_VITALS_NOT_REMEASURED" in codes


def test_post_latest_change_vital_measurement_counts_as_real_reassessment_evidence():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, case_id="TRIAGE-DYN-RLQ-001")
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": "Ⅲ级", "zone": "黄区", "reassessment_minutes": 15},
            headers=headers,
        )
        for _ in range(2):
            client.post(
                f"/api/triage/training/{record_id}/follow-up-decision",
                json={"selected_option": "reassess_15"},
                headers=headers,
            )
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "blood_pressure", "respiratory_rate", "spo2", "pain_score"]},
            headers=headers,
        )
        submitted = client.post(
            f"/api/triage/training/{record_id}/submit",
            json={"level": "Ⅱ级", "zone": "红区", "disposition": ["通知医生"]},
            headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        score = submitted.json()["score"]

    assert "NO_REASSESS_AFTER_WORSENING" not in score["serious_error_codes"]


def test_initial_decision_moves_to_waiting_even_if_prior_stage_was_arrival():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers)
        response = client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": L2, "zone": "\u4e13\u75c5\u7eff\u8272\u901a\u9053", "reassessment_minutes": 10},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        decision = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_10"},
            headers=headers,
        )
        assert decision.status_code == 200, decision.text
        assert decision.json()["state_update"]["current_stage"] == "REASSESSMENT_DUE"


def test_follow_up_decision_record_alias_accepts_post():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers)
        client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": L2, "zone": "\u4e13\u75c5\u7eff\u8272\u901a\u9053"},
            headers=headers,
        )
        response = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision/record",
            json={"selected_option": "reassess_10"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["decision"]["selected_option"] == "reassess_10"


def test_final_submit_after_follow_up_records_reassessment_upgrade_and_notify():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers)
        initial = client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={"level": L2, "zone": "\u4e13\u75c5\u7eff\u8272\u901a\u9053", "reassessment_minutes": 10},
            headers=headers,
        )
        assert initial.status_code == 200, initial.text
        decision = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision/record",
            json={"selected_option": "reassess_10"},
            headers=headers,
        )
        assert decision.status_code == 200, decision.text
        measured = client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": []},
            headers=headers,
        )
        assert measured.status_code == 200, measured.text
        submitted = client.post(
            f"/api/triage/training/{record_id}/submit",
            json={
                "level": "\u2160\u7ea7",
                "zone": "\u7ea2\u533a",
                "disposition": ["\u901a\u77e5\u533b\u751f"],
                "reason": "\u590d\u8bc4\u540e\u5347\u7ea7\u5e76\u901a\u77e5\u533b\u751f",
                "note": "\u8bb0\u5f55\u590d\u8bc4\u548c\u91cd\u65b0\u5206\u8bca\u7ed3\u679c",
            },
            headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        record = submitted.json()["record"]
        decisions = record.get("triage_decisions") or []
        actions = record.get("student_actions") or []
        action_types = {item.get("action_type") for item in actions}

        assert any(item.get("decision_type") == "initial" for item in decisions)
        assert any(item.get("decision_type") == "reassessment" and item.get("level") == "\u2160\u7ea7" for item in decisions)
        assert "reassess" in action_types
        assert "upgrade_triage" in action_types
        assert "notify_doctor" in action_types
        assert any((item.get("simulation_minute") or 0) > 0 for item in record.get("vital_measurement_log") or [])
        assert record.get("final_level_selected") == "\u2160\u7ea7"
        assert record.get("final_zone_selected") == "\u7ea2\u533a"


def test_stable_case_over_reassessment_is_light_deduction_not_critical():
    case = {
        "external_id": "stable-demo",
        "standard_answer": {"triage_level": "\u2163\u7ea7", "triage_zone": "\u7eff\u533a"},
    }
    record = {"follow_up_decisions": [], "student_actions": []}
    result = record_follow_up_decision(record, case, {"selected_option": "reassess_30"})
    assert result["decision"]["whether_correct"] is False

    scored = score_follow_up_decisions(record, case)
    assert scored["score"] < scored["max"]
    assert "OVER_REASSESSMENT" in scored["issue_codes"]
    assert not any(item["critical_fail"] for item in scored["serious_errors"])


def test_static_high_risk_case_upgrade_notify_is_not_over_triage():
    case = {
        "external_id": "static-chest-demo",
        "case_dynamic_type": "critical",
        "standard_answer": {"triage_level": "\u2161\u7ea7", "triage_zone": "\u7ea2\u533a"},
    }
    record = {"follow_up_decisions": [], "student_actions": []}
    result = record_follow_up_decision(record, case, {"selected_option": "upgrade_notify_doctor"})
    assert result["decision"]["whether_correct"] is True
    assert result["decision"]["issue_code"] == ""

    scored = score_follow_up_decisions(record, case)
    assert scored["score"] == scored["max"]
    assert "OVER_TRIAGE" not in scored["issue_codes"]


def test_same_minute_reassessment_and_safe_retriage_resolve_accidental_complete_choice():
    case = {
        "external_id": "dynamic-same-node-correction",
        "case_dynamic_type": "progressive_deterioration",
        "standard_final_triage_level": "\u2160\u7ea7",
        "standard_answer": {"triage_level": "\u2160\u7ea7", "triage_zone": "\u7ea2\u533a"},
    }
    record = {
        "follow_up_decisions": [
            {
                "selected_option": "complete_no_reassessment",
                "simulation_minute": 15,
                "whether_correct": False,
                "score_change": -8,
                "issue_code": "MISSED_REQUIRED_FOLLOW_UP",
            }
        ],
        "vital_measurement_log": [
            {
                "simulation_minute": 15,
                "measurement_ids": ["heart_rate", "blood_pressure", "respiratory_rate", "spo2", "pain_score"],
            }
        ],
        "triage_decisions": [
            {
                "decision_type": "reassessment",
                "simulation_minute": 15,
                "level": "\u2160\u7ea7",
                "area": "\u7ea2\u533a",
                "notify_doctor": True,
            }
        ],
        "student_actions": [
            {"action_type": "reassess", "simulation_minute": 15, "detail": {}},
            {"action_type": "notify_doctor", "simulation_minute": 15, "detail": {}},
        ],
    }

    scored = score_follow_up_decisions(record, case)

    assert scored["score"] == scored["max"]
    assert "MISSED_REQUIRED_FOLLOW_UP" not in scored["issue_codes"]
    assert "MISSED_REQUIRED_FOLLOW_UP" in scored["resolved_issue_codes"]
    assert not scored["serious_errors"]


def test_later_reassessment_does_not_erase_an_earlier_missed_follow_up():
    case = {
        "external_id": "dynamic-late-correction",
        "case_dynamic_type": "progressive_deterioration",
        "standard_final_triage_level": "\u2160\u7ea7",
        "standard_answer": {"triage_level": "\u2160\u7ea7", "triage_zone": "\u7ea2\u533a"},
    }
    record = {
        "follow_up_decisions": [
            {
                "selected_option": "complete_no_reassessment",
                "simulation_minute": 10,
                "whether_correct": False,
                "score_change": -8,
                "issue_code": "MISSED_REQUIRED_FOLLOW_UP",
            }
        ],
        "vital_measurement_log": [
            {"simulation_minute": 15, "measurement_ids": ["heart_rate", "blood_pressure"]}
        ],
        "triage_decisions": [
            {"decision_type": "reassessment", "simulation_minute": 15, "level": "\u2160\u7ea7", "area": "\u7ea2\u533a"}
        ],
        "student_actions": [
            {"action_type": "reassess", "simulation_minute": 15, "detail": {}},
            {"action_type": "notify_doctor", "simulation_minute": 15, "detail": {}},
        ],
    }

    scored = score_follow_up_decisions(record, case)

    assert "MISSED_REQUIRED_FOLLOW_UP" in scored["issue_codes"]
    assert any(item["critical_fail"] for item in scored["serious_errors"])

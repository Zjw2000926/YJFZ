import asyncio

from fastapi.testclient import TestClient

from main import app


def _headers(client: TestClient):
    response = client.post("/api/auth/login", json={"username": "student1", "password": "123456"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _start_dynamic(client: TestClient, headers: dict, mode: str = "practice", case_id: str = "TRIAGE-DYN-RLQ-001") -> str:
    response = client.post(
        "/api/triage/training/start",
        json={"case_external_id": case_id, "mode": mode},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["record_id"]


def _initial_triage(client: TestClient, headers: dict, record_id: str):
    response = client.post(
        f"/api/triage/training/{record_id}/initial-decision",
        json={"level": "Ⅲ级", "zone": "黄区", "reassessment_minutes": 30, "reason": "初始生命体征平稳但需候诊复评"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


def test_practice_timeline_hides_future_answer_details():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)

        response = client.get(f"/api/triage/training/{record_id}/timeline", headers=headers)
        assert response.status_code == 200
        events = response.json()["timeline_events"]
        future = [event for event in events if not event.get("triggered")]
        assert future
        forbidden_keys = {
            "expected_student_actions",
            "vital_changes",
            "standard_level_after_event",
            "severe_error_if_ignored",
            "severe_error_code",
            "consequence_if_missed",
        }
        for event in future:
            assert not forbidden_keys.intersection(event.keys())
            assert event.get("event_description") == "待观察"
            text = str(event)
            assert "升级为Ⅱ级" not in text
            assert "红区" not in text
            assert "HR 122" not in text


def test_due_event_cue_is_natural_not_answer_like():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)
        _initial_triage(client, headers, record_id)

        response = client.post(
            f"/api/triage/training/{record_id}/timeline/advance",
            json={"minutes": 30},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        text = str(response.json().get("due_events", [])) + str(response.json().get("events", []))
        for leak in ["升级为Ⅱ级", "调整至红区", "必须立即", "严重错误", "expected_student_actions"]:
            assert leak not in text
        assert "候诊巡视" in text or "患者主动表示" in text


def test_timeline_advance_returns_state_snapshot_without_patient_chat_message():
    from services.triage_repository import get_record

    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)
        _initial_triage(client, headers, record_id)

        response = client.post(
            f"/api/triage/training/{record_id}/timeline/advance",
            json={"minutes": 30},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["state_update"]["type"] == "patient_state_snapshot"
        assert data["state_update"]["minute"] == data["current_minute"]
        assert "模拟第" in data["state_update"]["title"]

        record = get_record(record_id)
        stored_messages = record.get("messages") or []
        assert not any("HR 122" in str(message.get("content")) for message in stored_messages)
        assert not any("疼痛明显加重" in str(message.get("content")) for message in stored_messages)


def test_timeline_advance_state_snapshot_changes_at_each_dynamic_patient_state():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers, case_id="TRIAGE-002")

        t8 = client.post(
            f"/api/triage/training/{record_id}/timeline/advance",
            json={"minutes": 8},
            headers=headers,
        )
        assert t8.status_code == 200, t8.text
        t8_update = t8.json()["state_update"]
        assert t8_update["minute"] == 8
        assert t8_update["expression"]
        assert "HR 112" not in str(t8_update)
        assert "112次/分" not in str(t8_update)
        for event in t8.json().get("visible_events", []):
            assert "HR 112" not in str(event)
            assert "112次/分" not in str(event)

        t15 = client.post(
            f"/api/triage/training/{record_id}/timeline/advance",
            json={"minutes": 7},
            headers=headers,
        )
        assert t15.status_code == 200, t15.text
        t15_update = t15.json()["state_update"]
        assert t15_update["minute"] == 15
        assert t15_update["expression"]
        assert "BP" not in str(t15_update)
        assert "92/60" not in str(t15_update)
        for event in t15.json().get("visible_events", []):
            assert "BP" not in str(event)
            assert "92/60" not in str(event)
        assert t15_update["expression"] != t8_update["expression"]


def test_t15_reassessment_uses_current_state_standard_not_global_rule():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)
        _initial_triage(client, headers, record_id)
        client.post(f"/api/triage/training/{record_id}/timeline/advance", json={"minutes": 15}, headers=headers)
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "blood_pressure", "pain_score", "respiratory_rate"]},
            headers=headers,
        )

        response = client.post(
            f"/api/triage/training/{record_id}/reassess",
            json={"selected_level": "Ⅲ级", "selected_zone": "黄区", "notify_doctor": True},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        rule = data["rule_result"]
        assert rule["final_standard_level"] == "Ⅲ级"
        assert rule["under_triage"] is False
        assert data["upgrade_needed"] is False


def test_t30_reassessment_requires_level_two_when_not_upgraded():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)
        _initial_triage(client, headers, record_id)
        client.post(f"/api/triage/training/{record_id}/timeline/advance", json={"minutes": 30}, headers=headers)
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "blood_pressure", "pain_score", "respiratory_rate"]},
            headers=headers,
        )

        response = client.post(
            f"/api/triage/training/{record_id}/reassess",
            json={"selected_level": "Ⅲ级", "selected_zone": "黄区", "notify_doctor": False},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["rule_result"]["final_standard_level"] == "Ⅱ级"
        assert data["rule_result"]["under_triage"] is True
        assert data["upgrade_needed"] is True


def test_dynamic_vital_interpretations_are_chinese():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)
        _initial_triage(client, headers, record_id)
        client.post(f"/api/triage/training/{record_id}/timeline/advance", json={"minutes": 30}, headers=headers)

        response = client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["temperature", "heart_rate", "respiratory_rate", "blood_pressure", "pain_score"]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        interpretations = " ".join(item.get("interpretation", "") for item in response.json()["measurements"])
        assert "Heart rate" not in interpretations
        assert "Fever may" not in interpretations
        assert "Blood pressure" not in interpretations
        assert "风险" in interpretations or "复评" in interpretations


def test_dynamic_vital_labels_units_and_early_warning_are_patient_facing():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers, case_id="TRIAGE-002")
        _initial_triage(client, headers, record_id)
        client.post(
            f"/api/triage/training/{record_id}/follow-up-decision/record",
            json={"selected_option": "reassess_10"},
            headers=headers,
        )
        response = client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate", "respiratory_rate", "spo2", "pain_score"]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        by_id = {item["id"]: item for item in response.json()["measurements"]}
        assert by_id["heart_rate"]["label"] == "心率"
        assert by_id["heart_rate"]["unit"] == "次/分"
        assert by_id["heart_rate"]["is_abnormal"] is True
        assert "复评" in by_id["heart_rate"]["interpretation"] or "风险" in by_id["heart_rate"]["interpretation"]
        assert by_id["spo2"]["label"] == "SpO₂"
        assert by_id["spo2"]["unit"] == "%"


def test_first_look_observation_uses_natural_defaults():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers)

        response = client.post(
            f"/api/triage/training/{record_id}/observe",
            json={"observation_ids": ["skin_perfusion", "consciousness"]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        values = [item["value"] for item in response.json()["observations"]]
        assert all("未描述" not in value for value in values)
        assert any("皮肤灌注" in value or "冷汗" in value or "苍白" in value for value in values)


def test_current_symptom_questions_do_not_match_trauma_or_head_injury():
    from services.triage_intent import match_intent

    questions = [
        "我看到你有点坐不住，现在疼痛比刚才怎么样？有没有新的不舒服？",
        "你现在脸色发白出汗，头晕吗？疼痛几分？",
    ]
    for question in questions:
        ids = {item["intent_id"] for item in match_intent(question)}
        assert "ask_trauma_detail" not in ids
        assert "ask_head_injury" not in ids
        assert {"ask_aggravating_relieving", "ask_severity"} & ids

    history_ids = {item["intent_id"] for item in match_intent("以前有没有做过相关手术？")}
    assert "ask_past_history" in history_ids


def test_llm_output_guard_blocks_unsupported_medical_facts(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "true")

    async def fake_call_llm(messages, **kwargs):
        return "以前做过一次阑尾手术，现在还有点头晕、冒冷汗。"

    monkeypatch.setattr("services.triage_llm_patient.call_llm", fake_call_llm)

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-006")
    result = asyncio.run(generate_triage_patient_reply(
        case,
        {"disclosed_slots": [], "messages": [], "variant_id": "default"},
        "什么时候开始疼的？",
    ))
    assert "阑尾手术" not in result["content"]
    assert "冒冷汗" not in result["content"]
    assert "头晕" not in result["content"]
    assert any("unsupported_medical_fact" in item for item in result.get("violations", []))


def test_required_llm_api_reply_also_uses_fact_guard(monkeypatch):
    async def fake_call_llm(messages, **kwargs):
        return "没有什么病史，就是现在头晕、冒冷汗，感觉血压掉下来了。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-DYN-RLQ-001")
    dialog_result = {
        "content": "没有高血压糖尿病，也没有明确相关手术史。",
        "reply_mode": "slot_rule",
        "matched_slots": ["past_history"],
        "question_type": "factual_question",
    }
    result = asyncio.run(require_llm_patient_reply(
        case,
        {"id": "guarded", "mode": "practice", "disclosed_slots": []},
        "以前有没有做过相关手术？",
        dialog_result,
    ))
    assert "头晕" not in result["content"]
    assert "冒冷汗" not in result["content"]
    assert "血压掉" not in result["content"]
    assert "手术史" in result["content"] or "高血压" in result["content"]
    assert any("unsupported_medical_fact" in item for item in result.get("llm_violations", []))


def test_t15_first_look_observation_is_a_current_state_snapshot():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers, case_id="TRIAGE-002")

        initial = client.post(
            f"/api/triage/training/{record_id}/observe",
            json={"observation_ids": ["appearance", "skin_perfusion", "consciousness"]},
            headers=headers,
        )
        assert initial.status_code == 200, initial.text
        initial_by_id = {item["id"]: item for item in initial.json()["observations"]}

        advanced = client.post(
            f"/api/triage/training/{record_id}/timeline/advance",
            json={"minutes": 15},
            headers=headers,
        )
        assert advanced.status_code == 200, advanced.text

        reassessment = client.post(
            f"/api/triage/training/{record_id}/observe",
            json={"observation_ids": ["appearance", "skin_perfusion", "consciousness"]},
            headers=headers,
        )
        assert reassessment.status_code == 200, reassessment.text
        current = reassessment.json()["observations"]
        current_by_id = {item["id"]: item for item in current}

        assert all(item["simulation_minute"] == 15 for item in current)
        assert all(item["patient_state_id"] == "T15_event_2" for item in current)
        assert current_by_id["appearance"]["value"] != initial_by_id["appearance"]["value"]
        assert "头晕" in current_by_id["appearance"]["value"]
        assert "苍白" in current_by_id["skin_perfusion"]["value"]
        assert "烦躁" in current_by_id["consciousness"]["value"]


def test_compound_history_message_route_does_not_turn_llm_omission_into_503(monkeypatch):
    async def incomplete_llm_reply(*args, **kwargs):
        return "护士，我有高血压。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", incomplete_llm_reply)

    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start_dynamic(client, headers, case_id="TRIAGE-002")
        response = client.post(
            f"/api/triage/training/{record_id}/message",
            json={"content": "有心脏病或者高血压吗？"},
            headers=headers,
        )

        assert response.status_code == 200, response.text
        reply = response.json()["reply"]
        assert "心脏" in reply
        assert "高血压" in reply or "血压高" in reply
        assert response.json()["llm_called"] is True

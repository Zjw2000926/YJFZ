import asyncio

from fastapi.testclient import TestClient

from main import app
from services.case_validator import validate_case
from services.feedback_evidence import (
    canonical_measurement,
    collect_measured_items,
    filter_missed_red_flags,
    filter_missed_slots,
)
from services.report_generator import generate_training_report
from services.triage_follow_up import selected_reassessment_interval
from services.triage_intent import match_intent
from services.triage_patient_dialogue import (
    _compound_history_reply_gaps,
    _fact_polarity_conflicts,
    _unsupported_history_assertions,
    _validated_slot_facts,
    classifyQuestionType,
    require_llm_patient_reply,
)
from services.triage_repository import get_case, get_record
from services.triage_reassessment import has_symptom_reassessment_evidence
from services.triage_rules.engine import evaluate as evaluate_triage_rules
from services.vital_sign_service import measure_multiple_vital_signs


def _headers(client: TestClient) -> dict:
    response = client.post("/api/auth/login", json={"username": "student1", "password": "123456"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _start(client: TestClient, headers: dict, case_id: str) -> str:
    response = client.post(
        "/api/triage/training/start",
        json={"case_external_id": case_id, "mode": "practice"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["record_id"]


def test_vital_aliases_do_not_convert_heart_rate_or_respiration_to_temperature():
    assert canonical_measurement("heart_rate") == "heart_rate"
    assert canonical_measurement("heart_rate_bpm") == "heart_rate"
    assert canonical_measurement("respiratory_rate") == "respiratory_rate"
    assert canonical_measurement("respiratory_rate_bpm") == "respiratory_rate"
    measured = collect_measured_items(
        {"measured_vitals": ["temperature_c", "heart_rate_bpm", "respiratory_rate_bpm"]}
    )
    assert {"temperature", "heart_rate", "respiratory_rate"}.issubset(measured)


def test_reviewed_required_question_fact_overrides_conflicting_legacy_slot():
    case = get_case("TRIAGE-DYN-RLQ-001")
    slot = next(
        item for item in case["dialogue_state_machine"]["slots"]
        if item.get("slot_id") == "past_history"
    )
    facts = _validated_slot_facts(slot, case)
    assert any("做过一次阑尾手术" in item for item in facts)
    assert not any("没有明确相关手术史" in item for item in facts)


def test_current_comparison_question_is_classified_as_subjective_state_question():
    assert classifyQuestionType("现在和刚才相比怎么样，有没有新的不舒服？") == "subjective_question"


def test_combined_chief_complaint_onset_and_location_question_matches_all_intents():
    matches = match_intent("你哪里不舒服，是什么时候开始的，疼在哪里？")
    intents = {item["intent_id"] for item in matches}
    assert {"ask_chief_complaint", "ask_onset_time", "ask_pain_location"}.issubset(intents)


def test_smoking_question_never_false_matches_pediatric_seizure_intent():
    smoking_intents = {
        item["intent_id"]
        for item in match_intent("以前有心脏病、高血压、糖尿病吗？平时抽烟吗？")
    }
    seizure_intents = {
        item["intent_id"]
        for item in match_intent("孩子刚才四肢抽搐，还翻白眼了吗？")
    }
    assert "ask_smoking_alcohol" in smoking_intents
    assert "ask_children_seizure" not in smoking_intents
    assert "ask_children_seizure" in seizure_intents


def test_required_llm_reply_repairs_fact_polarity_inversion(monkeypatch):
    case = get_case("TRIAGE-DYN-RLQ-001")
    replies = iter([
        "我有高血压糖尿病，以前也没做过什么手术。",
        "我没有高血压和糖尿病，不过很多年前做过一次阑尾手术。",
    ])
    calls = []

    async def fake_call_llm(*args, **kwargs):
        calls.append(kwargs.get("purpose"))
        return next(replies)

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    result = asyncio.run(
        require_llm_patient_reply(
            case,
            {"id": "polarity-test", "mode": "practice", "messages": []},
            "你以前有什么病，做过手术吗？",
            {
                "content": "没有高血压糖尿病，以前做过一次阑尾手术。",
                "reply_mode": "slot_rule",
                "matched_slots": ["past_history"],
                "matched_intents": ["ask_past_history"],
                "disclosed_slots": ["past_history"],
                "question_type": "factual_question",
            },
        )
    )
    assert calls == ["triage_patient_required", "triage_patient_fact_repair"]
    assert "没有高血压" in result["content"]
    assert "做过一次阑尾手术" in result["content"]


def test_fact_polarity_accepts_natural_postposed_chinese_negation():
    facts = ["没有高血压糖尿病，以前做过一次阑尾手术。"]
    assert _fact_polarity_conflicts("高血压、糖尿病我都没有，阑尾手术很多年前做过一次。", facts) == []


def test_fact_polarity_preserves_unknown_history_without_treating_it_as_positive():
    facts = ["有高血压，没查过心脏病。"]
    assert _fact_polarity_conflicts("我有高血压，心脏病以前没有专门查过。", facts) == []
    assert _fact_polarity_conflicts("我有高血压，也确诊过心脏病。", facts) == ["心脏病"]


def test_compound_history_question_requires_each_risk_factor_to_be_addressed():
    question = "以前有心脏病、高血压、糖尿病吗？平时抽烟吗？"
    incomplete = "有的，我有高血压，心脏病以前没查过。"
    complete = "我有高血压，心脏病没查过；糖尿病和抽烟这两项我现在说不太清楚。"
    assert _compound_history_reply_gaps(question, incomplete) == ["糖尿病", "吸烟"]
    assert _compound_history_reply_gaps(question, complete) == []


def test_unknown_history_factor_must_remain_uncertain_in_patient_reply():
    question = "以前有心脏病、高血压、糖尿病吗？平时抽烟吗？"
    facts = ["有高血压好几年了，平时吃降压药，没查过心脏。"]
    invented = "我有高血压，心脏病没查过，糖尿病不太确定，平时不抽烟。"
    grounded = "我有高血压，心脏病没查过；糖尿病和抽烟这两项我不太确定。"
    assert _unsupported_history_assertions(question, invented, facts) == ["吸烟"]
    assert _unsupported_history_assertions(question, grounded, facts) == []


def test_required_llm_reply_repairs_omitted_parts_of_compound_history_question(monkeypatch):
    case = get_case("TRIAGE-STATIC-CHEST-II-001")
    replies = iter([
        "有的，我有高血压，平时吃降压药，心脏病没查过。",
        "我有高血压，平时吃降压药，心脏病没查过；没有糖尿病，平时不抽烟。",
    ])
    calls = []

    async def fake_call_llm(*args, **kwargs):
        calls.append(kwargs.get("purpose"))
        return next(replies)

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    result = asyncio.run(
        require_llm_patient_reply(
            case,
            {"id": "compound-history-test", "mode": "practice", "messages": []},
            "以前有心脏病、高血压、糖尿病吗？平时抽烟吗？",
            {
                "content": "有高血压好几年了，平时吃降压药，没查过心脏。",
                "reply_mode": "slot_rule",
                "matched_slots": ["past_history", "smoking_history"],
                "matched_intents": ["ask_past_history", "ask_smoking_alcohol"],
                "disclosed_slots": ["past_history", "smoking_history"],
                "question_type": "factual_question",
            },
        )
    )
    assert calls == ["triage_patient_required", "triage_patient_fact_repair"]
    assert _compound_history_reply_gaps(
        "以前有心脏病、高血压、糖尿病吗？平时抽烟吗？",
        result["content"],
    ) == []


def test_static_measurement_creates_complete_timeline_evidence():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, "TRIAGE-STATIC-CHEST-II-001")
        response = client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": ["heart_rate_bpm", "respiratory_rate_bpm", "spo2_percent"]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        record = get_record(record_id)
    assert len(record.get("vital_measurement_log") or []) == 1
    assert set(record["vital_measurement_log"][0]["canonical_items"]) == {
        "heart_rate", "respiratory_rate", "spo2"
    }
    assert any(item.get("action_type") == "measure_vitals" for item in record.get("student_actions") or [])


def test_negative_skin_observation_is_not_marked_abnormal():
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, "TRIAGE-DYN-RLQ-001")
        response = client.post(
            f"/api/triage/training/{record_id}/observe",
            json={"observation_ids": ["skin_perfusion"]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        skin = response.json()["observations"][0]
    assert "未见明显" in skin["value"]
    assert skin["is_abnormal"] is False


def test_explicit_follow_up_interval_overrides_legacy_initial_value():
    record = {
        "triage_decisions": [
            {"decision_type": "initial", "reassessment_minutes": 30},
        ],
        "follow_up_decisions": [
            {"selected_option": "reassess_15", "selected_time": 15, "simulation_minute": 0},
        ],
    }
    assert selected_reassessment_interval(record) == 15


def test_dynamic_t15_t30_flow_records_due_deterioration_reassessment_and_retriage():
    all_vitals = [
        "temperature_c", "heart_rate_bpm", "respiratory_rate_bpm", "blood_pressure",
        "spo2_percent", "pain_score", "consciousness",
    ]
    with TestClient(app) as client:
        headers = _headers(client)
        record_id = _start(client, headers, "TRIAGE-DYN-RLQ-001")
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": all_vitals}, headers=headers,
        )
        initial = client.post(
            f"/api/triage/training/{record_id}/initial-decision",
            json={
                "level": "Ⅲ级", "zone": "黄区", "reason": "右下腹痛逐渐加重，育龄女性需关注。",
                "note": "黄区候诊，症状加重立即报告。", "disposition": ["普通候诊"],
            }, headers=headers,
        )
        assert initial.status_code == 200, initial.text
        t15 = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"}, headers=headers,
        )
        assert t15.status_code == 200, t15.text
        assert t15.json()["state_update"]["simulation_minute"] == 15
        assert t15.json()["state_update"]["current_stage"] == "REASSESSMENT_DUE"
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": all_vitals}, headers=headers,
        )
        t30 = client.post(
            f"/api/triage/training/{record_id}/follow-up-decision",
            json={"selected_option": "reassess_15"}, headers=headers,
        )
        assert t30.status_code == 200, t30.text
        assert t30.json()["state_update"]["simulation_minute"] == 30
        assert t30.json()["state_update"]["current_stage"] == "DETERIORATED"
        client.post(
            f"/api/triage/training/{record_id}/measure",
            json={"measurement_ids": all_vitals}, headers=headers,
        )
        submitted = client.post(
            f"/api/triage/training/{record_id}/submit",
            json={
                "level": "Ⅱ级", "zone": "红区", "disposition": ["通知医生", "立即处理"],
                "reason": "T30疼痛加重、冷汗、头晕、心率增快且血压下降。",
                "note": "完成复评并升级Ⅱ级红区，已通知医生。",
            }, headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        score = submitted.json()["score"]
        record = get_record(record_id)

    history = record["timeline_state"]["stage_history"]
    destinations = [item.get("to") for item in history]
    assert "REASSESSMENT_DUE" in destinations
    assert "DETERIORATED" in destinations
    assert "REASSESSMENT" in destinations
    assert "RE_TRIAGE" in destinations
    assert "FINAL_DISPOSITION" in destinations
    assert destinations[-1] == "COMPLETED"
    assert selected_reassessment_interval(record) == 15
    assert [item["simulation_minute"] for item in record["vital_measurement_log"]] == [0, 15, 30]
    assert len([d for d in record["triage_decisions"] if d.get("decision_type") == "reassessment"]) == 1
    assert any(item.get("action_type") == "record_note" for item in record.get("student_actions") or [])
    assert {"heart_rate", "respiratory_rate"}.issubset(
        set(score["feedback"]["feedback_evidence"]["measured_items"])
    )
    reassessment_time = next(
        item for item in score["score_explanations"]
        if item.get("dimension_id") == "reassessment_time"
    )
    interval = next(item for item in reassessment_time["criteria"] if item.get("id") == "set_interval")
    assert "15分钟" in interval["evidence"]
    assert all("Missing record note" not in item for item in score["timeline_report"]["incorrect_points"])
    for strength in score["feedback"]["strengths"]:
        name, displayed = strength.rsplit("：", 1)
        assert displayed == f"{score['detail_scores'][name]['score']:g}/{score['detail_scores'][name]['max']:g}"


def test_report_does_not_claim_note_missing_when_note_is_persisted():
    case = get_case("TRIAGE-DYN-RLQ-001")
    record = {
        "user_id": 2,
        "notes": [{"content": "完成复评并记录。", "simulation_minute": 30}],
        "triage_reason": "根据病情变化重新分诊。",
        "student_actions": [{"action_type": "record_note", "simulation_minute": 30, "detail": {}}],
        "timeline_state": {"timeline_events": [], "stage_history": []},
        "triage_decisions": [],
    }
    report = generate_training_report(record, case, {}, {})
    assert all("Missing record note" not in item for item in report["incorrect_points"])
    assert all("未记录分诊" not in item for item in report["incorrect_points"])


def test_case_validator_reports_dialogue_polarity_conflict_as_warning():
    case = {
        "case_id": "CONFLICT-CASE",
        "case_type": "static",
        "standard_answer": {"triage_level": "Ⅲ级"},
        "required_measurements": [{"id": "heart_rate", "value": 80}],
        "required_questions": [{"id": "past_history", "answer": "没有高血压，做过阑尾手术。"}],
        "dialogue_state_machine": {
            "slots": [{"slot_id": "past_history", "answer_facts": ["有高血压，没做过手术。"]}],
        },
    }
    result = validate_case(case)
    assert any("conflicts with reviewed required_question facts" in item for item in result["warnings"])


def test_case_validator_reports_broken_feedback_presentation_text():
    case = {
        "case_id": "BROKEN-FEEDBACK-CASE",
        "case_type": "static",
        "standard_answer": {"triage_level": "\u2162\u7ea7"},
        "required_measurements": [{"id": "heart_rate", "value": 80}],
        "feedback": {
            "reason_for_triage_level": "\u9ad8\u8840\u538b\u63d0\u793a\u98ce\u9669\u300210.",
        },
    }

    result = validate_case(case)

    assert any("dangling numbered fragment" in item for item in result["warnings"])


def test_acute_abdomen_reason_covers_peritoneal_irritation_risk_semantically():
    record = {
        "triage_reason": "考虑高危急腹症，需密切复评。",
        "messages": [],
        "student_actions": [],
    }
    assert filter_missed_red_flags(["腹膜刺激征可能"], record) == []


def test_potential_ectopic_risk_does_not_trigger_without_positive_bleeding_finding():
    case = get_case("TRIAGE-DYN-RLQ-001")
    result = evaluate_triage_rules(
        case,
        {
            "simulation_minute": 0,
            "disclosed_slots": ["menstrual_history"],
            "measured_vitals": [],
            "final_level_selected": "Ⅲ级",
        },
    ).to_dict()
    assert "SYMPTOM_ECTOPIC_MIN_II" not in {
        item["rule_id"] for item in result["rule_hits"]
    }
    assert result["minimum_level_by_rules"] != "Ⅱ级"


def test_ectopic_rule_triggers_when_risk_label_and_positive_bleeding_both_exist():
    case = {
        "patient_profile": {"age": 30, "gender": "女"},
        "clinical_information": {
            "key_positive_information": ["下腹痛伴阴道流血"],
        },
        "critical_signals": [{"id": "ectopic_risk", "label": "异位妊娠风险"}],
        "standard_answer": {
            "triage_level": "Ⅱ级",
            "triage_zone": "红区",
            "minimum_safe_level": "Ⅱ级",
        },
        "required_measurements": [],
    }
    result = evaluate_triage_rules(
        case,
        {
            "simulation_minute": 0,
            "disclosed_slots": ["menstrual_history"],
            "measured_vitals": [],
            "final_level_selected": "Ⅱ级",
        },
    ).to_dict()
    assert "SYMPTOM_ECTOPIC_MIN_II" in {
        item["rule_id"] for item in result["rule_hits"]
    }
    assert result["minimum_level_by_rules"] == "Ⅱ级"


def test_dynamic_rule_comparison_uses_state_standard_at_each_timeline_minute():
    case = get_case("TRIAGE-DYN-RLQ-001")
    initial = evaluate_triage_rules(
        case,
        {
            "status": "in_progress",
            "timeline_state": {"current_simulated_minute": 0},
            "measured_vitals": [],
            "disclosed_slots": [],
            "final_level_selected": "Ⅲ级",
        },
    ).to_dict()
    deteriorated = evaluate_triage_rules(
        case,
        {
            "status": "submitted",
            "timeline_state": {"current_simulated_minute": 30},
            "measured_vitals": [],
            "disclosed_slots": [],
            "final_level_selected": "Ⅱ级",
        },
    ).to_dict()

    assert initial["final_standard_level"] == "Ⅲ级"
    assert initial["over_triage"] is False
    assert deteriorated["final_standard_level"] == "Ⅱ级"
    assert deteriorated["under_triage"] is False
    assert deteriorated["over_triage"] is False


def test_current_feeling_question_counts_as_post_change_symptom_reassessment():
    record = {
        "timeline_state": {
            "timeline_events": [
                {
                    "event_type": "deterioration",
                    "scheduled_minute": 15,
                    "triggered": True,
                    "requires_reassessment": True,
                }
            ]
        },
        "messages": [
            {
                "role": "student",
                "content": "\u4f60\u73b0\u5728\u611f\u89c9\u600e\u4e48\u6837\uff1f",
                "simulation_minute": 15,
            }
        ],
        "student_actions": [],
    }

    assert has_symptom_reassessment_evidence(record) is True


def test_past_history_question_does_not_claim_medication_or_allergy_coverage():
    case = get_case("TRIAGE-002")
    question = "\u4f60\u6709\u9ad8\u8840\u538b\u5417\uff0c\u6700\u8fd1\u63a7\u5236\u5f97\u600e\u4e48\u6837\uff1f"
    record = {
        "messages": [{"role": "student", "content": question, "simulation_minute": 0}],
        "intent_events": [{"intent": "ask_past_history", "slot": "past_history", "simulation_minute": 0}],
        "student_actions": [
            {
                "action_type": "ask_question",
                "simulation_minute": 0,
                "detail": {
                    "content": question,
                    "matched_intents": ["ask_past_history"],
                    "matched_slots": ["past_history"],
                },
            }
        ],
    }

    missed = filter_missed_slots(case, record)

    assert "\u7528\u836f\u53f2" in missed
    assert "\u8fc7\u654f\u53f2" in missed


def test_later_skin_perfusion_uses_current_patient_state_in_measurement_and_report():
    case = get_case("TRIAGE-002")
    record = {
        "timeline_state": {
            "current_simulated_minute": 15,
            "current_patient_state_id": "T15_event_2",
            "timeline_events": [],
            "stage_history": [],
        },
        "vital_measurement_log": [
            {
                "simulation_minute": 15,
                "measurement_ids": ["skin_perfusion"],
                "result": {"skin_perfusion": "\u795e\u5fd7\u6e05\u695a\uff0c\u8f7b\u5ea6\u51fa\u6c57\uff0c\u9762\u8272\u7a0d\u82cd\u767d"},
            }
        ],
        "student_actions": [],
        "triage_decisions": [],
    }

    measured = measure_multiple_vital_signs(record, case, ["skin_perfusion"])[0]
    report = generate_training_report(record, case, {}, {})
    reported = report["vital_sign_timeline"][0]["result"]["skin_perfusion"]

    assert "\u9762\u8272\u82cd\u767d" in measured["value"]
    assert "\u51fa\u6c57" in measured["value"]
    assert "\u9762\u8272\u82cd\u767d" in reported
    assert "\u51fa\u6c57" in reported

from services.triage_v6_services import generate_learning_path


def _capture_storage(monkeypatch):
    saved = {}
    monkeypatch.setattr("services.triage_v6_services._load", lambda _path: [])
    monkeypatch.setattr("services.triage_v6_services._save", lambda _path, data: saved.update({"data": data}))
    return saved


def test_learning_path_uses_competency_evidence_and_recommended_cases(monkeypatch):
    saved = _capture_storage(monkeypatch)
    profile = {
        "summary": {"total_records": 4, "avg_score": 72},
        "competency_profile": {
            "version": "triage_competency_framework_v1",
            "evidence_attempts": 4,
            "readiness_status": "developing",
            "serious_error_attempts": 0,
            "undertriage_attempts": 0,
        },
        "recommended_practice": [
            {
                "case_category": "候诊复评与安全管理",
                "reason": "跨病例证据得分偏低。",
                "practice_action": "状态变化后重新比较症状和关键生命体征。",
                "recommended_case_ids": ["TRIAGE-DYN-RLQ-001"],
            }
        ],
    }

    path = generate_learning_path(12, profile)

    assert path["version"] == "competency_transfer_path_v2"
    assert path["source_competency_version"] == "triage_competency_framework_v1"
    assert path["recommendations"][0]["focus"] == "候诊复评与安全管理"
    assert path["recommendations"][0]["recommended_case_ids"] == ["TRIAGE-DYN-RLQ-001"]
    assert "至少2个不同病例" in path["recommendations"][0]["success_criteria"]
    assert saved["data"][-1]["id"] == path["id"]


def test_learning_path_prioritizes_safety_remediation(monkeypatch):
    _capture_storage(monkeypatch)
    profile = {
        "summary": {"total_records": 3},
        "competency_profile": {
            "evidence_attempts": 3,
            "readiness_status": "developing",
            "serious_error_attempts": 1,
            "undertriage_attempts": 1,
        },
        "recommended_practice": [],
    }

    path = generate_learning_path(13, profile)

    safety = path["recommendations"][0]
    assert safety["type"] == "safety"
    assert safety["priority"] == 1
    assert "严重错误" in safety["reason"]
    assert "教师复核" in safety["success_criteria"]


def test_learning_path_creates_baseline_plan_when_no_evidence_exists(monkeypatch):
    _capture_storage(monkeypatch)

    path = generate_learning_path(
        14,
        {
            "summary": {"total_records": 0},
            "competency_profile": {"evidence_attempts": 0, "readiness_status": "insufficient_evidence"},
            "recommended_practice": [],
        },
    )

    baseline = path["recommendations"][0]
    assert baseline["type"] == "baseline"
    assert "TRIAGE-STATIC-CHEST-II-001" in baseline["recommended_case_ids"]
    assert "TRIAGE-DYN-RLQ-001" in baseline["recommended_case_ids"]

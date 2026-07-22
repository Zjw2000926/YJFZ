from copy import deepcopy

from auth import hash_password
from models import User
from services.case_readiness import evaluate_case_library, evaluate_case_readiness
from services.triage_repository import get_case, list_cases


def test_approved_case_library_passes_six_pillar_readiness_gate():
    cases = [get_case(item["external_id"]) for item in list_cases(include_draft=True)]

    result = evaluate_case_library(cases)

    assert result["ready"] is True
    assert result["total"] >= 2
    assert result["static_count"] >= 1
    assert result["dynamic_count"] >= 1
    assert result["ready_count"] == result["total"]


def test_case_readiness_reports_missing_competency_rubric_instead_of_silently_passing():
    case = deepcopy(get_case("TRIAGE-DYN-RLQ-001"))
    case.pop("scoring_rubric", None)
    case.pop("dynamic_scoring_rubric", None)

    result = evaluate_case_readiness(case)
    competency = next(item for item in result["pillars"] if item["pillar_id"] == "competency_core")

    assert result["ready"] is False
    assert competency["passed"] is False
    assert any("评分量表" in issue for issue in competency["issues"])


def test_static_case_marks_dynamic_course_as_not_applicable_but_remains_ready():
    result = evaluate_case_readiness(get_case("TRIAGE-STATIC-CHEST-II-001"))
    dynamic = next(item for item in result["pillars"] if item["pillar_id"] == "dynamic_course")

    assert result["ready"] is True
    assert dynamic["status"] == "not_applicable"
    assert dynamic["passed"] is True


def test_case_readiness_rejects_doctor_address_in_nurse_triage_opening_line():
    case = deepcopy(get_case("TRIAGE-DYN-RLQ-001"))
    case["initial_exposure"]["opening_line"] = "医生，我胸口不舒服。"

    result = evaluate_case_readiness(case)
    dialogue = next(item for item in result["pillars"] if item["pillar_id"] == "grounded_llm_dialogue")

    assert result["ready"] is False
    assert any("护士错误称为医生" in issue for issue in dialogue["issues"])


def test_case_review_detail_exposes_six_pillar_readiness(client, teacher):
    _, token = teacher
    response = client.get(
        "/api/triage/cases/TRIAGE-DYN-RLQ-001/review-detail",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    readiness = response.json()["case"]["readiness"]
    assert readiness["ready"] is True
    assert len(readiness["pillars"]) == 6


def test_case_cannot_be_approved_when_teaching_readiness_fails(client, db_session, monkeypatch):
    reviewer = User(
        username="readiness_reviewer",
        password_hash=hash_password("reviewer123"),
        role="reviewer",
        display_name="就绪度审核员",
    )
    db_session.add(reviewer)
    db_session.commit()
    login = client.post("/api/auth/login", json={"username": "readiness_reviewer", "password": "reviewer123"})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    incomplete = deepcopy(get_case("TRIAGE-DYN-RLQ-001"))
    incomplete.pop("scoring_rubric", None)
    incomplete.pop("dynamic_scoring_rubric", None)
    monkeypatch.setattr("routers.triage.get_case", lambda _case_id: incomplete)

    response = client.post(
        "/api/triage/cases/TRIAGE-DYN-RLQ-001/review",
        json={"status": "approved", "comment": "should be blocked"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert detail["message"] == "病例训练就绪度校验未通过，不能审核通过"
    assert any("评分量表" in error for error in detail["errors"])


def test_teacher_cannot_directly_approve_or_reject_case(client, teacher):
    _, token = teacher
    headers = {"Authorization": f"Bearer {token}"}

    approve = client.post(
        "/api/triage/cases/TRIAGE-DYN-RLQ-001/review",
        json={"status": "approved", "comment": "teacher must not approve"},
        headers=headers,
    )
    reject = client.post(
        "/api/triage/cases/TRIAGE-DYN-RLQ-001/review",
        json={"status": "rejected", "comment": "teacher must not reject"},
        headers=headers,
    )

    assert approve.status_code == 403
    assert reject.status_code == 403
    assert "审核员或管理员" in approve.json()["detail"]

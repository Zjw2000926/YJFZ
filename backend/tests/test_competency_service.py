from services.competency_service import (
    build_attempt_competency_debrief,
    build_student_competency_profile,
)
from services import triage_stats


def _dimension(dimension_id, score, maximum, deductions=None):
    return {
        "dimension_id": dimension_id,
        "score": score,
        "max": maximum,
        "criteria": [
            {
                "met": not deductions,
                "evidence": "学员操作证据",
                "deduction_reason": deductions or "",
            }
        ],
    }


def _record(record_id, *, risk=15, triage=15, severe=False, under=False, category="胸痛"):
    return {
        "id": record_id,
        "user_id": 7,
        "case_external_id": f"CASE-{record_id}",
        "assessment_case_snapshot": {"external_id": f"CASE-{record_id}", "category": category},
        "total_score": 80,
        "pass_status": "pass",
        "severe_error_triggered": severe,
        "rule_result": {"under_triage": under},
        "started_at": f"2026-07-{int(record_id):02d}T08:00:00+00:00",
        "score_detail": {
            "第一眼评估": _dimension("first_look", 8, 8),
            "高危信号识别": _dimension("risk", risk, 15, "红旗证据不足" if risk < 12 else None),
            "分诊等级判断": _dimension("triage_level", triage, 15, "存在低估" if triage < 12 else None),
        },
    }


def test_attempt_debrief_links_deductions_to_transfer_practice():
    result = {
        "detail_scores": {
            "高危信号识别": _dimension("risk", 6, 15, "未明确归纳高危信号"),
            "分诊等级判断": _dimension("triage_level", 15, 15),
        },
        "severe_error_triggered": False,
    }

    debrief = build_attempt_competency_debrief(
        {"id": "record-1"},
        {"external_id": "CASE-1", "category": "胸痛"},
        result,
    )

    assert debrief["priority_gaps"][0]["competency_id"] == "risk"
    assert "未明确归纳高危信号" in debrief["priority_gaps"][0]["deductions"]
    assert debrief["transfer_plan"][0]["competency_id"] == "risk"
    assert debrief["reflection_prompts"]
    assert debrief["safety_gate_met"] is True


def test_profile_uses_weighted_dimension_evidence_and_reports_confidence():
    records = [
        _record("1", risk=6, triage=15, category="胸痛"),
        _record("2", risk=9, triage=15, category="卒中"),
        _record("3", risk=15, triage=15, category="感染"),
    ]

    profile = build_student_competency_profile(records, user_id=7)
    dimensions = {item["competency_id"]: item for item in profile["dimensions"]}

    assert dimensions["risk"]["score_percent"] == 66.7
    assert dimensions["risk"]["status"] == "developing"
    assert dimensions["risk"]["confidence"] == "moderate"
    assert profile["priority_gaps"][0]["competency_id"] == "risk"
    assert profile["evidence_attempts"] == 3


def test_serious_error_prevents_simulation_readiness_even_with_high_scores():
    records = [
        _record("1", severe=False, category="胸痛"),
        _record("2", severe=True, under=True, category="卒中"),
        _record("3", severe=False, category="感染"),
    ]

    profile = build_student_competency_profile(records, user_id=7)

    assert profile["gates"]["safety_gate"] is False
    assert profile["readiness_status"] == "developing"
    assert profile["serious_error_attempts"] == 1
    assert profile["undertriage_attempts"] == 1


def test_student_stats_no_longer_uses_pass_status_as_competency_accuracy(monkeypatch):
    records = [
        _record("1", risk=3, triage=6, category="胸痛"),
        _record("2", risk=3, triage=6, category="卒中"),
    ]
    # Both records are marked pass, but the evidence shows weak decisions.
    monkeypatch.setattr(triage_stats, "_all_records", lambda: records)

    stats = triage_stats.get_student_stats(7)

    assert stats["summary"]["triage_accuracy"] == 0.4
    assert stats["summary"]["critical_recognition_rate"] == 0.2
    assert stats["competency_profile"]["priority_gaps"]
    assert stats["weaknesses"][0]["type"] in {"risk", "triage_level"}

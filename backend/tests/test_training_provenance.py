from types import SimpleNamespace

from routers.triage import _filter_record_for_view
from services.scoring_engine import score_case
from services.training_provenance import (
    build_start_provenance,
    content_sha256,
    resolve_case_for_record,
    snapshot_case,
)
from services.triage_repository import get_case


def test_case_snapshot_is_immutable_and_resolves_before_live_library():
    original = {"external_id": "CASE-1", "title": "原始病例", "standard_answer": {"triage_level": "Ⅱ级"}}
    frozen = snapshot_case(original)
    record = {"case_external_id": "CASE-1", "assessment_case_snapshot": frozen}
    original["title"] = "病例库后来修改的标题"

    resolved = resolve_case_for_record(record, lambda _: original)

    assert resolved["title"] == "原始病例"
    assert resolved["standard_answer"]["triage_level"] == "Ⅱ级"


def test_provenance_contains_case_rubric_rule_and_reference_hashes():
    case = get_case("TRIAGE-001")
    provenance = build_start_provenance(case)

    assert provenance["case"]["content_sha256"] == content_sha256(snapshot_case(case))
    assert len(provenance["case"]["content_sha256"]) == 64
    assert len(provenance["rubric"]["content_sha256"]) == 64
    assert len(provenance["rule_set"]["content_sha256"]) == 64
    assert provenance["reference_set"]["id"] == "triage_reference_set_v1"
    assert {item["id"] for item in provenance["reference_set"]["references"]} >= {
        "ENA_ESI_5", "ACEM_ATS_G24_V6", "CTAS_2025"
    }


def test_scoring_result_records_complete_assessment_provenance():
    case = get_case("TRIAGE-001")
    record = {
        "id": "provenance-score",
        "case_external_id": "TRIAGE-001",
        "assessment_provenance": build_start_provenance(case),
        "messages": [],
        "actions": [],
        "student_actions": [],
        "disclosed_slots": [],
        "intent_events": [],
        "measured_vitals": [],
        "observed_items": [],
        "final_level_selected": "Ⅰ级",
        "final_zone_selected": "红区",
        "final_disposition": [],
        "timeline_state": {},
    }

    result = score_case(record, case)
    scoring = result["assessment_provenance"]["scoring"]

    assert result["app_version"]
    assert result["rule_set_version"] == result["rule_result"]["rule_set_version"]
    assert scoring["scoring_version"] == result["scoring_version"]
    assert scoring["score_explanation_version"] == result["score_explanation_version"]
    assert result["timeline_report"]["assessment_provenance"] == result["assessment_provenance"]


def test_complete_case_snapshot_is_never_exposed_through_record_view():
    record = {
        "id": "record-1",
        "mode": "practice",
        "show_feedback_immediately": True,
        "assessment_case_snapshot": {"standard_answer": {"triage_level": "Ⅰ级"}},
        "assessment_provenance": {"case": {"content_sha256": "abc"}},
    }
    manager = SimpleNamespace(role="teacher")
    student = SimpleNamespace(role="student")

    manager_view = _filter_record_for_view(record, manager)
    student_view = _filter_record_for_view(record, student)

    assert "assessment_case_snapshot" not in manager_view
    assert "assessment_case_snapshot" not in student_view
    assert manager_view["assessment_provenance"]["case"]["content_sha256"] == "abc"

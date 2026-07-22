import json

from services import triage_admin_repository, triage_repository, triage_stats


def test_all_records_detects_dynamic_assignment_attempt_from_case_library(monkeypatch, tmp_path):
    records_dir = tmp_path / "records"
    records_dir.mkdir()
    monkeypatch.setattr(triage_stats, "RECORDS_DIR", str(records_dir))
    monkeypatch.setattr(
        triage_admin_repository,
        "list_attempts",
        lambda: [
            {
                "attempt_id": "attempt-1",
                "case_id": "TRIAGE-002",
                "student_id": "student-1",
                "score": 88,
                "passed": True,
                "status": "submitted",
                "started_at": "2026-07-01T08:00:00+00:00",
                "submitted_at": "2026-07-01T08:10:00+00:00",
            }
        ],
    )
    monkeypatch.setattr(
        triage_repository,
        "get_case",
        lambda case_id: {
            "external_id": case_id,
            "is_dynamic": True,
            "dynamic_timeline": {"enabled": True},
        },
    )

    records = triage_stats._all_records()

    assert records[0]["case_external_id"] == "TRIAGE-002"
    assert records[0]["is_dynamic"] is True


def test_overview_tolerates_malformed_runtime_record_fields(monkeypatch, tmp_path):
    records_dir = tmp_path / "records"
    records_dir.mkdir()
    (records_dir / "record-1.json").write_text(
        json.dumps(
            {
                "id": "record-1",
                "case_external_id": "TRIAGE-002",
                "total_score": 82,
                "pass_status": "pass",
                "is_dynamic": True,
                "timeline_state": [],
                "measured_vitals": None,
                "severe_error_codes": {"unexpected": "shape"},
                "started_at": "bad-date",
                "submitted_at": "bad-date",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(triage_stats, "RECORDS_DIR", str(records_dir))
    monkeypatch.setattr(triage_admin_repository, "list_attempts", lambda: [])
    monkeypatch.setattr(
        triage_repository,
        "get_case",
        lambda case_id: {
            "external_id": case_id,
            "is_dynamic": True,
            "dynamic_timeline": {"enabled": True},
            "required_measurements": [{"id": "heart_rate_bpm"}],
        },
    )

    overview = triage_stats.get_overview()

    assert overview["total_records"] == 1
    assert overview["scored_records"] == 1
    assert overview["avg_score"] == 82
    assert overview["reassessment_rate"] == 0


def test_overview_critical_recognition_uses_high_acuity_denominator(monkeypatch, tmp_path):
    records_dir = tmp_path / "records"
    records_dir.mkdir()
    records = [
        {
            "id": "critical-correct",
            "case_external_id": "CASE-CRITICAL-2",
            "total_score": 90,
            "pass_status": "pass",
            "standard_answer": {"triage_level": "Ⅱ级"},
            "final_level_selected": "Ⅱ级",
            "severe_error_triggered": False,
        },
        {
            "id": "low-acuity-pass",
            "case_external_id": "CASE-LOW-4",
            "total_score": 95,
            "pass_status": "pass",
            "standard_answer": {"triage_level": "Ⅳ级"},
            "final_level_selected": "Ⅳ级",
            "severe_error_triggered": False,
        },
        {
            "id": "critical-undertriage",
            "case_external_id": "CASE-CRITICAL-1",
            "total_score": 40,
            "pass_status": "fail",
            "standard_answer": {"triage_level": "Ⅰ级"},
            "final_level_selected": "Ⅳ级",
            "severe_error_triggered": True,
            "severe_error_codes": ["LEVEL1_UNDER_TRIAGE"],
        },
    ]
    for record in records:
        (records_dir / f"{record['id']}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(triage_stats, "RECORDS_DIR", str(records_dir))
    monkeypatch.setattr(triage_admin_repository, "list_attempts", lambda: [])

    overview = triage_stats.get_overview()

    assert overview["scored_records"] == 3
    assert overview["critical_records"] == 2
    assert overview["critical_recognized_records"] == 1
    assert overview["critical_recognition_rate"] == 0.5
    assert overview["undertriage_records"] == 1


def test_overview_derives_critical_standard_from_case_library(monkeypatch, tmp_path):
    records_dir = tmp_path / "records"
    records_dir.mkdir()
    (records_dir / "record-1.json").write_text(
        json.dumps(
            {
                "id": "record-1",
                "case_external_id": "CASE-STANDARD-FROM-LIBRARY",
                "total_score": 88,
                "pass_status": "pass",
                "final_level_selected": "Ⅱ级",
                "severe_error_triggered": False,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(triage_stats, "RECORDS_DIR", str(records_dir))
    monkeypatch.setattr(triage_admin_repository, "list_attempts", lambda: [])
    monkeypatch.setattr(
        triage_repository,
        "get_case",
        lambda case_id: {
            "external_id": case_id,
            "standard_answer": {"triage_level": "Ⅱ级"},
        },
    )

    overview = triage_stats.get_overview()

    assert overview["critical_records"] == 1
    assert overview["critical_recognized_records"] == 1
    assert overview["critical_recognition_rate"] == 1

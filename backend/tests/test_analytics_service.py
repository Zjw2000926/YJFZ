from services import analytics_service


def test_class_analytics_counts_reassessment_selected_triage_level(monkeypatch):
    record = {
        "id": "record-1",
        "effective_score": 86,
        "pass_status": "pass",
        "is_dynamic": True,
        "timeline_state": {"reassessments": [{"minute": 30}]},
        "triage_decisions": [
            {
                "decision_type": "reassessment",
                "selected_triage_level": "Ⅱ级",
            }
        ],
        "student_actions": [{"action_type": "notify_doctor"}],
    }
    monkeypatch.setattr(
        analytics_service,
        "get_cohort",
        lambda class_id: {"id": class_id, "name": "测试班级", "members": [{"user_id": 1}]},
    )
    monkeypatch.setattr(
        analytics_service,
        "list_attempts",
        lambda task_id=None: [
            {"attempt_id": "attempt-1", "student_id": 1, "record_id": "record-1", "status": "submitted"}
        ],
    )
    monkeypatch.setattr(analytics_service, "list_records", lambda user_id=None: [{"id": "record-1"}])
    monkeypatch.setattr(analytics_service, "get_record", lambda record_id: record)
    monkeypatch.setattr(analytics_service, "get_teacher_review", lambda attempt_id: None)

    result = analytics_service.compute_class_analytics("class-1")

    assert result["completed_attempts"] == 1
    assert result["retriage_correct_rate"] == 100

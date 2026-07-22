def test_expert_feedback_includes_score_deduction_items():
    from services.score_explanation import enrich_score_result
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    assert case is not None
    result = {
        "total_score": 80,
        "feedback": {"correct_points": ["已识别部分高危信息"]},
        "detail_scores": {
            "主诉与聚焦病史采集": {"score": 4, "max": 12},
            "生命体征与客观评估": {"score": 5, "max": 12},
        },
    }

    enriched = enrich_score_result({"messages": [], "student_actions": []}, case, result)
    missed = (enriched.get("feedback") or {}).get("missed_content") or []

    assert missed, "expert feedback should not only show correct points when score dimensions lose points"

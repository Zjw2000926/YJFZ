from services.patient_speech_quality import deduplicate_patient_speech


def test_repeated_pain_score_and_emotion_are_removed_without_losing_other_facts():
    reply = (
        "我现在主要就是疼得大概有8分，脸色好像有点发白，出了冷汗，我头晕，"
        "疼痛大概有8分，有点难受，也有点担心，有点不舒服，也有点担心。"
    )

    cleaned = deduplicate_patient_speech(reply)

    assert cleaned.count("8分") == 1
    assert cleaned.count("担心") == 1
    assert sum(cleaned.count(term) for term in ("难受", "不舒服")) == 1
    assert "脸色好像有点发白" in cleaned
    assert "出了冷汗" in cleaned
    assert "我头晕" in cleaned


def test_positive_and_negative_symptom_statements_are_not_collapsed_together():
    cleaned = deduplicate_patient_speech("刚开始没有头晕，后来我有点头晕了。")

    assert "没有头晕" in cleaned
    assert "有点头晕" in cleaned


def test_distinct_symptoms_remain_available_for_triage_reasoning():
    cleaned = deduplicate_patient_speech("胸口疼得厉害，喘不上气，出了一身冷汗，还有点恶心。")

    assert "胸口疼" in cleaned
    assert "喘不上气" in cleaned
    assert "冷汗" in cleaned
    assert "恶心" in cleaned

import asyncio


def test_history_question_uses_history_slot_without_current_state_labels(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    assert case is not None
    result = asyncio.run(
        generate_triage_patient_reply(
            case,
            {"disclosed_slots": [], "messages": [], "variant_id": "default"},
            "你有高血压和糖尿病吗？有心脏病吗？",
        )
    )

    assert "past_history" in result["matched_slots"]
    assert "当前主诉" not in result["content"]
    assert "当前症状" not in result["content"]


def test_required_llm_reply_strips_structured_patient_labels(monkeypatch):
    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    async def fake_call_llm(*args, **kwargs):
        return (
            "嗯，有的，当前主诉: 以前有高血压、糖尿病，控制得不太好，"
            "心脏病以前没特别查过，"
            "当前症状: 胸口还是闷得厉害，严重程度/疼痛评分: 七八分，"
            "规则草稿中已经表达的病例事实: 感觉快受不了了。"
        )

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    case = get_case("TRIAGE-002")
    assert case is not None

    result = asyncio.run(
        require_llm_patient_reply(
            case,
            {"id": "dialogue-regression", "mode": "practice", "messages": []},
            "你有高血压和糖尿病吗？有心脏病吗？",
            {
                "content": "以前有高血压、糖尿病，控制得不太好。",
                "reply_mode": "slot_rule",
                "matched_slots": ["past_history"],
                "matched_intents": ["ask_past_history"],
                "disclosed_slots": ["past_history"],
                "should_append_disclosed": True,
                "question_type": "factual_question",
            },
        )
    )

    assert "当前主诉" not in result["content"]
    assert "当前症状" not in result["content"]
    assert "严重程度/疼痛评分" not in result["content"]
    assert "规则草稿" not in result["content"]
    assert "高血压" in result["content"] or "糖尿病" in result["content"]


def test_required_llm_reply_strips_english_case_field_labels(monkeypatch):
    from services.triage_patient_dialogue import require_llm_patient_reply

    async def fake_call_llm(*args, **kwargs):
        return (
            "chief_complaint: 胸口像被压着，"
            "symptom_description: 休息了还没完全好，"
            "risk_signals: 出汗多，有点喘。"
        )

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    case = {
        "case_id": "FIELD-LABEL-LEAK-REGRESSION",
        "initial_exposure": {"chief_complaint": "胸口像被压着，休息了还没完全好。"},
        "patient_states": [
            {
                "state_id": "s0",
                "time_minute": 0,
                "symptom_description": "胸口像被压着，休息了还没完全好，出汗多，有点喘。",
            }
        ],
    }

    result = asyncio.run(
        require_llm_patient_reply(
            case,
            {"id": "field-label-leak", "mode": "practice", "messages": []},
            "你现在哪里不舒服？",
            {
                "content": "胸口像被压着，休息了还没完全好，出汗多，有点喘。",
                "reply_mode": "subjective_policy",
                "matched_slots": [],
                "matched_intents": [],
                "disclosed_slots": [],
                "should_append_disclosed": False,
                "question_type": "subjective_question",
            },
        )
    )

    forbidden = ["chief_complaint", "symptom_description", "risk_signals", "patient_state"]
    assert all(term not in result["content"] for term in forbidden)
    assert "胸口" in result["content"]


def test_severity_reply_never_exposes_slot_label(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    assert case is not None
    result = asyncio.run(
        generate_triage_patient_reply(
            case,
            {"disclosed_slots": [], "messages": [], "variant_id": "default"},
            "疼痛程度怎样，1到10分打几分",
        )
    )

    assert "严重程度/疼痛评分" not in result["content"]
    assert "规则草稿" not in result["content"]
    assert "当前主诉" not in result["content"]
    assert "当前症状" not in result["content"]
    assert "分" in result["content"] or "疼" in result["content"]


def test_subjective_dynamic_reply_does_not_self_report_objective_vitals(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply

    case = {
        "case_id": "DYNAMIC-OBJECTIVE-VITAL-FILTER",
        "initial_exposure": {"chief_complaint": "腹痛"},
        "patient_states": [
            {
                "state_id": "s30",
                "time_minute": 30,
                "symptom_description": "我现在头晕，BP降至92/60 mmHg，面色苍白，疼痛大概8分，有点难受。",
                "appearance": "神志清楚，轻度出汗，面色稍苍白。",
                "pain_score": 8,
                "risk_signals": ["血压下降", "头晕", "疼痛加重"],
            }
        ],
    }
    record = {
        "timeline_state": {
            "current_patient_state_id": "s30",
            "current_simulated_minute": 30,
        },
        "disclosed_slots": [],
        "messages": [],
        "variant_id": "default",
    }

    result = asyncio.run(generate_triage_patient_reply(case, record, "您感觉怎么样？"))

    assert "BP" not in result["content"]
    assert "92/60" not in result["content"]
    assert "mmHg" not in result["content"]
    assert "血压下降" not in result["content"]
    assert "我现在我现在" not in result["content"]
    assert "头晕" in result["content"]


def test_required_llm_reply_filters_objective_vitals_from_patient_speech(monkeypatch):
    from services.triage_patient_dialogue import require_llm_patient_reply

    async def fake_call_llm(*args, **kwargs):
        return "我现在头晕，BP降至92/60 mmHg，面色苍白，疼痛大概8分，有点难受。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    case = {
        "case_id": "DYNAMIC-LLM-VITAL-FILTER",
        "initial_exposure": {"chief_complaint": "腹痛"},
        "patient_states": [
            {
                "state_id": "s30",
                "time_minute": 30,
                "symptom_description": "我现在头晕，BP降至92/60 mmHg，面色苍白，疼痛大概8分。",
                "appearance": "神志清楚，轻度出汗，面色稍苍白。",
                "pain_score": 8,
            }
        ],
    }
    record = {
        "id": "dialogue-vital-filter",
        "mode": "practice",
        "timeline_state": {"current_patient_state_id": "s30"},
        "messages": [],
    }

    result = asyncio.run(
        require_llm_patient_reply(
            case,
            record,
            "您感觉怎么样？",
            {
                "content": "头晕，面色苍白，疼痛大概8分。",
                "reply_mode": "subjective_policy",
                "matched_slots": [],
                "matched_intents": [],
                "disclosed_slots": [],
                "should_append_disclosed": False,
                "question_type": "subjective_question",
            },
        )
    )

    assert "BP" not in result["content"]
    assert "92/60" not in result["content"]
    assert "mmHg" not in result["content"]
    assert "头晕" in result["content"]


def test_required_llm_reply_blocks_unsupported_aggravating_relieving_facts(monkeypatch):
    from services.triage_patient_dialogue import require_llm_patient_reply

    async def fake_call_llm(*args, **kwargs):
        return "护士，我这胸口像压了块石头，按着或者动一动就更疼，不动还好点。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    case = {
        "case_id": "CHEST-GROUNDED-REPLY",
        "initial_exposure": {"chief_complaint": "胸口像被压着，休息了还没完全好。"},
        "patient_states": [
            {
                "state_id": "s0",
                "time_minute": 0,
                "symptom_description": "胸口像被压着，休息了还没完全好。",
                "appearance": "神志清楚，轻度出汗。",
            }
        ],
    }
    record = {
        "id": "unsupported-aggravating",
        "mode": "practice",
        "timeline_state": {"current_patient_state_id": "s0"},
        "messages": [],
    }

    result = asyncio.run(
        require_llm_patient_reply(
            case,
            record,
            "你现在感觉怎么样？",
            {
                "content": "胸口像被压着，休息了还没完全好。",
                "reply_mode": "subjective_policy",
                "matched_slots": [],
                "matched_intents": [],
                "disclosed_slots": [],
                "should_append_disclosed": False,
                "question_type": "subjective_question",
            },
        )
    )

    assert "按着" not in result["content"]
    assert "动一动" not in result["content"]
    assert "不动还好" not in result["content"]
    assert "胸口" in result["content"]


def test_dynamic_chest_pain_filters_template_chest_wall_slot(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    assert case is not None
    result = asyncio.run(
        generate_triage_patient_reply(
            case,
            {"disclosed_slots": [], "messages": [], "variant_id": "default"},
            "你现在胸口疼痛按压或者活动会更痛吗？不动会不会好一点？",
        )
    )

    assert "按压和活动时更痛" not in result["content"]
    assert "安静不动稍好" not in result["content"]
    assert "按着" not in result["content"]
    assert "不动" not in result["content"]
    assert "胸口" in result["content"]


def test_true_chest_wall_case_keeps_supported_pressure_pain(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-006")
    assert case is not None
    result = asyncio.run(
        generate_triage_patient_reply(
            case,
            {"disclosed_slots": [], "messages": [], "variant_id": "default"},
            "是不是搬东西后胸口疼，按着更痛？",
        )
    )

    assert "搬" in result["content"]
    assert "按" in result["content"] or "胸壁" in result["content"]


def test_required_llm_reply_patientizes_system_risk_language(monkeypatch):
    from services.triage_patient_dialogue import require_llm_patient_reply

    async def fake_call_llm(*args, **kwargs):
        return "我现在主要就是NRS 8，提示休克早期风险，面色苍白，额部冷汗，诉头晕，有点担心，也有点担心。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", fake_call_llm)
    case = {
        "case_id": "DYNAMIC-PATIENTIZE-SYSTEM-LANGUAGE",
        "initial_exposure": {"chief_complaint": "腹痛"},
        "patient_states": [
            {
                "state_id": "s30",
                "time_minute": 30,
                "symptom_description": "头晕，疼痛加重，面色苍白。",
                "appearance": "神志清楚，额部冷汗，面色苍白。",
                "pain_score": 8,
                "risk_signals": ["提示休克早期风险", "诉头晕"],
            }
        ],
    }
    record = {
        "id": "dialogue-system-language-filter",
        "mode": "practice",
        "timeline_state": {"current_patient_state_id": "s30"},
        "messages": [],
    }

    result = asyncio.run(
        require_llm_patient_reply(
            case,
            record,
            "你现在感觉怎么样？",
            {
                "content": "头晕，疼痛加重。",
                "reply_mode": "subjective_policy",
                "matched_slots": [],
                "matched_intents": [],
                "disclosed_slots": [],
                "should_append_disclosed": False,
                "question_type": "subjective_question",
            },
        )
    )

    forbidden = ["NRS", "疼痛评分", "提示休克", "休克早期风险", "低估分诊风险", "诉头晕", "面色苍白", "额部冷汗", "神志清楚"]
    assert all(term not in result["content"] for term in forbidden)
    assert "头晕" in result["content"]
    assert "8分" in result["content"] or "疼" in result["content"]


def test_subjective_reply_filters_state_authored_risk_language(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply

    case = {
        "case_id": "DYNAMIC-STATE-RISK-LANGUAGE-FILTER",
        "initial_exposure": {"chief_complaint": "腹痛"},
        "patient_states": [
            {
                "state_id": "s30",
                "time_minute": 30,
                "symptom_description": "NRS 8，提示休克早期风险，诉头晕。",
                "appearance": "神志清楚，面色苍白，额部冷汗。",
                "pain_score": 8,
                "risk_signals": ["提示休克早期风险", "诉头晕"],
            }
        ],
    }
    record = {
        "timeline_state": {"current_patient_state_id": "s30", "current_simulated_minute": 30},
        "disclosed_slots": [],
        "messages": [],
        "variant_id": "default",
    }

    result = asyncio.run(generate_triage_patient_reply(case, record, "你现在感觉怎么样？"))

    forbidden = ["NRS", "疼痛评分", "提示休克", "休克早期风险", "低估分诊风险", "诉头晕", "面色苍白", "额部冷汗", "神志清楚"]
    assert all(term not in result["content"] for term in forbidden)
    assert "头晕" in result["content"]
    assert "8分" in result["content"] or "疼" in result["content"]


def test_dynamic_dialogue_prefers_minute_matched_state_over_stale_state_id(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply

    case = {
        "case_id": "DYNAMIC-STALE-DIALOGUE-STATE",
        "initial_exposure": {"chief_complaint": "胸痛"},
        "patient_states": [
            {
                "state_id": "s8",
                "time_minute": 8,
                "symptom_description": "胸口压着不舒服，轻微出汗。",
                "appearance": "能正常交流。",
            },
            {
                "state_id": "s15",
                "time_minute": 15,
                "symptom_description": "现在头晕得明显，胸口更难受。",
                "appearance": "脸色发白，出了冷汗。",
            },
        ],
    }
    record = {
        "timeline_state": {
            "current_patient_state_id": "s8",
            "current_simulated_minute": 15,
        },
        "disclosed_slots": [],
        "messages": [],
        "variant_id": "default",
    }

    result = asyncio.run(generate_triage_patient_reply(case, record, "你现在感觉怎么样？"))

    assert "头晕" in result["content"]
    assert "更难受" in result["content"] or "冷汗" in result["content"]


def test_t15_general_wellbeing_questions_use_current_state_not_initial_history(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    record = {
        "timeline_state": {
            "current_patient_state_id": "T15_event_2",
            "current_simulated_minute": 15,
        },
        "disclosed_slots": [],
        "messages": [],
        "variant_id": "default",
    }

    questions = [
        "你还好吗？",
        "现在还好吗？",
        "目前情况怎么样？",
        "这会儿还难受吗？",
        "有没有好一点？",
        "现在还疼吗？",
    ]
    for question in questions:
        result = asyncio.run(generate_triage_patient_reply(case, record, question))
        assert result["reply_mode"] == "current_state_policy", (question, result)
        assert "头晕" in result["content"], (question, result)
        assert "上楼" not in result["content"], (question, result)
        assert "歇一会儿" not in result["content"], (question, result)

    from services.triage_patient_dialogue import classifyQuestionType, _asks_current_state_detail
    assert classifyQuestionType("你以前身体还好吗？") == "factual_question"
    assert _asks_current_state_detail("你以前身体还好吗？") is False


def test_every_dynamic_case_routes_generic_wellbeing_to_latest_patient_state(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case, list_cases

    checked = []
    for summary in list_cases(include_draft=True):
        case_id = summary.get("external_id") or summary.get("case_id") or summary.get("id")
        case = get_case(case_id)
        states = (case or {}).get("patient_states") or []
        if len(states) < 2:
            continue
        latest = max(states, key=lambda item: int(item.get("time_minute") or 0))
        result = asyncio.run(generate_triage_patient_reply(
            case,
            {
                "timeline_state": {
                    "current_patient_state_id": latest.get("state_id"),
                    "current_simulated_minute": int(latest.get("time_minute") or 0),
                },
                "disclosed_slots": [],
                "messages": [],
                "variant_id": "default",
            },
            "现在还好吗？",
        ))
        assert result["reply_mode"] == "current_state_policy", (case_id, result)
        assert result["content"].strip(), case_id
        assert not any(term in result["content"] for term in ["病例信息中", "系统未提供", "分诊等级"]), (case_id, result)
        checked.append(case_id)

    assert len(checked) >= 30


def test_required_llm_current_state_answer_cannot_reintroduce_t0_trigger_facts(monkeypatch):
    calls = []

    async def stale_t0_llm(messages, **kwargs):
        calls.append({"prompt": messages[-1]["content"], "purpose": kwargs.get("purpose")})
        return "护士，胸口疼得有七八分，一上楼或者用点力就明显，坐下来能缓一缓。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", stale_t0_llm)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    result = asyncio.run(require_llm_patient_reply(
        case,
        {
            "id": "t15-temporal-grounding",
            "mode": "practice",
            "timeline_state": {
                "current_patient_state_id": "T15_event_2",
                "current_simulated_minute": 15,
            },
            "messages": [],
        },
        "现在还好吗？",
        {
            "content": "胸口这股闷劲一上楼一使劲就明显，坐下歇一会儿轻一点。",
            "reply_mode": "slot_rule",
            "matched_slots": ["severity", "slot_003"],
            "matched_intents": ["ask_severity"],
            "disclosed_slots": [],
            "should_append_disclosed": True,
            "question_type": "out_of_scope_question",
        },
    ))

    assert calls and calls[0]["purpose"] == "triage_patient_required"
    assert "头晕" in calls[0]["prompt"]
    assert "一上楼一使劲" not in calls[0]["prompt"]
    assert "头晕" in result["content"] or "脸色" in result["content"]
    assert "上楼" not in result["content"]
    assert "用点力" not in result["content"]
    assert "坐下来能缓" not in result["content"]
    assert "unsupported_medical_fact:上楼" in result["llm_violations"]


def test_compound_history_review_completes_grounded_answer_instead_of_failing(monkeypatch):
    calls = []

    async def incomplete_llm_reply(*args, **kwargs):
        calls.append(kwargs.get("purpose"))
        return "护士，我有高血压。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", incomplete_llm_reply)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    result = asyncio.run(require_llm_patient_reply(
        case,
        {"id": "compound-history", "mode": "practice", "messages": []},
        "有心脏病或者高血压吗？",
        {
            "content": "血压高、糖尿病都有十来年了；心脏以前没正经查过。",
            "reply_mode": "slot_rule",
            "matched_slots": ["slot_006"],
            "matched_intents": ["ask_past_history"],
            "disclosed_slots": ["slot_006"],
            "should_append_disclosed": True,
            "question_type": "factual_question",
        },
    ))

    assert calls == ["triage_patient_required", "triage_patient_fact_repair"]
    assert "高血压" in result["content"] or "血压高" in result["content"]
    assert "心脏" in result["content"]
    assert "COMPOUND_HISTORY_GROUNDED_COMPLETION" in result["llm_violations"]


def test_duration_and_context_trigger_questions_select_specific_case_facts(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import classifyQuestionType, generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    record = {"disclosed_slots": [], "messages": [], "variant_id": "default"}

    duration = asyncio.run(generate_triage_patient_reply(case, record, "具体多久了？"))
    assert duration["matched_slots"] == ["slot_001"]
    assert "上楼" in duration["content"]
    assert "onset_time" not in duration["matched_slots"]

    trigger_question = "什么情况下出现这种情况的？"
    trigger = asyncio.run(generate_triage_patient_reply(case, record, trigger_question))
    assert classifyQuestionType(trigger_question) == "trigger_question"
    assert "ask_aggravating_relieving" in trigger["matched_intents"]
    assert "ask_chief_complaint" not in trigger["matched_intents"]
    assert trigger["matched_slots"] == ["slot_003"]
    assert "上楼" in trigger["content"] or "使劲" in trigger["content"]
    assert "不愿走动" not in trigger["content"]


def test_required_llm_repairs_answer_that_repeats_chief_complaint_instead_of_trigger(monkeypatch):
    calls = []
    responses = iter([
        "胸口又闷又痛，但不愿走动。",
        "我是上楼使劲的时候开始胸闷的，坐下来歇一会儿会轻一点，但一直没全好。",
    ])

    async def focus_aware_llm(messages, **kwargs):
        calls.append({"prompt": messages[-1]["content"], "purpose": kwargs.get("purpose")})
        return next(responses)

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", focus_aware_llm)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    result = asyncio.run(require_llm_patient_reply(
        case,
        {
            "id": "trigger-focus-repair",
            "mode": "practice",
            "messages": [
                {"role": "student", "content": "你哪里不舒服？"},
                {"role": "patient", "content": "胸口又闷又痛，但不愿走动。"},
            ],
        },
        "什么情况下出现这种情况的？",
        {
            "content": "就是胸口这股闷劲一上楼一使劲就明显，坐下歇一会儿轻一点，但没全好。",
            "reply_mode": "trigger_policy",
            "matched_slots": ["slot_003"],
            "matched_intents": ["ask_aggravating_relieving"],
            "disclosed_slots": ["slot_003"],
            "should_append_disclosed": True,
            "question_type": "trigger_question",
        },
    ))

    assert [item["purpose"] for item in calls] == [
        "triage_patient_required",
        "triage_patient_fact_repair",
    ]
    assert "本题回答焦点：trigger" in calls[0]["prompt"]
    assert "上楼" in result["content"] or "使劲" in result["content"]
    assert "不愿走动" not in result["content"]
    assert any(item.startswith("ANSWER_FOCUS_OMISSION:") for item in result["llm_violations"])
    assert "RECENT_REPLY_REPETITION" in result["llm_violations"]


def test_similar_episode_question_uses_specific_case_slot(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import generate_triage_patient_reply
    from services.triage_repository import get_case

    result = asyncio.run(generate_triage_patient_reply(
        get_case("TRIAGE-002"),
        {"disclosed_slots": [], "messages": [], "variant_id": "default"},
        "\u4ee5\u524d\u6709\u8fc7\u8fd9\u79cd\u60c5\u51b5\u5417\uff1f",
    ))

    assert "slot_007" in result["matched_slots"]
    assert "\u6700\u8fd1\u4e0a\u697c" in result["content"]
    assert "\u4eca\u5929\u8fd9\u6b21\u6700\u91cd" in result["content"]


def test_required_llm_cannot_invent_precise_duration_from_vague_case_fact(monkeypatch):
    calls = []
    responses = iter([
        "大概有十来分钟了吧，就是上楼那会儿开始的。",
        "就是上楼那会儿开始闷的，歇了好一阵也没完全缓过来，具体多久我没看时间。",
    ])

    async def duration_safe_llm(messages, **kwargs):
        calls.append(kwargs.get("purpose"))
        return next(responses)

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", duration_safe_llm)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    result = asyncio.run(require_llm_patient_reply(
        case,
        {"id": "duration-boundary", "mode": "practice", "messages": []},
        "具体多久了？",
        {
            "content": "上楼那会儿开始闷的，歇了好一阵还没完全缓过来。",
            "reply_mode": "slot_rule",
            "matched_slots": ["slot_001"],
            "matched_intents": ["ask_onset_time", "ask_duration"],
            "disclosed_slots": ["slot_001"],
            "should_append_disclosed": True,
            "question_type": "factual_question",
        },
    ))

    assert calls == ["triage_patient_required", "triage_patient_fact_repair"]
    assert "十来分钟" not in result["content"]
    assert "上楼" in result["content"]
    assert any(item.startswith("UNSUPPORTED_DURATION_ASSERTION:") for item in result["llm_violations"])


def test_natural_medication_questions_route_to_medication_slot(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import classifyQuestionType, generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    questions = [
        "目前在吃什么药？",
        "现在服用什么药？",
        "平时吃的什么药？",
        "能告诉我药名吗？",
    ]
    for question in questions:
        result = asyncio.run(generate_triage_patient_reply(
            case,
            {"disclosed_slots": [], "messages": [], "variant_id": "default"},
            question,
        ))
        assert classifyQuestionType(question) == "factual_question", (question, result)
        assert "ask_medication" in result["matched_intents"], (question, result)
        assert result["matched_slots"] == ["medication"], (question, result)
        assert "降压药" in result["content"] and "降糖药" in result["content"], (question, result)
        assert "胸口像被压着" not in result["content"], (question, result)


def test_required_llm_repairs_medication_answer_that_repeats_chief_complaint(monkeypatch):
    calls = []
    responses = iter([
        "这个我不太清楚，我现在主要是胸口像被压着，休息了还没完全好。",
        "平时在吃降压药和降糖药，具体叫什么名字我记不清了。",
    ])

    async def medication_focus_llm(messages, **kwargs):
        calls.append(kwargs.get("purpose"))
        return next(responses)

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", medication_focus_llm)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    result = asyncio.run(require_llm_patient_reply(
        case,
        {
            "id": "medication-focus-repair",
            "mode": "practice",
            "messages": [{"role": "patient", "content": "胸口像被压着，休息了还没完全好。"}],
        },
        "目前在吃什么药？",
        {
            "content": "平时吃降压药和降糖药，叫什么名字记不清了。",
            "reply_mode": "slot_rule",
            "matched_slots": ["medication"],
            "matched_intents": ["ask_medication"],
            "disclosed_slots": ["medication"],
            "should_append_disclosed": True,
            "question_type": "factual_question",
        },
    ))

    assert calls == ["triage_patient_required", "triage_patient_fact_repair"]
    assert "降压药" in result["content"] and "降糖药" in result["content"]
    assert "胸口像被压着" not in result["content"]
    assert any(item.startswith("ANSWER_FOCUS_OMISSION:") for item in result["llm_violations"])


def test_pain_quality_questions_keep_using_quality_fact_after_timeline_deterioration(monkeypatch):
    monkeypatch.setenv("TRIAGE_USE_LLM", "false")

    from services.triage_patient_dialogue import classifyQuestionType, generate_triage_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    questions = ["疼痛性质是怎样的？", "疼痛是什么性质？", "怎么疼？", "哪种疼法？"]
    for question in questions:
        result = asyncio.run(generate_triage_patient_reply(
            case,
            {
                "disclosed_slots": ["slot_002", "symptom_detail"],
                "messages": [],
                "variant_id": "default",
                "timeline_state": {
                    "current_simulated_minute": 8,
                    "current_patient_state_id": "T8_event_1",
                },
            },
            question,
        ))

        assert classifyQuestionType(question) in {"factual_question", "subjective_question"}
        assert result["matched_slots"] == ["slot_002"], (question, result)
        assert "压着" in result["content"] and "闷" in result["content"], (question, result)
        assert "8/10" not in result["content"] and "出汗增加" not in result["content"], (question, result)


def test_required_llm_repairs_pain_quality_answer_that_only_repeats_deterioration(monkeypatch):
    calls = []

    async def wrong_focus_llm(messages, **kwargs):
        calls.append(kwargs.get("purpose"))
        return "胸痛加重至8/10，出汗增加。"

    monkeypatch.setattr("services.triage_patient_dialogue.call_llm", wrong_focus_llm)

    from services.triage_patient_dialogue import require_llm_patient_reply
    from services.triage_repository import get_case

    case = get_case("TRIAGE-002")
    result = asyncio.run(require_llm_patient_reply(
        case,
        {
            "id": "pain-quality-focus-repair",
            "mode": "practice",
            "messages": [{"role": "patient", "content": "胸痛加重至8/10，出汗增加。"}],
            "timeline_state": {
                "current_simulated_minute": 8,
                "current_patient_state_id": "T8_event_1",
            },
        },
        "疼痛性质是怎样的？",
        {
            "content": "胸口正中偏左，像压着东西，闷闷的。",
            "reply_mode": "slot_rule",
            "matched_slots": ["slot_002"],
            "matched_intents": ["ask_pain_nature"],
            "disclosed_slots": ["slot_002"],
            "should_append_disclosed": True,
            "question_type": "factual_question",
        },
    ))

    assert calls == ["triage_patient_required", "triage_patient_fact_repair"]
    assert "压着" in result["content"] and "闷" in result["content"]
    assert "8/10" not in result["content"] and "出汗增加" not in result["content"]
    assert any(item.startswith("ANSWER_FOCUS_OMISSION:") for item in result["llm_violations"])

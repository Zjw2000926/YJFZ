import json
from pathlib import Path

import pytest

from services.student_observable_text import sanitize_observable_text
from services.triage_repository import get_case
from services.triage_timeline import (
    get_current_patient_state,
    initialize_timeline,
    sanitize_patient_state_for_mode,
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("疼痛从NRS 5升至7，恶心加重，心率、血压开始下降", "疼痛明显加重，恶心加重"),
        ("面色苍白，BP 92/60 mmHg，额部冷汗", "面色苍白，额部冷汗"),
        ("气促加重，SpO₂降至91%，只能说短句", "气促加重，只能说短句"),
        ("明显恶化伴循环不稳定表现", ""),
        ("头晕，提示休克早期风险，疼痛8/10", "头晕，疼痛明显"),
    ],
)
def test_student_observable_text_keeps_manifestations_without_objective_answers(source, expected):
    assert sanitize_observable_text(source) == expected


def test_all_dynamic_patient_state_cards_hide_unmeasured_objective_conclusions():
    case_dir = Path(__file__).resolve().parents[1] / "triage_data" / "cases_dynamic"
    forbidden = (
        "HR", "RR", "BP", "SpO", "mmHg", "次/分", "心率", "脉搏", "血压",
        "血氧", "循环不稳定", "血流动力学", "休克", "低氧", "低血压",
        "需要进一步复评", "需要复测确认", "规则引擎", "标准答案", "评分依据",
    )

    for path in sorted(case_dir.glob("*.json")):
        external_id = json.loads(path.read_text(encoding="utf-8"))["external_id"]
        case = get_case(external_id)
        for patient_state in case.get("patient_states") or []:
            record = {"mode": "practice"}
            initialize_timeline(record, case)
            timeline = record["timeline_state"]
            timeline["current_simulated_minute"] = int(patient_state.get("time_minute") or 0)
            timeline["current_patient_state_id"] = patient_state.get("state_id")
            current = sanitize_patient_state_for_mode(get_current_patient_state(record, case), "practice")
            visual = current.get("visual_state") or {}
            rendered = " | ".join(str(value or "") for value in (
                current.get("state_name"),
                current.get("appearance"),
                current.get("expression"),
                visual.get("summary"),
                "、".join(visual.get("observable_cues") or []),
            ))
            assert not any(token in rendered for token in forbidden), (external_id, rendered)
            assert "、、" not in rendered
            assert "，，" not in rendered


def test_abdominal_deterioration_card_retains_natural_t15_and_t30_cues():
    case = get_case("TRIAGE-DYN-RLQ-001")

    snapshots = []
    for minute, state_id in ((15, "T15_event_1"), (30, "T30_event_2")):
        record = {"mode": "practice"}
        initialize_timeline(record, case)
        record["timeline_state"]["current_simulated_minute"] = minute
        record["timeline_state"]["current_patient_state_id"] = state_id
        snapshots.append(sanitize_patient_state_for_mode(get_current_patient_state(record, case), "practice"))

    assert "恶心" in snapshots[0]["appearance"] or "恶心" in snapshots[0]["expression"]
    assert "血压" not in str(snapshots[0])
    final_cues = snapshots[1]["visual_state"]["observable_cues"]
    assert "面色苍白" in final_cues
    assert "明显汗湿" in final_cues
    assert "循环不稳定" not in str(snapshots[1])

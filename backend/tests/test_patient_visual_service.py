from services.patient_visual_service import build_patient_visual_state, build_visual_timeline
from services.triage_repository import get_case


def test_dynamic_abdominal_case_visual_state_changes_across_timeline():
    case = get_case("TRIAGE-DYN-RLQ-001")
    states = case["patient_states"]

    visuals = [build_patient_visual_state(case, state, state["time_minute"]) for state in states]

    assert [item["state_index"] for item in visuals] == list(range(len(states)))
    assert visuals[0]["pose"] == "guarding_abdomen"
    assert visuals[-1]["severity"] >= visuals[0]["severity"]
    assert visuals[-1]["skin"] == "pale"
    assert visuals[-1]["perspiration"] in {"mild", "marked"}


def test_visual_state_contains_only_observable_presentation_tokens():
    case = get_case("TRIAGE-DYN-RLQ-001")
    visual = build_patient_visual_state(case, case["patient_states"][-1], 30)
    serialized = str(visual)

    for forbidden in ("standard_triage_level", "standard_area", "vital_signs", "blood_pressure", "heart_rate"):
        assert forbidden not in visual
        assert forbidden not in serialized
    assert not any("mmHg" in cue or "次/分" in cue for cue in visual["observable_cues"])


def test_static_chest_case_receives_visual_stage_without_dynamic_timeline():
    case = get_case("TRIAGE-STATIC-CHEST-II-001")

    timeline = build_visual_timeline(case)

    assert len(timeline) == 1
    assert timeline[0]["minute"] == 0
    assert timeline[0]["visual_state"]["pose"] == "clutching_chest"
    assert timeline[0]["visual_state"]["scene"] == "wheelchair"


def test_visual_timeline_is_data_driven_for_every_patient_state():
    case = get_case("TRIAGE-013")

    timeline = build_visual_timeline(case)

    assert len(timeline) == len(case["patient_states"])
    assert [item["minute"] for item in timeline] == sorted(item["minute"] for item in timeline)
    assert all(item["visual_state"]["version"] == "triage_patient_visual_v3_photoreal" for item in timeline)
    assert [item["visual_state"]["asset_webp_src"] for item in timeline] == [
        "/patient-gifs/TRIAGE-013/state-0.webp",
        "/patient-gifs/TRIAGE-013/state-1.webp",
        "/patient-gifs/TRIAGE-013/state-2.webp",
    ]
    assert [item["visual_state"]["asset_src"] for item in timeline] == [
        "/patient-gifs/TRIAGE-013/state-0.gif",
        "/patient-gifs/TRIAGE-013/state-1.gif",
        "/patient-gifs/TRIAGE-013/state-2.gif",
    ]


def test_chest_pain_visual_summary_uses_current_node_without_leaking_vitals():
    timeline = build_visual_timeline(get_case("TRIAGE-002"))

    assert "胸痛明显加重" in timeline[1]["visual_state"]["summary"]
    assert "出汗增加" in timeline[1]["visual_state"]["summary"]
    assert "HR" not in timeline[1]["visual_state"]["summary"]
    assert "112" not in timeline[1]["visual_state"]["summary"]
    assert "头晕" in timeline[2]["visual_state"]["summary"]
    assert "BP" not in timeline[2]["visual_state"]["summary"]
    assert "mmHg" not in timeline[2]["visual_state"]["summary"]


def test_respiratory_visual_summary_highlights_fatigue_without_spo2_answer():
    timeline = build_visual_timeline(get_case("TRIAGE-013"))
    final = timeline[-1]["visual_state"]

    assert "疲惫" in final["summary"]
    assert "反应变慢" in final["summary"]
    assert "SpO" not in final["summary"]
    assert "88" not in final["summary"]
    assert final["consciousness"] == "drowsy"

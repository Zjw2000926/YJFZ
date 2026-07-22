import json
import re
from pathlib import Path

from config import TRIAGE_STATIC_DATA_DIR
from services.triage_timeline import sanitize_patient_state_for_mode, sanitize_timeline_events_for_mode


STUDENT_VISIBLE_FORBIDDEN = re.compile(
    r"("
    r"\b(?:HR|BP|RR|SpO2|SpO₂|GCS)\b"
    r"|mmHg"
    r"|\d{2,3}\s*次/分"
    r"|\d{2,3}\s*/\s*\d{2,3}"
    r"|NRS\s*\d+"
    r"|疼痛评分"
    r"|[ⅠⅡⅢⅣ]级"
    r"|II级"
    r"|红区|黄区|绿区"
    r"|升级"
    r"|严重错误"
    r"|标准答案"
    r"|规则引擎"
    r"|评分依据"
    r"|提示[^，。；;、]{0,20}风险"
    r")",
    re.IGNORECASE,
)


def _dynamic_case_files():
    return sorted(Path(TRIAGE_STATIC_DATA_DIR, "cases_dynamic").glob("*.json"))


def _assert_clean(case_file, source, key, value):
    text = str(value or "")
    assert not STUDENT_VISIBLE_FORBIDDEN.search(text), f"{case_file.name} {source}.{key} leaked: {text}"


def test_all_dynamic_patient_state_cards_are_student_visible_only_after_sanitization():
    for case_file in _dynamic_case_files():
        data = json.loads(case_file.read_text(encoding="utf-8"))
        for patient_state in data.get("patient_states") or []:
            safe = sanitize_patient_state_for_mode(patient_state, "practice") or {}
            source = f"patient_state[{patient_state.get('state_id')}]"
            for key in ("state_name", "appearance", "expression", "chief_complaint", "symptom_description"):
                _assert_clean(case_file, source, key, safe.get(key))


def test_all_dynamic_timeline_event_cues_are_student_visible_only_after_sanitization():
    for case_file in _dynamic_case_files():
        data = json.loads(case_file.read_text(encoding="utf-8"))
        events = ((data.get("dynamic_timeline") or {}).get("events") or [])
        for event in events:
            event_for_student = dict(event)
            event_for_student["triggered"] = True
            safe_events = sanitize_timeline_events_for_mode(
                [event_for_student],
                "practice",
                event.get("scheduled_minute"),
            )
            source = f"event[{event.get('event_id')}]"
            for safe_event in safe_events:
                for key in ("event_description", "patient_expression", "student_prompt"):
                    _assert_clean(case_file, source, key, safe_event.get(key))

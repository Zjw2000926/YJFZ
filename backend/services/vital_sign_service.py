"""Vital sign lookup and interpretation for dynamic triage cases."""

from typing import Any

from services.triage_timeline import get_current_vital_signs


VITAL_ALIASES = {
    "heart_rate": ["heart_rate", "heart_rate_bpm"],
    "heart_rate_bpm": ["heart_rate", "heart_rate_bpm"],
    "respiratory_rate": ["respiratory_rate", "respiratory_rate_bpm"],
    "respiratory_rate_bpm": ["respiratory_rate", "respiratory_rate_bpm"],
    "spo2": ["spo2", "spo2_percent"],
    "spo2_percent": ["spo2", "spo2_percent"],
    "temperature": ["temperature", "temperature_c"],
    "temperature_c": ["temperature", "temperature_c"],
    "pain_score": ["pain_score", "nrs"],
    "consciousness": ["consciousness", "mental_status"],
    "gcs": ["gcs", "gcs_score"],
    "gcs_score": ["gcs_score", "gcs"],
    "blood_glucose": ["blood_glucose", "blood_glucose_mmol_l"],
    "blood_glucose_mmol_l": ["blood_glucose_mmol_l", "blood_glucose"],
    "skin_perfusion": ["skin_perfusion"],
    "mews": ["mews"],
}

NON_VITAL_MEASUREMENT_IDS = {"other_assessments", "history_items", "focused_history"}
CONTINUOUS_MONITOR_ORDER = ("heart_rate", "respiratory_rate", "spo2", "blood_pressure")


def _canonical_monitor_id(item_id: str) -> str | None:
    normalized = str(item_id or "").strip().lower()
    if normalized in {"heart_rate", "heart_rate_bpm", "pulse"}:
        return "heart_rate"
    if normalized in {"respiratory_rate", "respiratory_rate_bpm"}:
        return "respiratory_rate"
    if normalized in {"spo2", "spo2_percent"}:
        return "spo2"
    if normalized in {
        "blood_pressure", "blood_pressure_systolic", "blood_pressure_diastolic",
        "systolic_bp_mmhg", "diastolic_bp_mmhg",
    }:
        return "blood_pressure"
    return None

DEFAULT_VITAL_DISPLAY = {
    "temperature": ("体温", "℃"),
    "temperature_c": ("体温", "℃"),
    "heart_rate": ("心率", "次/分"),
    "heart_rate_bpm": ("心率", "次/分"),
    "pulse": ("脉搏", "次/分"),
    "respiratory_rate": ("呼吸频率", "次/分"),
    "respiratory_rate_bpm": ("呼吸频率", "次/分"),
    "spo2": ("SpO₂", "%"),
    "spo2_percent": ("SpO₂", "%"),
    "blood_pressure": ("血压", "mmHg"),
    "pain_score": ("疼痛评分", "分"),
    "nrs": ("疼痛评分", "分"),
    "consciousness": ("意识状态", ""),
    "mental_status": ("意识状态", ""),
    "gcs": ("GCS", "分"),
    "gcs_score": ("GCS", "分"),
    "blood_glucose": ("血糖", "mmol/L"),
    "blood_glucose_mmol_l": ("血糖", "mmol/L"),
    "skin_perfusion": ("皮肤灌注", ""),
    "mews": ("MEWS评分", "分"),
}


def measure_multiple_vital_signs(record: dict[str, Any], case_data: dict[str, Any], item_ids: list[str]) -> list[dict[str, Any]]:
    current_vitals = get_current_vital_signs(record, case_data)
    label_map = {m["id"]: m.get("label", m["id"]) for m in case_data.get("required_measurements", [])}
    unit_map = {m["id"]: m.get("unit", "") for m in case_data.get("required_measurements", [])}

    measurements = []
    for item_id in item_ids:
        if item_id in NON_VITAL_MEASUREMENT_IDS:
            continue
        value = _state_specific_qualitative_value(record, case_data, item_id)
        if value is None:
            value = measure_vital_sign(item_id, current_vitals)
        if value is None:
            value = _fallback_required_measurement(case_data, item_id)
        interpretation = explain_vital_sign_abnormality(item_id, value)
        default_label, default_unit = DEFAULT_VITAL_DISPLAY.get(item_id, (item_id, ""))
        label = label_map.get(item_id) or default_label
        unit = unit_map.get(item_id) or default_unit
        measurements.append({
            "id": item_id,
            "label": label,
            "value": value if value is not None else "--",
            "unit": unit,
            "display_value": f"{value}{unit}" if value is not None else "--",
            "is_abnormal": interpretation["is_abnormal"],
            "interpretation": interpretation["message"],
        })
    return measurements


def _state_specific_qualitative_value(
    record: dict[str, Any],
    case_data: dict[str, Any],
    item_id: str,
) -> Any:
    if item_id != "skin_perfusion":
        return None
    minute = int((record.get("timeline_state") or {}).get("current_simulated_minute") or 0)
    if minute <= 0:
        return None
    states = sorted(
        [item for item in case_data.get("patient_states") or [] if isinstance(item, dict)],
        key=lambda item: int(item.get("time_minute") or 0),
    )
    current_state = next(
        (item for item in reversed(states) if int(item.get("time_minute") or 0) <= minute),
        None,
    )
    if not current_state:
        return None
    explicit = (current_state.get("vital_signs") or {}).get("skin_perfusion")
    if explicit not in (None, ""):
        return explicit

    from services.patient_visual_service import build_patient_visual_state

    visual = build_patient_visual_state(case_data, current_state, minute)
    parts: list[str] = []
    if visual.get("skin") == "cyanotic":
        parts.append("口唇或皮肤颜色异常")
    elif visual.get("skin") == "pale":
        parts.append("面色苍白")
    if visual.get("perspiration") == "marked":
        parts.append("明显汗湿")
    elif visual.get("perspiration") == "mild":
        parts.append("可见出汗")
    return "，".join(parts) or None


def measure_vital_sign(item_id: str, vital_signs: dict[str, Any]) -> Any:
    if item_id == "blood_pressure":
        sbp = vital_signs.get("blood_pressure_systolic") or vital_signs.get("systolic_bp_mmhg")
        dbp = vital_signs.get("blood_pressure_diastolic") or vital_signs.get("diastolic_bp_mmhg")
        if sbp is not None and dbp is not None:
            return f"{_format_number(sbp)}/{_format_number(dbp)}"

    for alias in VITAL_ALIASES.get(item_id, [item_id]):
        if vital_signs.get(alias) is not None:
            return vital_signs.get(alias)
    return vital_signs.get(item_id)


def get_required_vital_signs_for_current_state(record: dict[str, Any], case_data: dict[str, Any]) -> list[str]:
    state = record.get("timeline_state") or {}
    if state.get("deteriorated"):
        return state.get("reassessment_required_items") or ["heart_rate", "blood_pressure", "pain_score", "respiratory_rate"]
    return [m.get("id") for m in case_data.get("required_measurements", []) if m.get("id")]


def get_continuous_monitor_measurements(record: dict[str, Any], case_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Read current connected monitor channels without logging a student measurement.

    A channel becomes eligible only after the learner has measured it at least
    once and has recorded continuous monitoring as part of the disposition.
    These snapshots therefore update the display without satisfying reassessment
    or vital-measurement scoring requirements.
    """
    state = record.get("timeline_state") or {}
    if not state.get("continuous_monitoring_active"):
        return []

    connected: set[str] = set()
    for entry in record.get("vital_measurement_log") or []:
        for item_id in entry.get("measurement_ids") or []:
            canonical = _canonical_monitor_id(item_id)
            if canonical:
                connected.add(canonical)

    item_ids = [item_id for item_id in CONTINUOUS_MONITOR_ORDER if item_id in connected]
    if not item_ids:
        return []

    measurements = measure_multiple_vital_signs(record, case_data, item_ids)
    # Do not return teaching interpretation text through the passive monitor.
    visible_keys = {"id", "label", "value", "unit", "display_value"}
    return [
        {key: value for key, value in measurement.items() if key in visible_keys}
        for measurement in measurements
        if measurement.get("value") not in (None, "", "--")
    ]


def detect_abnormal_vitals(measurements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in measurements if m.get("is_abnormal")]


def explain_vital_sign_abnormality(item_id: str, value: Any) -> dict[str, Any]:
    numeric = _to_number(value)
    is_abnormal = False
    message = ""

    if item_id in {"heart_rate", "heart_rate_bpm"} and numeric is not None and (numeric >= 100 or numeric < 50):
        is_abnormal = True
        message = "心率增快，提示疼痛、缺氧、循环代偿或病情加重风险，需要结合症状变化复评。"
    elif item_id in {"respiratory_rate", "respiratory_rate_bpm"} and numeric is not None and (numeric >= 22 or numeric < 10):
        is_abnormal = True
        message = "呼吸频率异常，提示病情风险升高，需要结合SpO₂和意识状态判断紧急程度。"
    elif item_id in {"spo2", "spo2_percent"} and numeric is not None and numeric < 95:
        is_abnormal = True
        message = "SpO₂偏低，属于重要客观危险信号，应提高分诊警觉。"
    elif item_id in {"temperature", "temperature_c"} and numeric is not None and numeric >= 38.0:
        is_abnormal = True
        message = "体温升高，提示炎症或感染相关风险，需要结合主诉和生命体征趋势复评。"
    elif item_id == "pain_score" and numeric is not None and numeric >= 7:
        is_abnormal = True
        message = "疼痛评分较高或加重，应作为复评和分诊优先级判断的重要依据。"
    elif item_id == "blood_pressure" and isinstance(value, str) and "/" in value:
        try:
            sbp = float(value.split("/", 1)[0])
            if sbp < 100 or sbp >= 180:
                is_abnormal = True
                message = "血压超出安全观察范围或呈下降趋势，提示循环风险，需要及时复评。"
        except ValueError:
            pass

    return {"is_abnormal": is_abnormal, "message": message}


def _fallback_required_measurement(case_data: dict[str, Any], item_id: str) -> Any:
    for measurement in case_data.get("required_measurements", []):
        if measurement.get("id") == item_id:
            return measurement.get("value")
    return None


def _to_number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_number(value: Any) -> str:
    try:
        number = float(value)
        return str(int(number)) if number.is_integer() else str(number)
    except (TypeError, ValueError):
        return str(value)

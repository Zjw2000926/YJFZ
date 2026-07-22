"""Derive student-safe visual cues from structured patient state data.

The visual layer never changes case facts or triage decisions. It maps existing
observable wording to a small presentation vocabulary consumed by the frontend.
"""

from __future__ import annotations

import re
from typing import Any

from services.student_observable_text import sanitize_observable_text


PATIENT_VISUAL_VERSION = "triage_patient_visual_v3_photoreal"


def _text(value: Any) -> str:
    if isinstance(value, list):
        return "，".join(str(item) for item in value if item)
    return str(value or "")


def _contains(text: str, *terms: str) -> bool:
    return any(term and term in text for term in terms)


def _safe_asset_key(value: Any) -> str:
    key = re.sub(r"[^A-Za-z0-9._-]+", "-", _text(value)).strip("-.")
    return key or "generic"


def _pain_score(patient_state: dict[str, Any]) -> float | None:
    value = patient_state.get("pain_score")
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _observable_summary(text: str) -> str:
    """Remove objective values that the learner has not measured yet."""
    return sanitize_observable_text(text)


def observable_status_text(visual_state: dict[str, Any] | None, fallback: str = "") -> str:
    """Render a concise, value-free snapshot that changes with the patient state."""
    visual_state = visual_state or {}
    parts: list[str] = []
    summary = str(visual_state.get("summary") or "").strip(" ，,。；;")
    if summary:
        parts.append(summary)
    for cue in visual_state.get("observable_cues") or []:
        text = str(cue or "").strip(" ，,。；;")
        if text and text not in parts and text not in summary:
            parts.append(text)
    if not parts:
        return str(fallback or "").strip()
    return "；".join(parts[:4]) + "。"


def _state_index(case_data: dict[str, Any], patient_state: dict[str, Any], minute: int) -> int:
    states = sorted(
        [item for item in case_data.get("patient_states") or [] if isinstance(item, dict)],
        key=lambda item: int(item.get("time_minute") or 0),
    )
    state_id = patient_state.get("state_id") or patient_state.get("patient_state_id")
    for index, item in enumerate(states):
        if state_id and item.get("state_id") == state_id:
            return index
    resolved = 0
    for index, item in enumerate(states):
        if int(item.get("time_minute") or 0) <= int(minute or 0):
            resolved = index
    return resolved


def build_patient_visual_state(
    case_data: dict[str, Any],
    patient_state: dict[str, Any] | None = None,
    minute: int = 0,
) -> dict[str, Any]:
    patient_state = patient_state or {}
    profile = case_data.get("patient_profile") or {}
    exposure = case_data.get("initial_exposure") or {}
    explicit = patient_state.get("visual_cues") or case_data.get("visual_profile") or {}
    explicit = explicit if isinstance(explicit, dict) else {}

    appearance = _text(patient_state.get("appearance") or profile.get("appearance"))
    expression = _text(
        patient_state.get("expression")
        or patient_state.get("symptom_description")
        or patient_state.get("chief_complaint")
        or exposure.get("chief_complaint")
    )
    mental = _text(patient_state.get("mental_status") or patient_state.get("consciousness"))
    # risk_signals may describe a possible or later complication. Rendering
    # them as a current visual cue leaks future state and can make T0 look like
    # T15/T30. Only current observable fields drive the visual presentation.
    source = "，".join(value for value in (appearance, expression, mental) if value)
    pain = _pain_score(patient_state)

    if _contains(source, "捂右下腹", "护着右下腹", "右手捂", "按着肚子", "蜷曲"):
        pose = "guarding_abdomen"
    elif _contains(source, "按胸", "捂胸", "手扶胸", "胸前"):
        pose = "clutching_chest"
    elif _contains(source, "端坐", "前倾", "三脚架", "不能平卧"):
        pose = "tripod"
    elif _contains(source, "搀扶", "站立不稳", "扶墙", "头晕", "虚弱", "乏力"):
        pose = "supported_sitting"
    elif _contains(source, "卧位", "平卧", "躺"):
        pose = "lying"
    else:
        pose = "seated"

    severe_pain = pain is not None and pain >= 7
    if severe_pain or _contains(source, "剧烈", "明显加重", "疼痛难忍", "表情痛苦", "痛苦貌"):
        facial_expression = "severe_discomfort"
    elif _contains(source, "焦虑", "恐惧", "紧张", "濒死感"):
        facial_expression = "anxious"
    elif _contains(source, "不适", "疼痛", "不舒服", "皱眉"):
        facial_expression = "discomfort"
    elif _contains(source, "嗜睡", "反应迟缓", "意识模糊", "烦躁"):
        facial_expression = "altered"
    else:
        facial_expression = "attentive"

    if _contains(source, "发绀", "紫绀", "口唇紫"):
        skin = "cyanotic"
    elif _contains(source, "苍白", "发白", "灰白", "面色差"):
        skin = "pale"
    elif _contains(source, "潮红", "面红"):
        skin = "flushed"
    else:
        skin = "normal"

    if _contains(source, "呼吸困难", "喘不上气", "明显气促", "呼吸费力", "三凹征"):
        breathing = "labored"
    elif _contains(source, "气促", "呼吸急促", "呼吸加快", "只能说短句"):
        breathing = "rapid"
    else:
        breathing = "regular"

    if _contains(source, "大汗", "冷汗", "汗湿", "衣服湿"):
        perspiration = "marked"
    elif _contains(source, "出汗", "轻度汗", "额部汗"):
        perspiration = "mild"
    else:
        perspiration = "none"

    if _contains(source, "坐立不安", "坐不住", "反复变换", "躁动", "烦躁"):
        movement = "restless"
    elif pose in {"guarding_abdomen", "clutching_chest"}:
        movement = "guarding"
    elif pose == "supported_sitting" or _contains(source, "乏力", "虚弱"):
        movement = "weak"
    else:
        movement = "still"

    if _contains(source, "不能言语", "无法回答", "不能回答"):
        speech = "none"
    elif _contains(source, "只能说短句", "只能短句", "短句回答", "说话断续", "说话费力", "单词回答") or breathing == "labored":
        speech = "short_phrases"
    elif _contains(source, "反应迟缓", "反应变慢", "回答慢", "意识模糊"):
        speech = "delayed"
    else:
        speech = "full_sentences"

    if _contains(mental, "昏迷", "无反应"):
        consciousness = "unresponsive"
    elif _contains(source, "嗜睡", "反应迟缓", "反应变慢", "疲惫"):
        consciousness = "drowsy"
    elif _contains(mental, "模糊", "混乱", "定向障碍"):
        consciousness = "altered"
    else:
        consciousness = "alert"

    severity = 1
    if severe_pain or breathing == "labored" or skin in {"pale", "cyanotic"} or consciousness != "alert":
        severity = 3
    elif pain is not None and pain >= 4 or breathing == "rapid" or perspiration != "none" or movement == "restless":
        severity = 2

    cue_labels: list[str] = []
    for condition, label in (
        (pose == "guarding_abdomen", "保护腹部"),
        (pose == "clutching_chest", "按住胸口"),
        (pose == "tripod", "前倾端坐"),
        (movement == "restless", "反复变换体位"),
        (movement == "weak", "活动显得乏力"),
        (skin == "pale", "面色苍白"),
        (skin == "cyanotic", "口唇颜色异常"),
        (perspiration == "mild", "可见出汗"),
        (perspiration == "marked", "明显汗湿"),
        (breathing == "rapid", "呼吸较快"),
        (breathing == "labored", "呼吸费力"),
        (speech == "short_phrases", "只能短句交流"),
        (speech == "delayed", "回答较慢"),
        (consciousness == "drowsy", "反应较迟缓"),
        (consciousness == "altered", "交流状态异常"),
    ):
        if condition and label not in cue_labels:
            cue_labels.append(label)

    arrival = _text(profile.get("arrival_mode"))
    scene = "wheelchair" if _contains(arrival, "轮椅") else "stretcher" if _contains(arrival, "平车", "担架") else "triage_chair"
    state_index = _state_index(case_data, patient_state, minute)
    asset_key = _safe_asset_key(explicit.get("asset_key") or case_data.get("external_id") or "generic")
    asset_panel = int(explicit.get("asset_panel", state_index) or 0)

    dynamic_summary = _observable_summary(
        patient_state.get("symptom_description")
        or patient_state.get("state_name")
        or expression
    )
    summary = dynamic_summary if state_index > 0 and dynamic_summary else _observable_summary(appearance or expression)

    return {
        "version": PATIENT_VISUAL_VERSION,
        "state_key": patient_state.get("state_id") or patient_state.get("patient_state_id") or "initial",
        "state_index": state_index,
        "minute": int(minute or 0),
        "scene": explicit.get("scene") or scene,
        "pose": explicit.get("pose") or pose,
        "facial_expression": explicit.get("facial_expression") or facial_expression,
        "skin": explicit.get("skin") or skin,
        "breathing": explicit.get("breathing") or breathing,
        "perspiration": explicit.get("perspiration") or perspiration,
        "movement": explicit.get("movement") or movement,
        "speech": explicit.get("speech") or speech,
        "consciousness": explicit.get("consciousness") or consciousness,
        "severity": int(explicit.get("severity") or severity),
        "observable_cues": explicit.get("observable_cues") or cue_labels,
        "summary": summary or "患者在分诊区域等待评估",
        "asset_key": asset_key,
        "asset_panel": asset_panel,
        "asset_webp_src": f"/patient-gifs/{asset_key}/state-{asset_panel}.webp",
        "asset_src": f"/patient-gifs/{asset_key}/state-{asset_panel}.gif",
        "asset_poster_src": f"/patient-gifs/{asset_key}/state-{asset_panel}.png",
    }


def build_visual_timeline(case_data: dict[str, Any]) -> list[dict[str, Any]]:
    states = [item for item in case_data.get("patient_states") or [] if isinstance(item, dict)]
    if not states:
        return [{
            "minute": 0,
            "state_id": "initial",
            "visual_state": build_patient_visual_state(case_data, {}, 0),
        }]
    return [
        {
            "minute": int(state.get("time_minute") or 0),
            "state_id": state.get("state_id") or f"T{state.get('time_minute', 0)}",
            "visual_state": build_patient_visual_state(case_data, state, int(state.get("time_minute") or 0)),
        }
        for state in sorted(states, key=lambda item: int(item.get("time_minute") or 0))
    ]

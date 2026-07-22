"""Teaching-readiness gate for triage cases.

The structural validator answers whether a case can be parsed and traversed.
This module answers the stricter educational question: does the case contain
enough evidence to support competency training, grounded LLM dialogue,
rule-based judgement, and a useful debrief?
"""

from __future__ import annotations

from typing import Any

from services.case_types import (
    get_case_id,
    get_patient_states,
    get_standard_final_area,
    get_standard_final_level,
    get_standard_initial_area,
    get_standard_initial_level,
    get_timeline_events,
    is_dynamic_case,
)
from services.case_validator import validate_case


CASE_READINESS_VERSION = "triage_case_readiness_v1"


def _as_list(value: Any) -> list[Any]:
    if value in (None, ""):
        return []
    return value if isinstance(value, list) else [value]


def _rubric(case_data: dict[str, Any]) -> dict[str, Any]:
    value = case_data.get("dynamic_scoring_rubric") or case_data.get("scoring_rubric") or {}
    return value if isinstance(value, dict) else {}


def _rubric_dimensions(rubric: dict[str, Any]) -> list[dict[str, Any]]:
    values = rubric.get("dimensions") or rubric.get("items") or []
    return [item for item in values if isinstance(item, dict)]


def _rubric_total(rubric: dict[str, Any], dimensions: list[dict[str, Any]]) -> float:
    configured = rubric.get("total_score", rubric.get("total_max"))
    if configured not in (None, ""):
        try:
            return float(configured)
        except (TypeError, ValueError):
            return 0.0
    total = 0.0
    for item in dimensions:
        try:
            total += float(item.get("max_score", item.get("max", 0)) or 0)
        except (TypeError, ValueError):
            continue
    return total


def _feedback(case_data: dict[str, Any]) -> dict[str, Any]:
    value = case_data.get("dynamic_feedback") or case_data.get("feedback") or {}
    return value if isinstance(value, dict) else {}


def _severe_errors(case_data: dict[str, Any]) -> list[Any]:
    return _as_list(
        case_data.get("dynamic_severe_errors")
        or case_data.get("serious_errors")
        or case_data.get("severe_errors")
        or case_data.get("critical_errors")
    )


def _pillar(
    pillar_id: str,
    name: str,
    checks: list[tuple[bool, str]],
    evidence: list[str],
    *,
    applicable: bool = True,
) -> dict[str, Any]:
    issues = [message for passed, message in checks if not passed]
    return {
        "pillar_id": pillar_id,
        "name": name,
        "applicable": applicable,
        "passed": not issues,
        "status": "not_applicable" if not applicable else "passed" if not issues else "failed",
        "evidence": evidence,
        "issues": issues,
    }


def evaluate_case_readiness(case_data: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the six educational pillars required before case approval."""

    structural = validate_case(case_data)
    case_id = get_case_id(case_data)
    dynamic = is_dynamic_case(case_data)
    profile = case_data.get("patient_profile") or {}
    exposure = case_data.get("initial_exposure") or {}
    rubric = _rubric(case_data)
    dimensions = _rubric_dimensions(rubric)
    rubric_total = _rubric_total(rubric, dimensions)
    states = get_patient_states(case_data)
    events = get_timeline_events(case_data)
    dynamic_profile = structural.get("dynamic_profile") or {}
    dialogue_state = case_data.get("dialogue_state_machine") or {}
    dialogue_slots = dialogue_state.get("slots") or case_data.get("dialogue_slots") or []
    required_questions = case_data.get("required_questions") or []
    usable_dialogue_items = len(dialogue_slots) or len(required_questions)
    feedback = _feedback(case_data)
    severe_errors = _severe_errors(case_data)
    red_flags = _as_list(case_data.get("red_flags") or case_data.get("critical_signals"))
    focus = _as_list(case_data.get("training_focus"))

    pillars = [
        _pillar(
            "competency_core",
            "以分诊胜任力为核心",
            [
                (bool(focus), "缺少明确的训练重点"),
                (bool(rubric), "缺少病例评分量表"),
                (abs(rubric_total - 100.0) < 0.01, f"评分量表总分必须为100，当前为{rubric_total:g}"),
                (len(dimensions) >= 7, "评分量表维度不足，不能覆盖完整分诊过程"),
            ],
            [f"训练重点{len(focus)}项", f"评分维度{len(dimensions)}项", f"量表总分{rubric_total:g}"],
        ),
        _pillar(
            "structured_case",
            "以结构化病例为基础",
            [
                (bool(structural.get("valid")), "基础病例结构校验未通过"),
                (bool(case_id), "缺少病例ID"),
                (bool(case_data.get("source_version")), "缺少病例来源版本"),
                (bool(case_data.get("case_schema_version")), "缺少病例结构版本"),
                (bool(profile.get("age")) and bool(profile.get("gender")), "患者年龄或性别缺失"),
                (bool(exposure.get("chief_complaint")), "缺少结构化主诉"),
                (bool(exposure.get("opening_line")), "缺少患者开场表达"),
            ],
            [
                f"病例ID：{case_id or '缺失'}",
                f"来源版本：{case_data.get('source_version') or '缺失'}",
                f"结构版本：{case_data.get('case_schema_version') or '缺失'}",
            ],
        ),
        _pillar(
            "dynamic_course",
            "以动态病情演变为主线",
            [
                (len(states) >= 2, "动态病例至少需要两个患者状态"),
                (len(events) >= 1, "动态病例缺少时间轴事件"),
                (
                    bool(dynamic_profile.get("has_state_change") or dynamic_profile.get("has_vital_change")),
                    "多个时间节点之间没有可观察的症状、外观或生命体征变化",
                ),
            ] if dynamic else [],
            [
                f"患者状态{len(states)}个",
                f"时间轴事件{len(events)}个",
                f"状态变化：{'有' if dynamic_profile.get('has_state_change') else '无'}",
                f"生命体征变化：{'有' if dynamic_profile.get('has_vital_change') else '无'}",
            ] if dynamic else ["静态病例：本支柱不适用，保留用于基础分诊训练"],
            applicable=dynamic,
        ),
        _pillar(
            "grounded_llm_dialogue",
            "由大语言模型承担受控自然交互",
            [
                (usable_dialogue_items >= 3, "可披露问诊槽位不足，无法支持聚焦问诊"),
                (bool(exposure.get("opening_line")), "缺少患者角色开场表达"),
                ("医生" not in str(exposure.get("opening_line") or ""), "患者开场白把分诊护士错误称为医生"),
                (bool(case_data.get("dialogue_state_machine") or required_questions), "缺少LLM事实边界素材"),
            ],
            [f"可用问诊槽位/问题{usable_dialogue_items}项", "患者回答由病例事实包约束，最终表达经LLM API生成"],
        ),
        _pillar(
            "clinical_rule_judgement",
            "由临床规则负责判定",
            [
                (bool(get_standard_initial_level(case_data)), "缺少标准初始分诊等级"),
                (bool(get_standard_final_level(case_data)), "缺少标准最终分诊等级"),
                (bool(get_standard_initial_area(case_data)), "缺少标准初始就诊区域"),
                (bool(get_standard_final_area(case_data)), "缺少标准最终就诊区域"),
                (bool(severe_errors), "缺少严重错误规则"),
                (bool(red_flags), "缺少高危信号/红旗事实"),
            ],
            [
                f"标准等级：{get_standard_initial_level(case_data) or '-'} → {get_standard_final_level(case_data) or '-'}",
                f"标准区域：{get_standard_initial_area(case_data) or '-'} → {get_standard_final_area(case_data) or '-'}",
                f"严重错误规则{len(severe_errors)}项，高危信号{len(red_flags)}项",
            ],
        ),
        _pillar(
            "structured_transfer_debrief",
            "以结构化复盘促进能力迁移",
            [
                (bool(feedback), "缺少结构化反馈模板"),
                (bool(feedback.get("correct_points")), "反馈缺少正确点"),
                (bool(feedback.get("risk_if_missed")), "反馈缺少漏识别风险说明"),
                (bool(feedback.get("key_red_flag")), "反馈缺少关键红旗"),
                (
                    bool(feedback.get("recommended_remediation") or feedback.get("improvement_suggestions")),
                    "反馈缺少补训或改进建议",
                ),
            ],
            ["报告可生成得分证据、正确点、遗漏项、严重错误、反思问题和迁移建议"],
        ),
    ]

    errors = [
        f"{pillar['name']}：{issue}"
        for pillar in pillars
        for issue in pillar.get("issues") or []
    ]
    return {
        "version": CASE_READINESS_VERSION,
        "case_id": case_id,
        "ready": not errors,
        "case_type": "dynamic" if dynamic else "static",
        "passed_pillars": sum(1 for pillar in pillars if pillar["passed"]),
        "applicable_pillars": sum(1 for pillar in pillars if pillar["applicable"]),
        "pillars": pillars,
        "errors": errors,
        "structural_validation": structural,
    }


def evaluate_case_library(cases: list[dict[str, Any]]) -> dict[str, Any]:
    results = [evaluate_case_readiness(case) for case in cases]
    dynamic_count = sum(item["case_type"] == "dynamic" for item in results)
    static_count = len(results) - dynamic_count
    not_ready = [item for item in results if not item["ready"]]
    library_errors: list[str] = []
    if not static_count:
        library_errors.append("病例库至少需要一个静态基础病例")
    if not dynamic_count:
        library_errors.append("病例库至少需要一个动态病情演变病例")
    if not_ready:
        library_errors.append(f"{len(not_ready)}个病例未通过训练就绪度门禁")
    return {
        "version": CASE_READINESS_VERSION,
        "ready": not library_errors,
        "total": len(results),
        "static_count": static_count,
        "dynamic_count": dynamic_count,
        "ready_count": len(results) - len(not_ready),
        "not_ready_count": len(not_ready),
        "errors": library_errors,
        "cases": results,
    }

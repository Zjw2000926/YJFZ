"""Evidence-based triage competency debriefing and longitudinal profiles."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


COMPETENCY_VERSION = "triage_competency_framework_v1"

COMPETENCIES = {
    "first_look": {
        "label": "快速第一眼评估",
        "transfer_prompt": "换成另一类主诉时，先用外观、呼吸、循环、意识和明显痛苦形成初步紧急度判断。",
        "keywords": ("高危", "呼吸", "意识", "休克"),
    },
    "history": {
        "label": "主诉与聚焦病史",
        "transfer_prompt": "在下一病例中用主诉、起病、变化、伴随症状、既往史、用药和过敏构建最小完整问诊链。",
        "keywords": ("胸痛", "腹痛", "卒中", "感染"),
    },
    "vitals": {
        "label": "生命体征与客观评估",
        "transfer_prompt": "把每项测量与紧急度问题相连，并比较同一指标在不同时间点的趋势。",
        "keywords": ("生命体征", "低氧", "休克", "感染"),
    },
    "risk": {
        "label": "高危信号识别",
        "transfer_prompt": "面对不同主诉，先列出可能改变最低安全等级的红旗，再说明证据来自哪里。",
        "keywords": ("高危", "胸痛", "卒中", "休克"),
    },
    "triage_level": {
        "label": "分诊等级判断",
        "transfer_prompt": "在下一病例中明确写出学员等级、病例最低安全等级和支持该判断的关键证据。",
        "keywords": ("高危", "动态", "恶化"),
    },
    "disposition": {
        "label": "区域与处置一致性",
        "transfer_prompt": "检查等级、区域、优先流程、医生通知和候诊安排是否彼此一致。",
        "keywords": ("绿色通道", "候诊", "高危"),
    },
    "safety_management": {
        "label": "候诊复评与安全管理",
        "transfer_prompt": "在下一动态病例中预先设定复评触发条件，并在状态变化后重新比较症状和客观指标。",
        "keywords": ("动态", "恶化", "复评"),
    },
    "reassessment_time": {
        "label": "复评时机设置",
        "transfer_prompt": "区分固定复评时间与症状加重提前复评，并记录为什么选择该时机。",
        "keywords": ("动态", "候诊", "复评"),
    },
    "reassessment_content": {
        "label": "复评内容完整性",
        "transfer_prompt": "复评时同时覆盖症状变化、外观、意识、疼痛和关键生命体征趋势。",
        "keywords": ("动态", "恶化", "复评"),
    },
    "deterioration_upgrade": {
        "label": "恶化识别与重新分诊",
        "transfer_prompt": "练习用前后状态差异解释为何维持或升级等级，并同步调整区域与通知。",
        "keywords": ("动态", "恶化", "重新分诊"),
    },
    "communication": {
        "label": "沟通、解释与记录",
        "transfer_prompt": "下一病例提交前核对等待说明、异常报告要求、复评结果、重新分诊和医生通知是否可追溯。",
        "keywords": ("沟通", "候诊", "交接"),
    },
}


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _dimension_id(name: str, data: dict[str, Any]) -> str:
    known = str(data.get("dimension_id") or "")
    if known in COMPETENCIES:
        return known
    if "第一眼" in name:
        return "first_look"
    if "病史" in name or "主诉" in name:
        return "history"
    if "生命体征" in name or "客观" in name:
        return "vitals"
    if "高危" in name or "风险" in name:
        return "risk"
    if "等级" in name:
        return "triage_level"
    if "处置" in name or "区域" in name:
        return "disposition"
    if "复评时间" in name:
        return "reassessment_time"
    if "复评内容" in name:
        return "reassessment_content"
    if "变化" in name or "升级" in name or "重新分诊" in name:
        return "deterioration_upgrade"
    if "复评" in name or "安全管理" in name:
        return "safety_management"
    if "沟通" in name or "记录" in name or "解释" in name:
        return "communication"
    return "communication"


def _mastery_status(ratio: float) -> str:
    if ratio >= 0.9:
        return "mastered"
    if ratio >= 0.75:
        return "competent_in_simulation"
    if ratio >= 0.6:
        return "developing"
    return "priority_gap"


def _mastery_label(status: str) -> str:
    return {
        "mastered": "模拟训练中表现稳定",
        "competent_in_simulation": "模拟训练中基本达标",
        "developing": "仍在发展",
        "priority_gap": "优先补训",
    }.get(status, "证据不足")


def _dimension_rows(detail_scores: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for name, raw in (detail_scores or {}).items():
        if not isinstance(raw, dict):
            continue
        maximum = max(_number(raw.get("max")), 0)
        if maximum <= 0:
            continue
        score = max(0, min(maximum, _number(raw.get("score"))))
        competency_id = _dimension_id(str(name), raw)
        criteria = raw.get("criteria") if isinstance(raw.get("criteria"), list) else []
        rows.append({
            "competency_id": competency_id,
            "label": COMPETENCIES[competency_id]["label"],
            "source_dimension": name,
            "score": round(score, 2),
            "max_score": round(maximum, 2),
            "ratio": round(score / maximum, 4),
            "evidence": [str(item.get("evidence")) for item in criteria if isinstance(item, dict) and item.get("evidence")],
            "deductions": [str(item.get("deduction_reason")) for item in criteria if isinstance(item, dict) and item.get("deduction_reason")],
            "criteria_met": sum(1 for item in criteria if isinstance(item, dict) and item.get("met") is True),
            "criteria_total": len(criteria),
        })
    return rows


def build_attempt_competency_debrief(
    record: dict[str, Any],
    case_data: dict[str, Any],
    score_result: dict[str, Any],
) -> dict[str, Any]:
    rows = _dimension_rows(score_result.get("detail_scores") or {})
    for row in rows:
        row["status"] = _mastery_status(row["ratio"])
        row["status_label"] = _mastery_label(row["status"])

    strengths = sorted((row for row in rows if row["ratio"] >= 0.85), key=lambda row: -row["ratio"])
    gaps = sorted((row for row in rows if row["ratio"] < 0.8), key=lambda row: row["ratio"])
    serious = bool(score_result.get("severe_error_triggered") or score_result.get("serious_error_triggered"))
    prompts = []
    for row in gaps[:3]:
        prompts.append({
            "competency_id": row["competency_id"],
            "question": f"回看本病例，{row['label']}中哪条证据缺失或出现得太晚？换一种主诉时如何主动获取同类证据？",
        })
    if not prompts:
        prompts.append({
            "competency_id": "overall",
            "question": "如果患者主诉不同但出现相同危险趋势，你会用哪些可观察证据维持同样的安全判断？",
        })

    transfer_plan = [
        {
            "competency_id": row["competency_id"],
            "focus": row["label"],
            "practice_action": COMPETENCIES[row["competency_id"]]["transfer_prompt"],
            "success_evidence": "下一病例中对应评分点有明确学员操作证据，且无同类严重错误。",
        }
        for row in gaps[:3]
    ]
    return {
        "version": COMPETENCY_VERSION,
        "case_id": case_data.get("external_id") or case_data.get("case_id"),
        "case_category": case_data.get("category", ""),
        "dimensions": rows,
        "strengths": [{"competency_id": row["competency_id"], "label": row["label"], "ratio": row["ratio"]} for row in strengths],
        "priority_gaps": [{"competency_id": row["competency_id"], "label": row["label"], "ratio": row["ratio"], "deductions": row["deductions"]} for row in gaps],
        "reflection_prompts": prompts,
        "transfer_plan": transfer_plan,
        "safety_gate_met": not serious,
        "safety_gate_note": "本次未触发严重错误。" if not serious else "本次触发严重错误，相关能力必须在监督下完成针对性补训。",
        "interpretation_note": "该结果反映本次模拟训练证据，不等同于真实临床执业能力认证。",
    }

def build_student_competency_profile(records: list[dict[str, Any]], user_id: int | None = None) -> dict[str, Any]:
    scored = [record for record in records if isinstance(record.get("score_detail"), dict) and record.get("score_detail")]
    totals: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "score": 0.0,
        "max_score": 0.0,
        "attempt_ids": set(),
        "categories": set(),
        "ratios": [],
    })
    serious_count = 0
    undertriage_count = 0

    for record in scored:
        case = None
        try:
            from services.triage_repository import get_case_for_record

            case = get_case_for_record(record)
        except Exception:
            case = None
        category = (case or {}).get("category") or record.get("case_external_id") or "未分类"
        rows = _dimension_rows(record.get("score_detail") or {})
        for row in rows:
            bucket = totals[row["competency_id"]]
            bucket["score"] += row["score"]
            bucket["max_score"] += row["max_score"]
            bucket["attempt_ids"].add(str(record.get("id") or record.get("started_at") or len(bucket["attempt_ids"])))
            bucket["categories"].add(str(category))
            bucket["ratios"].append(row["ratio"])
        if record.get("severe_error_triggered"):
            serious_count += 1
        rule_result = record.get("rule_result") or {}
        if rule_result.get("under_triage") or rule_result.get("undertriage"):
            undertriage_count += 1

    dimensions = []
    for competency_id, metadata in COMPETENCIES.items():
        bucket = totals.get(competency_id)
        if not bucket or bucket["max_score"] <= 0:
            continue
        ratio = bucket["score"] / bucket["max_score"]
        attempt_count = len(bucket["attempt_ids"])
        category_count = len(bucket["categories"])
        confidence = "high" if attempt_count >= 5 and category_count >= 3 else "moderate" if attempt_count >= 2 else "preliminary"
        recent = bucket["ratios"][-3:]
        earlier = bucket["ratios"][:-3]
        trend_delta = None
        if recent and earlier:
            trend_delta = round(sum(recent) / len(recent) - sum(earlier) / len(earlier), 3)
        status = _mastery_status(ratio)
        dimensions.append({
            "competency_id": competency_id,
            "label": metadata["label"],
            "score_ratio": round(ratio, 3),
            "score_percent": round(ratio * 100, 1),
            "status": status,
            "status_label": _mastery_label(status),
            "evidence_attempts": attempt_count,
            "case_category_count": category_count,
            "confidence": confidence,
            "trend_delta": trend_delta,
        })

    priority_gaps = sorted((item for item in dimensions if item["score_ratio"] < 0.75), key=lambda item: item["score_ratio"])
    strengths = sorted((item for item in dimensions if item["score_ratio"] >= 0.85), key=lambda item: -item["score_ratio"])
    attempts = len(scored)
    core_ids = {"first_look", "vitals", "risk", "triage_level", "disposition"}
    core_rows = [item for item in dimensions if item["competency_id"] in core_ids]
    core_gate = bool(core_rows) and all(item["score_ratio"] >= 0.7 for item in core_rows)
    safety_gate = serious_count == 0 and undertriage_count == 0
    evidence_gate = attempts >= 3 and len({category for item in totals.values() for category in item["categories"]}) >= 2
    readiness = "simulation_ready" if core_gate and safety_gate and evidence_gate else "developing"

    recommendations = []
    for gap in priority_gaps[:3]:
        meta = COMPETENCIES[gap["competency_id"]]
        recommendations.append({
            "competency_id": gap["competency_id"],
            "focus": gap["label"],
            "reason": f"跨病例证据得分 {gap['score_percent']}%，当前状态为{gap['status_label']}。",
            "practice_action": meta["transfer_prompt"],
            "recommended_case_keywords": list(meta["keywords"]),
        })

    return {
        "version": COMPETENCY_VERSION,
        "user_id": user_id,
        "evidence_attempts": attempts,
        "dimensions": dimensions,
        "strengths": strengths,
        "priority_gaps": priority_gaps,
        "recommendations": recommendations,
        "gates": {
            "core_competency_gate": core_gate,
            "safety_gate": safety_gate,
            "evidence_diversity_gate": evidence_gate,
        },
        "readiness_status": readiness,
        "serious_error_attempts": serious_count,
        "undertriage_attempts": undertriage_count,
        "interpretation_note": "仅用于教学形成性评价；不能替代临床带教考核、机构授权或真实临床胜任力认证。",
    }

"""V5 预检分诊统计服务

指标：
- 分诊准确率 / 危重症识别率 / 低估分诊率 / 过度分诊率
- 关键问题采集率 / 生命体征完整率 / 复评完成率
- 绿色通道启动正确率 / 平均完成时间 / 沟通记录合格率
"""

import os, json
from datetime import datetime, timezone
from services.triage_repository import RECORDS_DIR, normalize_triage_level
from services.triage_rules.models import LEVEL_RANK


def _safe_list(value):
    return value if isinstance(value, list) else []


def _safe_dict(value):
    return value if isinstance(value, dict) else {}


def _measurement_id(item):
    if isinstance(item, dict):
        return item.get("id") or item.get("key") or item.get("vital_id")
    return item if isinstance(item, str) else None


def _is_score_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _level_rank(level):
    if not level:
        return None
    normalized = normalize_triage_level(str(level))
    return LEVEL_RANK.get(normalized)


def _first_level(*values):
    for value in values:
        if value:
            normalized = normalize_triage_level(str(value))
            if normalized in LEVEL_RANK:
                return normalized
    return ""


def _case_standard_level(case_id):
    if not case_id:
        return ""
    try:
        from services.triage_repository import get_case

        case = get_case(str(case_id))
        if not isinstance(case, dict):
            return ""
        standard = _safe_dict(case.get("standard_answer"))
        return _first_level(
            case.get("standard_final_triage_level"),
            case.get("standard_initial_triage_level"),
            standard.get("triage_level"),
            standard.get("minimum_safe_level"),
        )
    except Exception:
        return ""


def _standard_level_for_record(record):
    standard = _safe_dict(record.get("standard_answer"))
    rule_result = _safe_dict(record.get("rule_result"))
    level = _first_level(
        record.get("standard_final_triage_level"),
        record.get("standard_initial_triage_level"),
        standard.get("triage_level"),
        standard.get("minimum_safe_level"),
        rule_result.get("final_standard_level"),
        rule_result.get("minimum_level_by_rules"),
        rule_result.get("standard_level"),
    )
    return level or _case_standard_level(record.get("case_external_id"))


def _student_final_level_for_record(record):
    decisions = _safe_list(record.get("triage_decisions"))
    reassessments = [
        d for d in decisions
        if isinstance(d, dict) and d.get("decision_type") in ("reassessment", "final", "retrospective")
    ]
    initial_or_any = [d for d in decisions if isinstance(d, dict)]
    decision = (reassessments or initial_or_any or [{}])[-1]
    rule_result = _safe_dict(record.get("rule_result"))
    return _first_level(
        record.get("final_level_selected"),
        decision.get("level"),
        decision.get("selected_triage_level"),
        rule_result.get("student_level"),
    )


def _is_undertriage(record):
    rule_result = _safe_dict(record.get("rule_result"))
    if rule_result.get("undertriage") or rule_result.get("under_triage"):
        return True
    standard_rank = _level_rank(_standard_level_for_record(record))
    student_rank = _level_rank(_student_final_level_for_record(record))
    if standard_rank and student_rank:
        return student_rank > standard_rank
    return any("UNDER" in str(code).upper() or "BELOW_MINIMUM_SAFE_LEVEL" in str(code).upper()
               for code in _safe_list(record.get("severe_error_codes")))


def _is_critical_record(record):
    rank = _level_rank(_standard_level_for_record(record))
    if rank:
        return rank <= 2
    return bool(record.get("severe_error_triggered") and _student_final_level_for_record(record))


def _critical_recognized(record):
    standard_rank = _level_rank(_standard_level_for_record(record))
    student_rank = _level_rank(_student_final_level_for_record(record))
    if not standard_rank or standard_rank > 2 or not student_rank:
        return False
    return student_rank <= standard_rank and not record.get("severe_error_triggered")


def _case_is_dynamic(case_id):
    if not case_id:
        return False
    try:
        from services.triage_repository import get_case
        from services.case_types import is_dynamic_case

        case = get_case(str(case_id))
        return bool(case and is_dynamic_case(case))
    except Exception:
        return False


def _all_records():
    """获取所有训练记录。

    兼容两类运行期数据：
    1. records/*.json：传统单次训练快照。
    2. assignment_attempts.json：教师端任务/考核体系中的尝试记录。
    """
    records = []
    seen_record_ids = set()
    if not os.path.isdir(RECORDS_DIR):
        pass
    else:
        for fn in os.listdir(RECORDS_DIR):
            if fn.endswith(".json"):
                try:
                    with open(os.path.join(RECORDS_DIR, fn), encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        records.append(data)
                        if data.get("id"):
                            seen_record_ids.add(str(data.get("id")))
                except Exception:
                    # 单条历史记录损坏不应拖垮教师首页统计。
                    continue

    try:
        from services.triage_admin_repository import list_attempts
        attempts = list_attempts()
    except Exception:
        attempts = []

    for attempt in attempts:
        if not isinstance(attempt, dict):
            continue
        record_id = attempt.get("record_id") or attempt.get("report_id") or attempt.get("attempt_id")
        if record_id and str(record_id) in seen_record_ids:
            continue
        score = attempt.get("score")
        passed = attempt.get("passed")
        case_id = attempt.get("case_id") or attempt.get("case_external_id")
        try:
            score_value = float(score) if score is not None else None
        except (TypeError, ValueError):
            score_value = None
        records.append({
            "id": record_id,
            "user_id": attempt.get("student_id"),
            "case_external_id": case_id,
            "mode": attempt.get("mode"),
            "task_id": attempt.get("task_id") or attempt.get("assignment_id"),
            "status": attempt.get("status"),
            "total_score": score_value,
            "effective_score": score_value,
            "pass_status": "pass" if passed else "fail" if passed is False else None,
            "severe_error_triggered": bool(attempt.get("serious_error_triggered")),
            "severe_error_codes": _safe_list(attempt.get("serious_error_codes")),
            "is_dynamic": _case_is_dynamic(case_id),
            "started_at": attempt.get("started_at"),
            "submitted_at": attempt.get("submitted_at"),
        })
        if record_id:
            seen_record_ids.add(str(record_id))
    return records


def get_overview():
    """总览统计"""
    records = _all_records()
    scored = [r for r in records if _is_score_number(r.get("total_score"))]

    total = len(records)
    scored_count = len(scored)
    avg_score = round(sum(r.get("total_score", 0) for r in scored) / max(scored_count, 1), 1)

    # 准确率
    correct = sum(1 for r in scored if r.get("pass_status") in ("excellent", "good", "pass"))
    accuracy = round(correct / max(scored_count, 1), 2)

    # 低估分诊
    under = sum(1 for r in scored if _is_undertriage(r))
    under_rate = round(under / max(scored_count, 1), 2)

    # 危重症识别率：只以标准答案为Ⅰ/Ⅱ级的高危病例作分母，避免普通Ⅳ级病例稀释指标。
    critical_records = [r for r in scored if _is_critical_record(r)]
    critical_correct = sum(1 for r in critical_records if _critical_recognized(r))
    critical_rate = round(critical_correct / max(len(critical_records), 1), 2)

    # 复评完成率 (动态病例)
    dyn = [r for r in scored if r.get("is_dynamic") or _case_is_dynamic(r.get("case_external_id"))]
    reassess_done = sum(
        1
        for r in dyn
        if len(_safe_list(_safe_dict(r.get("timeline_state")).get("reassessments"))) > 0
    )
    reassess_rate = round(reassess_done / max(len(dyn), 1), 2)

    # P2-1: 生命体征完整率 (基于每个病例真实required_measurements)
    vitals_measured = 0
    vitals_required = 0
    for r in scored:
        case_id = r.get("case_external_id", "")
        case = None
        try:
            from services.triage_repository import get_case
            case = get_case(case_id)
        except: pass
        req_ms = _safe_list(case.get("required_measurements")) if case else []
        measured_vitals = set(_safe_list(r.get("measured_vitals")))
        vitals_measured += len([m for m in req_ms if _measurement_id(m) in measured_vitals])
        vitals_required += len(req_ms)
    vital_rate = round(vitals_measured / max(vitals_required, 1), 2)

    # 平均时间
    times = []
    for r in scored:
        try:
            st = datetime.fromisoformat(r.get("started_at", "").replace("Z", "+00:00"))
            sb = datetime.fromisoformat(r.get("submitted_at", "").replace("Z", "+00:00"))
            times.append((sb - st).total_seconds() / 60)
        except:
            pass
    avg_time = round(sum(times) / max(len(times), 1), 1)

    # Pass distribution
    pass_dist = {"excellent": 0, "good": 0, "pass": 0, "fail": 0}
    for r in scored:
        ps = r.get("pass_status", "fail")
        if ps in pass_dist: pass_dist[ps] += 1
    pass_distribution = [{"name": k, "value": v} for k, v in pass_dist.items()]

    return {
        "total_records": total,
        "scored_records": scored_count,
        "avg_score": avg_score,
        "triage_accuracy": accuracy,
        "critical_recognition_rate": critical_rate,
        "critical_records": len(critical_records),
        "critical_recognized_records": critical_correct,
        "undertriage_records": under,
        "under_triage_rate": under_rate,
        "reassessment_rate": reassess_rate,
        "vital_completeness": vital_rate,
        "avg_completion_minutes": avg_time,
        "recent_trend": _daily_trend(scored),
        "error_types": _error_breakdown(scored),
        "pass_distribution": pass_distribution,
    }


def get_student_stats(user_id=None):
    """学员个人统计，以评分证据而非及格状态推导胜任力。"""
    records = _all_records()
    if user_id:
        records = [r for r in records if r.get("user_id") == user_id]

    scored = [r for r in records if r.get("total_score") is not None]
    n = len(scored)

    if n == 0:
        return {
            "user_id": user_id,
            "summary": {"total_records": 0},
            "weaknesses": [],
            "recommended_practice": [],
            "competency_profile": {
                "version": "triage_competency_framework_v1",
                "evidence_attempts": 0,
                "dimensions": [],
                "readiness_status": "insufficient_evidence",
                "interpretation_note": "尚无可用于形成性评价的评分证据。",
            },
        }

    avg = round(sum(r.get("total_score", 0) for r in scored) / n, 1)
    under = sum(1 for r in scored if _is_undertriage(r))

    # 最近5次趋势
    recent = sorted(scored, key=lambda r: r.get("started_at", ""), reverse=True)[:5]
    trend = [r.get("total_score") for r in recent if r.get("total_score") is not None]

    from services.competency_service import build_student_competency_profile

    competency_profile = build_student_competency_profile(scored, user_id=user_id)
    dimensions = {item.get("competency_id"): item for item in competency_profile.get("dimensions", [])}
    triage_accuracy = float((dimensions.get("triage_level") or {}).get("score_ratio") or 0)
    critical_recognition = float((dimensions.get("risk") or {}).get("score_ratio") or 0)

    weaknesses = [
        {
            "type": item.get("competency_id"),
            "label": item.get("label"),
            "miss_rate": round(1 - float(item.get("score_ratio") or 0), 2),
            "evidence_attempts": item.get("evidence_attempts"),
            "confidence": item.get("confidence"),
        }
        for item in competency_profile.get("priority_gaps", [])[:5]
    ]

    recommended = []
    available_cases = []
    try:
        from services.triage_repository import list_cases

        available_cases = list_cases(include_draft=False)
    except Exception:
        available_cases = []
    for item in competency_profile.get("recommendations", [])[:3]:
        keywords = [str(value).lower() for value in item.get("recommended_case_keywords", [])]
        matched = []
        for case in available_cases:
            haystack = " ".join([
                str(case.get("display_name", "")),
                str(case.get("category", "")),
                " ".join(str(value) for value in case.get("training_focus", [])),
            ]).lower()
            if any(keyword and keyword in haystack for keyword in keywords):
                matched.append(case.get("external_id"))
            if len(matched) >= 3:
                break
        recommended.append({
            "case_category": item.get("focus"),
            "reason": item.get("reason"),
            "practice_action": item.get("practice_action"),
            "recommended_case_ids": matched,
        })

    return {
        "user_id": user_id,
        "summary": {
            "total_records": n,
            "avg_score": avg,
            "triage_accuracy": round(triage_accuracy, 2),
            "critical_recognition_rate": round(critical_recognition, 2),
            "under_triage_rate": round(under / n, 2),
            "recent_trend": trend,
        },
        "weaknesses": weaknesses,
        "recommended_practice": recommended,
        "competency_profile": competency_profile,
    }


def _daily_trend(scored):
    """按日统计趋势"""
    by_date = {}
    for r in scored:
        try:
            st = r.get("started_at", "")[:10]
            if st not in by_date:
                by_date[st] = {"count": 0, "total_score": 0}
            by_date[st]["count"] += 1
            by_date[st]["total_score"] += r.get("total_score", 0)
        except:
            pass
    return [{"date": d, "count": v["count"], "avg_score": round(v["total_score"] / v["count"], 1)}
            for d, v in sorted(by_date.items())[-30:]]


def _error_breakdown(scored):
    """错误类型统计"""
    errors = {}
    for r in scored:
        for se in _safe_list(r.get("severe_error_codes")):
            code = se if isinstance(se, str) else se.get("code", str(se))
            errors[code] = errors.get(code, 0) + 1
    return [{"code": k, "count": v} for k, v in sorted(errors.items(), key=lambda x: -x[1])[:10]]

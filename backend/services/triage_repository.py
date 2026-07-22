"""预检分诊数据访问层

V1 从 JSON 文件读取数据，提供稳定的 API 给路由层。
后续切数据库时只需修改本模块，不改变 API 和前端。

数据目录结构：
    triage_data/
    ├── manifest.json
    ├── cases/*.json
    ├── rubrics/triage_v1.json
    └── records/*.json  (训练记录存为 JSON 快照)
"""

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from config import TRIAGE_STATIC_DATA_DIR, TRIAGE_RUNTIME_DATA_DIR
from services.case_types import is_dynamic_case
from services.runtime_json_store import load_json, save_json
from services.training_provenance import (
    build_start_provenance,
    finalize_scoring_provenance,
    resolve_case_for_record,
    snapshot_case,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 静态病例数据（Docker 中可只读挂载）
TRIAGE_DATA_DIR = TRIAGE_STATIC_DATA_DIR
CASES_DIR = os.path.join(TRIAGE_STATIC_DATA_DIR, "cases")
CASES_DYNAMIC_DIR = os.path.join(TRIAGE_STATIC_DATA_DIR, "cases_dynamic")
RUBRICS_DIR = os.path.join(TRIAGE_STATIC_DATA_DIR, "rubrics")
# 运行时训练记录（必须可写）
RECORDS_DIR = os.path.join(TRIAGE_RUNTIME_DATA_DIR, "records")

# 确保 records 目录存在
os.makedirs(RECORDS_DIR, exist_ok=True)

# 内存缓存：避免每次请求都读文件
_case_cache: dict = {}
_cache_loaded = False


def _load_cases():
    """加载全部病例到内存缓存"""
    global _case_cache, _cache_loaded
    if _cache_loaded:
        return
    if not os.path.isdir(CASES_DIR):
        _cache_loaded = True
        return
    for subdir in [CASES_DIR, CASES_DYNAMIC_DIR]:
        if not os.path.isdir(subdir):
            continue
        for fname in sorted(os.listdir(subdir)):
            if fname.endswith(".json"):
                path = os.path.join(subdir, fname)
                with open(path, "r", encoding="utf-8") as f:
                    case = json.load(f)
                try:
                    from services.case_validator import validate_case
                    case["_validation"] = validate_case(case)
                except Exception as exc:
                    case["_validation"] = {
                        "valid": False,
                        "errors": [f"case validation crashed: {exc}"],
                        "warnings": [],
                    }
                eid = case.get("external_id", fname.replace(".json", ""))
                _case_cache[eid] = case
    _cache_loaded = True


def list_cases(include_draft: bool = False) -> list:
    """列出病例摘要。include_draft=True 时返回全部（教师），False 时只返回已审核病例（学生）。"""
    _load_cases()
    result = []
    for eid, case in sorted(_case_cache.items()):
        rs = case.get("review_status") or {}
        if not include_draft and rs.get("approved_for_training") is False:
            continue
        result.append({
            "external_id": eid,
            "display_name": case.get("display_name", case.get("title", "")),
            "difficulty": case.get("difficulty", 1),
            "category": case.get("category", ""),
            "is_dynamic": is_dynamic_case(case),
            "dynamic_profile": (case.get("_validation") or {}).get("dynamic_profile", {}),
            "training_focus": case.get("training_focus", []),
            "review_status": {"approved_for_training": rs.get("approved_for_training", True)},
            "patient_profile": {
                "age": case.get("patient_profile", {}).get("age"),
                "gender": case.get("patient_profile", {}).get("gender"),
                "arrival_mode": case.get("patient_profile", {}).get("arrival_mode"),
                "appearance": case.get("patient_profile", {}).get("appearance"),
            },
            "initial_exposure": {
                "chief_complaint": case.get("initial_exposure", {}).get("chief_complaint"),
                "opening_line": case.get("initial_exposure", {}).get("opening_line"),
            },
        })
    return result


def get_case(external_id: str) -> Optional[dict]:
    """获取完整病例数据（含标准答案，仅后端评分使用，不可返回前端）"""
    _load_cases()
    return _case_cache.get(external_id)


def get_case_safe(external_id: str) -> Optional[dict]:
    """获取病例安全版本（不含标准答案），用于训练页面"""
    case = get_case(external_id)
    if not case:
        return None
    result = dict(case)
    # P0-B: 移除所有答案字段（训练中不可见）
    for key in ["standard_answer", "severe_errors", "standard_feedback",
                "scoring_rubric", "feedback", "red_flags", "critical_errors",
                "common_errors", "triage_standard", "standard_actions",
                "clinical_information", "review_status", "assessment_checklist",
                # P0-1: 动态病例敏感字段
                "case_type", "is_dynamic", "case_dynamic_type", "dynamic_profile",
                "requires_reassessment", "reassessment_reason",
                "recommended_reassessment_time", "reassessment_triggers",
                "next_state_if_observed", "consequence_if_no_reassessment",
                "reassessment_required_after_node",
                "standard_initial_triage_level", "standard_final_triage_level",
                "standard_initial_area", "standard_final_area",
                "dynamic_scoring_rubric", "dynamic_severe_errors",
                "dynamic_feedback", "required_dynamic_actions",
                "_validation",
                # Dialogue/scoring internals. These contain required question
                # answers and slot-level fact packs used only by backend
                # dialogue/scoring engines, never by the student client.
                "required_questions", "dialogue_state_machine",
                "dialogue_slots", "patient_variants",
                ]:
        result.pop(key, None)

    # P0-1: 脱敏 patient_states — 仅保留当前外观
    ps = case.get("patient_states", [])
    if ps:
        safe_states = []
        for s in ps:
            safe_states.append({
                "state_id": s.get("state_id", ""),
                "time_minute": s.get("time_minute", 0),
                "appearance": s.get("appearance", ""),
            })
        result["patient_states"] = safe_states
    else:
        result.pop("patient_states", None)

    # P0-B: 替换 required_measurements 为 measurement_options（不含值）
    ms = case.get("required_measurements", [])
    result["measurement_options"] = [
        {"id": m.get("id"), "label": m.get("label"), "unit": m.get("unit", ""),
         "category": m.get("category", "vital_sign")}
        for m in ms
    ]
    result.pop("required_measurements", None)

    # 学生前台不暴露动态/时间轴属性；是否复评由学员主动判断。
    dt = case.get("dynamic_timeline")
    if isinstance(dt, dict):
        result["dynamic_timeline"] = {
            "enabled": bool(dt.get("enabled")),
            "has_dynamic_events": bool(dt.get("events")),
        }
    else:
        result.pop("dynamic_timeline", None)

    # P0-B: observation_options
    result["observation_options"] = [
        {"id": "appearance", "label": "一般状态"},
        {"id": "breathing_effort", "label": "呼吸状态"},
        {"id": "skin_perfusion", "label": "皮肤灌注"},
        {"id": "consciousness", "label": "意识状态"},
    ]

    return result


def start_record(user_id: int, external_id: str, user_display_name: str = "",
                 mode: str = "practice", time_limit_minutes: int = None,
                 task_id: str = None, show_feedback_immediately: bool = True) -> dict:
    """创建训练记录"""
    case = get_case(external_id)
    if not case:
        raise ValueError(f"病例不存在: {external_id}")

    record_id = str(uuid.uuid4())[:12]
    now = datetime.now(timezone.utc).isoformat()

    record = {
        "id": record_id,
        "user_id": user_id,
        "user_display_name": user_display_name,
        "case_external_id": external_id,
        "case_id": None,
        "mode": mode,
        "time_limit_minutes": time_limit_minutes,
        "task_id": task_id,
        "show_feedback_immediately": show_feedback_immediately,
        "status": "in_progress",
        "started_at": now,
        "submitted_at": None,
        "total_score": None,
        "pass_status": None,
        "severe_error_triggered": False,
        "severe_error_codes": [],
        "final_level_selected": None,
        "final_zone_selected": None,
        "final_disposition": None,
        "triage_reason": "",
        "notes": [],
        "score_detail": None,
        "feedback": None,
        "messages": [],
        "actions": [],
        "asked_questions": [],
        "measured_vitals": [],
        "created_at": now,
        "updated_at": now,
        "assessment_case_snapshot": snapshot_case(case),
        "assessment_provenance": build_start_provenance(case),
    }

    # 添加开场白消息
    opening = case.get("initial_exposure", {}).get("opening_line", "你好，我是来看病的。")
    record["messages"].append({
        "role": "patient",
        "content": opening,
        "created_at": now,
    })

    _save_record(record)
    return record


def append_message(record_id: str, role: str, content: str, simulation_minute: int | None = None) -> Optional[dict]:
    """追加消息到训练记录"""
    record = _load_record(record_id)
    if not record:
        return None

    message = {
        "role": role,
        "content": content,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if simulation_minute is not None:
        message["simulation_minute"] = int(simulation_minute)
    record["messages"].append(message)
    record["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_record(record)
    return record


def record_action(record_id: str, action_type: str, payload: dict) -> Optional[dict]:
    """记录测量/选择等行为"""
    record = _load_record(record_id)
    if not record:
        return None

    action = {
        "action_type": action_type,
        "payload": payload,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    record["actions"].append(action)

    # 更新对应状态
    if action_type == "measure_vitals":
        record["measured_vitals"] = list(set(
            record.get("measured_vitals", []) + payload.get("measurement_ids", [])
        ))
    elif action_type == "select_level":
        record["final_level_selected"] = payload.get("level")
    elif action_type == "select_zone":
        record["final_zone_selected"] = payload.get("zone")
    elif action_type == "submit_disposition":
        record["final_disposition"] = payload.get("disposition", [])

    record["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_record(record)
    return record


def submit_record(record_id: str, payload: dict) -> Optional[dict]:
    """提交训练记录（状态变为 submitted）"""
    record = _load_record(record_id)
    if not record:
        return None

    record["status"] = "submitted"
    record["submitted_at"] = datetime.now(timezone.utc).isoformat()
    if payload.get("level"):
        record["final_level_selected"] = payload.get("level")
    if payload.get("zone"):
        record["final_zone_selected"] = payload.get("zone")
    if payload.get("disposition") is not None:
        record["final_disposition"] = payload.get("disposition", [])
    if payload.get("reason"):
        record["triage_reason"] = payload.get("reason")
    if payload.get("note"):
        record.setdefault("notes", []).append({
            "content": payload.get("note"),
            "simulation_minute": (record.get("timeline_state") or {}).get("current_simulated_minute", 0),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    record["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_record(record)
    return record


def get_record(record_id: str, user_id: Optional[int] = None) -> Optional[dict]:
    """获取训练记录"""
    record = _load_record(record_id)
    if not record:
        return None
    if user_id is not None and record.get("user_id") != user_id:
        return None
    return record


def get_case_for_record(record: dict) -> Optional[dict]:
    """Return the immutable case version captured when this attempt started."""
    return resolve_case_for_record(record or {}, get_case)


def list_records(user_id: Optional[int] = None) -> list:
    """列出训练记录"""
    result = []
    if not os.path.isdir(RECORDS_DIR):
        return result
    for fname in os.listdir(RECORDS_DIR):
        if fname.endswith(".json"):
            path = os.path.join(RECORDS_DIR, fname)
            with open(path, "r", encoding="utf-8") as f:
                record = json.load(f)
            if user_id is None or record.get("user_id") == user_id:
                result.append({
                    "id": record["id"],
                    "user_id": record.get("user_id"),
                    "user_display_name": record.get("user_display_name", ""),
                    "case_external_id": record.get("case_external_id"),
                    "mode": record.get("mode"),
                    "task_id": record.get("task_id"),
                    "time_limit_minutes": record.get("time_limit_minutes"),
                    "status": record.get("status"),
                    "total_score": record.get("total_score"),
                    "effective_score": record.get("effective_score"),
                    "pass_status": record.get("pass_status"),
                    "severe_error_triggered": record.get("severe_error_triggered", False),
                    "severe_error_codes": record.get("severe_error_codes", []),
                    "started_at": record.get("started_at"),
                    "submitted_at": record.get("submitted_at"),
                })
    result.sort(key=lambda r: r.get("started_at", ""), reverse=True)
    return result


def delete_records(record_ids: list[str], user_id: Optional[int] = None) -> dict:
    """Delete training record snapshots and report missing or forbidden ids."""
    ids = {str(record_id) for record_id in record_ids if record_id}
    if not ids:
        return {"requested": 0, "deleted": 0, "deleted_ids": [], "missing_ids": []}

    deleted_ids = []
    missing_ids = []
    for record_id in sorted(ids):
        record = _load_record(record_id)
        if not record or (user_id is not None and record.get("user_id") != user_id):
            missing_ids.append(record_id)
            continue
        path = _record_path(record_id)
        try:
            os.remove(path)
            deleted_ids.append(record_id)
        except FileNotFoundError:
            missing_ids.append(record_id)

    if deleted_ids:
        _delete_record_runtime_links(set(deleted_ids))

    return {
        "requested": len(ids),
        "deleted": len(deleted_ids),
        "deleted_ids": deleted_ids,
        "missing_ids": missing_ids,
    }


def _load_runtime_list(filename: str) -> list:
    path = os.path.join(TRIAGE_RUNTIME_DATA_DIR, filename)
    return load_json(path, default=[], expected_type=list)


def _save_runtime_list(filename: str, items: list) -> None:
    path = os.path.join(TRIAGE_RUNTIME_DATA_DIR, filename)
    save_json(path, items, expected_type=list)


def _delete_record_runtime_links(record_ids: set[str]) -> None:
    record_ids = {str(rid) for rid in record_ids if rid}
    if not record_ids:
        return

    attempts = _load_runtime_list("assignment_attempts.json")
    removed_attempt_ids = {
        str(a.get("attempt_id"))
        for a in attempts
        if str(a.get("record_id") or "") in record_ids or str(a.get("report_id") or "") in record_ids
    }
    kept_attempts = [
        a for a in attempts
        if str(a.get("record_id") or "") not in record_ids and str(a.get("report_id") or "") not in record_ids
    ]
    if len(kept_attempts) != len(attempts):
        _save_runtime_list("assignment_attempts.json", kept_attempts)

    reviews = _load_runtime_list("teacher_reviews.json")
    kept_reviews = [
        r for r in reviews
        if str(r.get("attempt_id") or "") not in removed_attempt_ids
        and str(r.get("attempt_id") or "") not in record_ids
    ]
    if len(kept_reviews) != len(reviews):
        _save_runtime_list("teacher_reviews.json", kept_reviews)

    events = _load_runtime_list("ai_events.json")
    kept_events = [e for e in events if str(e.get("record_id") or "") not in record_ids]
    if len(kept_events) != len(events):
        _save_runtime_list("ai_events.json", kept_events)

    tasks = _load_runtime_list("tasks.json")
    changed = False
    for task in tasks:
        for assignment in task.get("assignments", []):
            if str(assignment.get("latest_record_id") or "") in record_ids:
                assignment["latest_record_id"] = None
                changed = True
            old_attempt_ids = [str(x) for x in assignment.get("attempt_ids", [])]
            new_attempt_ids = [x for x in old_attempt_ids if x not in removed_attempt_ids]
            if new_attempt_ids != old_attempt_ids:
                assignment["attempt_ids"] = new_attempt_ids
                changed = True
            if not assignment.get("attempt_ids") and assignment.get("status") in ("submitted", "scored", "completed"):
                assignment["status"] = "not_started"
                assignment["best_score"] = None
                changed = True
    if changed:
        _save_runtime_list("tasks.json", tasks)


def save_score(record_id: str, score_data: dict) -> Optional[dict]:
    """保存完整评分结果（含规则依据、标准答案、时间线报告）"""
    record = _load_record(record_id)
    if not record:
        return None

    record["status"] = "scored"
    record["total_score"] = score_data.get("total_score")
    record["pass_status"] = score_data.get("pass_status")
    record["severe_error_triggered"] = score_data.get("severe_error_triggered", False)
    severe_errors = score_data.get("severe_errors", []) or []
    serious_codes = score_data.get("serious_error_codes") or [
        item.get("code") if isinstance(item, dict) else str(item)
        for item in severe_errors
        if item
    ]
    record["severe_errors"] = severe_errors
    record["severe_error_codes"] = serious_codes
    record["serious_error_triggered"] = score_data.get(
        "serious_error_triggered",
        score_data.get("severe_error_triggered", False),
    )
    record["serious_error_codes"] = serious_codes
    record["serious_error_reasons"] = score_data.get("serious_error_reasons", [])
    record["final_result"] = score_data.get("final_result", "")
    record["override_reason"] = score_data.get("override_reason", "")
    record["score_detail"] = score_data.get("detail_scores")
    record["score_explanations"] = score_data.get("score_explanations", [])
    record["score_explanation_version"] = score_data.get("score_explanation_version", "")
    record["feedback"] = score_data.get("feedback")
    # P0-2: 完整持久化规则依据、标准答案、时间线报告
    record["rule_result"] = score_data.get("rule_result")
    record["standard_answer"] = score_data.get("standard_answer")
    record["timeline_report"] = score_data.get("timeline_report")
    record["core_scores"] = score_data.get("core_scores")
    record["complex_scores"] = score_data.get("complex_scores")
    record["scoring_version"] = score_data.get("scoring_version", "v4")
    record["rubric_version"] = score_data.get("rubric_version", "")
    record["rule_set_version"] = score_data.get("rule_set_version", "")
    record["app_version"] = score_data.get("app_version", "")
    record["assessment_provenance"] = finalize_scoring_provenance(
        record.get("assessment_provenance"), score_data
    )
    record["competency_debrief"] = score_data.get("competency_debrief") or (
        score_data.get("timeline_report") or {}
    ).get("competency_debrief")
    # P0-D: 持久化 criteria 级证据
    record["effective_score"] = score_data.get("effective_score", score_data.get("total_score"))
    record["criterion_scores"] = score_data.get("criterion_scores", [])
    record["critical_failures"] = score_data.get("critical_failures") or [
        item for item in severe_errors
        if isinstance(item, dict) and item.get("critical_fail")
    ]
    record["missed_required_questions"] = score_data.get("feedback", {}).get("missed_required_questions", [])
    record["missed_measurements"] = score_data.get("feedback", {}).get("missed_measurements", [])
    record["missed_red_flags"] = score_data.get("feedback", {}).get("missed_red_flags", [])
    record["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_record(record)
    return record


def _record_path(record_id: str) -> str:
    return os.path.join(RECORDS_DIR, f"{record_id}.json")


def _load_record(record_id: str) -> Optional[dict]:
    path = _record_path(record_id)
    if not os.path.exists(path):
        return None
    return load_json(path, default={}, expected_type=dict)


def _save_record(record: dict):
    path = _record_path(record["id"])
    save_json(path, record, expected_type=dict)


def normalize_triage_level(level_str: str) -> str:
    """P1-1: 统一分诊等级格式"""
    if not level_str:
        return "Ⅳ级"
    s = str(level_str).strip().upper()
    mapping = {
        "I": "Ⅰ级", "1": "Ⅰ级", "Ⅰ": "Ⅰ级", "Ⅰ级": "Ⅰ级", "1级": "Ⅰ级",
        "II": "Ⅱ级", "2": "Ⅱ级", "Ⅱ": "Ⅱ级", "Ⅱ级": "Ⅱ级", "2级": "Ⅱ级",
        "III": "Ⅲ级", "3": "Ⅲ级", "Ⅲ": "Ⅲ级", "Ⅲ级": "Ⅲ级", "3级": "Ⅲ级",
        "IV": "Ⅳ级", "4": "Ⅳ级", "Ⅳ": "Ⅳ级", "Ⅳ级": "Ⅳ级", "4级": "Ⅳ级",
    }
    for k, v in mapping.items():
        if k in s:
            return v
    return "Ⅳ级"

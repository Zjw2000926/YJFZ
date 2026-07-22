"""V6 完整平台服务：多患者场景 + 个性化学习路径 + 科研导出 + 安全审计 + AI事件日志"""

import json, os, uuid, hashlib
from datetime import datetime, timezone

from config import TRIAGE_RUNTIME_DATA_DIR
from services.runtime_json_store import load_json, save_json

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 运行时数据（学习路径/AI事件/安全审计等 — 必须可写）
DATA = TRIAGE_RUNTIME_DATA_DIR

def _load(fpath):
    return load_json(fpath, default=[], expected_type=list)
def _save(fpath, data):
    save_json(fpath, data, expected_type=list)

# ── Multi-Patient Scenarios ──
SCENARIOS_FILE = os.path.join(DATA, "scenarios", "scenarios.json")
SCENARIO_PATIENTS_FILE = os.path.join(DATA, "scenarios", "scenario_patients.json")
QUEUE_RECORDS_FILE = os.path.join(DATA, "scenarios", "queue_records.json")

def list_scenarios():
    return _load(SCENARIOS_FILE)

def get_scenario(sid):
    return next((s for s in _load(SCENARIOS_FILE) if s["id"] == sid), None)

def create_scenario(external_id, title, scenario_type, difficulty, description, resource_context=None, standard_strategy=None):
    scenarios = _load(SCENARIOS_FILE)
    s = {"id": str(uuid.uuid4())[:8], "external_id": external_id, "title": title,
         "scenario_type": scenario_type, "difficulty": difficulty, "description": description,
         "resource_context": resource_context or {}, "standard_strategy": standard_strategy or {},
         "expert_review_status": "pending", "created_at": datetime.now(timezone.utc).isoformat()}
    scenarios.append(s); _save(SCENARIOS_FILE, scenarios); return s

def add_scenario_patient(scenario_id, patient_external_id, case_external_id, arrival_minute=0, priority_order=0, scenario_role="patient"):
    patients = _load(SCENARIO_PATIENTS_FILE)
    p = {"id": str(uuid.uuid4())[:8], "scenario_id": scenario_id, "patient_external_id": patient_external_id,
         "case_external_id": case_external_id, "arrival_minute": arrival_minute,
         "initial_visibility": "visible", "priority_order": priority_order, "scenario_role": scenario_role}
    patients.append(p); _save(SCENARIO_PATIENTS_FILE, patients); return p

def start_queue_record(record_id, scenario_id):
    records = _load(QUEUE_RECORDS_FILE)
    qr = {"id": str(uuid.uuid4())[:8], "record_id": record_id, "scenario_id": scenario_id,
          "queue_state": {}, "selected_priority_order": [], "resource_allocation": {},
          "final_queue_score": None, "created_at": datetime.now(timezone.utc).isoformat()}
    records.append(qr); _save(QUEUE_RECORDS_FILE, records); return qr

def save_queue_result(record_id, priority_order, resource_allocation, final_score):
    records = _load(QUEUE_RECORDS_FILE)
    for qr in records:
        if qr["record_id"] == record_id:
            qr["selected_priority_order"] = priority_order
            qr["resource_allocation"] = resource_allocation
            qr["final_queue_score"] = final_score
            _save(QUEUE_RECORDS_FILE, records); return qr
    return None

# ── Learning Paths ──
LEARNING_PATHS_FILE = os.path.join(DATA, "learning_paths.json")
LEARNING_PATH_VERSION = "competency_transfer_path_v2"

def generate_learning_path(user_id, profile_snapshot):
    paths = _load(LEARNING_PATHS_FILE)
    # Remove old active paths
    paths = [p for p in paths if not (p["user_id"] == user_id and p["status"] == "active")]
    recommendations = []
    snapshot = profile_snapshot.get("summary", {})
    competency = profile_snapshot.get("competency_profile") or {}
    evidence_attempts = int(competency.get("evidence_attempts") or snapshot.get("total_records") or 0)

    for index, item in enumerate(profile_snapshot.get("recommended_practice") or []):
        case_ids = [str(value) for value in item.get("recommended_case_ids") or [] if value]
        recommendations.append({
            "type": "competency",
            "target": item.get("case_category") or "分诊综合能力",
            "focus": item.get("case_category") or "分诊综合能力",
            "reason": item.get("reason") or "根据跨病例评分证据生成补训建议。",
            "practice_action": item.get("practice_action") or "在下一病例中补齐对应操作证据。",
            "recommended_case_ids": case_ids,
            "success_criteria": "在至少2个不同病例中该能力达到80%，且不再触发同类严重错误。",
            "priority": index + 1,
        })

    if evidence_attempts <= 0:
        recommendations.append({
            "type": "baseline",
            "target": "基础分诊基线评估",
            "focus": "基础分诊基线评估",
            "reason": "尚无足够训练证据，先完成静态高危病例和动态复评病例以建立能力基线。",
            "practice_action": "完成至少1个静态病例和1个动态病例，并保留完整问诊、测量、分诊与复评记录。",
            "recommended_case_ids": ["TRIAGE-STATIC-CHEST-II-001", "TRIAGE-DYN-RLQ-001"],
            "success_criteria": "完成至少2次有效训练后重新生成胜任力画像。",
            "priority": 1,
        })
    elif not recommendations:
        recommendations.append({
            "type": "transfer",
            "target": "跨主诉能力迁移",
            "focus": "跨主诉能力迁移",
            "reason": "当前未发现优先薄弱项，建议用不同类别病例验证能力稳定性。",
            "practice_action": "选择尚未训练的主诉类别，重复完整第一眼评估、聚焦问诊、规则判断和复评闭环。",
            "recommended_case_ids": [],
            "success_criteria": "连续3个不同类别病例无严重错误，核心能力维度均达到80%。",
            "priority": 1,
        })

    # Safety remediation must stay ahead of ordinary score improvement.
    serious_count = int(competency.get("serious_error_attempts") or 0)
    undertriage_count = int(competency.get("undertriage_attempts") or 0)
    if serious_count or undertriage_count:
        recommendations.insert(0, {
            "type": "safety",
            "target": "患者安全与低估分诊纠正",
            "focus": "患者安全与低估分诊纠正",
            "reason": f"既往证据中有{serious_count}次严重错误、{undertriage_count}次低估分诊，需优先在监督下补训。",
            "practice_action": "复盘严重错误触发证据，完成同类高危病例并明确最低安全等级、区域和医生通知链。",
            "recommended_case_ids": [],
            "success_criteria": "连续2个高危病例无低估分诊、无严重错误，并由教师复核通过。",
            "priority": 1,
        })
        for index, item in enumerate(recommendations[1:], start=2):
            item["priority"] = index

    recs = [{"id": str(uuid.uuid4())[:8], **r, "completed": False} for r in recommendations[:5]]
    path = {"id": str(uuid.uuid4())[:8], "user_id": user_id, "generated_at": datetime.now(timezone.utc).isoformat(),
            "version": LEARNING_PATH_VERSION,
            "source_competency_version": competency.get("version"),
            "readiness_status": competency.get("readiness_status", "insufficient_evidence"),
            "profile_snapshot": profile_snapshot, "recommendations": recs, "status": "active"}
    paths.append(path); _save(LEARNING_PATHS_FILE, paths)
    return path

def get_learning_path(user_id):
    paths = _load(LEARNING_PATHS_FILE)
    active = [p for p in paths if p["user_id"] == user_id and p["status"] == "active"]
    return active[0] if active else None

# ── Research Export ──
def export_research_data(deidentify=True):
    from services.triage_repository import RECORDS_DIR
    records = []
    if os.path.isdir(RECORDS_DIR):
        for fn in os.listdir(RECORDS_DIR):
            if fn.endswith(".json"):
                with open(os.path.join(RECORDS_DIR, fn), encoding="utf-8") as f:
                    records.append(json.load(f))
    result = []
    for r in records:
        row = {"case_category": r.get("case_external_id", "")[:20],
               "standard_level": r.get("score_detail", {}).get("standard_answer", {}).get("triage_level", ""),
               "student_level": r.get("final_level_selected", ""),
               "total_score": r.get("total_score"),
               "pass_status": r.get("pass_status"),
               "severe_error": r.get("severe_error_triggered", False),
               "disclosed_count": len(r.get("disclosed_slots", [])),
               "measured_count": len(r.get("measured_vitals", [])),
               "reassessment_count": len(r.get("timeline_state", {}).get("reassessments", [])),
               "teacher_review_score": r.get("teacher_review", {}).get("teacher_score_20"),
               }
        if deidentify:
            row["user_anon_id"] = hashlib.sha256(str(r.get("user_id", "")).encode()).hexdigest()[:12]
            row.pop("user_id", None)
            row.pop("user_display_name", None)
        else:
            row["user_id"] = r.get("user_id")
        result.append(row)
    return result

# ── Safety Audit ──
SAFETY_AUDITS_FILE = os.path.join(DATA, "safety_audits.json")
def log_safety_audit(audit_type, target_id, result, findings=None):
    audits = _load(SAFETY_AUDITS_FILE)
    a = {"id": str(uuid.uuid4())[:8], "audit_type": audit_type, "target_id": target_id, "result": result,
         "findings": findings or {}, "created_at": datetime.now(timezone.utc).isoformat()}
    audits.append(a); _save(SAFETY_AUDITS_FILE, audits); return a

def list_safety_audits():
    return _load(SAFETY_AUDITS_FILE)

# ── AI Events ──
AI_EVENTS_FILE = os.path.join(DATA, "ai_events.json")
def log_ai_event(record_id, purpose, model, prompt_version, input_summary, output, guard_result=None):
    events = _load(AI_EVENTS_FILE)
    e = {"id": str(uuid.uuid4())[:8], "record_id": record_id, "purpose": purpose, "model": model or "deepseek-chat",
         "prompt_version": prompt_version, "input_summary": input_summary[:200], "output": output[:500],
         "guard_result": guard_result or {}, "created_at": datetime.now(timezone.utc).isoformat()}
    events.append(e); _save(AI_EVENTS_FILE, events); return e

def list_ai_events(record_id=None):
    events = _load(AI_EVENTS_FILE)
    if record_id: return [e for e in events if e["record_id"] == record_id]
    return events

# ── Mural Cues expansion ──
# ── Voice Events ──
VOICE_EVENTS_FILE = os.path.join(DATA, "voice_events.json")
def log_voice_event(record_id, transcript, confidence=None, corrected_transcript=None):
    events = _load(VOICE_EVENTS_FILE)
    e = {"id": str(uuid.uuid4())[:8], "record_id": record_id, "transcript": transcript,
         "confidence": confidence, "corrected_transcript": corrected_transcript,
         "created_at": datetime.now(timezone.utc).isoformat()}
    events.append(e); _save(VOICE_EVENTS_FILE, events); return e

# ── Organizations ──
ORGS_FILE = os.path.join(DATA, "organizations.json")
SCOPES_FILE = os.path.join(DATA, "case_library_scopes.json")
def list_orgs(): return _load(ORGS_FILE)
def create_org(name, org_type): orgs=_load(ORGS_FILE); o={"id":str(uuid.uuid4())[:8],"name":name,"type":org_type,"created_at":datetime.now(timezone.utc).isoformat()}; orgs.append(o); _save(ORGS_FILE,orgs); return o
def set_case_scope(case_id, org_id, visibility="global"): scopes=_load(SCOPES_FILE); s={"id":str(uuid.uuid4())[:8],"case_id":case_id,"organization_id":org_id,"visibility":visibility,"created_at":datetime.now(timezone.utc).isoformat()}; scopes.append(s); _save(SCOPES_FILE,scopes); return s

# ── Calibration ──
def get_calibration_data():
    from services.triage_repository import RECORDS_DIR
    records = []
    if os.path.isdir(RECORDS_DIR):
        for fn in os.listdir(RECORDS_DIR):
            if fn.endswith(".json"):
                with open(os.path.join(RECORDS_DIR, fn), encoding="utf-8") as f: records.append(json.load(f))
    calibrated = []
    for r in records:
        tr = r.get("teacher_review")
        if tr:
            calibrated.append({"record_id": r["id"], "system_score": r.get("total_score",0),
                              "teacher_score": tr.get("teacher_score_20",0),
                              "final_score": tr.get("final_score",0),
                              "diff": abs(r.get("total_score",0)*0.8 - tr.get("teacher_score_20",0)),
                              "case_id": r.get("case_external_id","")})
    drift = round(sum(c["diff"] for c in calibrated) / max(len(calibrated), 1), 2) if calibrated else 0
    return {"records": calibrated, "count": len(calibrated), "avg_score_drift": drift, "target_agreement": 0.9}

# ── Mural Cues ──
def add_multimodal_cues(external_id, cues):
    """Add multimodal visual/behavioral cues to a case"""
    from services.triage_repository import get_case
    case = get_case(external_id)
    if case:
        case["multimodal_cues"] = cues
        return case
    return None

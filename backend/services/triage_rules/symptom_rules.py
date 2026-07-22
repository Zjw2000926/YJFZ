"""高危症状规则。

病例中的 ``critical_signals`` 既可能表示已经出现的阳性征象，也可能表示
训练中需要排除的潜在风险。规则可通过 ``all_positive_findings`` 要求结构化
阳性事实同时存在，避免把“需要排除”误判为“已经发生”。
"""

import json, os

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RULES_PATH = os.path.join(BASE,"triage_data","rules","triage_rule_set_v1.json")

_cache = None


def _positive_finding_text(case_data, record):
    """Return explicit positive findings available at the current simulation time."""
    findings = []
    clinical = case_data.get("clinical_information") or {}
    findings.extend(clinical.get("key_positive_information") or [])
    findings.extend(case_data.get("key_positive_information") or [])
    findings.extend(case_data.get("positive_findings") or [])

    timeline_state = record.get("timeline_state") or {}
    current_minute = record.get("simulation_minute", timeline_state.get("simulation_minute", 0))
    try:
        current_minute = int(current_minute or 0)
    except (TypeError, ValueError):
        current_minute = 0

    states = case_data.get("patient_states") or []
    eligible_states = []
    for state in states:
        try:
            minute = int(state.get("time_minute", 0) or 0)
        except (TypeError, ValueError):
            minute = 0
        if minute <= current_minute:
            eligible_states.append((minute, state))
    if eligible_states:
        _, current_state = max(eligible_states, key=lambda item: item[0])
        for key in ("risk_signals", "positive_findings"):
            findings.extend(current_state.get(key) or [])
        for key in ("appearance", "chief_complaint", "symptom_description"):
            if current_state.get(key):
                findings.append(current_state[key])

    return "；".join(str(item) for item in findings if item).lower()


def _has_required_positive_findings(case_data, record, terms):
    if not terms:
        return True, []
    positive_text = _positive_finding_text(case_data, record)
    matched = [str(term) for term in terms if str(term).lower() in positive_text]
    return len(matched) == len(terms), matched

def _load():
    global _cache
    if _cache is None:
        with open(RULES_PATH,encoding="utf-8") as f:
            _cache = json.load(f)
    return _cache

def evaluate_symptoms(case_data, disclosed_slots, record):
    """评估高危症状规则。"""
    from .models import LEVEL_RANK
    critical_signals = case_data.get("critical_signals",[])
    rule_set = _load()
    rules = rule_set.get("rules",[])
    hits = []
    min_level = "Ⅳ级"
    for rule in rules:
        cond = rule.get("conditions",{})
        matched = False
        evidence_parts = []

        # Check critical signals
        any_cs = cond.get("any_critical_signal",[])
        for cs_id in any_cs:
            for cs in critical_signals:
                if cs.get("id") == cs_id:
                    matched = True
                    evidence_parts.append(f"高危信号:{cs.get('label','')}")

        # Check disclosed slots
        any_slot = cond.get("any_slot_detected",[])
        if any_slot:
            ds = disclosed_slots or record.get("disclosed_slots",[])
            for sid in any_slot:
                if sid in ds:
                    matched = True
                    evidence_parts.append(f"已采集槽:{sid}")

        # Some risk labels mean “must be ruled out”, not “already positive”.
        # Such rules must also name the explicit positive case facts they require.
        required_positive = cond.get("all_positive_findings", [])
        positive_ok, positive_matches = _has_required_positive_findings(
            case_data, record, required_positive
        )
        if required_positive and not positive_ok:
            matched = False
        elif positive_matches:
            evidence_parts.extend(f"阳性事实:{item}" for item in positive_matches)

        if matched:
            rl = rule.get("minimum_level","Ⅱ级")
            hr = {"rule_id":rule["rule_id"],"level":rl,"category":rule.get("category",""),
                  "evidence":rule.get("explanation","") + " " + ";".join(evidence_parts),
                  "source":evidence_parts}
            hits.append(hr)
            if LEVEL_RANK.get(rl,4) < LEVEL_RANK.get(min_level,4):
                min_level = rl

    return hits, min_level

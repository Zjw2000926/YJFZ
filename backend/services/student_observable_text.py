"""Sanitize patient-state text before it is shown to a learner.

State data can legitimately contain objective trends and rule-engine language
for scoring. The observation UI, however, may only reveal what a learner can
see or what the simulated patient can naturally report before measurements.
"""

from __future__ import annotations

import re
from typing import Any


_CLAUSE_SPLIT_RE = re.compile(r"[，,；;。]+")
_OBJECTIVE_MARKER_RE = re.compile(
    r"(?:(?<![A-Za-z])(?:HR|RR|BP|SpO2|SpO₂|GCS|MEWS)(?![A-Za-z])|mmHg|次/分|"
    r"心率|脉搏|血压|血氧(?:饱和度)?|循环不稳定|血流动力学|"
    r"休克|低氧|低血压|高血压|低血糖|高血糖|高热|低体温|"
    r"需要(?:进一步)?复评|需要复测确认|提示.{0,18}风险|规则引擎|"
    r"标准答案|评分依据|严重错误|[ⅠⅡⅢⅣ]级|II级|红区|黄区|绿区)",
    re.IGNORECASE,
)
_OBJECTIVE_VALUE_RE = re.compile(
    r"(?:\d{2,3}\s*/\s*\d{2,3}|\d+(?:\.\d+)?\s*%|\d{2,3}\s*次/分)",
    re.IGNORECASE,
)
_PAIN_SCORE_PATTERNS = (
    re.compile(r"(?:疼痛|胸痛|腹痛)?\s*从?\s*NRS\s*\d+(?:\s*(?:升至|到|至|-|~)\s*\d+)?\s*分?", re.IGNORECASE),
    re.compile(r"(?:疼痛|胸痛|腹痛)?\s*(?:加重至|评分(?:为)?|NRS)?\s*\d+\s*/\s*10", re.IGNORECASE),
)


def _replace_pain_score(clause: str) -> str:
    result = clause
    for pattern in _PAIN_SCORE_PATTERNS:
        if pattern.search(result):
            worsening = any(token in result for token in ("加重", "升至", "越来越", "更疼", "增至"))
            pain_label = "胸痛" if "胸痛" in result else "腹痛" if "腹痛" in result else "疼痛"
            result = pattern.sub(f"{pain_label}明显加重" if worsening else f"{pain_label}明显", result)
    return result


def sanitize_observable_text(value: Any) -> str:
    """Return only subjective or directly observable presentation details."""
    source = str(value or "").strip()
    if not source:
        return ""

    safe_clauses: list[str] = []
    for raw_clause in _CLAUSE_SPLIT_RE.split(source):
        clause = _replace_pain_score(raw_clause.strip())
        if not clause:
            continue
        if _OBJECTIVE_MARKER_RE.search(clause) or _OBJECTIVE_VALUE_RE.search(clause):
            continue
        clause = re.sub(r"^[、\s]+|[、\s]+$", "", clause)
        clause = re.sub(r"\s+", " ", clause)
        clause = re.sub(r"([、，])\1+", r"\1", clause)
        if clause and clause not in safe_clauses:
            safe_clauses.append(clause)

    return "，".join(safe_clauses).strip(" ，,。；;、")

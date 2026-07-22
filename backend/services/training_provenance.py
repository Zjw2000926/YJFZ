"""Version and evidence provenance for reproducible triage assessments."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from config import APP_VERSION, TRIAGE_STATIC_DATA_DIR


PROVENANCE_SCHEMA_VERSION = "triage_assessment_provenance_v1"
PATIENT_PROMPT_VERSION = "triage_patient_v2@1.0"
REFERENCE_SET_PATH = Path(TRIAGE_STATIC_DATA_DIR) / "standards" / "triage_reference_set_v1.json"
RULE_SET_PATH = Path(TRIAGE_STATIC_DATA_DIR) / "rules" / "triage_rule_set_v1.json"


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def content_sha256(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def snapshot_case(case_data: dict[str, Any]) -> dict[str, Any]:
    """Create an immutable, serializable case snapshot without loader metadata."""

    return {
        key: deepcopy(value)
        for key, value in (case_data or {}).items()
        if not str(key).startswith("_")
    }


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else deepcopy(default)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return deepcopy(default)


def _rule_set_identity() -> dict[str, Any]:
    rule_set = _read_json(RULE_SET_PATH, {"id": "triage_rule_set_v1", "version": "1.0"})
    return {
        "id": rule_set.get("id", "triage_rule_set_v1"),
        "version": rule_set.get("version", "1.0"),
        "content_sha256": content_sha256(rule_set),
    }


def _rubric_identity(case_data: dict[str, Any]) -> dict[str, Any]:
    rubric = case_data.get("dynamic_scoring_rubric") or case_data.get("scoring_rubric") or {}
    return {
        "id": rubric.get("id") or case_data.get("rubric_id") or "embedded_case_rubric",
        "version": rubric.get("version") or case_data.get("source_version") or "unversioned",
        "content_sha256": content_sha256(rubric),
    }


def _reference_set_identity() -> dict[str, Any]:
    reference_set = _read_json(
        REFERENCE_SET_PATH,
        {"id": "triage_reference_set_v1", "version": "1.0", "references": []},
    )
    return {
        "id": reference_set.get("id", "triage_reference_set_v1"),
        "version": reference_set.get("version", "1.0"),
        "verified_on": reference_set.get("verified_on"),
        "scope_note": reference_set.get("scope_note", ""),
        "content_sha256": content_sha256(reference_set),
        "references": [
            {
                "id": item.get("id"),
                "organization": item.get("organization"),
                "title": item.get("title"),
                "edition": item.get("edition"),
                "published": item.get("published"),
                "url": item.get("url"),
            }
            for item in reference_set.get("references", [])
            if isinstance(item, dict)
        ],
    }


def build_start_provenance(case_data: dict[str, Any]) -> dict[str, Any]:
    case_snapshot = snapshot_case(case_data)
    review = case_snapshot.get("review_status") or {}
    if not isinstance(review, dict):
        review = {}
    return {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "app_version": APP_VERSION,
        "case": {
            "case_id": case_snapshot.get("external_id") or case_snapshot.get("case_id"),
            "source_case_id": case_snapshot.get("source_case_id"),
            "source_version": case_snapshot.get("source_version") or "unversioned",
            "schema_version": case_snapshot.get("case_schema_version") or "unversioned",
            "content_sha256": content_sha256(case_snapshot),
            "review_status": review.get("status") or ("approved" if review.get("approved_for_training") else "draft"),
            "expert_reviewed": bool(review.get("expert_reviewed")),
            "reviewer_id": review.get("reviewer_id"),
            "reviewed_at": review.get("reviewed_at"),
        },
        "rubric": _rubric_identity(case_snapshot),
        "rule_set": _rule_set_identity(),
        "reference_set": _reference_set_identity(),
        "patient_prompt_version": PATIENT_PROMPT_VERSION,
    }


def finalize_scoring_provenance(
    start_provenance: dict[str, Any] | None,
    score_data: dict[str, Any],
) -> dict[str, Any]:
    provenance = deepcopy(start_provenance or {})
    provenance.setdefault("schema_version", PROVENANCE_SCHEMA_VERSION)
    provenance.setdefault("app_version", APP_VERSION)
    rule_result = score_data.get("rule_result") or {}
    provenance["scoring"] = {
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "scoring_version": score_data.get("scoring_version") or "unversioned",
        "score_explanation_version": score_data.get("score_explanation_version") or "unversioned",
        "rubric_version": score_data.get("rubric_version") or (provenance.get("rubric") or {}).get("version"),
        "rule_set_version": score_data.get("rule_set_version") or rule_result.get("rule_set_version") or "unversioned",
        "feedback_version": (score_data.get("feedback") or {}).get("feedback_version") or "unversioned",
    }
    return provenance


def resolve_case_for_record(
    record: dict[str, Any],
    case_lookup: Callable[[str], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Use the case frozen at training start; fall back for legacy records."""

    snapshot = record.get("assessment_case_snapshot")
    if isinstance(snapshot, dict) and snapshot:
        return snapshot
    return case_lookup(str(record.get("case_external_id") or ""))

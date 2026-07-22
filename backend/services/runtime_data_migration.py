"""Runtime data migration helpers.

The project originally stored mutable training records, assignments and
reviews inside ``backend/triage_data`` next to static case definitions. Newer
deployments keep runtime data in a separate writable directory. This module
performs a conservative copy-only migration so existing demo/training data does
not appear to disappear after upgrading.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any


RUNTIME_LIST_FILES = (
    "ai_events.json",
    "assignment_attempts.json",
    "case_reviews.json",
    "cohorts.json",
    "learning_paths.json",
    "safety_audits.json",
    "tasks.json",
    "teacher_reviews.json",
    "voice_events.json",
)


def _safe_resolve(path: str | Path) -> Path:
    return Path(path).resolve()


def _json_has_payload(path: Path) -> bool:
    if not path.exists() or not path.is_file():
        return False
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8") or "null")
    except Exception:
        return path.stat().st_size > 0
    if isinstance(payload, (list, dict)):
        return bool(payload)
    return payload is not None


def runtime_dir_has_payload(runtime_dir: str | Path) -> bool:
    root = _safe_resolve(runtime_dir)
    records_dir = root / "records"
    if records_dir.exists() and any(records_dir.glob("*.json")):
        return True
    return any(_json_has_payload(root / name) for name in RUNTIME_LIST_FILES)


def migrate_legacy_runtime_data(
    legacy_dir: str | Path,
    runtime_dir: str | Path,
    *,
    enabled: bool = True,
    explicit_runtime_dir: bool = False,
) -> dict[str, Any]:
    """Copy legacy runtime data to the separated runtime directory if needed.

    The function is intentionally non-destructive: it never deletes source
    files and never overwrites non-empty destination runtime data.
    """

    legacy_root = _safe_resolve(legacy_dir)
    runtime_root = _safe_resolve(runtime_dir)
    summary: dict[str, Any] = {
        "migrated": False,
        "reason": "",
        "legacy_dir": str(legacy_root),
        "runtime_dir": str(runtime_root),
        "copied_files": [],
        "copied_records": 0,
    }

    if not enabled:
        summary["reason"] = "disabled"
        return summary
    if explicit_runtime_dir:
        summary["reason"] = "explicit_runtime_dir"
        return summary
    if legacy_root == runtime_root:
        summary["reason"] = "same_directory"
        return summary
    if not legacy_root.exists():
        summary["reason"] = "legacy_missing"
        return summary
    if not runtime_dir_has_payload(legacy_root):
        summary["reason"] = "legacy_empty"
        return summary
    if runtime_dir_has_payload(runtime_root):
        summary["reason"] = "runtime_not_empty"
        return summary

    runtime_root.mkdir(parents=True, exist_ok=True)
    for name in RUNTIME_LIST_FILES:
        source = legacy_root / name
        if not source.exists() or not source.is_file():
            continue
        target = runtime_root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        summary["copied_files"].append(name)

    source_records = legacy_root / "records"
    target_records = runtime_root / "records"
    if source_records.exists() and source_records.is_dir():
        target_records.mkdir(parents=True, exist_ok=True)
        for record_path in source_records.glob("*.json"):
            if not record_path.is_file():
                continue
            shutil.copy2(record_path, target_records / record_path.name)
            summary["copied_records"] += 1
    else:
        target_records.mkdir(parents=True, exist_ok=True)

    summary["migrated"] = bool(summary["copied_files"] or summary["copied_records"])
    summary["reason"] = "copied" if summary["migrated"] else "nothing_to_copy"
    return summary

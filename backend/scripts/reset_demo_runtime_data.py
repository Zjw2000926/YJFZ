"""Archive and reset local triage runtime data for a clean demo workspace."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import TRIAGE_RUNTIME_DATA_DIR


RUNTIME_FILES = [
    "ai_events.json",
    "assignment_attempts.json",
    "case_reviews.json",
    "cohorts.json",
    "learning_paths.json",
    "safety_audits.json",
    "tasks.json",
    "teacher_reviews.json",
    "voice_events.json",
]


def _assert_inside(child: Path, parent: Path) -> None:
    child.resolve().relative_to(parent.resolve())


def main() -> None:
    runtime_dir = Path(TRIAGE_RUNTIME_DATA_DIR).resolve()
    if not runtime_dir.exists():
        runtime_dir.mkdir(parents=True, exist_ok=True)

    archive_dir = runtime_dir / "archive" / f"runtime_cleanup_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    archive_dir.mkdir(parents=True, exist_ok=False)

    reset_files = []
    for name in RUNTIME_FILES:
        path = runtime_dir / name
        _assert_inside(path, runtime_dir)
        if path.exists():
            shutil.copy2(path, archive_dir / name)
        path.write_text(json.dumps([], ensure_ascii=False, indent=2), encoding="utf-8")
        reset_files.append(name)

    records_dir = runtime_dir / "records"
    archived_record_count = 0
    if records_dir.exists():
        _assert_inside(records_dir, runtime_dir)
        archive_records = archive_dir / "records"
        archive_records.mkdir(parents=True, exist_ok=True)
        for record_path in records_dir.glob("*.json"):
            _assert_inside(record_path, records_dir)
            shutil.copy2(record_path, archive_records / record_path.name)
            record_path.unlink()
            archived_record_count += 1
    else:
        records_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "runtime_dir": str(runtime_dir),
        "archive_dir": str(archive_dir),
        "reset_files": reset_files,
        "archived_record_count": archived_record_count,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

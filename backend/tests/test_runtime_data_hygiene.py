from pathlib import Path

from config import (
    BASE_DIR,
    DEFAULT_TRIAGE_RUNTIME_DATA_DIR,
    DEFAULT_TRIAGE_STATIC_DATA_DIR,
)
from services.runtime_data_migration import RUNTIME_LIST_FILES


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_default_runtime_data_directory_is_separate_from_static_case_library():
    assert Path(DEFAULT_TRIAGE_RUNTIME_DATA_DIR).resolve() == Path(BASE_DIR, "runtime_triage_data").resolve()
    assert Path(DEFAULT_TRIAGE_STATIC_DATA_DIR).resolve() == Path(BASE_DIR, "triage_data").resolve()
    assert Path(DEFAULT_TRIAGE_RUNTIME_DATA_DIR).resolve() != Path(DEFAULT_TRIAGE_STATIC_DATA_DIR).resolve()


def test_gitignore_excludes_runtime_data_and_legacy_mutable_files():
    ignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")

    required_patterns = {
        "backend/runtime_triage_data/",
        "backend/triage_data/archive/runtime_cleanup_*/",
        "backend/triage_data/records/",
        "backend/triage_data/records/*.json",
    }
    required_patterns.update(f"backend/triage_data/{name}" for name in RUNTIME_LIST_FILES)

    missing = sorted(pattern for pattern in required_patterns if pattern not in ignore_text)
    assert missing == []

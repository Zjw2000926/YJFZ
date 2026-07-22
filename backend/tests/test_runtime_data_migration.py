import json

from services.runtime_data_migration import migrate_legacy_runtime_data, runtime_dir_has_payload


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_migrate_legacy_runtime_data_copies_lists_and_records(tmp_path):
    legacy = tmp_path / "triage_data"
    runtime = tmp_path / "runtime_triage_data"
    _write_json(legacy / "tasks.json", [{"id": "task-1", "title": "old task"}])
    _write_json(legacy / "cohorts.json", [{"id": "cohort-1", "name": "old class"}])
    _write_json(legacy / "records" / "record-1.json", {"id": "record-1", "score": 88})

    summary = migrate_legacy_runtime_data(legacy, runtime)

    assert summary["migrated"] is True
    assert summary["reason"] == "copied"
    assert set(summary["copied_files"]) == {"tasks.json", "cohorts.json"}
    assert summary["copied_records"] == 1
    assert json.loads((runtime / "tasks.json").read_text(encoding="utf-8"))[0]["id"] == "task-1"
    assert json.loads((runtime / "records" / "record-1.json").read_text(encoding="utf-8"))["score"] == 88
    assert runtime_dir_has_payload(runtime) is True


def test_migration_does_not_overwrite_existing_runtime_data(tmp_path):
    legacy = tmp_path / "triage_data"
    runtime = tmp_path / "runtime_triage_data"
    _write_json(legacy / "tasks.json", [{"id": "legacy-task"}])
    _write_json(runtime / "tasks.json", [{"id": "current-task"}])

    summary = migrate_legacy_runtime_data(legacy, runtime)

    assert summary["migrated"] is False
    assert summary["reason"] == "runtime_not_empty"
    assert json.loads((runtime / "tasks.json").read_text(encoding="utf-8"))[0]["id"] == "current-task"


def test_migration_skips_when_runtime_dir_is_explicit(tmp_path):
    legacy = tmp_path / "triage_data"
    runtime = tmp_path / "custom_runtime"
    _write_json(legacy / "tasks.json", [{"id": "legacy-task"}])

    summary = migrate_legacy_runtime_data(legacy, runtime, explicit_runtime_dir=True)

    assert summary["migrated"] is False
    assert summary["reason"] == "explicit_runtime_dir"
    assert not runtime.exists()

def test_empty_legacy_runtime_data_is_not_copied(tmp_path):
    legacy = tmp_path / "triage_data"
    runtime = tmp_path / "runtime_triage_data"
    _write_json(legacy / "tasks.json", [])
    (legacy / "records").mkdir(parents=True)

    summary = migrate_legacy_runtime_data(legacy, runtime)

    assert summary["migrated"] is False
    assert summary["reason"] == "legacy_empty"
    assert not runtime.exists()

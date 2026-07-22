import json
import threading

import pytest

from services.runtime_json_store import (
    RuntimeDataCorruptionError,
    load_json,
    save_json,
)


def test_concurrent_list_additions_are_merged(tmp_path):
    path = tmp_path / "tasks.json"
    save_json(path, [], expected_type=list)
    barrier = threading.Barrier(12)
    errors = []

    def add_item(index):
        try:
            snapshot = load_json(path, default=[], expected_type=list)
            snapshot.append({"id": f"task-{index}", "title": f"任务 {index}"})
            barrier.wait(timeout=5)
            save_json(path, snapshot, expected_type=list)
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            errors.append(exc)

    threads = [threading.Thread(target=add_item, args=(index,)) for index in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert errors == []
    stored = load_json(path, default=[], expected_type=list)
    assert {item["id"] for item in stored} == {f"task-{index}" for index in range(12)}


def test_stale_record_snapshot_preserves_newer_timeline_and_new_message(tmp_path):
    path = tmp_path / "record.json"
    save_json(
        path,
        {
            "id": "record-1",
            "timeline_state": {"current_simulated_minute": 0, "state_id": "T0"},
            "messages": [],
        },
        expected_type=dict,
    )
    timeline_request = load_json(path, default={}, expected_type=dict)
    dialogue_request = load_json(path, default={}, expected_type=dict)

    timeline_request["timeline_state"] = {"current_simulated_minute": 15, "state_id": "T15"}
    save_json(path, timeline_request, expected_type=dict)

    dialogue_request["messages"].append({"role": "patient", "content": "现在更痛了。"})
    save_json(path, dialogue_request, expected_type=dict)

    stored = load_json(path, default={}, expected_type=dict)
    assert stored["timeline_state"] == {"current_simulated_minute": 15, "state_id": "T15"}
    assert stored["messages"] == [{"role": "patient", "content": "现在更痛了。"}]


def test_corrupted_runtime_file_is_not_silently_treated_as_empty(tmp_path):
    path = tmp_path / "cohorts.json"
    path.write_text('[{"id": "broken"}', encoding="utf-8")

    with pytest.raises(RuntimeDataCorruptionError, match="运行时数据文件损坏"):
        load_json(path, default=[], expected_type=list)

    assert path.read_text(encoding="utf-8") == '[{"id": "broken"}'


def test_atomic_save_keeps_previous_version_as_backup(tmp_path):
    path = tmp_path / "attempts.json"
    save_json(path, [{"attempt_id": "attempt-1"}], expected_type=list)
    current = load_json(path, default=[], expected_type=list)
    current.append({"attempt_id": "attempt-2"})
    save_json(path, current, expected_type=list)

    backup = path.with_name(f"{path.name}.bak")
    assert backup.exists()
    assert json.loads(backup.read_text(encoding="utf-8")) == [{"attempt_id": "attempt-1"}]

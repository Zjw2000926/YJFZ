"""Reliable JSON document storage for triage runtime data.

The case library is immutable JSON, but training records and teaching-management
documents are mutable runtime state.  This module protects those documents from
lost updates and partial writes while the project is still using file storage.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class RuntimeDataError(RuntimeError):
    """Base error for runtime document persistence."""


class RuntimeDataCorruptionError(RuntimeDataError):
    """Raised when a runtime JSON document cannot be decoded."""


class RuntimeDataLockTimeout(RuntimeDataError):
    """Raised when another process holds a runtime document lock too long."""


class JsonDictSnapshot(dict):
    """Dictionary carrying an in-memory base snapshot for three-way merge."""

    def __init__(self, value: dict[str, Any], *, base: dict[str, Any] | None = None):
        super().__init__(value)
        self._runtime_snapshot_base = _plain(value if base is None else base)


class JsonListSnapshot(list):
    """List carrying an in-memory base snapshot for three-way merge."""

    def __init__(self, value: list[Any], *, base: list[Any] | None = None):
        super().__init__(value)
        self._runtime_snapshot_base = _plain(value if base is None else base)


_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}
_MISSING = object()


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return copy.deepcopy(value)


def _snapshot(value: Any, base: Any | None = None) -> Any:
    if isinstance(value, dict):
        return JsonDictSnapshot(_plain(value), base=_plain(value if base is None else base))
    if isinstance(value, list):
        return JsonListSnapshot(_plain(value), base=_plain(value if base is None else base))
    return value


def _thread_lock(path: Path) -> threading.RLock:
    key = str(path.resolve()).lower()
    with _LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(key, threading.RLock())


@contextmanager
def _process_lock(path: Path, timeout_seconds: float = 10.0):
    """Take a process-wide and OS-level exclusive lock for one document."""

    lock_path = Path(f"{path}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    local_lock = _thread_lock(lock_path)
    with local_lock:
        handle = lock_path.open("a+b")
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            deadline = time.monotonic() + timeout_seconds
            while True:
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt

                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except (BlockingIOError, OSError):
                    if time.monotonic() >= deadline:
                        raise RuntimeDataLockTimeout(f"运行时数据文件加锁超时: {path}")
                    time.sleep(0.02)
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _read_plain(path: Path, default: Any) -> Any:
    if not path.exists():
        return _plain(default)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        backup = Path(f"{path}.bak")
        backup_note = "，存在可供人工恢复的 .bak 备份" if backup.exists() else ""
        raise RuntimeDataCorruptionError(
            f"运行时数据文件损坏，已停止覆盖该文件: {path}{backup_note}"
        ) from exc


def load_json(path: str | os.PathLike[str], *, default: Any, expected_type: type | None = None) -> Any:
    """Load a runtime document and remember its base for conflict-safe saving."""

    target = Path(path)
    value = _read_plain(target, default)
    if expected_type is not None and not isinstance(value, expected_type):
        raise RuntimeDataCorruptionError(
            f"运行时数据文件结构错误: {target}，期望 {expected_type.__name__}"
        )
    return _snapshot(value)


def _stable_item_key(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    for key in ("id", "attempt_id", "review_id", "assignment_id", "task_id"):
        value = item.get(key)
        if value not in (None, ""):
            return f"{key}:{value}"
    return None


def _fingerprint(value: Any) -> str:
    return json.dumps(_plain(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _merge_dict(base: dict[str, Any], current: dict[str, Any], proposed: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    keys = set(base) | set(current) | set(proposed)
    for key in keys:
        merged = _three_way_merge(
            base.get(key, _MISSING),
            current.get(key, _MISSING),
            proposed.get(key, _MISSING),
        )
        if merged is not _MISSING:
            result[key] = merged
    return result


def _merge_keyed_list(base: list[Any], current: list[Any], proposed: list[Any]) -> list[Any]:
    base_map = {_stable_item_key(item): item for item in base}
    current_map = {_stable_item_key(item): item for item in current}
    proposed_map = {_stable_item_key(item): item for item in proposed}

    order: list[str] = []
    for collection in (current, proposed):
        for item in collection:
            key = _stable_item_key(item)
            if key is not None and key not in order:
                order.append(key)

    result = []
    for key in order:
        merged = _three_way_merge(
            base_map.get(key, _MISSING),
            current_map.get(key, _MISSING),
            proposed_map.get(key, _MISSING),
        )
        if merged is not _MISSING:
            result.append(merged)
    return result


def _is_prefix(base: list[Any], value: list[Any]) -> bool:
    return len(value) >= len(base) and value[: len(base)] == base


def _append_unique(target: list[Any], values: list[Any]) -> list[Any]:
    seen = {_fingerprint(item) for item in target}
    for item in values:
        marker = _fingerprint(item)
        if marker not in seen:
            target.append(_plain(item))
            seen.add(marker)
    return target


def _merge_list(base: list[Any], current: list[Any], proposed: list[Any]) -> list[Any]:
    keyed = all(_stable_item_key(item) is not None for item in base + current + proposed)
    if keyed and (base or current or proposed):
        return _merge_keyed_list(base, current, proposed)

    if _is_prefix(base, current) and _is_prefix(base, proposed):
        result = _plain(base)
        _append_unique(result, current[len(base) :])
        _append_unique(result, proposed[len(base) :])
        return result

    # Respect explicit removals in the proposed value while retaining items
    # concurrently appended by another request.
    result = _plain(proposed)
    current_additions = [item for item in current if item not in base]
    return _append_unique(result, current_additions)


def _three_way_merge(base: Any, current: Any, proposed: Any) -> Any:
    if proposed is _MISSING:
        return current if base is _MISSING else _MISSING
    if current is _MISSING:
        if base is _MISSING:
            return _plain(proposed)
        return _MISSING if proposed == base else _plain(proposed)
    if base is _MISSING:
        if current == proposed:
            return _plain(current)
        if isinstance(current, dict) and isinstance(proposed, dict):
            return _merge_dict({}, current, proposed)
        if isinstance(current, list) and isinstance(proposed, list):
            return _merge_list([], current, proposed)
        return _plain(proposed)

    if proposed == base:
        return _plain(current)
    if current == base:
        return _plain(proposed)
    if isinstance(base, dict) and isinstance(current, dict) and isinstance(proposed, dict):
        return _merge_dict(base, current, proposed)
    if isinstance(base, list) and isinstance(current, list) and isinstance(proposed, list):
        return _merge_list(base, current, proposed)
    return _plain(proposed)


def _replace_with_retry(source: Path, destination: Path) -> None:
    last_error: PermissionError | None = None
    for attempt in range(8):
        try:
            os.replace(source, destination)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.03 * (attempt + 1))
    if last_error is not None:
        raise last_error


def _atomic_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(f"{path}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    backup_temp = Path(f"{path}.{os.getpid()}.{uuid.uuid4().hex}.bak.tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            shutil.copyfile(path, backup_temp)
            _replace_with_retry(backup_temp, Path(f"{path}.bak"))
        _replace_with_retry(temp, path)
    finally:
        for leftover in (temp, backup_temp):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass


def save_json(
    path: str | os.PathLike[str],
    value: Any,
    *,
    expected_type: type | None = None,
    lock_timeout_seconds: float = 10.0,
) -> Any:
    """Save a runtime document without losing changes from a newer snapshot."""

    target = Path(path)
    proposed = _plain(value)
    if expected_type is not None and not isinstance(proposed, expected_type):
        raise TypeError(f"{target} 期望保存 {expected_type.__name__}，实际为 {type(proposed).__name__}")
    base = getattr(value, "_runtime_snapshot_base", _MISSING)

    with _process_lock(target, timeout_seconds=lock_timeout_seconds):
        current = _read_plain(target, [] if isinstance(proposed, list) else {})
        merged = proposed if base is _MISSING else _three_way_merge(base, current, proposed)
        if expected_type is not None and not isinstance(merged, expected_type):
            raise RuntimeDataCorruptionError(f"运行时数据合并后结构错误: {target}")
        _atomic_write(target, merged)

    if isinstance(value, JsonDictSnapshot):
        value.clear()
        value.update(_plain(merged))
        value._runtime_snapshot_base = _plain(merged)
    elif isinstance(value, JsonListSnapshot):
        value[:] = _plain(merged)
        value._runtime_snapshot_base = _plain(merged)
    return _snapshot(merged)

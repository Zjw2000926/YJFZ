"""P2 并发写入测试: 验证训练记录不会损坏或丢失更新。"""
import json
import tempfile
import threading

from services.triage_repository import append_message


def test_concurrent_message_appends_do_not_lose_updates():
    """多个对话请求基于旧快照保存时，所有消息仍应被保留。"""
    import uuid
    # 使用临时目录隔离测试
    import services.triage_repository as repo
    old_records_dir = repo.RECORDS_DIR
    tmpdir = tempfile.mkdtemp()
    repo.RECORDS_DIR = tmpdir

    try:
        user_id = 9999
        record_id = str(uuid.uuid4())[:12]

        # 创建初始记录
        record = {
            "id": record_id, "user_id": user_id,
            "case_external_id": "TEST-CONCURRENT",
            "status": "in_progress", "messages": [],
            "total_score": None, "created_at": "2026-01-01T00:00:00",
            "updated_at": "2026-01-01T00:00:00",
        }
        repo._save_record(record)

        errors = []

        def concurrent_write(worker_id):
            try:
                for i in range(10):
                    append_message(record_id, "student", f"worker_{worker_id}_msg_{i}")
            except Exception as e:
                errors.append(f"worker_{worker_id}: {e}")

        threads = []
        for w in range(5):
            t = threading.Thread(target=concurrent_write, args=(w,))
            threads.append(t)
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        final = repo._load_record(record_id)
        assert final is not None, "record should exist after concurrent writes"
        assert len(final.get("messages", [])) == 50
        assert len({message["content"] for message in final["messages"]}) == 50
        assert isinstance(final, dict), "final record must be dict"

    finally:
        repo.RECORDS_DIR = old_records_dir
        # 清理临时目录
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_atomic_write_no_json_error():
    """原子写入不会产生半截文件"""
    import services.triage_repository as repo
    old_records_dir = repo.RECORDS_DIR
    tmpdir = tempfile.mkdtemp()
    repo.RECORDS_DIR = tmpdir

    try:
        record = {
            "id": "test-atomic",
            "user_id": 1,
            "case_external_id": "TEST",
            "messages": [{"role": "patient", "content": "hello"}],
            "status": "in_progress",
        }
        repo._save_record(record)
        # 读取不应崩溃
        loaded = repo._load_record("test-atomic")
        assert loaded is not None
        assert json.dumps(loaded)  # 确保可 JSON 序列化

    finally:
        repo.RECORDS_DIR = old_records_dir
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)

"""P0-01 路由顺序测试
验证 /training/records/all 在 /training/records/{record_id} 之前注册，
教师可访问全局记录，学生被拒绝，个人记录不受影响。
"""
import pytest
from fastapi.testclient import TestClient
from main import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def teacher_token(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert r.status_code == 200
    return r.json()["access_token"]


@pytest.fixture
def student_token(client):
    r = client.post("/api/auth/login", json={"username": "student1", "password": "123456"})
    assert r.status_code == 200
    return r.json()["access_token"]


@pytest.fixture
def reviewer_token(client):
    r = client.post("/api/auth/login", json={"username": "reviewer1", "password": "reviewer123"})
    assert r.status_code == 200
    return r.json()["access_token"]


def test_teacher_can_get_all_records(client, teacher_token):
    """P0-01: 教师可以获取全部训练记录"""
    r = client.get("/api/triage/training/records/all",
                   headers={"Authorization": f"Bearer {teacher_token}"})
    assert r.status_code == 200
    data = r.json()
    assert "items" in data
    assert "total" in data


def test_student_cannot_get_all_records(client, student_token):
    """P0-01: 学生不能获取全部训练记录"""
    r = client.get("/api/triage/training/records/all",
                   headers={"Authorization": f"Bearer {student_token}"})
    assert r.status_code == 403


def test_reviewer_can_access_case_reviews_but_not_teaching_management(client, reviewer_token):
    headers = {"Authorization": f"Bearer {reviewer_token}"}

    reviews = client.get("/api/triage/cases/reviews", headers=headers)
    assert reviews.status_code == 200

    for path in (
        "/api/triage/training/records/all",
        "/api/triage/cohorts",
        "/api/triage/tasks",
        "/api/triage/attempts",
    ):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, path

    batch = client.post("/api/triage/export/full-reports.html", json={"ids": ["not-owned"]}, headers=headers)
    assert batch.status_code == 403
    batch_get = client.get("/api/triage/export/records/pdf?ids=not-owned", headers=headers)
    assert batch_get.status_code == 403
    single = client.get("/api/triage/export/full-report/not-owned.html", headers=headers)
    assert single.status_code == 404


def test_student_can_get_own_records(client, student_token):
    """P0-01: 学生可以获取自己的训练记录列表"""
    r = client.get("/api/triage/training/records",
                   headers={"Authorization": f"Bearer {student_token}"})
    assert r.status_code == 200
    data = r.json()
    assert "items" in data


def test_management_roles_can_get_stats_overview(client):
    accounts = [
        {"username": "teacher1", "password": "teacher123"},
        {"username": "admin", "password": "admin123"},
        {"username": "reviewer1", "password": "reviewer123"},
    ]
    for account in accounts:
        login = client.post("/api/auth/login", json=account)
        assert login.status_code == 200
        token = login.json()["access_token"]
        response = client.get(
            "/api/triage/stats/overview",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        assert "total_records" in response.json()


def test_student_cannot_get_stats_overview(client, student_token):
    response = client.get(
        "/api/triage/stats/overview",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert response.status_code == 403


def test_student_cannot_access_management_case_versions_or_global_stats(client, student_token):
    headers = {"Authorization": f"Bearer {student_token}"}
    for path in (
        "/api/triage/cases/TRIAGE-002/versions",
        "/api/triage/stats/case-quality",
        "/api/triage/stats/rubric-items",
    ):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, path


def test_management_roles_can_access_case_versions_and_global_stats(client):
    for account in (
        {"username": "teacher1", "password": "teacher123"},
        {"username": "admin", "password": "admin123"},
        {"username": "reviewer1", "password": "reviewer123"},
    ):
        login = client.post("/api/auth/login", json=account)
        assert login.status_code == 200, account["username"]
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        for path in (
            "/api/triage/cases/TRIAGE-002/versions",
            "/api/triage/stats/case-quality",
            "/api/triage/stats/rubric-items",
        ):
            response = client.get(path, headers=headers)
            assert response.status_code == 200, f"{account['username']} {path}: {response.text}"


def test_student_cannot_access_extended_management_modules(client, student_token):
    headers = {"Authorization": f"Bearer {student_token}"}

    for path in (
        "/api/triage/scenarios",
        "/api/triage/scenarios/not-real",
        "/api/triage/research/dataset-schema",
        "/api/triage/safety/audits",
        "/api/triage/ai-events",
    ):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, path


def test_student_cannot_forge_ai_or_voice_events_for_owned_record(client, student_token):
    headers = {"Authorization": f"Bearer {student_token}"}
    started = client.post(
        "/api/triage/training/start",
        json={"case_external_id": "TRIAGE-001", "mode": "practice"},
        headers=headers,
    )
    assert started.status_code == 200, started.text
    record_id = started.json()["record_id"]

    ai_event = client.post(
        "/api/triage/ai-events",
        json={
            "record_id": record_id,
            "purpose": "forged audit",
            "model": "manual",
            "prompt_version": "student",
            "input_summary": "student controlled",
            "output": "student controlled",
        },
        headers=headers,
    )
    assert ai_event.status_code == 403

    voice_event = client.post(
        "/api/triage/voice-events",
        json={"record_id": record_id, "transcript": "student forged transcript"},
        headers=headers,
    )
    assert voice_event.status_code == 403


def test_management_roles_can_read_extended_audit_surfaces(client):
    for account in (
        {"username": "teacher1", "password": "teacher123"},
        {"username": "admin", "password": "admin123"},
        {"username": "reviewer1", "password": "reviewer123"},
    ):
        login = client.post("/api/auth/login", json=account)
        assert login.status_code == 200, account["username"]
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        for path in (
            "/api/triage/scenarios",
            "/api/triage/safety/audits",
            "/api/triage/ai-events",
        ):
            response = client.get(path, headers=headers)
            assert response.status_code == 200, f"{account['username']} {path}: {response.text}"


def test_record_detail_still_works(client, student_token):
    """P0-01: 路由修复后，/training/records/{record_id} 仍然正常工作（返回404表示路由匹配正确）"""
    r = client.get("/api/triage/training/records/nonexistent-id",
                   headers={"Authorization": f"Bearer {student_token}"})
    # 应返回 404（记录不存在）而非被 all 路由拦截
    assert r.status_code == 404

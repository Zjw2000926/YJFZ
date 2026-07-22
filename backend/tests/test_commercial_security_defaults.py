import pytest

from config import _bcrypt_rounds_from_env
from main import _build_yjfz_demo_user_seeds, _seed_yjfz_users, _should_seed_yjfz_users
from models import User


def test_demo_user_seed_is_disabled_by_default_in_production(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("YJFZ_SEED_DEMO_USERS", raising=False)

    assert _should_seed_yjfz_users() is False


def test_demo_user_seed_can_be_explicitly_enabled_for_demo(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("YJFZ_SEED_DEMO_USERS", "true")

    assert _should_seed_yjfz_users() is True


def test_demo_user_seed_remains_enabled_by_default_for_development(monkeypatch):
    monkeypatch.setenv("ENV", "development")
    monkeypatch.delenv("YJFZ_SEED_DEMO_USERS", raising=False)

    assert _should_seed_yjfz_users() is True


def test_explicit_demo_user_seed_requires_password_env(monkeypatch):
    monkeypatch.setenv("YJFZ_SEED_DEMO_USERS", "true")
    for name in (
        "YJFZ_DEMO_TEACHER_PASSWORD",
        "YJFZ_DEMO_REVIEWER_PASSWORD",
        "YJFZ_DEMO_ADMIN_PASSWORD",
        "YJFZ_DEMO_STUDENT_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(RuntimeError, match="缺少环境变量"):
        _build_yjfz_demo_user_seeds()


def test_demo_user_seed_reads_passwords_from_environment(monkeypatch):
    monkeypatch.setenv("YJFZ_DEMO_TEACHER_PASSWORD", "teacher-secret")
    monkeypatch.setenv("YJFZ_DEMO_REVIEWER_PASSWORD", "reviewer-secret")
    monkeypatch.setenv("YJFZ_DEMO_ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setenv("YJFZ_DEMO_STUDENT_PASSWORD", "student-secret")

    seeds = _build_yjfz_demo_user_seeds()

    assert ("teacher1", "teacher-secret", "teacher", "预检分诊教师", None) in seeds
    assert ("reviewer1", "reviewer-secret", "reviewer", "病例审核专家", None) in seeds
    assert ("admin", "admin-secret", "admin", "系统管理员", None) in seeds
    assert all(seed[1] != "admin123" for seed in seeds)


class _SessionWrapper:
    def __init__(self, session):
        self._session = session

    def __getattr__(self, name):
        return getattr(self._session, name)

    def close(self):
        pass


def _insert_demo_users(db_session):
    specs = [
        ("teacher1", "teacher", "预检分诊教师", None),
        ("reviewer1", "reviewer", "病例审核专家", None),
        ("admin", "admin", "系统管理员", None),
    ]
    specs.extend((f"student{i}", "student", f"新护士{i}", f"YJFZ{i:03d}") for i in range(1, 6))
    for username, role, display_name, student_id in specs:
        db_session.add(User(username=username, password_hash="already-seeded", role=role, display_name=display_name, student_id=student_id))
    db_session.commit()


def test_existing_demo_users_do_not_emit_missing_password_warning_by_default(monkeypatch, db_session, capsys):
    monkeypatch.delenv("YJFZ_SEED_DEMO_USERS", raising=False)
    for name in (
        "YJFZ_DEMO_TEACHER_PASSWORD",
        "YJFZ_DEMO_REVIEWER_PASSWORD",
        "YJFZ_DEMO_ADMIN_PASSWORD",
        "YJFZ_DEMO_STUDENT_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)
    _insert_demo_users(db_session)

    import database

    monkeypatch.setattr(database, "SessionLocal", lambda: _SessionWrapper(db_session))

    _seed_yjfz_users()

    captured = capsys.readouterr()
    assert "缺少环境变量" not in captured.out
    assert db_session.query(User).count() == 8


def test_explicit_demo_seed_still_requires_passwords_even_if_users_exist(monkeypatch, db_session):
    monkeypatch.setenv("YJFZ_SEED_DEMO_USERS", "true")
    for name in (
        "YJFZ_DEMO_TEACHER_PASSWORD",
        "YJFZ_DEMO_REVIEWER_PASSWORD",
        "YJFZ_DEMO_ADMIN_PASSWORD",
        "YJFZ_DEMO_STUDENT_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)
    _insert_demo_users(db_session)

    import database

    monkeypatch.setattr(database, "SessionLocal", lambda: _SessionWrapper(db_session))

    with pytest.raises(RuntimeError, match="缺少环境变量"):
        _seed_yjfz_users()


def test_bcrypt_rounds_can_be_lowered_for_tests_but_not_production():
    assert _bcrypt_rounds_from_env("test", "4") == 4
    assert _bcrypt_rounds_from_env("development", "bad-value") == 12
    with pytest.raises(RuntimeError):
        _bcrypt_rounds_from_env("production", "4")

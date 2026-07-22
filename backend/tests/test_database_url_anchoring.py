"""P0-2 回归: DATABASE_URL 相对 sqlite 路径必须锚定到 backend 目录。

历史问题: .env 中 sqlite:///./yjfz.db 随启动目录变化解析出不同数据库文件，
根目录与 backend/ 各出现一份 yjfz.db 且用户数据分叉。
"""
import os

from config import BASE_DIR, _anchor_data_dir, _anchor_sqlite_url, _env_data_dir, _should_override_env_file


def test_relative_sqlite_url_anchored_to_backend_dir():
    url = _anchor_sqlite_url("sqlite:///./yjfz.db")
    expected = "sqlite:///" + os.path.abspath(os.path.join(BASE_DIR, "./yjfz.db"))
    assert url == expected
    assert os.path.isabs(url[len("sqlite:///"):])


def test_bare_relative_name_anchored():
    url = _anchor_sqlite_url("sqlite:///data.db")
    assert url == "sqlite:///" + os.path.abspath(os.path.join(BASE_DIR, "data.db"))


def test_memory_url_untouched():
    assert _anchor_sqlite_url("sqlite:///:memory:") == "sqlite:///:memory:"


def test_absolute_path_untouched():
    abs_url = "sqlite:///" + os.path.abspath(os.path.join(BASE_DIR, "yjfz.db"))
    assert _anchor_sqlite_url(abs_url) == abs_url


def test_non_sqlite_url_untouched():
    pg = "postgresql://user:pass@localhost/yjfz"
    assert _anchor_sqlite_url(pg) == pg


def test_file_uri_untouched():
    uri = "sqlite:///file:shared?mode=memory&cache=shared"
    assert _anchor_sqlite_url(uri) == uri


def test_relative_data_dir_anchored_to_backend_dir():
    path = _anchor_data_dir("./runtime_triage_data")
    assert path == os.path.abspath(os.path.join(BASE_DIR, "./runtime_triage_data"))
    assert os.path.isabs(path)


def test_absolute_data_dir_untouched():
    abs_path = os.path.abspath(os.path.join(BASE_DIR, "custom_runtime"))
    assert _anchor_data_dir(abs_path) == abs_path


def test_env_file_override_is_opt_in(monkeypatch):
    monkeypatch.delenv("ENV_FILE_OVERRIDE", raising=False)
    assert _should_override_env_file() is False
    monkeypatch.setenv("ENV_FILE_OVERRIDE", "true")
    assert _should_override_env_file() is True


def test_empty_data_dir_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("TRIAGE_RUNTIME_DATA_DIR", "  ")
    default = os.path.join(BASE_DIR, "runtime_triage_data")
    assert _env_data_dir("TRIAGE_RUNTIME_DATA_DIR", default) == default

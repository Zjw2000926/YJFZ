from pathlib import Path


def test_start_bat_is_portable_and_windows_safe():
    start_script = Path(__file__).resolve().parents[2] / "start.bat"
    text = start_script.read_text(encoding="utf-8")

    assert "%~dp0" in text
    assert "D:\\" not in text
    assert ">/dev/null" not in text
    assert ">nul" in text
    assert "netstat -ano" in text
    assert "Backend port 8010 is already running. Skip." in text
    assert "Frontend port 3010 is already running. Skip." in text

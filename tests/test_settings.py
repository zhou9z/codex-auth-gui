"""设置持久化、路径与开机自启动命令测试。"""

from __future__ import annotations

import json
from pathlib import Path

from app.core.settings import (
    AppSettings,
    SettingsStore,
    app_data_dir,
    build_autostart_command,
    codex_home_dir,
    default_backup_dir,
)


def test_settings_normalization():
    settings = AppSettings(
        theme="neon",
        auto_refresh_interval=5,
        refresh_mode="weird",
        backup_dir="  ",
    ).normalized()
    assert settings.theme == "dark"
    assert settings.auto_refresh_interval == 60
    assert settings.refresh_mode == "api"
    assert settings.backup_dir == ""
    assert AppSettings(auto_refresh_interval=99999).normalized().auto_refresh_interval == 3600
    assert AppSettings(theme="light", refresh_mode="local").normalized().theme == "light"


def test_settings_store_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path, data_dir=tmp_path)
    assert store.load() == AppSettings()
    custom = AppSettings(
        theme="light",
        auto_refresh_enabled=False,
        auto_refresh_interval=900,
        refresh_mode="local",
        minimize_to_tray=False,
        autostart=True,
        notifications_enabled=True,
        auto_switch_enabled=True,
        backup_dir=str(tmp_path / "mybackups"),
    )
    store.save(custom)
    loaded = store.load()
    assert loaded == custom.normalized()
    assert store.load_error is None


def test_settings_store_corrupt_file_falls_back(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = SettingsStore(path, data_dir=tmp_path)
    loaded = store.load()
    assert loaded == AppSettings()
    assert store.load_error is not None


def test_settings_store_ignores_unknown_keys(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "light", "future_key": 1}), encoding="utf-8")
    loaded = SettingsStore(path, data_dir=tmp_path).load()
    assert loaded.theme == "light"


def test_effective_backup_dir(tmp_path):
    settings = AppSettings()
    assert settings.effective_backup_dir(tmp_path) == str(tmp_path / "backups")
    custom = AppSettings(backup_dir=str(tmp_path / "custom"))
    assert custom.effective_backup_dir(tmp_path) == str(tmp_path / "custom")


def test_app_data_dir_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AUTH_GUI_HOME", str(tmp_path / "home"))
    assert app_data_dir() == tmp_path / "home"
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codexhome"))
    assert codex_home_dir() == tmp_path / "codexhome"
    assert default_backup_dir(Path(str(tmp_path / "home"))) == str(tmp_path / "home" / "backups")


def test_build_autostart_command_frozen():
    cmd = build_autostart_command(frozen=True, executable=r"C:\Apps\CodexAuthGUI.exe")
    assert cmd == '"C:\\Apps\\CodexAuthGUI.exe" --minimized'


def test_build_autostart_command_source(tmp_path):
    pythonw = tmp_path / "pythonw.exe"
    pythonw.write_bytes(b"")
    cmd = build_autostart_command(
        frozen=False,
        executable=str(tmp_path / "python.exe"),
        entry_script=r"C:\Project\run.py",
    )
    assert str(pythonw) in cmd
    assert r'"C:\Project\run.py" --minimized' in cmd
    assert cmd.endswith("--minimized")

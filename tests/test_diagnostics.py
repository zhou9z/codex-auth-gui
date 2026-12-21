"""诊断信息导出测试。"""

from __future__ import annotations

import zipfile
from types import SimpleNamespace

from app import APP_NAME, __version__
from app.core.cli import CliInfo
from app.core.codex_client import CodexClientInfo
from app.core.diagnostics import build_diagnostics_text, export_diagnostics


def _fake_controller(tmp_path):
    data_dir = tmp_path / "appdata"
    logs_dir = data_dir / "logs"
    logs_dir.mkdir(parents=True)
    (logs_dir / "app.log").write_text("2026-12-20 [INFO] 启动完成\n", encoding="utf-8")
    (logs_dir / "app.log.1").write_text("2026-12-19 [INFO] 旧日志\n", encoding="utf-8")
    settings_path = data_dir / "settings.json"
    settings_path.write_text('{"theme": "dark"}', encoding="utf-8")
    state = SimpleNamespace(
        cli_info=CliInfo(available=True, version="0.4.1", executable=r"C:\npm\codex-auth.exe", source="test"),
        client_info=CodexClientInfo(found=False),
        accounts=SimpleNamespace(accounts=(object(), object())),
        status_text="就绪",
        last_refresh_error=None,
        refresh_warning=None,
        client_running=False,
    )
    return SimpleNamespace(
        data_dir=data_dir,
        settings_store=SimpleNamespace(path=settings_path),
        state=state,
    )


def test_build_diagnostics_text_contains_runtime_summary(tmp_path):
    controller = _fake_controller(tmp_path)
    text = build_diagnostics_text(controller)
    assert APP_NAME in text
    assert __version__ in text
    assert "codex-auth 版本：0.4.1" in text
    assert "账号数量：2" in text
    assert "当前状态：就绪" in text


def test_export_diagnostics_bundles_logs_and_settings(tmp_path):
    controller = _fake_controller(tmp_path)
    target = tmp_path / "out" / "diagnostics.zip"
    result = export_diagnostics(controller, target)
    assert result == target
    with zipfile.ZipFile(target) as archive:
        names = set(archive.namelist())
        assert {"diagnostics.txt", "logs/app.log", "logs/app.log.1", "settings.json"} <= names
        text = archive.read("diagnostics.txt").decode("utf-8")
        assert "codex-auth 路径" in text
        assert "账号凭证" not in text

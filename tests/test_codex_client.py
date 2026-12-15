"""Codex 客户端探测/匹配逻辑测试（不修改或启动真实客户端）。"""

from __future__ import annotations

from app.core.codex_client import (
    CodexClientController,
    CodexClientInfo,
    build_info_from_appx,
    matches_client_process,
    parse_appx_discovery,
)


def test_parse_appx_discovery():
    raw = '{"package_family":"OpenAI.Codex_2p2nqsd0c76g0","app_id":"App","install_location":"C:\\\\Program Files\\\\WindowsApps\\\\OpenAI.Codex_1"}'
    data = parse_appx_discovery(raw)
    assert data["package_family"] == "OpenAI.Codex_2p2nqsd0c76g0"
    assert parse_appx_discovery("\ufeff" + raw)["app_id"] == "App"
    assert parse_appx_discovery("noise " + raw + " tail")["package_family"].startswith("OpenAI.Codex")
    assert parse_appx_discovery("") is None
    assert parse_appx_discovery("not json") is None
    assert parse_appx_discovery('{"app_id":"App"}') is None


def test_build_info_from_appx():
    info = build_info_from_appx(
        {"package_family": "OpenAI.Codex_x", "app_id": "App", "install_location": r"C:\Program Files\WindowsApps\OpenAI.Codex_1"}
    )
    assert info.found is True
    assert info.source == "msix"
    assert info.launch_target == r"shell:AppsFolder\OpenAI.Codex_x!App"
    assert info.exe_path is not None and info.exe_path.endswith(r"app\ChatGPT.exe")
    assert "OpenAI Codex" in info.describe()

    default_app = build_info_from_appx({"package_family": "OpenAI.Codex_x"})
    assert default_app.app_id == "App"
    assert default_app.source == "msix"


def test_launch_target_fallbacks():
    nothing = CodexClientInfo()
    assert nothing.launch_target is None
    assert "未检测到" in nothing.describe()
    exe_only = CodexClientInfo(found=True, exe_path=r"C:\X\ChatGPT.exe", source="exe")
    assert exe_only.launch_target == r"C:\X\ChatGPT.exe"
    assert "ChatGPT / Codex" in exe_only.describe()


def test_matches_client_process():
    info = CodexClientInfo(
        found=True,
        package_family="OpenAI.Codex_x",
        app_id="App",
        install_location=r"C:\Program Files\WindowsApps\OpenAI.Codex_1",
        source="msix",
    )
    codex_exe = r"C:\Program Files\WindowsApps\OpenAI.Codex_1\app\ChatGPT.exe"
    assert matches_client_process("ChatGPT.exe", codex_exe, info) is True
    assert matches_client_process("chatgpt.exe", codex_exe, info) is True
    assert matches_client_process("ChatGPT.exe", r"C:\Users\me\ChatGPT\ChatGPT.exe", info) is False
    assert matches_client_process("Codex.exe", codex_exe, info) is False
    assert matches_client_process("ChatGPT.exe", None, info) is True
    assert matches_client_process("ChatGPT.exe", None, None) is False
    assert matches_client_process(None, codex_exe, info) is False


def test_controller_launch_without_client():
    info = CodexClientInfo()
    controller = CodexClientController(info)
    ok, message = controller.launch()
    assert ok is False
    assert "未检测到" in message


def test_controller_stop_when_not_running(monkeypatch):
    info = CodexClientInfo(found=True, package_family="OpenAI.Codex_x", app_id="App", source="msix")
    controller = CodexClientController(info)
    monkeypatch.setattr(controller, "processes", lambda: [])
    ok, message = controller.stop()
    assert ok is True
    assert "未在运行" in message

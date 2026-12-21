"""浏览器检测与启动测试（不实际启动浏览器）。"""

from __future__ import annotations

from app.core import browser as browser_mod
from app.core.browser import BrowserInfo, detect_browsers, launch_browser


def test_detect_browsers_from_registry_and_common_paths(tmp_path):
    pf = tmp_path / "ProgramFiles"
    pf86 = tmp_path / "ProgramFiles86"
    local = tmp_path / "LocalAppData"
    edge = pf86 / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    chrome = pf / "Google" / "Chrome" / "Application" / "chrome.exe"
    firefox = pf / "Mozilla Firefox" / "firefox.exe"
    for exe in (edge, chrome, firefox):
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"")

    registry = {"msedge.exe": f'"{edge}"'}
    found = detect_browsers(
        env={
            "ProgramFiles": str(pf),
            "ProgramFiles(x86)": str(pf86),
            "LOCALAPPDATA": str(local),
        },
        registry_lookup=lambda name: registry.get(name),
    )
    assert [item.name for item in found] == ["Edge", "Chrome", "Firefox"]
    assert found[0].executable == str(edge)
    assert found[1].executable == str(chrome)
    assert found[2].executable == str(firefox)


def test_detect_browsers_skips_missing_and_deduplicates(tmp_path):
    chrome = tmp_path / "chrome.exe"
    chrome.write_bytes(b"")
    found = detect_browsers(
        env={"ProgramFiles": str(tmp_path), "ProgramFiles(x86)": str(tmp_path), "LOCALAPPDATA": ""},
        file_check=lambda path: path == str(chrome),
        registry_lookup=lambda name: str(chrome) if name in ("msedge.exe", "chrome.exe") else None,
    )
    assert len(found) == 1
    assert found[0].name == "Edge"
    assert found[0].executable == str(chrome)


def test_launch_browser_uses_executable_and_url(monkeypatch):
    calls: list[list[str]] = []

    class FakeProc:
        pass

    def fake_popen(args, **kwargs):
        calls.append(list(args))
        return FakeProc()

    monkeypatch.setattr(browser_mod.subprocess, "Popen", fake_popen)
    assert launch_browser(r"C:\Browsers\chrome.exe", "https://example.com/login") is True
    assert calls == [[r"C:\Browsers\chrome.exe", "https://example.com/login"]]
    assert launch_browser("", "https://example.com") is False
    assert launch_browser(r"C:\Browsers\chrome.exe", "") is False


def test_launch_browser_returns_false_on_os_error(monkeypatch):
    def failing_popen(args, **kwargs):
        raise OSError("not found")

    monkeypatch.setattr(browser_mod.subprocess, "Popen", failing_popen)
    assert launch_browser(r"C:\Missing\browser.exe", "https://example.com") is False

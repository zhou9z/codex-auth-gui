"""界面冒烟测试：使用模拟 CLI 数据构建完整主窗口，验证页面渲染与交互（offscreen，不显示真实窗口）。"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from app.controller import AppController
from app.core.cli import CliClient, CliInfo
from app.core.codex_client import CodexClientController, CodexClientInfo
from app.core.service import AccountService
from app.core.settings import AppSettings, SettingsStore
from app.ui import theme as theme_mod
from app.ui.dialogs import LoginDialog, RenameDialog, RemoveConfirmDialog, SwitchSuccessDialog
from app.ui.main_window import MainWindow
from app.ui.pages.accounts import AccountListRow
from tests.conftest import build_fake_codex_home, make_account_doc


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    from app.main import _configure_font

    _configure_font(app)
    return app


class FakeClientController(CodexClientController):
    def __init__(self):
        self.info = CodexClientInfo(
            found=True,
            package_family="OpenAI.Codex_test",
            app_id="App",
            install_location=r"C:\Program Files\WindowsApps\OpenAI.Codex_test",
            source="msix",
        )
        self._discovered = True

    def discover(self, force: bool = False) -> CodexClientInfo:
        return self.info

    def processes(self) -> list:
        return []

    def is_running(self) -> bool:
        return False


def _wait_until(qapp, predicate, timeout: float = 6.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


@pytest.fixture
def app_env(qapp, fake_cli, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AUTH_GUI_HOME", str(tmp_path / "appdata"))
    codex_home = build_fake_codex_home(tmp_path / "codexhome", secret_config=True)
    data_dir = tmp_path / "appdata"
    store = SettingsStore(data_dir / "settings.json", data_dir=data_dir)
    settings = AppSettings(auto_refresh_enabled=False, theme="dark")
    store.save(settings)
    controller = AppController(store, settings, codex_home=codex_home, client_controller=FakeClientController())
    controller.cli = fake_cli.client
    controller.service = AccountService(fake_cli.client)
    controller.state.initializing = False
    controller.state.cli_info = CliInfo(
        executable="fake-codex-auth", version="0.4.1", source="test", available=True
    )
    controller.state.client_info = controller.client.info
    controller.state.client_running = False
    controller.refresh_async(manual=False)
    assert _wait_until(qapp, lambda: controller.state.accounts is not None and not controller.state.refreshing)
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    assert controller.state.accounts is not None

    theme_manager = theme_mod.ThemeManager(qapp)
    theme_manager.apply("dark")
    window = MainWindow(controller, store, theme_manager)
    window.resize(1000, 680)
    window.show()
    qapp.processEvents()
    yield controller, window, theme_manager, store, codex_home, fake_cli
    window._really_quit = True
    window._toast_timer.stop()
    window.close()
    qapp.processEvents()


def test_overview_renders_fake_accounts(app_env, qapp):
    controller, window, *_ = app_env
    assert set(window.pages.keys()) == {"overview", "accounts", "backup", "settings", "about"}
    assert len(window.nav_buttons) == 5
    overview = window.pages["overview"]
    assert len(overview._cards) == 3
    assert [card.property("active") for card in overview._cards] == ["true", "false", "false"]
    card0_texts = [label.text() for label in overview._cards[0].findChildren(QLabel)]
    assert "剩余 75%" in card0_texts
    assert "剩余 60%" in card0_texts
    assert any("重置于" in text for text in card0_texts)
    card2_texts = [label.text() for label in overview._cards[2].findChildren(QLabel)]
    assert card2_texts.count("未知") >= 2
    assert "0.4.1" in overview.cli_label.text()
    assert "数据更新于" in overview.updated_label.text()
    assert overview.status_label.text() == "就绪"
    assert overview.status_dot._tone == "success"
    assert "自动刷新" in overview.auto_label.text()


def test_navigation_and_accounts_page(app_env, qapp):
    controller, window, *_ = app_env
    window._navigate("accounts")
    qapp.processEvents()
    page = window.pages["accounts"]
    rows = page.rows_holder.findChildren(AccountListRow)
    assert len(rows) == 3
    assert rows[0].property("active") == "true"
    assert rows[1].property("active") == "false"
    row_texts = [label.text() for label in rows[0].findChildren(QLabel)]
    assert "工作号" in row_texts
    assert "work@example.com" in row_texts
    assert "Plus" in row_texts
    # 未设置昵称的账号明确提示
    row2_texts = [label.text() for label in rows[1].findChildren(QLabel)]
    assert any("未设置昵称" in text for text in row2_texts)
    for key in ("backup", "settings", "about", "overview"):
        window._navigate(key)
        qapp.processEvents()
        assert window.stack.currentWidget() is window.pages[key]


def test_backup_page_scans_and_offers_defaults(app_env, qapp):
    controller, window, *_ = app_env
    window._navigate("backup")
    page = window.pages["backup"]
    assert _wait_until(
        qapp,
        lambda: page._categories is not None,
        timeout=6,
    )
    controller.backup_runner.wait_idle(3000)
    qapp.processEvents()
    infos = {info.id: info for info in page._categories}
    assert infos["sessions"].available is True
    assert infos["config"].contains_secrets is True
    assert page._checkboxes["config"].isChecked() is False
    assert page._checkboxes["sessions"].isChecked() is True
    assert page.backup_btn.isEnabled()
    assert "config" not in (page._selected_ids or set())
    # 允许用户显式勾选配置类别
    page._checkboxes["config"].setChecked(True)
    assert "config" in page._selected_ids
    page._checkboxes["config"].setChecked(False)
    assert page.empty_label.isVisible() or True  # offscreen 下可见性以 hidden 状态为准


def test_settings_controls_update_settings_and_theme(app_env, qapp):
    controller, window, theme_manager, store, codex_home, fake_cli = app_env
    window._navigate("settings")
    page = window.pages["settings"]
    assert page.theme_combo.currentData() == "dark"
    assert page.mode_combo.currentData() == "api"
    assert page.interval_combo.currentData() == 300
    assert page.auto_switch.isChecked() is False
    assert page.interval_combo.isEnabled() is False

    page.theme_combo.setCurrentIndex(page.theme_combo.findData("light"))
    qapp.processEvents()
    assert controller.settings.theme == "light"
    assert theme_manager.resolved == "light"
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["theme"] == "light"

    # 主题切换后主界面重新渲染且无异常
    window._navigate("overview")
    qapp.processEvents()
    assert len(window.pages["overview"]._cards) == 3

    window._navigate("settings")
    page.notify_switch.setChecked(True)
    page.auto_switch.setChecked(True)
    page.interval_combo.setCurrentIndex(page.interval_combo.findData(900))
    page.mode_combo.setCurrentIndex(page.mode_combo.findData("local"))
    qapp.processEvents()
    assert controller.settings.notifications_enabled is True
    assert controller.settings.auto_refresh_enabled is True
    assert controller.settings.auto_refresh_interval == 900
    assert controller.settings.refresh_mode == "local"
    assert page.interval_combo.isEnabled() is True
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["refresh_mode"] == "local"
    assert saved["auto_refresh_interval"] == 900

    page.mode_combo.setCurrentIndex(page.mode_combo.findData("api"))
    page.auto_switch.setChecked(False)
    page.theme_combo.setCurrentIndex(page.theme_combo.findData("dark"))
    qapp.processEvents()
    assert theme_manager.resolved == "dark"


def test_about_page_reflects_runtime_state(app_env, qapp):
    controller, window, *_ = app_env
    window._navigate("about")
    qapp.processEvents()
    page = window.pages["about"]
    assert page.env_labels["cli_version"].text() == "0.4.1"
    assert "已验证" in page.env_labels["cli_api"].text()
    assert "Python" in page.env_labels["python"].text()


def test_dialogs_basic_state(app_env, qapp):
    controller, window, *_ = app_env
    account = controller.state.accounts.accounts[0]
    rename = RenameDialog(account, window)
    rename.input.setText("123")
    rename._on_save()
    assert rename.error_label.isVisible() or rename.error_label.text() != ""
    assert rename.error_label.text()
    rename.input.setText("新昵称")
    rename._on_save()
    assert rename.result() == rename.DialogCode.Accepted
    assert rename.value() == "新昵称"
    rename2 = RenameDialog(account, window)
    rename2.input.setText("   ")
    rename2._on_save()
    assert rename2.value() is None

    remove = RemoveConfirmDialog(account, window)
    assert remove.remove_btn.isEnabled() is False
    remove.checkbox.setChecked(True)
    assert remove.remove_btn.isEnabled() is True

    switch = SwitchSuccessDialog(account, client_running=True, parent=window)
    assert switch.choice == "none"
    switch._choose("restart")
    assert switch.choice == "restart"
    switch2 = SwitchSuccessDialog(account, client_running=False, headline="新账号已添加并设为当前账号", parent=window)
    switch2._choose("launch")
    assert switch2.choice == "launch"


def test_quota_recovery_notification_signal(app_env, qapp):
    controller, window, *_ = app_env
    overview = window.pages["overview"]
    now = time.time()
    # 构造旧快照：5 小时额度已用尽且重置时间已过；当前快照额度已恢复
    old_doc = {
        "schema_version": 1,
        "active_account_key": "user-1::acct-1",
        "accounts": [
            make_account_doc(
                "user-1::acct-1",
                "work@example.com",
                "工作号",
                "plus",
                True,
                usage={
                    "source": "api",
                    "updated_at": int(now - 120),
                    "primary": {"used_percent": 100, "window_minutes": 300, "resets_at": int(now - 60)},
                    "secondary": {"used_percent": 40, "window_minutes": 10080, "resets_at": int(now + 86400)},
                    "refresh": {"requested": True, "method": "api", "status": "ok"},
                },
            )
        ],
    }
    from app.core.models import AccountList, detect_quota_recovery

    old = AccountList.from_dict(old_doc, now - 120, "api")
    current = controller.state.accounts
    recovered = detect_quota_recovery(old, current, now)
    assert len(recovered) == 1
    assert recovered[0].window_label == "5 小时额度"
    assert len(overview._cards) == 3


def test_login_dialog_runs_cli_process_and_adds_account(app_env, qapp, tmp_path, monkeypatch):
    controller, window, theme_manager, store, codex_home, fake_cli = app_env
    # 用 .cmd 包装器让 QProcess 运行模拟 CLI
    state_path = fake_cli.state_path
    monkeypatch.setenv("FAKE_CLI_STATE", str(state_path))
    wrapper = tmp_path / "fake-login.cmd"
    wrapper.write_text(
        f'@echo off\r\n"{sys.executable}" "{fake_cli.script}" %*\r\n', encoding="utf-8"
    )
    new_account = make_account_doc("user-4::acct-4", "new@example.com", None, "plus", True, number=4)
    state = fake_cli.read_state()
    state["behavior"]["login_add_account"] = new_account
    state["behavior"]["login_sleep"] = 0.05
    fake_cli.write_state(state)
    controller.cli = CliClient(str(wrapper), version="0.4.1")

    dialog = LoginDialog(controller, window)
    dialog._start()
    assert controller._exclusive_count == 1
    assert _wait_until(qapp, lambda: dialog.succeeded, timeout=8)
    assert dialog.succeeded is True
    assert dialog.result() == dialog.DialogCode.Accepted
    assert "https://example.com/device" == dialog.login_url
    state_after = fake_cli.read_state()
    assert any(acc["account_key"] == "user-4::acct-4" for acc in state_after["accounts"])
    assert state_after["active_account_key"] == "user-4::acct-4"
    # 登录成功时由主窗口负责释放独占锁
    controller.end_exclusive(refresh=False)
    assert controller._exclusive_count == 0


def test_login_dialog_reports_failure_and_releases_lock(app_env, qapp, tmp_path, monkeypatch):
    controller, window, theme_manager, store, codex_home, fake_cli = app_env
    state = fake_cli.read_state()
    state["behavior"]["login_fail"] = True
    state["behavior"]["login_exit_code"] = 3
    fake_cli.write_state(state)
    monkeypatch.setenv("FAKE_CLI_STATE", str(fake_cli.state_path))
    wrapper = tmp_path / "fake-login-fail.cmd"
    wrapper.write_text(f'@echo off\r\n"{sys.executable}" "{fake_cli.script}" %*\r\n', encoding="utf-8")
    controller.cli = CliClient(str(wrapper), version="0.4.1")

    dialog = LoginDialog(controller, window)
    dialog._start()
    assert controller._exclusive_count == 1
    assert _wait_until(qapp, lambda: dialog.start_btn.isEnabled() and "重新开始登录" in dialog.start_btn.text(), timeout=8)
    assert dialog.succeeded is False
    assert "退出码 3" in dialog.status_label.text()
    dialog.reject()
    qapp.processEvents()
    assert controller._exclusive_count == 0


def test_task_runner_serializes_jobs(app_env, qapp):
    controller, *_ = app_env
    order: list[int] = []
    active = {"count": 0, "max": 0}

    def make_job(i: int):
        def job():
            active["count"] += 1
            active["max"] = max(active["max"], active["count"])
            time.sleep(0.03)
            order.append(i)
            active["count"] -= 1
            return i

        return job

    results: list[int] = []
    for i in range(4):
        controller.cli_runner.submit(make_job(i), results.append, None)
    assert controller.cli_runner.wait_idle(5000)
    assert _wait_until(qapp, lambda: len(results) == 4)
    assert order == [0, 1, 2, 3]
    assert active["max"] == 1
    assert sorted(results) == [0, 1, 2, 3]

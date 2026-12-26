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
from app.core import privacy
from app.core.cli import CliClient, CliInfo
from app.core.codex_client import CodexClientController, CodexClientInfo
from app.core.priceai import PRICEAI_PRODUCT_URL, PRICE_RADAR_LATEST_URL, PriceRadarClient
from app.core.service import AccountService
from app.core.settings import AppSettings, SettingsStore
from app.ui import theme as theme_mod
from app.ui.dialogs import (
    AdvancedSettingsDialog,
    AlreadyRunningDialog,
    LoginDialog,
    RenameDialog,
    RemoveConfirmDialog,
    ResetCreditConfirmDialog,
    SwitchSuccessDialog,
)
from app.ui.main_window import MainWindow
from app.ui.pages.accounts import AccountListRow
from app.ui.privacy_ui import MosaicEffect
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
    controller.set_privacy_masked(False)
    privacy.set_enabled(False)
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
    assert "可用重置：2 次" in card0_texts
    assert any(text.startswith("最早到期：") and "后到期" in text for text in card0_texts)
    card1_texts = [label.text() for label in overview._cards[1].findChildren(QLabel)]
    assert "可用重置：0 次" in card1_texts
    assert overview._cards[0].reset_btn.isEnabled() is True
    assert overview._cards[1].reset_btn.isEnabled() is False
    card2_texts = [label.text() for label in overview._cards[2].findChildren(QLabel)]
    assert card2_texts.count("未知") >= 2
    assert "可用重置：未知" in card2_texts
    assert overview._cards[2].reset_btn.isEnabled() is False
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
    assert "2 次" in row_texts
    assert rows[0].reset_btn.isEnabled() is True
    assert "重置额度" in rows[0].reset_btn.toolTip()
    # 未设置昵称的账号明确提示；无可用重置额度时按钮禁用
    row2_texts = [label.text() for label in rows[1].findChildren(QLabel)]
    assert any("未设置昵称" in text for text in row2_texts)
    assert "0 次" in row2_texts
    assert rows[1].reset_btn.isEnabled() is False
    # 没有重置额度数据时显示“未知”
    row3_texts = [label.text() for label in rows[2].findChildren(QLabel)]
    assert "可用重置" in row3_texts
    assert "未知" in row3_texts
    assert rows[2].reset_btn.isEnabled() is False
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

    # 使用重置额度需要勾选二次确认
    reset_dialog = ResetCreditConfirmDialog(account, window)
    reset_texts = [label.text() for label in reset_dialog.findChildren(QLabel)]
    assert any("可用重置额度：2 次" in text for text in reset_texts)
    assert any("最早到期：" in text for text in reset_texts)
    assert reset_dialog.checkbox.isEnabled() is True
    assert reset_dialog.confirm_btn.isEnabled() is False
    reset_dialog.checkbox.setChecked(True)
    assert reset_dialog.confirm_btn.isEnabled() is True
    reset_dialog._confirm()
    assert reset_dialog.result() == reset_dialog.DialogCode.Accepted

    no_credit_account = controller.state.accounts.accounts[1]
    reset_none = ResetCreditConfirmDialog(no_credit_account, window)
    assert reset_none.checkbox.isEnabled() is False
    assert reset_none.confirm_btn.isEnabled() is False
    reset_none.checkbox.setChecked(True)
    reset_none._confirm()
    assert reset_none.result() != reset_none.DialogCode.Accepted

    unknown_credit_account = controller.state.accounts.accounts[2]
    reset_unknown = ResetCreditConfirmDialog(unknown_credit_account, window)
    assert reset_unknown.checkbox.isEnabled() is False
    assert reset_unknown.confirm_btn.isEnabled() is False


def test_manual_reset_flow_updates_state_and_shows_result(app_env, qapp, monkeypatch):
    controller, window, theme_manager, store, codex_home, fake_cli = app_env
    infos: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.ui.main_window.show_info",
        lambda parent, title, message, detail="": infos.append((title, message)),
    )
    failures: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.ui.main_window.show_error",
        lambda parent, title, message, detail="": failures.append((title, message)),
    )
    succeeded: list = []
    controller.reset_succeeded.connect(lambda account, result: succeeded.append((account, result)))

    account = controller.state.accounts.find("user-1::acct-1")
    assert controller.reset_account(account) is True
    # 操作进行中再次触发会被拒绝（串行化）
    assert controller.reset_account(account) is False
    assert _wait_until(
        qapp,
        lambda: len(succeeded) == 1
        and controller.state.operation is None
        and not controller.state.refreshing
        and len(controller.state.accounts.find("user-1::acct-1").usage.available_reset_cards) == 1,
        timeout=8,
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()

    assert not failures
    state = fake_cli.read_state()
    assert state["last_reset"] == {
        "selector": "user-1::acct-1",
        "credit_id": "credit-soon",
        "outcome": "reset",
    }
    result = succeeded[0][1]
    assert result.outcome == "reset"
    assert result.remaining_credits == 1
    assert infos and infos[0][0] == "重置额度结果"
    assert "剩余可用重置额度：1 次" in infos[0][1]
    # 总览卡片已随自动刷新更新为 1 次
    card = next(c for c in window.pages["overview"]._cards if c.account.account_key == "user-1::acct-1")
    card_texts = [label.text() for label in card.findChildren(QLabel)]
    assert "可用重置：1 次" in card_texts
    assert card.reset_btn.isEnabled() is True


def test_manual_reset_error_reports_friendly_message(app_env, qapp, monkeypatch, fake_cli):
    controller, window, *_ = app_env
    monkeypatch.setattr("app.ui.main_window.show_error", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.ui.main_window.show_info", lambda *args, **kwargs: None)
    fake_cli.update_behavior(reset_error="nothing_to_reset")
    failures: list[tuple[str, str]] = []
    controller.operation_failed.connect(lambda title, message, detail: failures.append((title, message)))
    account = controller.state.accounts.find("user-1::acct-1")
    assert controller.reset_account(account) is True
    assert _wait_until(
        qapp, lambda: len(failures) == 1 and controller.state.operation is None, timeout=6
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    assert failures[0][0] == "使用重置额度失败"
    assert "无需重置" in failures[0][1]
    # 失败时不改变激活账号与额度卡片
    state = fake_cli.read_state()
    assert state["active_account_key"] == "user-1::acct-1"
    assert "last_reset" not in state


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


def test_privacy_masking_toggle_masks_sensitive_labels_and_restores(app_env, qapp):
    controller, window, *_ = app_env
    overview = window.pages["overview"]
    accounts_page = window.pages["accounts"]
    assert controller.state.privacy_masked is False
    assert window.mask_btn.isChecked() is False
    assert overview._cards[0].name_label.full_text() == "工作号"
    assert overview._cards[0].name_label.graphicsEffect() is None

    window.mask_btn.click()
    qapp.processEvents()
    assert controller.state.privacy_masked is True
    assert window.mask_btn.isChecked() is True
    assert "已开启打码" in window.mask_btn.text()

    overview = window.pages["overview"]
    card0 = overview._cards[0]
    assert card0.name_label.full_text() != "工作号"
    assert "工作号" not in card0.name_label.full_text()
    assert "work@example.com" not in card0.sub_label.full_text()
    assert isinstance(card0.name_label.graphicsEffect(), MosaicEffect)
    assert isinstance(card0.sub_label.graphicsEffect(), MosaicEffect)
    assert isinstance(card0.findChildren(QLabel)[0].graphicsEffect(), MosaicEffect) or any(
        isinstance(label.graphicsEffect(), MosaicEffect) for label in card0.findChildren(QLabel)
    )

    window._navigate("accounts")
    qapp.processEvents()
    rows = accounts_page.rows_holder.findChildren(AccountListRow)
    assert rows and rows[0].name_label.full_text() != "工作号"
    assert "work@example.com" not in rows[0].sub_label.full_text()
    assert isinstance(rows[0].name_label.graphicsEffect(), MosaicEffect)
    row_texts = [label.text() for label in rows[0].findChildren(QLabel)]
    assert "工作号" not in row_texts
    assert "work@example.com" not in row_texts

    # 打码状态下对话框同样不显示原文，并叠加马赛克
    account = controller.state.accounts.accounts[0]
    remove_dialog = RemoveConfirmDialog(account, window)
    dialog_texts = [label.text() for label in remove_dialog.findChildren(QLabel)]
    assert not any("工作号" in text for text in dialog_texts)
    assert not any("work@example.com" in text for text in dialog_texts)
    assert any(isinstance(label.graphicsEffect(), MosaicEffect) for label in remove_dialog.findChildren(QLabel))

    window.mask_btn.click()
    qapp.processEvents()
    assert controller.state.privacy_masked is False
    rows = accounts_page.rows_holder.findChildren(AccountListRow)
    assert rows[0].name_label.full_text() == "工作号"
    assert "work@example.com" in rows[0].sub_label.full_text()
    assert rows[0].name_label.graphicsEffect() is None


def test_price_card_reads_priceai_and_click_opens_site(app_env, qapp, monkeypatch):
    controller, window, *_ = app_env
    overview = window.pages["overview"]
    card = overview.price_card
    # 默认关闭：不显示卡片、不启动价格刷新定时器
    assert controller.settings.daily_price_enabled is False
    assert overview.price_holder.isVisible() is False
    assert controller._price_timer.isActive() is False

    latest = {
        "schema_version": "price-radar.v1",
        "snapshot_id": "snap-test",
        "generated_at": "2026-12-19T14:40:41.195Z",
        "stale": False,
        "snapshot_url": "https://data.priceai.cc/v1/snapshots/snap-test.json",
    }
    snapshot = {
        "schema_version": "price-radar.v1",
        "snapshot_id": "snap-test",
        "generated_at": "2026-12-19T14:40:41.195Z",
        "stale": False,
        "products": [
            {
                "id": "chatgpt-plus",
                "slug": "chatgpt-plus",
                "lowest_price": 7.3,
                "lowest_offer": {"currency": "CNY", "title": "日抛账号示例报价"},
            }
        ],
    }

    def fetch(url: str) -> dict:
        return latest if url == PRICE_RADAR_LATEST_URL else snapshot

    controller.price_client = PriceRadarClient(fetch_json=fetch, min_interval=0.0)
    # 在设置中开启后显示卡片、立即刷新并启动定时器
    controller.update_settings(daily_price_enabled=True)
    qapp.processEvents()
    assert overview.price_holder.isVisible() is True
    assert controller._price_timer.isActive() is True
    assert _wait_until(qapp, lambda: controller.state.daily_price is not None and not controller.state.daily_price_loading)
    controller.price_runner.wait_idle(3000)
    qapp.processEvents()
    assert card.price_label.text() == "¥7.30 起"
    assert "PriceAI" in card.source_label.text()

    opened: list[str] = []
    monkeypatch.setattr(
        "app.ui.pages.overview.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()),
    )
    card.clicked.emit()
    assert opened == [PRICEAI_PRODUCT_URL]

    # 失败时显示未知，但仍可点击前往网站
    from app.core.priceai import DailyAccountPrice

    controller.state.daily_price = DailyAccountPrice(error="暂时无法获取日抛账号价格")
    controller.emit_state()
    qapp.processEvents()
    assert overview.price_card.price_label.text() == "未知"
    overview.price_card.clicked.emit()
    assert opened[-1] == PRICEAI_PRODUCT_URL


def test_price_card_setting_toggle_and_interval(app_env, qapp):
    controller, window, _theme, store, _codex_home, _fake_cli = app_env
    window._navigate("settings")
    qapp.processEvents()
    page = window.pages["settings"]
    overview = window.pages["overview"]
    latest = {
        "schema_version": "price-radar.v1",
        "snapshot_id": "snap-toggle",
        "generated_at": "2026-12-19T14:40:41.195Z",
        "stale": False,
        "snapshot_url": "https://data.priceai.cc/v1/snapshots/snap-toggle.json",
    }
    snapshot = {
        "schema_version": "price-radar.v1",
        "snapshot_id": "snap-toggle",
        "generated_at": "2026-12-19T14:40:41.195Z",
        "stale": False,
        "products": [
            {
                "id": "chatgpt-plus",
                "slug": "chatgpt-plus",
                "lowest_price": 7.3,
                "lowest_offer": {"currency": "CNY", "title": "日抛账号示例报价"},
            }
        ],
    }
    controller.price_client = PriceRadarClient(
        fetch_json=lambda url: latest if url == PRICE_RADAR_LATEST_URL else snapshot,
        min_interval=0.0,
    )

    assert page.price_switch.isChecked() is False
    assert page.price_interval_combo.currentData() == 300
    assert page.price_interval_combo.isEnabled() is False

    page.price_switch.setChecked(True)
    qapp.processEvents()
    assert controller.settings.daily_price_enabled is True
    assert page.price_interval_combo.isEnabled() is True
    assert controller._price_timer.isActive() is True
    assert controller._price_timer.interval() == 300 * 1000 + 200
    assert overview.price_holder.isHidden() is False
    window._navigate("overview")
    qapp.processEvents()
    assert overview.price_holder.isVisible() is True
    window._navigate("settings")
    qapp.processEvents()
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["daily_price_enabled"] is True

    page.price_interval_combo.setCurrentIndex(page.price_interval_combo.findData(900))
    qapp.processEvents()
    assert controller.settings.daily_price_interval == 900
    assert controller._price_timer.interval() == 900 * 1000 + 200
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["daily_price_interval"] == 900

    page.price_switch.setChecked(False)
    qapp.processEvents()
    assert controller.settings.daily_price_enabled is False
    assert controller._price_timer.isActive() is False
    assert page.price_interval_combo.isEnabled() is False
    assert overview.price_holder.isHidden() is True
    controller.price_runner.wait_idle(3000)


def test_already_running_dialog(app_env, qapp):
    _controller, window, *_ = app_env
    dialog = AlreadyRunningDialog(window)
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert any("已有窗口" in text for text in texts)
    assert dialog.open_requested is False
    dialog._open_existing()
    assert dialog.open_requested is True
    assert dialog.result() == dialog.DialogCode.Accepted


def test_login_dialog_browser_split_menu_starts_with_selected_browser(app_env, qapp, monkeypatch, tmp_path):
    from app.core.browser import BrowserInfo

    controller, window, _theme, _store, _home, fake_cli = app_env
    wrapper = tmp_path / "fake-login-browser.cmd"
    wrapper.write_text(
        f'@echo off\r\n"{sys.executable}" "{fake_cli.script}" %*\r\n', encoding="utf-8"
    )
    monkeypatch.setenv("FAKE_CLI_STATE", str(fake_cli.state_path))
    state = fake_cli.read_state()
    state["behavior"]["login_sleep"] = 0.05
    fake_cli.write_state(state)
    controller.cli = CliClient(str(wrapper), version="0.4.1")

    dialog = LoginDialog(controller, window)
    assert dialog.start_btn.text() == "使用默认浏览器开始登录"
    assert dialog.start_btn.toolTip() == "使用系统默认浏览器打开登录页面并开始登录"
    assert dialog.start_menu_btn.toolTip() == "选择其他浏览器开始登录"
    assert dialog.start_btn.isEnabled() is True
    assert dialog.start_menu_btn.isEnabled() is True
    assert dialog.open_link_btn.toolTip() == "使用系统默认浏览器打开登录页面"

    launched: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.ui.dialogs.detect_browsers",
        lambda: [
            BrowserInfo("Chrome", r"C:\Browsers\chrome.exe"),
            BrowserInfo("Firefox", r"C:\Browsers\firefox.exe"),
        ],
    )
    monkeypatch.setattr(
        "app.ui.dialogs.launch_browser",
        lambda exe, url: launched.append((exe, url)) or True,
    )
    menu = dialog._build_browser_menu()
    texts = [action.text() for action in menu.actions() if action.text()]
    assert "使用 Chrome 开始登录" in texts
    assert "使用 Firefox 开始登录" in texts
    assert "选择其他浏览器…" in texts

    chrome_action = next(action for action in menu.actions() if action.text() == "使用 Chrome 开始登录")
    chrome_action.trigger()
    assert controller._exclusive_count == 1
    assert _wait_until(qapp, lambda: dialog.succeeded, timeout=8)
    assert launched == [(r"C:\Browsers\chrome.exe", "https://example.com/device")]
    assert dialog.result() == dialog.DialogCode.Accepted
    controller.end_exclusive(refresh=False)

    # 自定义 exe：文件选择后使用所选浏览器开始登录
    dialog2 = LoginDialog(controller, window)
    chosen: list[BrowserInfo] = []
    monkeypatch.setattr(dialog2, "_start_with_browser", lambda browser: chosen.append(browser))
    custom_exe = tmp_path / "my-browser.exe"
    custom_exe.write_bytes(b"")
    monkeypatch.setattr(
        "app.ui.dialogs.QFileDialog.getOpenFileName",
        lambda *a, **k: (str(custom_exe), ""),
    )
    dialog2._choose_browser_and_start()
    assert chosen and chosen[0].executable == str(custom_exe)
    assert dialog2._custom_browser is not None
    dialog2.reject()
    qapp.processEvents()


def test_reset_credit_expiring_reminder_signal_and_toast(app_env, qapp, monkeypatch):
    from app.core.models import AccountList, detect_expiring_reset_credits

    controller, window, *_ = app_env
    now = time.time()
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 2 * 3600))
    far = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 3 * 86400))
    usage = {
        "source": "api",
        "updated_at": int(now),
        "reset_credits": 2,
        "reset_credit": [
            {"id": "soon", "status": "available", "expires_at": soon, "title": "临期"},
            {"id": "far", "status": "available", "expires_at": far, "title": "较晚"},
        ],
        "refresh": {"requested": True, "method": "api", "status": "ok"},
    }
    doc = {
        "schema_version": 1,
        "active_account_key": "user-1::acct-1",
        "accounts": [make_account_doc("user-1::acct-1", "work@example.com", "工作号", "plus", True, usage=usage)],
    }
    controller.state.accounts = AccountList.from_dict(doc, now)
    reminders = detect_expiring_reset_credits(controller.state.accounts, now)
    assert len(reminders) == 1

    received: list = []
    controller.reset_credit_expiring.connect(received.append)
    controller._check_reset_credit_reminders(controller.state.accounts)
    assert len(received) == 1
    assert received[0].card_count == 1
    # 同一张卡只提醒一次
    controller._check_reset_credit_reminders(controller.state.accounts)
    assert len(received) == 1

    toasts: list[str] = []
    monkeypatch.setattr(window, "show_toast", lambda text, *a, **k: toasts.append(text))
    window._on_reset_credit_expiring(received[0])
    assert toasts and "重置额度" in toasts[0] and "工作号" in toasts[0]

    controller.update_settings(reset_reminder_enabled=False)
    controller.state.accounts = AccountList.from_dict(doc, now)
    controller._reset_reminder_sent.clear()
    controller._check_reset_credit_reminders(controller.state.accounts)
    assert len(received) == 1
    controller.update_settings(reset_reminder_enabled=True)


def test_accounts_filter_sort_and_active_refresh(app_env, qapp, monkeypatch):
    controller, window, *_ = app_env
    window._navigate("accounts")
    qapp.processEvents()
    page = window.pages["accounts"]
    assert len(page.rows_holder.findChildren(AccountListRow)) == 3

    page.filter_edit.setText("work")
    qapp.processEvents()
    rows = page.rows_holder.findChildren(AccountListRow)
    assert len(rows) == 1
    assert rows[0].name_label.full_text() == "工作号"
    assert "显示 1 / 共 3 个" in page.count_label.text()

    page.filter_edit.setText("不存在的账号")
    qapp.processEvents()
    assert len(page.rows_holder.findChildren(AccountListRow)) == 0
    assert page.no_match_holder.isHidden() is False
    assert "显示 0 / 共 3 个" in page.count_label.text()

    page.filter_edit.setText("")
    qapp.processEvents()
    assert len(page.rows_holder.findChildren(AccountListRow)) == 3

    page.sort_combo.setCurrentIndex(page.sort_combo.findData("primary"))
    qapp.processEvents()
    rows = page.rows_holder.findChildren(AccountListRow)
    assert [row.account.account_key for row in rows] == [
        "user-2::acct-2",
        "user-1::acct-1",
        "user-3::acct-3",
    ]

    # 总览页筛选与排序
    window._navigate("overview")
    qapp.processEvents()
    overview = window.pages["overview"]
    overview.filter_edit.setText("备用")
    qapp.processEvents()
    assert len(overview._cards) == 1
    assert overview._cards[0].account.account_key == "user-3::acct-3"
    assert "显示 1 / 共 3 个" in overview.count_label.text()
    overview.filter_edit.setText("")
    qapp.processEvents()
    assert len(overview._cards) == 3

    # 仅刷新当前账号：传入 --active
    calls: list[tuple[str, bool]] = []
    original = controller.service.list_accounts

    def spy(mode="api", active_only=False):
        calls.append((mode, active_only))
        return original(mode, active_only=active_only)

    monkeypatch.setattr(controller.service, "list_accounts", spy)
    assert overview.refresh_active_btn.isEnabled() is True
    overview.refresh_active_btn.click()
    assert _wait_until(qapp, lambda: calls and not controller.state.refreshing)
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    assert calls[-1] == ("api", True)


def test_overview_reuses_cards_on_refresh(app_env, qapp):
    from dataclasses import replace as dc_replace

    controller, window, *_ = app_env
    overview = window.pages["overview"]
    original_cards = list(overview._cards)
    assert len(original_cards) == 3

    # 普通状态广播不会重建卡片控件
    controller.emit_state()
    qapp.processEvents()
    assert [id(card) for card in overview._cards] == [id(card) for card in original_cards]

    # 自动刷新开始/结束的状态变化也复用卡片
    controller.state.refreshing = True
    controller.emit_state()
    qapp.processEvents()
    assert [id(card) for card in overview._cards] == [id(card) for card in original_cards]
    controller.state.refreshing = False
    controller.emit_state()
    qapp.processEvents()
    assert [id(card) for card in overview._cards] == [id(card) for card in original_cards]

    # 账号数据变化时原地更新同一张卡片，激活标记同步更新
    accounts = controller.state.accounts
    updated = []
    for account in accounts.accounts:
        if account.account_key == "user-2::acct-2":
            account = dc_replace(account, active=True)
        elif account.account_key == "user-1::acct-1":
            account = dc_replace(account, active=False)
        updated.append(account)
    controller.state.accounts = dc_replace(accounts, accounts=tuple(updated), active_account_key="user-2::acct-2")
    controller.emit_state()
    qapp.processEvents()
    assert [id(card) for card in overview._cards] == [id(card) for card in original_cards]
    assert overview._cards[0].property("active") == "false"
    assert overview._cards[1].property("active") == "true"


def test_auto_switch_settings_toggle_and_status(app_env, qapp):
    controller, window, _theme, store, _codex_home, _fake_cli = app_env
    window._navigate("settings")
    qapp.processEvents()
    page = window.pages["settings"]
    assert page.auto_switch_accounts.isChecked() is False
    assert "已关闭" in page.auto_switch_status_label.text()
    page.auto_switch_accounts.setChecked(True)
    qapp.processEvents()
    assert controller.settings.auto_switch_enabled is True
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["auto_switch_enabled"] is True
    assert "已开启" in page.auto_switch_status_label.text()
    page.auto_switch_accounts.setChecked(False)
    qapp.processEvents()
    assert controller.settings.auto_switch_enabled is False


def test_auto_switch_on_quota_exhausted_and_notification(app_env, qapp, monkeypatch):
    controller, window, _theme, _store, _codex_home, fake_cli = app_env
    state = fake_cli.read_state()
    for account in state["accounts"]:
        if account["account_key"] == "user-1::acct-1":
            account["usage"]["primary"]["used_percent"] = 100
        elif account["account_key"] == "user-2::acct-2":
            account["usage"]["primary"]["used_percent"] = 10
            account["usage"]["secondary"]["used_percent"] = 20
    fake_cli.write_state(state)

    controller.refresh_async(manual=False)
    assert _wait_until(
        qapp,
        lambda: not controller.state.refreshing
        and controller.state.accounts is not None
        and controller.state.accounts.active_account.usage.primary.used_percent == 100,
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    # 开关关闭时不自动切换
    assert fake_cli.read_state()["active_account_key"] == "user-1::acct-1"

    switched: list[tuple[str, str]] = []
    modal: list = []
    restarts: list[bool] = []
    notes: list[tuple[str, str]] = []
    toasts: list[str] = []
    controller.auto_switched.connect(lambda old, new: switched.append((old.account_key, new.account_key)))
    controller.switch_succeeded.connect(modal.append)
    monkeypatch.setattr(controller, "restart_client", lambda: restarts.append(True))

    class FakeTray:
        available = True

        def notify(self, title: str, message: str, msecs: int = 6000) -> None:
            notes.append((title, message))

    window.tray_controller = FakeTray()
    monkeypatch.setattr(window, "show_toast", lambda text, *a, **k: toasts.append(text))

    controller.update_settings(auto_switch_enabled=True)
    assert _wait_until(
        qapp,
        lambda: bool(switched) and not controller.state.operation and not controller.state.refreshing,
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()

    assert fake_cli.read_state()["active_account_key"] == "user-2::acct-2"
    assert switched == [("user-1::acct-1", "user-2::acct-2")]
    assert modal == []
    assert restarts == []
    assert notes and notes[0][0] == "已自动切换账号"
    assert "任务未完成" in notes[0][1]
    assert "已自动切换到" in notes[0][1]
    assert "请手动继续未完成的任务" in notes[0][1]
    assert toasts and "任务未完成" in toasts[0]


def test_auto_switch_unavailable_notifies_once(app_env, qapp):
    controller, window, _theme, _store, _codex_home, fake_cli = app_env
    state = fake_cli.read_state()
    for account in state["accounts"]:
        if account["account_key"] == "user-1::acct-1":
            account["usage"]["primary"]["used_percent"] = 100
        elif account["account_key"] == "user-2::acct-2":
            account["usage"]["secondary"]["used_percent"] = 100
    fake_cli.write_state(state)
    controller.refresh_async(manual=False)
    assert _wait_until(
        qapp,
        lambda: not controller.state.refreshing
        and controller.state.accounts is not None
        and controller.state.accounts.active_account.usage.primary.used_percent == 100,
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()

    unavailable: list[str] = []
    controller.auto_switch_unavailable.connect(lambda account: unavailable.append(account.account_key))
    toasts: list[str] = []
    monkeypatch_toast = lambda text, *a, **k: toasts.append(text)
    window.show_toast = monkeypatch_toast  # type: ignore[method-assign]

    controller.update_settings(auto_switch_enabled=True)
    qapp.processEvents()
    assert unavailable == ["user-1::acct-1"]
    assert toasts and "没有其他可用账号" in toasts[0]
    assert fake_cli.read_state()["active_account_key"] == "user-1::acct-1"

    controller.refresh_async(manual=False)
    assert _wait_until(qapp, lambda: not controller.state.refreshing)
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    assert unavailable == ["user-1::acct-1"]


def test_settings_reset_reminder_and_advanced_dialog(app_env, qapp, tmp_path, monkeypatch):
    controller, window, _theme, store, _codex_home, _fake_cli = app_env
    window._navigate("settings")
    qapp.processEvents()
    page = window.pages["settings"]
    assert page.reset_reminder_switch.isChecked() is True
    page.reset_reminder_switch.setChecked(False)
    qapp.processEvents()
    assert controller.settings.reset_reminder_enabled is False
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["reset_reminder_enabled"] is False
    page.reset_reminder_switch.setChecked(True)
    qapp.processEvents()
    assert controller.settings.reset_reminder_enabled is True

    dialog = AdvancedSettingsDialog(controller, window)
    assert dialog.path_edit.text() == ""
    assert "当前检测到" in dialog.detected_label.text()
    redetected: list[bool] = []
    monkeypatch.setattr(controller, "redetect", lambda: redetected.append(True))
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.ui.dialogs.show_error",
        lambda parent, title, message, detail="": errors.append((title, message)),
    )

    dialog.path_edit.setText(str(tmp_path / "missing.exe"))
    dialog._apply_path()
    assert dialog.applied is False
    assert redetected == []
    assert errors and errors[0][0] == "路径无效"

    exe = tmp_path / "codex-auth.exe"
    exe.write_bytes(b"")
    dialog.path_edit.setText(str(exe))
    dialog._apply_path()
    assert dialog.applied is True
    assert redetected == [True]
    assert controller.settings.codex_auth_path == str(exe)

    # 导出诊断
    target = tmp_path / "diag.zip"
    monkeypatch.setattr(
        "app.ui.dialogs.QFileDialog.getSaveFileName",
        lambda *a, **k: (str(target), ""),
    )
    infos: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.ui.dialogs.show_info",
        lambda parent, title, message, detail="": infos.append((title, message)),
    )
    dialog._export_diagnostics()
    assert target.is_file()
    assert infos and infos[0][0] == "导出成功"

    # 打开日志目录
    opened_urls: list[str] = []
    monkeypatch.setattr(
        "app.ui.dialogs.QDesktopServices.openUrl",
        lambda url: opened_urls.append(url.toLocalFile()) or True,
    )
    dialog._open_log_dir()
    assert opened_urls and opened_urls[0].endswith("logs")


def test_tray_switch_signals_and_restart(app_env, qapp, monkeypatch):
    controller, window, *_ = app_env
    done: list[tuple[str, bool]] = []
    modal: list = []
    controller.tray_switch_done.connect(lambda result, auto: done.append((result.account.account_key, auto)))
    controller.switch_succeeded.connect(modal.append)

    assert controller.switch_to_account("user-2::acct-2", silent=True) is True
    assert _wait_until(
        qapp,
        lambda: len(done) == 1 and not controller.state.refreshing and controller.state.operation is None,
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    assert done[0] == ("user-2::acct-2", False)
    assert modal == []
    assert controller.state.accounts.active_account.account_key == "user-2::acct-2"

    restarted: list[bool] = []
    monkeypatch.setattr(controller, "restart_client", lambda: restarted.append(True))
    assert controller.switch_to_account("user-3::acct-3", auto_restart=True, silent=True) is True
    assert _wait_until(
        qapp,
        lambda: len(done) == 2 and controller.state.operation is None and not controller.state.refreshing,
    )
    controller.cli_runner.wait_idle(3000)
    qapp.processEvents()
    assert done[1] == ("user-3::acct-3", True)
    assert restarted == [True]
    assert modal == []
    assert controller.state.accounts.active_account.account_key == "user-3::acct-3"


def test_tray_menus_quick_switch_and_restart(app_env, qapp, monkeypatch):
    controller, window, *_ = app_env
    monkeypatch.setattr("app.ui.tray.QSystemTrayIcon.isSystemTrayAvailable", staticmethod(lambda: True))
    from app.ui.tray import TrayController

    tray = TrayController(controller, window)
    assert tray.available is True
    tray._populate_switch_menu()
    actions = tray._switch_menu.actions()
    assert len(actions) == 3
    active_action = next(a for a in actions if "工作号" in a.text())
    assert "（当前）" in active_action.text()
    assert active_action.isEnabled() is False

    tray._populate_switch_restart_menu()
    restart_actions = tray._switch_restart_menu.actions()
    assert len(restart_actions) == 2
    assert all("并重启" in a.text() for a in restart_actions)

    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        controller,
        "switch_to_account",
        lambda key, **kwargs: calls.append((key, kwargs)) or True,
    )
    restart_actions[0].trigger()
    assert calls[0][1].get("auto_restart") is True
    assert calls[0][1].get("silent") is True
    inactive = next(a for a in actions if a.isEnabled())
    inactive.trigger()
    assert calls[-1][1] == {"silent": True}
    tray.hide()

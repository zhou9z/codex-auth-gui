"""Windows 系统托盘：当前账号、额度快捷查看、快速切换账号、切换并重启客户端、打开客户端、退出。"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..controller import AppController
from ..core.models import (
    UsageWindow,
    format_local,
    format_percent,
)
from ..core.privacy import mask_text
from . import icons


def _quota_text(window: UsageWindow | None, now: float | None = None) -> str:
    if window is None:
        return "未知"
    remaining = window.remaining_percent
    if remaining is None:
        return "未知"
    now = now or time.time()
    text = format_percent(remaining)
    if window.is_stale(now):
        text += "（数据已过期）"
    return text


class TrayController(QObject):
    def __init__(self, controller: AppController, window, parent: QObject | None = None):
        super().__init__(parent)
        self.controller = controller
        self.window = window
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray: QSystemTrayIcon | None = None
        self._quota_menu: QMenu | None = None
        self._switch_menu: QMenu | None = None
        self._switch_restart_menu: QMenu | None = None
        self._account_action: QAction | None = None
        self._launch_action: QAction | None = None
        self._pending_restart_label: str | None = None
        if not self.available:
            return

        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        menu = QMenu()

        self._account_action = QAction("当前账号：—", menu)
        self._account_action.setEnabled(False)
        menu.addAction(self._account_action)

        self._quota_menu = menu.addMenu("查看额度")
        self._quota_menu.aboutToShow.connect(self._populate_quota_menu)

        self._switch_menu = menu.addMenu("快速切换账号")
        self._switch_menu.aboutToShow.connect(self._populate_switch_menu)

        self._switch_restart_menu = menu.addMenu("切换并重启客户端")
        self._switch_restart_menu.aboutToShow.connect(self._populate_switch_restart_menu)

        menu.addSeparator()
        open_action = QAction("打开主界面", menu)
        open_action.triggered.connect(self.window.show_main)
        menu.addAction(open_action)

        self._launch_action = QAction("启动 Codex 客户端", menu)
        self._launch_action.triggered.connect(self.controller.start_client)
        menu.addAction(self._launch_action)

        refresh_action = QAction("立即刷新数据", menu)
        refresh_action.triggered.connect(self._refresh_all)
        menu.addAction(refresh_action)

        refresh_active_action = QAction("仅刷新当前账号", menu)
        refresh_active_action.triggered.connect(self._refresh_active)
        menu.addAction(refresh_active_action)

        menu.addSeparator()
        quit_action = QAction("退出", menu)
        quit_action.triggered.connect(self.window.quit_application)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)

        self.controller.state_changed.connect(self.refresh_state)
        self.controller.tray_switch_done.connect(self._on_tray_switch_done)
        self.controller.client_action_done.connect(self._on_client_action_done)
        self._populate_quota_menu()
        self.refresh_state()

    def show(self) -> None:
        if self.tray is not None:
            self.tray.show()

    def hide(self) -> None:
        if self.tray is not None:
            self.tray.hide()

    def _on_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.window.show_main()

    def _refresh_all(self) -> None:
        self.controller.refresh_daily_price_async()
        self.controller.refresh_async(manual=True)

    def _refresh_active(self) -> None:
        self.controller.refresh_async(manual=True, active_only=True)

    def _quick_switch(self, account_key: str) -> None:
        if not self.controller.switch_to_account(account_key, silent=True):
            self.notify("无法切换账号", "当前有操作正在进行，请稍候再试。")

    def _quick_switch_restart(self, account_key: str) -> None:
        if not self.controller.switch_to_account(account_key, auto_restart=True, silent=True):
            self.notify("无法切换账号", "当前有操作正在进行，请稍候再试。")

    def _populate_switch_menu(self) -> None:
        if self._switch_menu is None:
            return
        self._switch_menu.clear()
        state = self.controller.state
        accounts = state.accounts.accounts if state.accounts is not None else []
        if not accounts:
            action = self._switch_menu.addAction("暂无账号数据")
            action.setEnabled(False)
            return
        busy = bool(state.operation) or state.refreshing or not state.cli_ready
        for account in accounts:
            name = mask_text(account.display_name) or account.display_name
            text = f"● {name}（当前）" if account.active else f"○ {name}"
            action = self._switch_menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(account.active)
            action.setEnabled(not account.active and not busy)
            action.triggered.connect(
                lambda checked=False, key=account.account_key: self._quick_switch(key)
            )

    def _populate_switch_restart_menu(self) -> None:
        if self._switch_restart_menu is None:
            return
        self._switch_restart_menu.clear()
        state = self.controller.state
        accounts = state.accounts.accounts if state.accounts is not None else []
        candidates = [account for account in accounts if not account.active]
        if not candidates:
            action = self._switch_restart_menu.addAction("没有其他可切换账号")
            action.setEnabled(False)
            return
        busy = bool(state.operation) or state.refreshing or not state.cli_ready
        for account in candidates:
            name = mask_text(account.display_name) or account.display_name
            action = self._switch_restart_menu.addAction(f"切换到 {name} 并重启")
            action.setEnabled(not busy)
            action.triggered.connect(
                lambda checked=False, key=account.account_key: self._quick_switch_restart(key)
            )

    def _on_tray_switch_done(self, result, auto_restart: bool) -> None:
        account = result.account
        name = mask_text(account.display_name) or account.display_name
        if auto_restart:
            self._pending_restart_label = name
            self.notify("正在切换账号", f"已切换到 {name}，正在重启 Codex 客户端…")
            return
        suffix = "，重启 Codex 客户端后生效" if self.controller.state.client_running else ""
        self.notify("账号已切换", f"已切换到 {name}{suffix}。")

    def _on_client_action_done(self, action: str, ok: bool, message: str) -> None:
        if action != "restart" or self._pending_restart_label is None:
            return
        name = self._pending_restart_label
        self._pending_restart_label = None
        if ok:
            self.notify("切换并重启完成", f"已切换到 {name}，Codex 客户端已重启。")

    def refresh_state(self) -> None:
        if self.tray is None:
            return
        state = self.controller.state
        accounts = state.accounts.accounts if state.accounts is not None else []
        active = state.accounts.active_account if state.accounts is not None else None
        now = time.time()
        if active is not None:
            name = mask_text(active.display_name) or active.display_name
            self._account_action.setText(f"当前账号：{name}（{active.plan_label}）")
            lines = ["Codex Auth GUI", f"当前账号：{name} · {active.plan_label}"]
            lines.append(f"5 小时剩余：{_quota_text(active.usage.primary, now)}")
            lines.append(f"每周剩余：{_quota_text(active.usage.secondary, now)}")
            lines.append(f"自动切换账号：{'已开启' if self.controller.settings.auto_switch_enabled else '已关闭'}")
            if state.last_refresh_at:
                lines.append(f"数据更新于 {format_local(state.last_refresh_at, '%H:%M:%S')}")
            self.tray.setToolTip("\n".join(lines))
        else:
            self._account_action.setText("当前账号：无" if not accounts else "当前账号：未激活")
            tip = "Codex Auth GUI\n" + ("未检测到 codex-auth" if state.cli_error is not None else "暂无激活账号")
            tip += f"\n自动切换账号：{'已开启' if self.controller.settings.auto_switch_enabled else '已关闭'}"
            self.tray.setToolTip(tip)

        if state.client_running:
            self._launch_action.setText("Codex 客户端运行中")
            self._launch_action.setEnabled(False)
        else:
            self._launch_action.setText("启动 Codex 客户端")
            self._launch_action.setEnabled(True)

    def _populate_quota_menu(self) -> None:
        if self._quota_menu is None:
            return
        self._quota_menu.clear()
        state = self.controller.state
        accounts = state.accounts.accounts if state.accounts is not None else []
        if not accounts:
            action = self._quota_menu.addAction("暂无账号数据")
            action.setEnabled(False)
            return
        now = time.time()
        for account in accounts:
            prefix = "● " if account.active else "○ "
            name = mask_text(account.display_name) or account.display_name
            text = (
                f"{prefix}{name} — 5 小时 {_quota_text(account.usage.primary, now)}"
                f" / 每周 {_quota_text(account.usage.secondary, now)}"
            )
            action = self._quota_menu.addAction(text)
            action.triggered.connect(self.window.show_main)
        self._quota_menu.addSeparator()
        updated = format_local(state.last_refresh_at, "%H:%M:%S") or "未知"
        info = self._quota_menu.addAction(f"数据更新于 {updated}")
        info.setEnabled(False)

    def notify(self, title: str, message: str, msecs: int = 6000) -> None:
        if self.tray is not None and self.tray.isVisible():
            self.tray.showMessage(title, message, icons.app_icon(), msecs)

"""主窗口：侧边导航、页面栈、提示消息与全局信号协调。"""

from __future__ import annotations

import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..controller import AppController
from ..core.models import format_duration, format_local, format_percent, format_reset_credit_expiry
from ..core.privacy import mask_text
from ..core.settings import AppSettings
from . import icons
from . import theme as theme_mod
from .dialogs import LoginDialog, SwitchSuccessDialog, show_error, show_info
from .pages.about import AboutPage
from .pages.accounts import AccountsPage
from .pages.backup import BackupPage
from .pages.overview import OverviewPage
from .pages.settings_page import SettingsPage
from .tray import TrayController
from .widgets import make_button, make_label, repolish

NAV_ITEMS = (
    ("overview", "总览", "overview"),
    ("accounts", "账号管理", "accounts"),
    ("backup", "工作区备份", "backup"),
    ("settings", "设置", "settings"),
    ("about", "关于", "about"),
)


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController, settings_store, theme_manager: theme_mod.ThemeManager):
        super().__init__()
        self.controller = controller
        self.settings_store = settings_store
        self.theme_manager = theme_manager
        self._really_quit = False
        self._tray_hint_shown = False
        self.tray_controller: TrayController | None = None
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon())
        self.resize(1000, 680)
        self.setMinimumSize(940, 600)

        root = QWidget()
        root.setObjectName("root")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # -- 侧边导航栏 ------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(208)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 14)
        side_layout.setSpacing(4)

        brand = QHBoxLayout()
        brand.setSpacing(9)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(30))
        logo.setFixedSize(30, 30)
        brand.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addWidget(make_label("Codex Auth", "brandName"))
        brand_text.addWidget(make_label("GUI 管理工具", "brandSub"))
        brand.addLayout(brand_text, 1)
        side_layout.addLayout(brand)
        side_layout.addSpacing(14)

        self.nav_buttons: dict[str, QPushButton] = {}
        for key, label, icon_name in NAV_ITEMS:
            button = QPushButton(label)
            button.setProperty("nav", "true")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(38)
            icons.bind_icon(button, icon_name, "secondary", 17)
            button.clicked.connect(lambda checked=False, k=key: self._navigate(k))
            side_layout.addWidget(button)
            self.nav_buttons[key] = button
        side_layout.addStretch(1)
        self.mask_btn = make_button(
            "敏感信息打码",
            icon_name="eye_off",
            size="sm",
            checkable=True,
            on_click=self._on_mask_clicked,
        )
        self.mask_btn.setToolTip("开启后对界面显示的账号名、邮箱等敏感信息随机替换并叠加马赛克")
        side_layout.addWidget(self.mask_btn)
        side_layout.addSpacing(8)

        footer_sep = QFrame()
        footer_sep.setObjectName("separator")
        footer_sep.setFixedHeight(1)
        side_layout.addWidget(footer_sep)
        side_layout.addSpacing(6)
        self.sidebar_status = make_label("正在检测运行环境…", "muted", wrap=True)
        side_layout.addWidget(self.sidebar_status)
        side_layout.addWidget(make_label(f"Codex Auth GUI v{__version__}", "brandSub"))
        root_layout.addWidget(sidebar)

        # -- 页面栈 ----------------------------------------------------------
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {
            "overview": OverviewPage(controller, self),
            "accounts": AccountsPage(controller, self),
            "backup": BackupPage(controller, self),
            "settings": SettingsPage(controller, self),
            "about": AboutPage(controller, self),
        }
        for key, _label, _icon in NAV_ITEMS:
            self.stack.addWidget(self.pages[key])
        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        # 浮动提示
        self._toast = QLabel("", self)
        self._toast.setObjectName("toast")
        self._toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toast.hide()

        # 信号连接
        controller.state_changed.connect(self._on_state_changed)
        controller.switch_succeeded.connect(self._on_switch_succeeded)
        controller.account_removed.connect(self._on_account_removed)
        controller.account_renamed.connect(self._on_account_renamed)
        controller.reset_succeeded.connect(self._on_reset_succeeded)
        controller.operation_failed.connect(self._on_operation_failed)
        controller.client_action_done.connect(self._on_client_action_done)
        controller.quota_recovered.connect(self._on_quota_recovered)
        controller.reset_credit_expiring.connect(self._on_reset_credit_expiring)
        controller.auto_switched.connect(self._on_auto_switched)
        controller.auto_switch_unavailable.connect(self._on_auto_switch_unavailable)
        controller.auto_switch_failed.connect(self._on_auto_switch_failed)
        controller.toast_requested.connect(self.show_toast)
        theme_manager.changed.connect(self._on_theme_changed)

        self._navigate("overview", trigger_show=False)
        self._on_state_changed()

    # -- 导航 -------------------------------------------------------------

    def _navigate(self, key: str, trigger_show: bool = True) -> None:
        page = self.pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        button = self.nav_buttons.get(key)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        if trigger_show:
            page.on_show()

    # -- 托盘与窗口显示 -----------------------------------------------------

    def attach_tray(self, tray: TrayController) -> None:
        self.tray_controller = tray

    @property
    def tray_available(self) -> bool:
        return bool(self.tray_controller and self.tray_controller.available)

    def show_main(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def quit_application(self) -> None:
        self._really_quit = True
        if self.tray_controller is not None:
            self.tray_controller.hide()
        QApplication.instance().quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        if (
            not self._really_quit
            and self.controller.settings.minimize_to_tray
            and self.tray_available
        ):
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray_controller.notify(
                    "Codex Auth GUI 仍在后台运行",
                    "已最小化到系统托盘。点击托盘图标可重新打开主界面，或从托盘菜单退出程序。",
                )
            return
        self._really_quit = True
        event.accept()
        QApplication.instance().quit()

    # -- 主题 -------------------------------------------------------------

    def apply_theme_setting(self, setting: str) -> None:
        self.controller.update_settings(theme=setting)
        self.theme_manager.apply(setting)

    def _on_theme_changed(self) -> None:
        icons.refresh_all()
        for page in self.pages.values():
            handler = getattr(page, "on_theme_changed", None)
            if callable(handler):
                handler()
        self._toast.adjustSize()

    # -- 提示 -------------------------------------------------------------

    def show_toast(self, text: str, _level: str = "info") -> None:
        if not text:
            return
        self._toast.setText(text)
        self._toast.adjustSize()
        self._position_toast()
        self._toast.show()
        self._toast.raise_()
        self._toast_timer.start(2600)

    def _hide_toast(self) -> None:
        self._toast.hide()

    def _position_toast(self) -> None:
        x = max(8, (self.width() - self._toast.width()) // 2)
        y = max(8, self.height() - self._toast.height() - 30)
        self._toast.move(x, y)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._toast.isVisible():
            self._position_toast()

    # -- 状态更新 ---------------------------------------------------------

    def _on_mask_clicked(self, checked: bool) -> None:
        self.controller.set_privacy_masked(checked)

    def _on_state_changed(self) -> None:
        state = self.controller.state
        masked = state.privacy_masked
        self.mask_btn.blockSignals(True)
        self.mask_btn.setChecked(masked)
        self.mask_btn.blockSignals(False)
        self.mask_btn.setText("已开启打码 · 点击恢复" if masked else "敏感信息打码")
        self.mask_btn.setToolTip("当前已打码，点击关闭打码" if masked else "开启后对界面显示的账号名、邮箱等敏感信息随机替换并叠加马赛克")
        if state.cli_error is not None and not state.cli_ready:
            self.sidebar_status.setText("codex-auth 不可用\n请检查安装")
            self.sidebar_status.setProperty("color", "danger")
        elif state.cli_info.available:
            version = state.cli_info.version or "版本未知"
            self.sidebar_status.setText(f"codex-auth {version}\n已连接")
            self.sidebar_status.setProperty("color", "muted")
        else:
            self.sidebar_status.setText("正在检测运行环境…")
            self.sidebar_status.setProperty("color", "muted")
        repolish(self.sidebar_status)

    # -- 添加账号 ---------------------------------------------------------

    def open_login_dialog(self) -> None:
        state = self.controller.state
        if state.cli_error is not None or self.controller.service is None:
            show_error(self, "无法添加账号", "未找到可用的 codex-auth，请先安装后点击“重新检测”。")
            return
        if state.operation is not None or state.refreshing:
            self.show_toast("当前有操作正在进行，请稍候")
            return
        dialog = LoginDialog(self.controller, self)
        result = dialog.exec()
        if result == dialog.DialogCode.Accepted and dialog.succeeded:
            # 登录进程成功结束；释放独占锁并刷新列表
            self.controller.end_exclusive(refresh=False)
            self.show_toast("登录成功，正在刷新账号列表…")
            self.controller.refresh_async(
                manual=False,
                on_complete=self._after_login_refresh,
            )

    def _after_login_refresh(self, ok: bool) -> None:
        if not ok:
            show_info(self, "登录结果", "登录流程已完成，但刷新账号列表失败，请稍后点击“刷新数据”。")
            return
        accounts = self.controller.state.accounts
        active = accounts.active_account if accounts is not None else None
        if active is not None:
            self._show_post_switch(active, headline="新账号已添加并设为当前账号")
        else:
            show_info(self, "账号已添加", "新账号已通过 codex-auth 添加。")

    # -- 切换与登录后的处理 --------------------------------------------------

    def _on_switch_succeeded(self, result) -> None:
        self.controller.refresh_client_status()
        account = result.account
        accounts = self.controller.state.accounts
        if accounts is not None:
            current = accounts.find(account.account_key)
            if current is not None:
                account = current
        self._show_post_switch(account, headline="账号已切换")

    def _show_post_switch(self, account, headline: str) -> None:
        running = self.controller.refresh_client_status()
        dialog = SwitchSuccessDialog(account, client_running=running, headline=headline, parent=self)
        dialog.exec()
        if dialog.choice == "restart":
            self.show_toast("正在重启 Codex 客户端…")
            self.controller.restart_client()
        elif dialog.choice == "launch":
            self.show_toast("正在启动 Codex 客户端…")
            self.controller.start_client()

    # -- 其他控制器信号 ------------------------------------------------------

    def _on_account_removed(self, account, result) -> None:
        removed_active = bool(account.active)
        if removed_active:
            show_info(
                self,
                "账号已移除",
                f"已移除当前正在使用的账号 {mask_text(account.identity_label)}。\n"
                "请重启 Codex 客户端，使新激活的账号生效。",
            )
        else:
            self.show_toast(f"已移除账号 {mask_text(account.display_name)}")

    def _on_account_renamed(self, account, alias) -> None:
        if alias:
            self.show_toast(f"已更新账号昵称：{mask_text(alias)}")
        else:
            self.show_toast("已清除账号昵称")

    def _on_reset_succeeded(self, account, result) -> None:
        accounts = self.controller.state.accounts
        current = accounts.find(account.account_key) if accounts is not None else None
        if current is not None:
            account = current
        if result.outcome == "already_redeemed":
            lines = ["该重置额度此前已被兑换，本次未重复消耗。"]
        else:
            lines = [f"已为 {mask_text(account.display_name)} 使用 1 次重置额度。"]
        if result.remaining_credits is not None:
            lines.append(f"剩余可用重置额度：{result.remaining_credits} 次")
        else:
            lines.append("剩余可用重置额度：未知")
        if result.next_expires_at:
            expiry = format_reset_credit_expiry(result.next_expires_at, time.time())
            lines.append(f"下一张最早到期：{expiry}")
        elif result.remaining_credits == 0:
            lines.append("已没有剩余的重置额度卡。")
        lines.append("正在刷新账号列表以同步最新状态；若额度显示未更新，请稍后手动刷新。")
        show_info(self, "重置额度结果", "\n".join(lines))

    def _on_operation_failed(self, title: str, message: str, detail: str) -> None:
        show_error(self, title, message, detail)

    def _on_client_action_done(self, action: str, ok: bool, message: str) -> None:
        if not ok:
            show_error(self, "Codex 客户端", message)
            return
        if action == "restart":
            self.show_toast("Codex 客户端已重启")
        elif action == "start":
            if "已在运行" in message:
                self.show_toast(message)
            else:
                self.show_toast("Codex 客户端已启动")

    def _on_quota_recovered(self, item) -> None:
        if not self.controller.settings.notifications_enabled:
            return
        if self.tray_controller is None or not self.tray_controller.available:
            return
        self.tray_controller.notify(
            "额度已恢复",
            f"{mask_text(item.account_label)} 的{item.window_label}已重置，当前剩余 {format_percent(item.current_remaining)}。",
        )

    def _on_reset_credit_expiring(self, item) -> None:
        if not self.controller.settings.reset_reminder_enabled:
            return
        name = mask_text(item.account_label) or item.account_label
        when = format_local(item.expires_at, "%m-%d %H:%M") or "未知"
        remaining = format_duration(item.remaining_seconds)
        message = (
            f"{name} 有 {item.card_count} 张可用重置额度将在 {remaining}后到期（{when}），请及时使用。"
        )
        if self.tray_controller is not None and self.tray_controller.available:
            self.tray_controller.notify("重置额度即将到期", message)
        else:
            self.show_toast(message)

    def _notify_auto_switch(self, title: str, message: str) -> None:
        if self.tray_controller is not None and self.tray_controller.available:
            self.tray_controller.notify(title, message, 10000)
        if self.isVisible():
            self.show_toast(message)

    def _on_auto_switched(self, from_account, to_account) -> None:
        from_name = mask_text(from_account.display_name) or from_account.display_name
        to_name = mask_text(to_account.display_name) or to_account.display_name
        message = (
            f"任务未完成：{from_name} 额度已用完，已自动切换到 {to_name}，"
            "请手动继续未完成的任务。"
        )
        self._notify_auto_switch("已自动切换账号", message)

    def _on_auto_switch_unavailable(self, account) -> None:
        name = mask_text(account.display_name) or account.display_name
        message = f"{name} 额度已用完，没有其他可用账号可自动切换，请手动处理。"
        self._notify_auto_switch("无法自动切换账号", message)

    def _on_auto_switch_failed(self, account, error: str) -> None:
        name = mask_text(account.display_name) or account.display_name
        message = f"自动切换到 {name} 失败：{error}"
        self._notify_auto_switch("自动切换账号失败", message)

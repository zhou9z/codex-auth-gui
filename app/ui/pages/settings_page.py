"""设置页：主题、刷新、托盘、自启动、备份目录与运行环境。"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...controller import AppController
from ...core.settings import (
    default_backup_dir,
    is_autostart_enabled,
    set_autostart,
)
from ..dialogs import AdvancedSettingsDialog, show_error
from ..widgets import (
    Badge,
    Card,
    Separator,
    ToggleSwitch,
    make_button,
    make_label,
    repolish,
)
from . import BasePage

_INTERVAL_CHOICES = [(60, "1 分钟"), (300, "5 分钟"), (900, "15 分钟"), (1800, "30 分钟"), (3600, "60 分钟")]
_PRICE_INTERVAL_CHOICES = _INTERVAL_CHOICES


class SettingsPage(BasePage):
    def __init__(self, controller: AppController, main_window, parent: QWidget | None = None):
        super().__init__(controller, main_window, parent)
        self._autostart_actual = is_autostart_enabled()

        self.root_layout.addWidget(self.build_header("设置", "外观、刷新、托盘与运行环境"))


        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 4)
        layout.setSpacing(14)

        # -- 外观 ------------------------------------------------------------
        appearance = Card(padding=18, spacing=12)
        appearance.vbox.addWidget(make_label("外观", "sectionTitle"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("深色（默认）", "dark")
        self.theme_combo.addItem("浅色", "light")
        self.theme_combo.addItem("跟随系统", "system")
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        appearance.vbox.addWidget(
            self._setting_row("主题", "默认使用深色主题，同时支持浅色主题与跟随 Windows 系统设置。", self.theme_combo)
        )
        layout.addWidget(appearance)

        # -- 数据刷新 --------------------------------------------------------
        refresh_card = Card(padding=18, spacing=12)
        refresh_card.vbox.addWidget(make_label("数据刷新", "sectionTitle"))
        self.auto_switch = ToggleSwitch()
        self.auto_switch.toggled.connect(self._on_auto_refresh_toggled)
        refresh_card.vbox.addWidget(
            self._setting_row(
                "低频自动刷新",
                "按设定的低频间隔自动调用 codex-auth 刷新账号与额度数据。可随时关闭。",
                self.auto_switch,
            )
        )
        refresh_card.vbox.addWidget(Separator())
        self.interval_combo = QComboBox()
        for seconds, label in _INTERVAL_CHOICES:
            self.interval_combo.addItem(label, seconds)
        self.interval_combo.currentIndexChanged.connect(self._on_interval_changed)
        refresh_card.vbox.addWidget(
            self._setting_row("自动刷新间隔", "间隔范围为 1 分钟到 60 分钟。", self.interval_combo)
        )
        refresh_card.vbox.addWidget(Separator())
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("接口刷新（默认，更准确）", "api")
        self.mode_combo.addItem("仅本地数据（不联网）", "local")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        refresh_card.vbox.addWidget(
            self._setting_row(
                "刷新方式",
                "接口刷新：使用 codex-auth 默认方式，由其向 OpenAI 读取最新用量（需要联网与 curl）。\n"
                "仅本地数据：使用 --skip-api 读取本地缓存/会话数据，可能滞后数小时。",
                self.mode_combo,
            )
        )
        refresh_card.vbox.addWidget(Separator())
        self.price_switch = ToggleSwitch()
        self.price_switch.toggled.connect(self._on_price_toggled)
        refresh_card.vbox.addWidget(
            self._setting_row(
                "显示日抛账号价格卡片",
                "在总览页右下角显示 PriceAI 的日抛账号最低价卡片，点击可跳转到 PriceAI 查看实时价格。默认关闭。",
                self.price_switch,
            )
        )
        refresh_card.vbox.addWidget(Separator())
        self.price_interval_combo = QComboBox()
        for seconds, label in _PRICE_INTERVAL_CHOICES:
            self.price_interval_combo.addItem(label, seconds)
        self.price_interval_combo.currentIndexChanged.connect(self._on_price_interval_changed)
        refresh_card.vbox.addWidget(
            self._setting_row(
                "价格卡片刷新间隔",
                "按设定间隔自动刷新价格（1 分钟到 60 分钟）。PriceAI 快照约每 5 分钟更新一次。",
                self.price_interval_combo,
            )
        )
        layout.addWidget(refresh_card)

        # -- 账号切换 --------------------------------------------------------
        switch_card = Card(padding=18, spacing=12)
        switch_card.vbox.addWidget(make_label("账号切换", "sectionTitle"))
        self.auto_switch_accounts = ToggleSwitch()
        self.auto_switch_accounts.toggled.connect(self._on_auto_switch_accounts_toggled)
        switch_card.vbox.addWidget(
            self._setting_row(
                "自动切换账号",
                "当前账号额度用完后，自动切换到仍有可用额度的其他账号，并提醒你继续未完成的任务。默认关闭。",
                self.auto_switch_accounts,
            )
        )
        self.auto_switch_status_label = make_label("", "muted")
        switch_card.vbox.addWidget(self.auto_switch_status_label)
        layout.addWidget(switch_card)

        # -- Codex 客户端 ----------------------------------------------------
        client_card = Card(padding=18, spacing=12)
        client_card.vbox.addWidget(make_label("Codex 客户端", "sectionTitle"))
        self.client_status_label = make_label("未检测", "value")
        self.client_btn = make_button("启动 Codex 客户端", icon_name="play", size="sm", on_click=controller.start_client)
        client_box = QWidget()
        cb_layout = QVBoxLayout(client_box)
        cb_layout.setContentsMargins(0, 0, 0, 0)
        cb_layout.setSpacing(2)
        cb_layout.addWidget(self.client_status_label)
        cb_layout.addWidget(
            make_label(
                "本工具负责检测、启动与在确认后重启官方 Codex 客户端。",
                "small",
                wrap=True,
            )
        )
        row_wrap = QWidget()
        row_layout = QHBoxLayout(row_wrap)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(12)
        row_layout.addWidget(client_box, 1)
        row_layout.addWidget(self.client_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        client_card.vbox.addWidget(row_wrap)
        self.client_detail_label = make_label("", "muted", wrap=True)
        client_card.vbox.addWidget(self.client_detail_label)
        layout.addWidget(client_card)

        # -- 系统托盘 --------------------------------------------------------
        tray_card = Card(padding=18, spacing=12)
        tray_card.vbox.addWidget(make_label("系统托盘", "sectionTitle"))
        self.minimize_switch = ToggleSwitch()
        self.minimize_switch.toggled.connect(self._on_minimize_toggled)
        tray_card.vbox.addWidget(
            self._setting_row(
                "关闭窗口时最小化到托盘",
                "开启后点击窗口关闭按钮会隐藏到系统托盘并保持后台运行；可从托盘菜单彻底退出。",
                self.minimize_switch,
            )
        )
        tray_card.vbox.addWidget(Separator())
        self.autostart_switch = ToggleSwitch()
        self.autostart_switch.toggled.connect(self._on_autostart_toggled)
        tray_card.vbox.addWidget(
            self._setting_row(
                "开机自启动",
                "登录 Windows 后自动启动本程序并最小化到系统托盘（写入当前用户的启动项）。",
                self.autostart_switch,
            )
        )
        tray_card.vbox.addWidget(Separator())
        self.notify_switch = ToggleSwitch()
        self.notify_switch.toggled.connect(self._on_notify_toggled)
        tray_card.vbox.addWidget(
            self._setting_row(
                "额度恢复通知",
                "检测到 5 小时或每周额度重置恢复时，通过系统托盘通知提醒。",
                self.notify_switch,
            )
        )
        tray_card.vbox.addWidget(Separator())
        self.reset_reminder_switch = ToggleSwitch()
        self.reset_reminder_switch.toggled.connect(self._on_reset_reminder_toggled)
        tray_card.vbox.addWidget(
            self._setting_row(
                "重置额度临期提醒",
                "有可用重置额度将在 24 小时内到期时，通过系统托盘通知提醒，避免过期浪费。",
                self.reset_reminder_switch,
            )
        )
        layout.addWidget(tray_card)

        # -- 工作区备份 ------------------------------------------------------
        backup_card = Card(padding=18, spacing=12)
        backup_card.vbox.addWidget(make_label("工作区备份", "sectionTitle"))
        backup_box = QWidget()
        bb_layout = QVBoxLayout(backup_box)
        bb_layout.setContentsMargins(0, 0, 0, 0)
        bb_layout.setSpacing(3)
        bb_layout.addWidget(make_label("备份存放目录", "value"))
        self.backup_dir_label = make_label("", "small", wrap=True)
        self.backup_dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bb_layout.addWidget(self.backup_dir_label)
        change_btn = make_button("更改…", size="sm", on_click=self._change_backup_dir)
        default_btn = make_button("恢复默认", variant="ghost", size="sm", on_click=self._reset_backup_dir)
        btn_col = QVBoxLayout()
        btn_col.setSpacing(6)
        btn_col.addWidget(change_btn)
        btn_col.addWidget(default_btn)
        bb_row = QHBoxLayout()
        bb_row.setSpacing(12)
        bb_row.addWidget(backup_box, 1)
        bb_row.addLayout(btn_col)
        backup_card.vbox.addLayout(bb_row)
        backup_card.vbox.addWidget(
            make_label("更改目录后，新的备份会保存到新目录，已有备份文件保留在原位置。备份范围为工作区数据，登录凭证保留在原处。", "muted", wrap=True)
        )
        layout.addWidget(backup_card)

        # -- 运行环境 --------------------------------------------------------
        env_card = Card(padding=18, spacing=12)
        env_title = QHBoxLayout()
        env_title.addWidget(make_label("运行环境", "sectionTitle"))
        env_title.addStretch(1)
        advanced_btn = make_button(
            "高级与诊断…", icon_name="settings", size="sm", on_click=self._open_advanced
        )
        env_title.addWidget(advanced_btn)
        redetect_btn = make_button("重新检测", icon_name="refresh", size="sm", on_click=controller.redetect)
        env_title.addWidget(redetect_btn)
        env_card.vbox.addLayout(env_title)
        self.cli_path_label = self._env_row(env_card, "codex-auth 路径")
        self.cli_version_label = self._env_row(env_card, "codex-auth 版本")
        self.cli_api_label = self._env_row(env_card, "接口状态")
        self.codex_cli_label = self._env_row(env_card, "Codex CLI")
        self.data_dir_label = self._env_row(env_card, "应用数据目录")
        layout.addWidget(env_card)
        layout.addStretch(1)

        scroll.setWidget(content)
        self.root_layout.addWidget(scroll, 1)

        controller.state_changed.connect(self._sync_state)
        self._sync_state()
        self._load_controls()

    # -- 构造辅助 ---------------------------------------------------------

    @staticmethod
    def _setting_row(title: str, description: str, control: QWidget) -> QWidget:
        wrap = QWidget()
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(make_label(title, "value"))
        desc = make_label(description, "small", wrap=True)
        col.addWidget(desc)
        row.addLayout(col, 1)
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignTop)
        return wrap

    def _env_row(self, card: Card, title: str):
        row = QHBoxLayout()
        row.setSpacing(12)
        title_label = make_label(title, "secondary")
        title_label.setFixedWidth(130)
        row.addWidget(title_label, 0, Qt.AlignmentFlag.AlignTop)
        value_label = make_label("—", "small", wrap=True)
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(value_label, 1)
        card.vbox.addLayout(row)
        return value_label

    # -- 状态同步 ---------------------------------------------------------

    def _load_controls(self) -> None:
        settings = self.controller.settings
        controls = [
            (self.theme_combo, settings.theme),
            (self.interval_combo, settings.auto_refresh_interval),
            (self.mode_combo, settings.refresh_mode),
            (self.price_interval_combo, settings.daily_price_interval),
        ]
        for combo, value in controls:
            combo.blockSignals(True)
            index = combo.findData(value)
            if index < 0 and combo in (self.interval_combo, self.price_interval_combo):
                # 不在预设选项中的间隔，追加一个自定义项
                combo.addItem(f"{value} 秒", value)
                index = combo.findData(value)
            combo.setCurrentIndex(max(0, index))
            combo.blockSignals(False)
        for switch, value in (
            (self.auto_switch, settings.auto_refresh_enabled),
            (self.price_switch, settings.daily_price_enabled),
            (self.minimize_switch, settings.minimize_to_tray),
            (self.autostart_switch, self._autostart_actual),
            (self.notify_switch, settings.notifications_enabled),
            (self.reset_reminder_switch, settings.reset_reminder_enabled),
            (self.auto_switch_accounts, settings.auto_switch_enabled),
        ):
            switch.blockSignals(True)
            switch.setChecked(value)
            switch.blockSignals(False)

    def on_show(self) -> None:
        self._autostart_actual = is_autostart_enabled()
        self._sync_state()

    def _sync_state(self) -> None:
        settings = self.controller.settings
        state = self.controller.state
        self._autostart_actual = is_autostart_enabled()

        for combo, value in (
            (self.theme_combo, settings.theme),
            (self.interval_combo, settings.auto_refresh_interval),
            (self.mode_combo, settings.refresh_mode),
            (self.price_interval_combo, settings.daily_price_interval),
        ):
            if combo.currentData() != value:
                combo.blockSignals(True)
                index = combo.findData(value)
                if index < 0 and combo in (self.interval_combo, self.price_interval_combo):
                    combo.addItem(f"{value} 秒", value)
                    index = combo.findData(value)
                combo.setCurrentIndex(max(0, index))
                combo.blockSignals(False)
        self.interval_combo.setEnabled(settings.auto_refresh_enabled)
        self.price_interval_combo.setEnabled(settings.daily_price_enabled)
        for switch, value in (
            (self.auto_switch, settings.auto_refresh_enabled),
            (self.price_switch, settings.daily_price_enabled),
            (self.minimize_switch, settings.minimize_to_tray),
            (self.autostart_switch, self._autostart_actual),
            (self.notify_switch, settings.notifications_enabled),
            (self.reset_reminder_switch, settings.reset_reminder_enabled),
            (self.auto_switch_accounts, settings.auto_switch_enabled),
        ):
            if switch.isChecked() != value:
                switch.blockSignals(True)
                switch.setChecked(value)
                switch.blockSignals(False)
        if settings.auto_switch_enabled:
            self.auto_switch_status_label.setText("当前状态：已开启，当前账号额度用完后会自动切换账号并提醒。")
        else:
            self.auto_switch_status_label.setText("当前状态：已关闭。")

        backup_dir = str(self.controller.backup_manager.backup_root)
        self.backup_dir_label.setText(backup_dir)
        self.backup_dir_label.setToolTip(backup_dir)

        if state.client_running:
            self.client_status_label.setText("Codex 客户端：运行中")
            self.client_status_label.setProperty("color", "success")
            self.client_btn.setEnabled(False)
            self.client_btn.setText("运行中")
        else:
            self.client_status_label.setText("Codex 客户端：未运行")
            self.client_status_label.setProperty("color", "secondary")
            self.client_btn.setEnabled(not state.operation and not state.initializing)
            self.client_btn.setText("启动 Codex 客户端")
        repolish(self.client_status_label)
        if state.client_info.found:
            detail = state.client_info.install_location or state.client_info.exe_path or ""
            self.client_detail_label.setText(f"检测到的客户端：{state.client_info.describe()}" + (f"（{detail}）" if detail else ""))
        else:
            self.client_detail_label.setText("未检测到官方 Codex（OpenAI.Codex）客户端，启动功能不可用。")

        info = state.cli_info
        self.cli_path_label.setText(info.executable or "未检测到 codex-auth")
        self.cli_version_label.setText(info.version or ("未知" if info.available else "—"))
        if state.cli_error is not None and state.cli_error.code == "version_incompatible":
            self.cli_api_label.setText("不兼容（需要升级 codex-auth）")
            self.cli_api_label.setProperty("color", "danger")
        elif state.cli_info.available:
            verified = self.controller.cli.json_api_verified if self.controller.cli is not None else None
            if verified is True:
                self.cli_api_label.setText("已验证（接口版本 1）")
                self.cli_api_label.setProperty("color", "success")
            elif verified is False:
                self.cli_api_label.setText("不可用")
                self.cli_api_label.setProperty("color", "danger")
            else:
                self.cli_api_label.setText("待刷新验证")
                self.cli_api_label.setProperty("color", "secondary")
        else:
            self.cli_api_label.setText("未检测到 codex-auth")
            self.cli_api_label.setProperty("color", "danger")
        repolish(self.cli_api_label)
        self.codex_cli_label.setText(self._detect_codex_cli_text())
        self.data_dir_label.setText(str(self.controller.data_dir))

    def _detect_codex_cli_text(self) -> str:
        from ...core.cli import find_codex_cli

        if getattr(self, "_codex_cli_text", None) is None:
            self._codex_cli_text = find_codex_cli() or "未检测到（账号管理可正常使用，“登录状态”可能显示未知）"
        return self._codex_cli_text

    # -- 事件回调 ---------------------------------------------------------

    def _on_theme_changed(self) -> None:
        value = self.theme_combo.currentData()
        if value:
            self.main_window.apply_theme_setting(value)

    def _on_auto_refresh_toggled(self, checked: bool) -> None:
        self.controller.update_settings(auto_refresh_enabled=checked)

    def _on_interval_changed(self) -> None:
        value = self.interval_combo.currentData()
        if value:
            self.controller.update_settings(auto_refresh_interval=int(value))

    def _on_mode_changed(self) -> None:
        value = self.mode_combo.currentData()
        if value:
            self.controller.update_settings(refresh_mode=value)

    def _on_price_toggled(self, checked: bool) -> None:
        self.controller.update_settings(daily_price_enabled=checked)

    def _on_price_interval_changed(self) -> None:
        value = self.price_interval_combo.currentData()
        if value:
            self.controller.update_settings(daily_price_interval=int(value))

    def _on_minimize_toggled(self, checked: bool) -> None:
        self.controller.update_settings(minimize_to_tray=checked)

    def _on_autostart_toggled(self, checked: bool) -> None:
        try:
            set_autostart(checked)
            self._autostart_actual = checked
            self.controller.update_settings(autostart=checked)
            self.main_window.show_toast("已开启开机自启动" if checked else "已关闭开机自启动")
        except OSError as exc:
            show_error(self.window(), "设置开机自启动失败", "无法写入 Windows 启动项，请检查当前用户权限后重试。")
            self.autostart_switch.blockSignals(True)
            self.autostart_switch.setChecked(is_autostart_enabled())
            self.autostart_switch.blockSignals(False)

    def _on_notify_toggled(self, checked: bool) -> None:
        self.controller.update_settings(notifications_enabled=checked)

    def _on_reset_reminder_toggled(self, checked: bool) -> None:
        self.controller.update_settings(reset_reminder_enabled=checked)

    def _on_auto_switch_accounts_toggled(self, checked: bool) -> None:
        self.controller.update_settings(auto_switch_enabled=checked)

    def _open_advanced(self) -> None:
        dialog = AdvancedSettingsDialog(self.controller, self)
        dialog.exec()
        if dialog.applied:
            self.main_window.show_toast("已保存 codex-auth 路径，正在重新检测…")

    def _change_backup_dir(self) -> None:
        current = str(self.controller.backup_manager.backup_root)
        chosen = QFileDialog.getExistingDirectory(self.window(), "选择备份存放目录", current)
        if chosen:
            self.controller.update_settings(backup_dir=chosen)
            self.main_window.show_toast("已更新备份目录")

    def _reset_backup_dir(self) -> None:
        self.controller.update_settings(backup_dir="")
        self.main_window.show_toast("已恢复默认备份目录")

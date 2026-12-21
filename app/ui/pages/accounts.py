"""账号管理页：账号列表、添加、切换、重命名、移除、切回上一个账号。"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...controller import AppController
from ...core.models import (
    ACCOUNT_SORT_OPTIONS,
    Account,
    UsageInfo,
    UsageWindow,
    filter_accounts,
    format_percent,
    format_reset_count,
    format_reset_credit_expiry,
    quota_level,
    sort_accounts,
)
from ...core.privacy import mask_text
from ..dialogs import RemoveConfirmDialog, RenameDialog, ResetCreditConfirmDialog
from ..privacy_ui import apply_mosaic
from ..widgets import (
    Avatar,
    Badge,
    Banner,
    Card,
    ElidedLabel,
    EmptyState,
    IconButton,
    make_button,
    make_label,
)
from . import BasePage
from .overview import clear_layout, display_parts

_LEVEL_COLOR = {"good": "success", "low": "warning", "critical": "danger", "unknown": "muted"}
_QUOTA_COL_WIDTH = 76
_RESET_COL_WIDTH = 62
_ACTION_COL_WIDTH = 176


class AccountListRow(Card):
    def __init__(self, account: Account, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent, active=account.active, padding=14, spacing=8)
        self.account = account
        self.controller = controller
        now = time.time()

        row = QHBoxLayout()
        row.setSpacing(8)
        avatar = Avatar(mask_text(account.display_name) or "?", 36)
        apply_mosaic(avatar)
        row.addWidget(avatar, 0, Qt.AlignmentFlag.AlignVCenter)

        title, subtitle = display_parts(account)
        if account.alias and account.account_name and account.account_name != account.alias:
            masked_name = mask_text(account.account_name) or ""
            subtitle = f"{masked_name} · {subtitle}" if account.email else masked_name
        col = QVBoxLayout()
        col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self.name_label = ElidedLabel(title, "cardTitle")
        apply_mosaic(self.name_label)
        name_row.addWidget(self.name_label, 1)
        if account.active:
            name_row.addWidget(Badge("当前使用", "accent"))
        name_row.addWidget(Badge(account.plan_label, "outline"))
        col.addLayout(name_row)
        self.sub_label = ElidedLabel(subtitle, "muted")
        apply_mosaic(self.sub_label)
        col.addWidget(self.sub_label)
        row.addLayout(col, 1)

        row.addWidget(self._quota_cell(account.usage.primary, now, "5 小时额度"), 0)
        row.addWidget(self._quota_cell(account.usage.secondary, now, "每周额度"), 0)
        row.addWidget(self._reset_cell(account.usage, now), 0)

        busy = bool(controller.state.operation) or controller.state.refreshing
        actions = QHBoxLayout()
        actions.setSpacing(4)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addStretch(1)
        if account.active:
            in_use = make_button("使用中", size="sm")
            in_use.setEnabled(False)
            in_use.setToolTip("这是当前正在使用的账号")
            actions.addWidget(in_use)
        else:
            switch_btn = make_button("切换", icon_name="switch", variant="primary", size="sm", on_click=self._switch)
            switch_btn.setEnabled(not busy and controller.state.cli_ready)
            actions.addWidget(switch_btn)
        reset_count = account.usage.available_reset_count
        reset_available = reset_count is not None and reset_count > 0
        if reset_available:
            reset_tip = "使用 1 次重置额度（需二次确认）"
        elif reset_count == 0:
            reset_tip = "没有可用的重置额度"
        else:
            reset_tip = "暂未获取到可用重置额度信息，请先刷新数据"
        self.reset_btn = IconButton("reset", reset_tip, on_click=self._reset)
        self.reset_btn.setEnabled(not busy and controller.state.cli_ready and reset_available)
        actions.addWidget(self.reset_btn)
        rename_btn = IconButton("edit", "修改昵称", on_click=self._rename)
        rename_btn.setEnabled(not busy and controller.state.cli_ready)
        remove_btn = IconButton("trash", "移除账号", tone="danger", variant="danger", on_click=self._remove)
        remove_btn.setEnabled(not busy and controller.state.cli_ready)
        actions.addWidget(rename_btn)
        actions.addWidget(remove_btn)
        action_wrap = QWidget()
        action_wrap.setFixedWidth(_ACTION_COL_WIDTH)
        action_wrap.setLayout(actions)
        row.addWidget(action_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        self.vbox.addLayout(row)

    @staticmethod
    def _quota_cell(window: UsageWindow | None, now: float, title: str) -> QWidget:
        remaining = window.remaining_percent if window is not None else None
        stale = window.is_stale(now) if window is not None else False
        wrap = QWidget()
        wrap.setFixedWidth(_QUOTA_COL_WIDTH)
        box = QVBoxLayout(wrap)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(make_label(title, "muted"))
        if remaining is None:
            text, color, tip = "未知", "muted", "暂未获取到用量数据"
        elif stale:
            text, color, tip = format_percent(remaining), "muted", "用量数据已过期（已超过重置时间），请刷新数据"
        else:
            text = format_percent(remaining)
            color = _LEVEL_COLOR.get(quota_level(remaining), "secondary")
            tip = "剩余额度"
        value = make_label(text, "value")
        value.setProperty("color", color)
        value.setToolTip(tip)
        box.addWidget(value)
        return wrap

    @staticmethod
    def _reset_cell(usage: UsageInfo, now: float) -> QWidget:
        count = usage.available_reset_count
        wrap = QWidget()
        wrap.setFixedWidth(_RESET_COL_WIDTH)
        box = QVBoxLayout(wrap)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(make_label("可用重置", "muted"))
        if count is None:
            text, color, tip = "未知", "muted", "暂未获取到可用重置额度信息，请先刷新数据"
        elif count <= 0:
            text, color, tip = "0 次", "muted", "没有可用的重置额度"
        else:
            text, color = format_reset_count(count), "warning"
            earliest = usage.next_reset_credit
            if earliest is not None:
                expiry = format_reset_credit_expiry(earliest.expires_at, now)
                tip = f"可用重置额度：{count} 次\n最早到期：{expiry}"
            else:
                tip = f"可用重置额度：{count} 次\n最早到期：未知"
        value = make_label(text, "value")
        value.setProperty("color", color)
        value.setToolTip(tip)
        box.addWidget(value)
        return wrap

    def _switch(self) -> None:
        self.controller.switch_to_account(self.account.account_key)

    def _rename(self) -> None:
        dialog = RenameDialog(self.account, self.window())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controller.rename_account(self.account, dialog.value())

    def _remove(self) -> None:
        dialog = RemoveConfirmDialog(self.account, self.window())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controller.remove_account(self.account)

    def _reset(self) -> None:
        dialog = ResetCreditConfirmDialog(self.account, self.window())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controller.reset_account(self.account)


class AccountsPage(BasePage):
    def __init__(self, controller: AppController, main_window, parent: QWidget | None = None):
        super().__init__(controller, main_window, parent)
        self._filter_query = ""
        self._sort_key = "default"
        self.refresh_active_btn = make_button(
            "仅刷新当前",
            icon_name="refresh",
            tooltip="只刷新当前账号的用量数据（codex-auth list --active），其他账号沿用上次数据",
            on_click=lambda: controller.refresh_async(manual=True, active_only=True),
        )
        self.refresh_btn = make_button("刷新", icon_name="refresh", on_click=lambda: controller.refresh_async(manual=True))
        self.add_btn = make_button("添加账号", icon_name="plus", variant="primary", on_click=main_window.open_login_dialog)
        self.root_layout.addWidget(
            self.build_header(
                "账号管理",
                "管理本机保存的 Codex 账号，支持切换、重命名与移除",
                [self.refresh_active_btn, self.refresh_btn, self.add_btn],
            )
        )

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName("scrollContent")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 6, 4)
        self.content_layout.setSpacing(10)

        self.banner_holder = QWidget()
        self.banner_layout = QVBoxLayout(self.banner_holder)
        self.banner_layout.setContentsMargins(0, 0, 0, 0)
        self.banner_layout.setSpacing(8)
        self.content_layout.addWidget(self.banner_holder)

        self.section_holder = QWidget()
        section_row = QHBoxLayout(self.section_holder)
        section_row.setContentsMargins(0, 4, 0, 0)
        section_row.setSpacing(8)
        section_row.addWidget(make_label("已保存的账号", "sectionTitle"))
        self.count_label = make_label("", "muted")
        section_row.addWidget(self.count_label)
        section_row.addStretch(1)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选账号（昵称 / 邮箱 / 订阅）")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setFixedWidth(190)
        self.filter_edit.textChanged.connect(self._on_filter_changed)
        section_row.addWidget(self.filter_edit)
        self.sort_combo = QComboBox()
        for key, label in ACCOUNT_SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.setFixedWidth(170)
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        section_row.addWidget(self.sort_combo)
        self.prev_btn = make_button(
            "切回上一个账号", icon_name="undo", size="sm", on_click=controller.switch_previous_account
        )
        section_row.addWidget(self.prev_btn)
        self.content_layout.addWidget(self.section_holder)

        self.column_header = QWidget()
        header_row = QHBoxLayout(self.column_header)
        header_row.setContentsMargins(14, 0, 14, 0)
        header_row.setSpacing(8)
        header_row.addSpacing(36)
        header_row.addWidget(make_label("账号", "muted"), 1)
        for text in ("5 小时额度", "每周额度"):
            col = make_label(text, "muted")
            col.setFixedWidth(_QUOTA_COL_WIDTH)
            header_row.addWidget(col)
        reset_head = make_label("可用重置", "muted")
        reset_head.setFixedWidth(_RESET_COL_WIDTH)
        header_row.addWidget(reset_head)
        action_head = make_label("操作", "muted")
        action_head.setFixedWidth(_ACTION_COL_WIDTH)
        action_head.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(action_head)
        self.content_layout.addWidget(self.column_header)

        self.rows_holder = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_holder)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(8)
        self.content_layout.addWidget(self.rows_holder)

        self.no_match_holder = QWidget()
        no_match_layout = QVBoxLayout(self.no_match_holder)
        no_match_layout.setContentsMargins(0, 18, 0, 18)
        self.no_match_label = make_label("没有匹配的账号，请调整筛选关键词。", "muted")
        self.no_match_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        no_match_layout.addWidget(self.no_match_label)
        self.no_match_holder.setVisible(False)
        self.content_layout.addWidget(self.no_match_holder)

        self.empty_holder = QWidget()
        empty_layout = QVBoxLayout(self.empty_holder)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.addWidget(
            EmptyState(
                "accounts",
                "还没有保存的账号",
                "点击“添加账号”通过官方 codex-auth 登录命令添加 ChatGPT 账号；已保存的账号会显示在这里。",
                "添加账号",
                main_window.open_login_dialog,
            )
        )
        self.content_layout.addWidget(self.empty_holder)
        self.content_layout.addStretch(1)

        self.scroll.setWidget(self.content)
        self.root_layout.addWidget(self.scroll, 1)

        controller.state_changed.connect(self.refresh_ui)
        self.refresh_ui()

    def on_show(self) -> None:
        self.refresh_ui()

    def _on_filter_changed(self, text: str) -> None:
        self._filter_query = text
        self.refresh_ui()

    def _on_sort_changed(self) -> None:
        self._sort_key = self.sort_combo.currentData() or "default"
        self.refresh_ui()

    def refresh_ui(self) -> None:
        state = self.controller.state
        self.refresh_active_btn.setEnabled(state.cli_ready and not state.operation and not state.refreshing)
        self.refresh_btn.setEnabled(state.cli_ready and not state.operation and not state.refreshing)
        self.add_btn.setEnabled(state.cli_ready and not state.operation)

        clear_layout(self.banner_layout)
        if state.cli_error is not None:
            self.banner_layout.addWidget(Banner(state.cli_error.user_message(), tone="danger"))
        elif state.last_refresh_error:
            prefix = "刷新失败，当前显示的是上次缓存数据：" if state.accounts is not None else "刷新失败："
            self.banner_layout.addWidget(
                Banner(
                    f"{prefix}{state.last_refresh_error}",
                    tone="danger",
                    action_text="重试",
                    on_action=lambda: self.controller.refresh_async(manual=True),
                )
            )
        elif state.refresh_warning:
            self.banner_layout.addWidget(Banner(state.refresh_warning, tone="warning"))

        all_accounts = list(state.accounts.accounts) if state.accounts is not None else []
        has_accounts = bool(all_accounts)
        filtered = filter_accounts(all_accounts, self._filter_query)
        accounts = sort_accounts(filtered, self._sort_key)
        filtering = bool(self._filter_query.strip())
        self.section_holder.setVisible(has_accounts)
        self.column_header.setVisible(has_accounts and bool(accounts))
        self.rows_holder.setVisible(has_accounts and bool(accounts))
        self.no_match_holder.setVisible(has_accounts and not accounts)
        self.empty_holder.setVisible(not has_accounts and state.cli_error is None)
        if filtering:
            self.count_label.setText(f"显示 {len(accounts)} / 共 {len(all_accounts)} 个")
        else:
            self.count_label.setText(f"共 {len(all_accounts)} 个")
        self.prev_btn.setEnabled(has_accounts and not state.operation and not state.refreshing and state.cli_ready)

        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        for account in accounts:
            self.rows_layout.addWidget(AccountListRow(account, self.controller, self.rows_holder))

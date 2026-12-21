"""总览页：当前账号、运行状态、各账号额度卡片与底部状态栏。"""

from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...controller import AppController, AppState
from ...core.priceai import DailyAccountPrice, PRICEAI_PRODUCT_URL, format_price
from ...core.privacy import mask_text
from ...core.models import (
    ACCOUNT_SORT_OPTIONS,
    Account,
    UsageWindow,
    filter_accounts,
    format_countdown,
    format_local,
    format_percent,
    format_plan_expiry,
    format_reset_at,
    format_reset_count,
    format_reset_credit_expiry,
    format_source,
    quota_level,
    sort_accounts,
    window_title,
)
from .. import icons
from ..dialogs import RemoveConfirmDialog, RenameDialog, ResetCreditConfirmDialog
from ..privacy_ui import apply_mosaic
from ..widgets import (
    Avatar,
    Badge,
    Banner,
    Card,
    ClickableFrame,
    Dot,
    ElidedLabel,
    FlowLayout,
    QuotaBar,
    Separator,
    make_button,
    make_label,
    repolish,
)
from . import BasePage

_LEVEL_COLOR = {"good": "success", "low": "warning", "critical": "danger", "unknown": "muted"}


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def display_parts(account: Account) -> tuple[str, str]:
    """返回 (标题, 副标题)：标题优先昵称/账号名，其次邮箱；未设置昵称时明确提示。开启打码时返回打码文本。"""
    has_nickname = bool(account.alias or account.account_name)
    title = account.alias or account.account_name or account.email or "未知账号"
    if has_nickname:
        subtitle = account.email or "（无邮箱）"
    else:
        subtitle = "未设置昵称" if account.email else "（无邮箱）"
    return mask_text(title) or "未知账号", mask_text(subtitle) or subtitle


class DailyPriceCard(ClickableFrame):
    """总览页右下角：日抛账号最低价（数据来自 PriceAI，点击跳转）。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("priceCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(216)
        self.setToolTip("数据来自 PriceAI Price Radar（github.com/dimthink/PriceAI），点击打开 priceai.cc 查看实时价格")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)
        icon = QLabel()
        icons.bind_icon(icon, "tag", "warning", 16)
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(1)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        title_row.addWidget(make_label("日抛账号最低价", "small"))
        title_row.addStretch(1)
        self.source_label = make_label("PriceAI", "muted")
        title_row.addWidget(self.source_label)
        col.addLayout(title_row)
        self.price_label = make_label("正在获取…", "cardTitle")
        self.price_label.setProperty("color", "muted")
        col.addWidget(self.price_label)
        row.addLayout(col, 1)
        arrow = QLabel()
        icons.bind_icon(arrow, "external", "muted", 14)
        row.addWidget(arrow, 0, Qt.AlignmentFlag.AlignVCenter)
        self.clicked.connect(self._open_priceai)

    def _open_priceai(self) -> None:
        QDesktopServices.openUrl(QUrl(PRICEAI_PRODUCT_URL))

    def update_state(self, price: DailyAccountPrice | None, loading: bool) -> None:
        if loading and (price is None or not price.available):
            self.source_label.setText("PriceAI")
            self.price_label.setText("正在获取…")
            self.price_label.setProperty("color", "muted")
            repolish(self.price_label)
            return
        if price is not None and price.available:
            self.price_label.setText(f"{format_price(price.lowest_price, price.currency)} 起")
            self.price_label.setProperty("color", "muted" if price.stale else "warning")
            self.source_label.setText("PriceAI")
            tip_lines = [
                "日抛账号当前参考最低价",
                "数据来源：PriceAI Price Radar",
                "商品：ChatGPT Plus 试用订阅",
            ]
            if price.stale:
                tip_lines.append("当前快照可能已过期，点击可查看实时价格")
            if price.offer_title:
                tip_lines.append(f"最低价报价：{price.offer_title}")
            if price.generated_at:
                tip_lines.append(f"快照生成时间：{price.generated_at}")
            self.price_label.setToolTip("\n".join(tip_lines))
        else:
            self.source_label.setText("PriceAI")
            self.price_label.setText("未知")
            self.price_label.setProperty("color", "muted")
            tip = "暂时无法获取日抛账号价格；点击仍可打开 PriceAI 查看"
            if price is not None and price.error:
                tip = f"{price.error}；点击仍可打开 PriceAI 查看"
            self.price_label.setToolTip(tip)
        repolish(self.price_label)


def _status_chip(dot_tone: str, text: str, color: str | None = None) -> QWidget:
    widget = QWidget()
    row = QHBoxLayout(widget)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(5)
    row.addWidget(Dot(dot_tone, 7), 0, Qt.AlignmentFlag.AlignVCenter)
    label = make_label(text, "small")
    if color:
        label.setProperty("color", color)
    row.addWidget(label)
    return widget


class AccountQuotaCard(Card):
    """单个账号的额度卡片；自动刷新时优先原地更新，避免整页重建。"""

    def __init__(self, account: Account, controller: AppController, parent: QWidget | None = None):
        super().__init__(parent, active=account.active, padding=16, spacing=10)
        self.account = account
        self.controller = controller
        self.setMinimumWidth(336)
        self.setMaximumWidth(336)
        self._updaters: list[Callable[[float], None]] = []
        self._sync_snapshot: tuple | None = None
        self._build_ui()
        self._remember_snapshot()

    def _snapshot(self, account: Account, controller: AppController) -> tuple:
        state = controller.state
        return (
            account,
            bool(state.operation),
            bool(state.refreshing),
            bool(state.cli_ready),
            bool(state.privacy_masked),
        )

    def _remember_snapshot(self) -> None:
        self._sync_snapshot = self._snapshot(self.account, self.controller)

    def sync_account(self, account: Account, controller: AppController) -> None:
        """账号或按钮可用状态变化时更新卡片内容；无变化则跳过。"""
        self.controller = controller
        snapshot = self._snapshot(account, controller)
        if snapshot == self._sync_snapshot:
            return
        self.account = account
        self.set_active(account.active)
        clear_layout(self.vbox)
        self._updaters.clear()
        self._build_ui()
        self._remember_snapshot()

    def _build_ui(self) -> None:
        account = self.account
        controller = self.controller
        now = time.time()

        title, subtitle = display_parts(account)
        top = QHBoxLayout()
        top.setSpacing(10)
        avatar = Avatar(mask_text(account.display_name) or "?", 34)
        apply_mosaic(avatar)
        top.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self.name_label = ElidedLabel(title, "cardTitle")
        apply_mosaic(self.name_label)
        name_row.addWidget(self.name_label, 1)
        if account.active:
            name_row.addWidget(Badge("当前使用", "accent"))
        col.addLayout(name_row)
        self.sub_label = ElidedLabel(subtitle, "muted")
        apply_mosaic(self.sub_label)
        col.addWidget(self.sub_label)
        top.addLayout(col, 1)
        top.addWidget(Badge(account.plan_label, "outline"), 0, Qt.AlignmentFlag.AlignTop)
        self.vbox.addLayout(top)
        self.vbox.addWidget(Separator())

        self.vbox.addLayout(self._build_quota_block(account.usage.primary, "5 小时额度", now))
        self.vbox.addLayout(self._build_quota_block(account.usage.secondary, "每周额度", now))

        info_row = QHBoxLayout()
        info_row.setSpacing(16)
        info_row.addWidget(make_label(f"订阅到期：{format_plan_expiry(account.plan_expires_at, now)}", "small"))
        updated = format_local(account.usage.updated_at, "%m-%d %H:%M") or "未知"
        info_row.addWidget(make_label(f"用量更新：{updated}", "small"))
        info_row.addStretch(1)
        self.vbox.addLayout(info_row)

        reset_count = account.usage.available_reset_count
        reset_available = reset_count is not None and reset_count > 0
        reset_col = QVBoxLayout()
        reset_col.setSpacing(1)
        reset_title = make_label(f"可用重置：{format_reset_count(reset_count)}", "small")
        reset_title.setProperty("color", "warning" if reset_available else "muted")
        reset_col.addWidget(reset_title)
        earliest_credit = account.usage.next_reset_credit
        if earliest_credit is not None:
            expiry_text = format_reset_credit_expiry(earliest_credit.expires_at, now)
            expiry_label = make_label(f"最早到期：{expiry_text}", "muted")
            expiry_label.setToolTip(f"最早到期的可用重置额度：{expiry_text}")
            reset_col.addWidget(expiry_label)
        elif reset_available:
            reset_col.addWidget(make_label("最早到期：未知", "muted"))
        reset_row = QHBoxLayout()
        reset_row.setSpacing(6)
        reset_row.addLayout(reset_col, 1)
        self.reset_btn = make_button("使用重置", icon_name="reset", size="sm", on_click=self._reset)
        if reset_available:
            self.reset_btn.setToolTip("手动使用 1 次最早过期的重置额度（需二次确认）")
        elif reset_count == 0:
            self.reset_btn.setToolTip("没有可用的重置额度")
        else:
            self.reset_btn.setToolTip("暂未获取到可用重置额度信息，请先刷新数据")
        reset_row.addWidget(self.reset_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.vbox.addLayout(reset_row)

        warning = account.login_warning()
        if warning:
            warn_row = QHBoxLayout()
            warn_row.setSpacing(6)
            warn_icon = QLabel()
            icons.bind_icon(warn_icon, "alert", "warning", 14)
            warn_row.addWidget(warn_icon, 0, Qt.AlignmentFlag.AlignTop)
            warn_label = make_label(f"用量刷新失败：{warning}", "small", wrap=True)
            warn_label.setProperty("color", "warning")
            warn_row.addWidget(warn_label, 1)
            self.vbox.addLayout(warn_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        operation = controller.state.operation
        busy = bool(operation) or controller.state.refreshing
        self.reset_btn.setEnabled(reset_available and not busy and controller.state.cli_ready)
        if account.active:
            switch_btn = make_button("当前使用中", icon_name="check", size="sm")
            switch_btn.setEnabled(False)
        else:
            switch_btn = make_button("切换到此账号", icon_name="switch", variant="primary", size="sm", on_click=self._switch)
            switch_btn.setEnabled(not busy and controller.state.cli_ready)
        self.rename_btn = make_button("重命名", icon_name="edit", size="sm", variant="ghost", on_click=self._rename)
        self.remove_btn = make_button("移除", icon_name="trash", size="sm", variant="danger", on_click=self._remove)
        self.rename_btn.setEnabled(not busy and controller.state.cli_ready)
        self.remove_btn.setEnabled(not busy and controller.state.cli_ready)
        btn_row.addWidget(switch_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.rename_btn)
        btn_row.addWidget(self.remove_btn)
        self.vbox.addLayout(btn_row)

    def _build_quota_block(self, window: UsageWindow | None, fallback: str, now: float) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(5)
        title = window_title(window, fallback)
        remaining = window.remaining_percent if window is not None else None
        level = quota_level(remaining)
        stale = window.is_stale(now) if window is not None else False

        header = QHBoxLayout()
        header.addWidget(make_label(title, "small"))
        header.addStretch(1)
        value_label = make_label("", "value")
        color_name = "muted" if (remaining is None or stale) else _LEVEL_COLOR.get(level, "secondary")
        value_label.setProperty("color", color_name)
        header.addWidget(value_label)
        box.addLayout(header)

        bar = QuotaBar()
        bar.set_state(remaining, "unknown" if stale else level, stale)
        box.addWidget(bar)

        reset_label = make_label("", "muted")
        box.addWidget(reset_label)

        state = {"stale": stale, "remaining": remaining, "level": level, "window": window}

        def apply(now_ts: float) -> None:
            win = state["window"]
            remaining_now = state["remaining"]
            if remaining_now is None:
                value_label.setText("未知")
            else:
                value_label.setText(f"剩余 {format_percent(remaining_now)}")
            reset_label.setText(_reset_text(win, now_ts))
            stale_now = win.is_stale(now_ts) if win is not None else False
            if stale_now != state["stale"]:
                state["stale"] = stale_now
                bar.set_state(remaining_now, "unknown" if stale_now else state["level"], stale_now)
                value_label.setProperty(
                    "color",
                    "muted" if (remaining_now is None or stale_now) else _LEVEL_COLOR.get(state["level"], "secondary"),
                )
                repolish(value_label)

        apply(now)
        self._updaters.append(apply)
        return box

    def update_countdown(self, now: float) -> None:
        for updater in self._updaters:
            updater(now)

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


def _reset_text(window: UsageWindow | None, now: float) -> str:
    if window is None or window.resets_at is None:
        return "恢复时间：未知"
    if window.resets_at <= now:
        return f"重置于 {format_reset_at(window.resets_at)} · 已到重置时间（数据待刷新）"
    return f"重置于 {format_reset_at(window.resets_at)} · {format_countdown(window.resets_at, now)}"


def _format_interval(seconds: int) -> str:
    if seconds % 60 == 0 and seconds < 3600:
        return f"{seconds // 60} 分钟"
    if seconds % 3600 == 0:
        return f"{seconds // 3600} 小时"
    return f"{seconds} 秒"


class OverviewPage(BasePage):
    def __init__(self, controller: AppController, main_window, parent: QWidget | None = None):
        super().__init__(controller, main_window, parent)
        self._cards: list[AccountQuotaCard] = []
        self._filter_query = ""
        self._sort_key = "default"
        self._hero_signature: tuple | None = None
        self._banner_signature: tuple | None = None

        self.refresh_active_btn = make_button(
            "仅刷新当前",
            icon_name="refresh",
            tooltip="只刷新当前账号的用量数据（codex-auth list --active），其他账号沿用上次数据",
            on_click=self._manual_refresh_active,
        )
        self.refresh_btn = make_button("刷新数据", icon_name="refresh", variant="primary", on_click=self._manual_refresh)
        self.prev_btn = make_button("切回上一个账号", icon_name="undo", on_click=self._switch_previous)
        self.root_layout.addWidget(
            self.build_header(
                "总览",
                "当前账号、运行状态与各账号剩余额度",
                [self.prev_btn, self.refresh_active_btn, self.refresh_btn],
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
        self.content_layout.setSpacing(14)

        self.hero_holder = QWidget()
        self.hero_layout = QVBoxLayout(self.hero_holder)
        self.hero_layout.setContentsMargins(0, 0, 0, 0)
        self.hero_layout.setSpacing(10)
        self.content_layout.addWidget(self.hero_holder)

        self.banner_holder = QWidget()
        self.banner_layout = QVBoxLayout(self.banner_holder)
        self.banner_layout.setContentsMargins(0, 0, 0, 0)
        self.banner_layout.setSpacing(8)
        self.content_layout.addWidget(self.banner_holder)

        self.section_holder = QWidget()
        section_row = QHBoxLayout(self.section_holder)
        section_row.setContentsMargins(0, 4, 0, 0)
        section_row.setSpacing(8)
        section_row.addWidget(make_label("账号额度", "sectionTitle"))
        self.count_label = make_label("", "muted")
        section_row.addWidget(self.count_label)
        section_row.addStretch(1)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选账号")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setFixedWidth(140)
        self.filter_edit.setToolTip("按昵称、账号名、邮箱或订阅类型筛选账号卡片")
        self.filter_edit.textChanged.connect(self._on_filter_changed)
        section_row.addWidget(self.filter_edit)
        self.sort_combo = QComboBox()
        for key, label in ACCOUNT_SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.setFixedWidth(160)
        self.sort_combo.setToolTip("按剩余额度或可用重置数量排序")
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        section_row.addWidget(self.sort_combo)
        self.auto_label = make_label("", "muted")
        section_row.addWidget(self.auto_label)
        self.content_layout.addWidget(self.section_holder)

        self.cards_holder = QWidget()
        self.flow = FlowLayout(self.cards_holder, 14, 14)
        self.content_layout.addWidget(self.cards_holder)
        self.no_match_label = make_label("没有匹配的账号，请调整筛选关键词。", "muted")
        self.no_match_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_match_label.setVisible(False)
        self.content_layout.addWidget(self.no_match_label)
        self.content_layout.addStretch(1)

        self.scroll.setWidget(self.content)
        self.root_layout.addWidget(self.scroll, 1)

        # 右下角价格卡片（默认关闭，可在设置中开启）
        self.price_holder = QWidget()
        price_row = QHBoxLayout(self.price_holder)
        price_row.setContentsMargins(0, 8, 0, 8)
        price_row.addStretch(1)
        self.price_card = DailyPriceCard(self.price_holder)
        price_row.addWidget(self.price_card, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self.price_holder.setVisible(False)
        self.root_layout.addWidget(self.price_holder)

        # 底部状态栏
        status_bar = QFrame()
        status_bar.setObjectName("statusBar")
        status_row = QHBoxLayout(status_bar)
        status_row.setContentsMargins(2, 10, 2, 0)
        status_row.setSpacing(8)
        self.status_dot = Dot("muted", 7)
        status_row.addWidget(self.status_dot)
        self.status_label = make_label("就绪", "small")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        self.cli_label = make_label("codex-auth —", "small")
        status_row.addWidget(self.cli_label)
        divider = make_label("·", "muted")
        status_row.addWidget(divider)
        self.updated_label = make_label("数据更新于 未知", "small")
        status_row.addWidget(self.updated_label)
        self.root_layout.addWidget(status_bar)

        controller.state_changed.connect(self.refresh_ui)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

        self.refresh_ui()

    # -- 交互 -------------------------------------------------------------

    def _manual_refresh(self) -> None:
        if self.controller.settings.daily_price_enabled:
            self.controller.refresh_daily_price_async()
        self.controller.refresh_async(manual=True)

    def _manual_refresh_active(self) -> None:
        self.controller.refresh_async(manual=True, active_only=True)

    def _on_filter_changed(self, text: str) -> None:
        self._filter_query = text
        self.refresh_ui()

    def _on_sort_changed(self) -> None:
        self._sort_key = self.sort_combo.currentData() or "default"
        self.refresh_ui()

    def _switch_previous(self) -> None:
        self.controller.switch_previous_account()

    def _on_tick(self) -> None:
        now = time.time()
        for card in self._cards:
            try:
                card.update_countdown(now)
            except RuntimeError:
                continue

    def on_show(self) -> None:
        self.controller.refresh_client_status()
        self.refresh_ui()

    def on_theme_changed(self) -> None:
        self.refresh_ui()

    # -- 刷新界面 ---------------------------------------------------------

    def refresh_ui(self) -> None:
        state = self.controller.state
        has_accounts = bool(state.accounts and state.accounts.accounts)
        has_active = bool(state.accounts and state.accounts.active_account is not None)
        busy = state.refreshing or bool(state.operation)
        self.refresh_btn.setEnabled(state.cli_ready and not busy)
        self.refresh_btn.setText("刷新中…" if state.refreshing else "刷新数据")
        self.refresh_active_btn.setEnabled(state.cli_ready and has_active and not busy)
        self.prev_btn.setEnabled(state.cli_ready and has_accounts and not busy)

        price_enabled = bool(self.controller.settings.daily_price_enabled)
        self.price_holder.setVisible(price_enabled)
        if price_enabled:
            self.price_card.update_state(state.daily_price, state.daily_price_loading)
        self._sync_hero(state)
        self._sync_banners(state)
        self._sync_cards(state)

        settings = self.controller.settings
        if settings.auto_refresh_enabled:
            self.auto_label.setText(f"自动刷新：每 {_format_interval(settings.auto_refresh_interval)}（低频）")
        else:
            self.auto_label.setText("自动刷新：已关闭")

        # 状态栏
        self.status_label.setText(state.status_text)
        if state.initializing or state.refreshing or state.operation:
            self.status_dot.set_tone("accent")
        elif state.cli_error is not None or state.last_refresh_error:
            self.status_dot.set_tone("danger")
        elif state.refresh_warning:
            self.status_dot.set_tone("warning")
        else:
            self.status_dot.set_tone("success")

        if state.cli_info.available:
            version = state.cli_info.version or "版本未知"
            self.cli_label.setText(f"codex-auth {version}")
            self.cli_label.setToolTip(state.cli_info.executable or "")
        else:
            self.cli_label.setText("codex-auth 未连接")
            self.cli_label.setToolTip("")
        if state.last_refresh_at:
            self.updated_label.setText(f"数据更新于 {format_local(state.last_refresh_at, '%H:%M:%S')}")
        else:
            self.updated_label.setText("数据更新于 未知")

    def _hero_signature_for(self, state: AppState) -> tuple:
        if state.cli_error is not None:
            error = state.cli_error
            return ("error", getattr(error, "code", None), error.user_message(), error.technical_detail())
        if state.accounts is None:
            return ("loading" if (state.initializing or state.refreshing) else "no_data",)
        accounts = state.accounts
        active = accounts.active_account
        if active is None and not accounts.accounts:
            return ("no_accounts",)
        if active is None:
            return ("no_active",)
        return (
            "active",
            active.account_key,
            display_parts(active),
            active.plan_label,
            state.login_status.logged_in,
            state.login_status.label,
            state.client_running,
            active.usage.source,
            state.last_refresh_at,
            state.operation,
            state.initializing,
            state.privacy_masked,
        )

    def _sync_hero(self, state: AppState) -> None:
        signature = self._hero_signature_for(state)
        if signature == self._hero_signature:
            return
        self._hero_signature = signature
        self._rebuild_hero(state)

    def _banner_signature_for(self, state: AppState) -> tuple:
        return (state.last_refresh_error, state.refresh_warning, state.accounts is not None)

    def _sync_banners(self, state: AppState) -> None:
        signature = self._banner_signature_for(state)
        if signature == self._banner_signature:
            return
        self._banner_signature = signature
        self._rebuild_banners(state)

    def _rebuild_hero(self, state: AppState) -> None:
        clear_layout(self.hero_layout)
        if state.cli_error is not None:
            self.hero_layout.addWidget(self._error_hero(state))
            return
        if state.accounts is None:
            card = Card(padding=20, spacing=8)
            title = "正在读取账号数据…" if (state.initializing or state.refreshing) else "尚未获取到账号数据"
            card.vbox.addWidget(make_label(title, "cardTitle"))
            card.vbox.addWidget(make_label("正在通过 codex-auth 读取本机保存的账号信息与用量。", "secondary", wrap=True))
            self.hero_layout.addWidget(card)
            return
        accounts = state.accounts
        active = accounts.active_account
        if active is None and not accounts.accounts:
            card = Card(padding=24, spacing=10)
            card.vbox.addWidget(make_label("还没有保存的账号", "cardTitle"))
            card.vbox.addWidget(
                make_label(
                    "通过“添加账号”登录 ChatGPT 账号后，codex-auth 会将其保存在本机，你可以在这里随时切换与查看额度。",
                    "secondary",
                    wrap=True,
                )
            )
            add_btn = make_button("添加账号", icon_name="plus", variant="primary", on_click=self.main_window.open_login_dialog)
            btn_row = QHBoxLayout()
            btn_row.addWidget(add_btn)
            btn_row.addStretch(1)
            card.vbox.addLayout(btn_row)
            self.hero_layout.addWidget(card)
            return
        if active is None:
            card = Card(padding=20, spacing=8)
            card.vbox.addWidget(make_label("未找到当前激活账号", "cardTitle"))
            card.vbox.addWidget(make_label("账号列表中没有激活标记，请点击“刷新数据”或手动切换一个账号。", "secondary", wrap=True))
            self.hero_layout.addWidget(card)
            return

        title, subtitle = display_parts(active)
        card = Card(padding=20, spacing=12)
        top = QHBoxLayout()
        top.setSpacing(14)
        hero_avatar = Avatar(mask_text(active.display_name) or "?", 46)
        apply_mosaic(hero_avatar)
        top.addWidget(hero_avatar, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        hero_name = ElidedLabel(title, "heroName")
        apply_mosaic(hero_name)
        name_row.addWidget(hero_name, 1)
        name_row.addWidget(Badge("当前使用", "accent"))
        name_row.addWidget(Badge(active.plan_label, "outline"))
        col.addLayout(name_row)
        hero_sub = ElidedLabel(subtitle, "secondary")
        apply_mosaic(hero_sub)
        col.addWidget(hero_sub)
        top.addLayout(col, 1)

        self.start_btn = make_button("启动 Codex 客户端", icon_name="play", on_click=self.controller.start_client)
        if state.client_running:
            self.start_btn.setText("Codex 客户端运行中")
            self.start_btn.setEnabled(False)
        else:
            self.start_btn.setEnabled(not state.operation and not state.initializing)
        top.addWidget(self.start_btn, 0, Qt.AlignmentFlag.AlignTop)
        card.vbox.addLayout(top)

        chips = QHBoxLayout()
        chips.setSpacing(14)
        login = state.login_status
        if login.logged_in is True:
            login_tone, login_color = "success", None
        elif login.logged_in is False:
            login_tone, login_color = "danger", "danger"
        else:
            login_tone, login_color = "muted", None
        chips.addWidget(_status_chip(login_tone, f"登录状态：{login.label}", login_color))
        if state.client_running:
            chips.addWidget(_status_chip("success", "Codex 客户端：运行中"))
        else:
            chips.addWidget(_status_chip("muted", "Codex 客户端：未运行"))
        chips.addWidget(_status_chip("muted", f"用量来源：{format_source(active.usage.source)}"))
        chips.addStretch(1)
        card.vbox.addLayout(chips)
        updated = format_local(state.last_refresh_at, "%Y-%m-%d %H:%M:%S") or "未知"
        card.vbox.addWidget(make_label(f"数据更新于 {updated}", "muted"))
        self.hero_layout.addWidget(card)

    def _error_hero(self, state: AppState) -> QWidget:
        card = Card(padding=20, spacing=10)
        row = QHBoxLayout()
        row.setSpacing(14)
        icon_label = QLabel()
        icons.bind_icon(icon_label, "alert", "danger", 28)
        row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(5)
        error = state.cli_error
        title = "无法使用 codex-auth"
        if error is not None and error.code == "version_incompatible":
            title = "codex-auth 版本不兼容"
        col.addWidget(make_label(title, "cardTitle"))
        message = error.user_message() if error is not None else "codex-auth 不可用"
        col.addWidget(make_label(message, "secondary", wrap=True))
        if error is not None and error.code == "cli_not_found":
            hint = "请在 PowerShell 中执行以下命令安装后，点击“重新检测”：\n    npm install -g @loongphy/codex-auth"
        elif error is not None and error.code == "version_incompatible":
            hint = "请在 PowerShell 中执行以下命令升级后，点击“重新检测”：\n    npm install -g @loongphy/codex-auth"
        else:
            hint = "请确认 codex-auth 可正常运行后，点击“重新检测”。"
        hint_label = make_label(hint, "muted", wrap=True)
        hint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(hint_label)
        detail = error.technical_detail() if error is not None else ""
        if detail:
            from ...core.errors import translate_cli_message
            import re

            localized_detail = translate_cli_message(detail)
            if localized_detail:
                detail_text = localized_detail[:300]
            elif re.search(r"[\u4e00-\u9fff]", detail):
                detail_text = detail[:300]
            else:
                detail_text = "详细诊断信息已写入日志，请查看日志或重试。"
            detail_label = make_label(detail_text, "muted", wrap=True)
            detail_label.setProperty("color", "muted")
            col.addWidget(detail_label)
        row.addLayout(col, 1)
        btn = make_button("重新检测", icon_name="refresh", variant="primary", on_click=self.controller.redetect)
        row.addWidget(btn, 0, Qt.AlignmentFlag.AlignTop)
        card.vbox.addLayout(row)
        return card

    def _rebuild_banners(self, state: AppState) -> None:
        clear_layout(self.banner_layout)
        if state.last_refresh_error:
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
            self.banner_layout.addWidget(
                Banner(
                    state.refresh_warning,
                    tone="warning",
                    action_text="重试",
                    on_action=lambda: self.controller.refresh_async(manual=True),
                )
            )

    def _clear_cards(self) -> None:
        while self.flow.count():
            item = self.flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._cards.clear()
        self.flow.invalidate()

    def _sync_cards(self, state: AppState) -> None:
        all_accounts = list(state.accounts.accounts) if state.accounts is not None else []
        has_accounts = bool(all_accounts)
        visible = sort_accounts(filter_accounts(all_accounts, self._filter_query), self._sort_key)
        filtering = bool(self._filter_query.strip())
        if state.accounts is not None:
            if filtering:
                self.count_label.setText(f"显示 {len(visible)} / 共 {len(all_accounts)} 个账号")
            else:
                self.count_label.setText(f"共 {len(all_accounts)} 个账号")
        else:
            self.count_label.setText("")
        self.section_holder.setVisible(has_accounts)
        self.cards_holder.setVisible(has_accounts and bool(visible))
        self.no_match_label.setVisible(has_accounts and not visible)
        if not has_accounts or not visible:
            self._clear_cards()
            return
        existing = {card.account.account_key: card for card in self._cards}
        desired_keys = [account.account_key for account in visible]
        current_keys = [card.account.account_key for card in self._cards]
        if current_keys == desired_keys:
            for card, account in zip(self._cards, visible):
                card.sync_account(account, self.controller)
            return
        # 复用已有卡片控件，只调整顺序并增删差异项，保留滚动位置与控件状态
        while self.flow.count():
            self.flow.takeAt(0)
        desired_set = set(desired_keys)
        new_cards: list[AccountQuotaCard] = []
        for account in visible:
            card = existing.get(account.account_key)
            if card is None:
                card = AccountQuotaCard(account, self.controller, self.cards_holder)
            else:
                card.sync_account(account, self.controller)
            self.flow.addWidget(card)
            new_cards.append(card)
        for key, card in existing.items():
            if key not in desired_set:
                card.setParent(None)
                card.deleteLater()
        self._cards = new_cards
        self.flow.invalidate()
        self.cards_holder.updateGeometry()

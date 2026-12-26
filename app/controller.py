"""应用控制器：状态管理、串行异步任务调度与业务编排。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Qt

from .core.backup import WorkspaceBackupManager
from .core.cli import CliClient, CliInfo, detect_cli
from .core.codex_client import CodexClientController, CodexClientInfo
from .core.errors import (
    CliNotFoundError,
    CodexAuthGuiError,
    VersionIncompatibleError,
    friendly_message,
)
from .core.logging_setup import get_logger
from .core.models import (
    Account,
    AccountList,
    LoginStatus,
    QuotaRecovery,
    RemoveResult,
    ResetResult,
    SwitchResult,
    account_quota_exhausted,
    choose_auto_switch_candidate,
    detect_expiring_reset_credits,
    detect_quota_recovery,
)
from .core import privacy
from .core.priceai import DailyAccountPrice, PriceRadarClient
from .core.redaction import redact_text
from .core.service import AccountService, ListOutcome
from .core.settings import AppSettings, SettingsStore, codex_home_dir

logger = get_logger("controller")


# ---------------------------------------------------------------------------
# 串行后台任务（回调始终在主线程执行）
# ---------------------------------------------------------------------------

class _Job(QRunnable):
    def __init__(self, task_id: int, fn: Callable[[], object], signal):
        super().__init__()
        self._task_id = task_id
        self._fn = fn
        self._signal = signal

    def run(self) -> None:  # noqa: D401
        try:
            result = self._fn()
            self._signal.emit(self._task_id, True, result)
        except BaseException as exc:  # noqa: BLE001 - 需要把异常传回主线程
            self._signal.emit(self._task_id, False, exc)


class TaskRunner(QObject):
    """基于单线程（或多线程）线程池的任务执行器，保证 CLI 操作串行化。"""

    _completed = Signal(int, bool, object)

    def __init__(self, parent: QObject | None = None, max_threads: int = 1):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_threads))
        self._callbacks: dict[int, tuple[Callable | None, Callable | None]] = {}
        self._next_id = 0
        self._completed.connect(self._on_completed, Qt.ConnectionType.QueuedConnection)

    def submit(
        self,
        fn: Callable[[], object],
        on_success: Callable[[object], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> int:
        self._next_id += 1
        task_id = self._next_id
        self._callbacks[task_id] = (on_success, on_error)
        self._pool.start(_Job(task_id, fn, self._completed))
        return task_id

    def _on_completed(self, task_id: int, ok: bool, payload: object) -> None:
        callbacks = self._callbacks.pop(task_id, None)
        if callbacks is None:
            return
        on_success, on_error = callbacks
        try:
            if ok:
                if on_success is not None:
                    on_success(payload)
            else:
                if on_error is not None:
                    on_error(payload)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001
            logger.exception("后台任务回调执行失败")

    def wait_idle(self, timeout_ms: int = 30000) -> bool:
        return self._pool.waitForDone(timeout_ms)


# ---------------------------------------------------------------------------
# 应用状态
# ---------------------------------------------------------------------------

@dataclass
class AppState:
    initializing: bool = True
    cli_info: CliInfo = field(default_factory=CliInfo)
    cli_error: CodexAuthGuiError | None = None
    accounts: AccountList | None = None
    login_status: LoginStatus = field(default_factory=LoginStatus)
    refreshing: bool = False
    last_refresh_error: str | None = None
    last_refresh_error_detail: str | None = None
    refresh_warning: str | None = None
    last_refresh_at: float | None = None
    operation: str | None = None
    client_info: CodexClientInfo = field(default_factory=CodexClientInfo)
    client_running: bool = False
    privacy_masked: bool = False
    daily_price: DailyAccountPrice | None = None
    daily_price_loading: bool = False

    @property
    def cli_ready(self) -> bool:
        return self.cli_info.available and self.cli_error is None

    @property
    def status_text(self) -> str:
        if self.initializing:
            return "正在检测运行环境…"
        if self.operation:
            return self.operation
        if self.refreshing:
            return "正在刷新数据…"
        if self.cli_error is not None:
            return "codex-auth 不可用"
        if self.last_refresh_error:
            return "最近一次刷新失败"
        if self.refresh_warning:
            return "部分数据可能不是最新"
        return "就绪"


# ---------------------------------------------------------------------------
# 控制器
# ---------------------------------------------------------------------------

class AppController(QObject):
    state_changed = Signal()
    switch_succeeded = Signal(object)        # SwitchResult
    account_removed = Signal(object, object)  # Account, RemoveResult
    account_renamed = Signal(object, object)  # Account, str|None
    reset_succeeded = Signal(object, object)  # Account, ResetResult
    operation_failed = Signal(str, str, str)  # title, message, detail
    client_action_done = Signal(str, bool, str)  # action, ok, message
    quota_recovered = Signal(object)         # QuotaRecovery
    reset_credit_expiring = Signal(object)   # ResetCreditReminder
    auto_switched = Signal(object, object)   # 原账号, 新账号
    auto_switch_unavailable = Signal(object)  # 当前已用尽账号
    auto_switch_failed = Signal(object, str)  # 目标账号, 错误信息
    tray_switch_done = Signal(object, bool)  # SwitchResult, auto_restart
    toast_requested = Signal(str, str)       # message, level

    def __init__(
        self,
        settings_store: SettingsStore,
        settings: AppSettings,
        codex_home: Path | None = None,
        client_controller: CodexClientController | None = None,
        price_client: PriceRadarClient | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.settings_store = settings_store
        self.settings = settings.normalized()
        self.data_dir = settings_store.data_dir
        self.codex_home = Path(codex_home) if codex_home is not None else codex_home_dir()
        self.state = AppState()
        privacy.set_enabled(False)
        self.cli_runner = TaskRunner(self, max_threads=1)      # 所有 codex-auth CLI 操作串行
        self.client_runner = TaskRunner(self, max_threads=1)   # 启动/重启客户端
        self.backup_runner = TaskRunner(self, max_threads=1)   # 备份/恢复
        self.price_runner = TaskRunner(self, max_threads=1)    # PriceAI 价格读取
        self.price_client = price_client or PriceRadarClient()
        self.client = client_controller or CodexClientController()
        self.cli: CliClient | None = None
        self.service: AccountService | None = None
        self.backup_manager = WorkspaceBackupManager(
            self.codex_home, Path(self.settings.effective_backup_dir(self.data_dir))
        )

        self._exclusive_count = 0
        self._previous_accounts: AccountList | None = None
        self._refresh_callback: Callable[[bool], None] | None = None
        self._reset_reminder_sent: set[str] = set()
        self._auto_switch_cycle_keys: set[str] = set()
        self._auto_switch_unavailable_notified: set[str] = set()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(False)
        self._refresh_timer.timeout.connect(self._on_auto_refresh_timeout)

        self._price_timer = QTimer(self)
        self._price_timer.setSingleShot(False)
        self._price_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._price_timer.timeout.connect(self._on_price_refresh_timeout)

        self._client_timer = QTimer(self)
        self._client_timer.setInterval(5000)
        self._client_timer.timeout.connect(self.refresh_client_status)

    # -- 状态广播 ---------------------------------------------------------

    def emit_state(self) -> None:
        self.state_changed.emit()

    def update_settings(self, **changes) -> AppSettings:
        was_price_enabled = self.settings.daily_price_enabled
        was_reset_reminder = self.settings.reset_reminder_enabled
        was_auto_switch = self.settings.auto_switch_enabled
        self.settings = replace(self.settings, **changes).normalized()
        try:
            self.settings_store.save(self.settings)
        except OSError as exc:
            logger.warning("保存设置失败：%s", exc)
        self.backup_manager.backup_root = Path(self.settings.effective_backup_dir(self.data_dir))
        self._configure_refresh_timer()
        self._configure_price_timer()
        if self.settings.daily_price_enabled and not was_price_enabled:
            self.refresh_daily_price_async()
        if self.settings.reset_reminder_enabled and not was_reset_reminder:
            self._check_reset_credit_reminders(self.state.accounts)
        if self.settings.auto_switch_enabled != was_auto_switch:
            self._auto_switch_cycle_keys.clear()
            self._auto_switch_unavailable_notified.clear()
        self.emit_state()
        if self.settings.auto_switch_enabled and not was_auto_switch:
            self._maybe_auto_switch(self.state.accounts)
        return self.settings

    # -- 敏感信息打码与日抛价格 ---------------------------------------------

    def set_privacy_masked(self, enabled: bool) -> None:
        """开启/关闭界面敏感信息打码（随机字符替换 + 马赛克）。"""
        enabled = bool(enabled)
        if self.state.privacy_masked == enabled:
            return
        self.state.privacy_masked = enabled
        privacy.set_enabled(enabled)
        self.emit_state()

    def refresh_daily_price_async(self) -> None:
        """异步获取 PriceAI 日抛账号最低价（带缓存与频率限制）。"""
        if not self.settings.daily_price_enabled:
            return
        if self.state.daily_price_loading:
            return
        self.state.daily_price_loading = True
        self.emit_state()
        client = self.price_client

        def on_success(result) -> None:
            self.state.daily_price = result if isinstance(result, DailyAccountPrice) else DailyAccountPrice(
                error="暂时无法获取日抛账号价格"
            )
            self.state.daily_price_loading = False
            self.emit_state()

        def on_error(exc: BaseException) -> None:
            self.state.daily_price = DailyAccountPrice(error="暂时无法获取日抛账号价格")
            self.state.daily_price_loading = False
            self.emit_state()

        self.price_runner.submit(client.fetch_latest, on_success, on_error)

    # -- 初始化与探测 -----------------------------------------------------

    def initialize(self) -> None:
        self.state.initializing = True
        self.state.operation = "正在检测 codex-auth 与 Codex 客户端…"
        self.emit_state()
        if self.settings.daily_price_enabled:
            self.refresh_daily_price_async()

        override = self.settings.codex_auth_path or None

        def task():
            client, info = detect_cli(override)
            client_info = self.client.discover(force=True)
            return client, info, client_info

        self.cli_runner.submit(task, self._on_initialized, self._on_init_failed)

    def initialize_sync(self) -> None:
        """同步初始化（供测试与无事件循环场景使用）。"""
        self.state.initializing = True
        self.state.operation = "正在检测 codex-auth 与 Codex 客户端…"
        self.emit_state()
        if self.settings.daily_price_enabled:
            self.refresh_daily_price_async()
        try:
            client, info = detect_cli(self.settings.codex_auth_path or None)
            client_info = self.client.discover(force=True)
        except Exception as exc:  # noqa: BLE001
            self._on_init_failed(exc)
            return
        self._on_initialized((client, info, client_info))

    def _on_initialized(self, payload) -> None:
        client, info, client_info = payload  # type: ignore[misc]
        self.cli = client
        self.state.cli_info = info
        self.state.client_info = client_info
        self.client.info = client_info
        self.state.client_running = self.client.is_running()
        self.state.initializing = False
        self.state.operation = None
        if self.cli is None:
            self.service = None
            self.state.cli_error = CliNotFoundError()
            logger.warning("未找到 codex-auth")
            self.emit_state()
            return
        self.service = AccountService(self.cli)
        self.state.cli_error = None
        self.emit_state()
        self._configure_refresh_timer()
        self._configure_price_timer()
        self._client_timer.start()
        self.refresh_async(manual=False)

    def _on_init_failed(self, exc: BaseException) -> None:
        self.state.initializing = False
        self.state.operation = None
        self.state.cli_error = exc if isinstance(exc, CodexAuthGuiError) else CliNotFoundError(friendly_message(exc))
        logger.exception("初始化失败", exc_info=exc)
        self.emit_state()

    def redetect(self) -> None:
        """重新检测 codex-auth（设置中的路径变更后调用）。"""
        self.initialize()

    def refresh_client_status(self) -> bool:
        try:
            running = self.client.is_running()
        except Exception:  # noqa: BLE001
            running = False
        if running != self.state.client_running:
            self.state.client_running = running
            self.emit_state()
        return running

    # -- 刷新 -------------------------------------------------------------

    def _configure_refresh_timer(self) -> None:
        self._refresh_timer.stop()
        if self.settings.auto_refresh_enabled:
            interval = max(60, int(self.settings.auto_refresh_interval)) * 1000
            self._refresh_timer.start(interval)

    def _on_auto_refresh_timeout(self) -> None:
        self.refresh_async(manual=False)

    def _configure_price_timer(self) -> None:
        self._price_timer.stop()
        if self.settings.daily_price_enabled:
            interval = max(60, int(self.settings.daily_price_interval)) * 1000
            self._price_timer.start(interval + 200)

    def _on_price_refresh_timeout(self) -> None:
        self.refresh_daily_price_async()

    def refresh_async(
        self,
        manual: bool = False,
        on_complete: Callable[[bool], None] | None = None,
        active_only: bool = False,
    ) -> None:
        if self.service is None:
            if manual:
                self.emit_state()
            if on_complete is not None:
                on_complete(False)
            return
        if self._exclusive_count > 0 or self.state.refreshing or self.state.operation:
            if manual:
                self.emit_state()
            if on_complete is not None:
                on_complete(False)
            return
        self.state.refreshing = True
        if manual:
            self.state.operation = "正在刷新当前账号…" if active_only else "正在刷新数据…"
        else:
            self.state.operation = None
        self._refresh_callback = on_complete
        self.emit_state()

        mode = self.settings.refresh_mode
        service = self.service

        def task():
            outcome = service.list_accounts(mode, active_only=active_only)
            login = service.login_status()
            return outcome, login

        self.cli_runner.submit(
            task,
            lambda payload: self._on_refresh_done(payload, manual),
            lambda exc: self._on_refresh_error(exc, manual),
        )

    @staticmethod
    def collect_usage_warning(accounts: AccountList | None) -> str | None:
        if accounts is None:
            return None
        failures: list[str] = []
        for account in accounts.accounts:
            summary = account.login_warning()
            if summary and summary not in failures:
                failures.append(summary)
        if failures:
            return "用量刷新失败：" + "；".join(failures)
        return None

    def _on_refresh_done(self, payload, manual: bool) -> None:
        outcome, login = payload  # type: ignore[misc]
        assert isinstance(outcome, ListOutcome)
        accounts = outcome.account_list
        previous = self._previous_accounts
        self._previous_accounts = accounts
        self.state.refreshing = False
        self.state.operation = None
        self.state.accounts = accounts
        self.state.login_status = login
        self.state.last_refresh_at = time.time()
        self.state.last_refresh_error = None
        self.state.last_refresh_error_detail = None
        self.state.cli_error = None
        self.state.refresh_warning = outcome.warning or self.collect_usage_warning(accounts)
        self.emit_state()

        if self.settings.notifications_enabled and previous is not None:
            now = time.time()
            for item in detect_quota_recovery(previous, accounts, now):
                self.quota_recovered.emit(item)
        self._check_reset_credit_reminders(accounts)
        callback = self._refresh_callback
        self._refresh_callback = None
        if callback is not None:
            callback(True)
        self._maybe_auto_switch(accounts)

    def _on_refresh_error(self, exc: BaseException, manual: bool) -> None:
        self.state.refreshing = False
        self.state.operation = None
        message = friendly_message(exc)
        detail = redact_text(exc.technical_detail()) if isinstance(exc, CodexAuthGuiError) else ""
        self.state.last_refresh_error = message
        self.state.last_refresh_error_detail = detail or None
        if isinstance(exc, (VersionIncompatibleError, CliNotFoundError)):
            self.state.cli_error = exc
        self.emit_state()
        if manual:
            self.operation_failed.emit("刷新失败", message, detail)
        callback = self._refresh_callback
        self._refresh_callback = None
        if callback is not None:
            callback(False)

    def _check_reset_credit_reminders(self, accounts: AccountList | None) -> None:
        """对即将到期的重置额度发出一次提醒，同一张卡本次会话内只提醒一次。"""
        if accounts is None:
            return
        active_keys = {
            f"{account.account_key}|{card.id or int(card.expires_timestamp)}"
            for account in accounts.accounts
            for card in account.usage.available_reset_cards
            if card.expires_timestamp is not None
        }
        self._reset_reminder_sent &= active_keys
        if not self.settings.reset_reminder_enabled:
            return
        for reminder in detect_expiring_reset_credits(accounts, time.time()):
            if reminder.dedupe_key in self._reset_reminder_sent:
                continue
            self._reset_reminder_sent.add(reminder.dedupe_key)
            self.reset_credit_expiring.emit(reminder)

    # -- 额度用尽自动切换账号 -----------------------------------------------

    def _maybe_auto_switch(self, accounts: AccountList | None) -> None:
        """当前账号额度用尽且开启自动切换时，切换到其他仍有额度的账号。"""
        if accounts is None:
            return
        active = accounts.active_account
        if active is None:
            return
        now = time.time()
        if not account_quota_exhausted(active, now):
            self._auto_switch_cycle_keys.clear()
            self._auto_switch_unavailable_notified.clear()
            return
        if not self.settings.auto_switch_enabled:
            return
        if self.state.operation is not None or self.state.refreshing or self._exclusive_count > 0:
            return
        if active.account_key not in self._auto_switch_cycle_keys:
            self._auto_switch_cycle_keys.add(active.account_key)
        candidate = choose_auto_switch_candidate(
            accounts,
            active.account_key,
            now,
            exclude_keys=self._auto_switch_cycle_keys,
        )
        if candidate is None:
            if active.account_key not in self._auto_switch_unavailable_notified:
                self._auto_switch_unavailable_notified.add(active.account_key)
                self.auto_switch_unavailable.emit(active)
            return
        self._start_auto_switch(active, candidate)

    def _start_auto_switch(self, from_account: Account, target: Account) -> bool:
        if not self._begin_operation("正在自动切换账号…"):
            return False
        service = self.service
        if service is None:
            self._finish_operation()
            return False
        target_key = target.account_key

        def on_success(result: SwitchResult) -> None:
            self._apply_active_account(result.account)
            self._finish_operation()
            logger.info("账号额度已用尽，已自动切换到 %s", target_key)
            self.auto_switched.emit(from_account, result.account)
            self.refresh_async(manual=False)

        def on_error(exc: BaseException) -> None:
            self._finish_operation()
            self._auto_switch_cycle_keys.add(target_key)
            message = friendly_message(exc)
            logger.info("自动切换账号失败：%s", message)
            self.auto_switch_failed.emit(target, message)

        self.cli_runner.submit(lambda: service.switch(target_key), on_success, on_error)
        return True

    # -- 通用操作封装 -----------------------------------------------------

    def _begin_operation(self, text: str) -> bool:
        if self.state.operation is not None:
            return False
        if self.service is None:
            self.operation_failed.emit("操作不可用", "未找到可用的 codex-auth", "")
            return False
        self.state.operation = text
        self.emit_state()
        return True

    def _finish_operation(self) -> None:
        self.state.operation = None
        self.emit_state()

    def _fail(self, title: str, exc: BaseException) -> None:
        message = friendly_message(exc)
        detail = redact_text(exc.technical_detail()) if isinstance(exc, CodexAuthGuiError) else ""
        logger.info("操作失败：%s（%s）", title, message)
        self.operation_failed.emit(title, message, detail)

    def _apply_active_account(self, account: Account) -> None:
        """切换成功后先本地更新激活标记，随后再异步刷新完整数据。"""
        accounts = self.state.accounts
        if accounts is None:
            return
        updated: list[Account] = []
        for item in accounts.accounts:
            if item.account_key == account.account_key:
                merged = replace(
                    item,
                    alias=account.alias if account.alias is not None else item.alias,
                    email=account.email or item.email,
                    plan=account.plan or item.plan,
                    active=True,
                )
                updated.append(merged)
            else:
                updated.append(replace(item, active=False))
        self.state.accounts = replace(accounts, accounts=tuple(updated), active_account_key=account.account_key)

    def _current_account(self, account_key: str) -> Account | None:
        if self.state.accounts is None:
            return None
        return self.state.accounts.find(account_key)

    # -- 切换账号 ---------------------------------------------------------

    def switch_to_account(
        self,
        account_key: str,
        *,
        auto_restart: bool = False,
        silent: bool = False,
    ) -> bool:
        if not self._begin_operation("正在切换账号…"):
            return False
        service = self.service
        assert service is not None

        def on_success(result: SwitchResult) -> None:
            self._auto_switch_cycle_keys.clear()
            self._auto_switch_unavailable_notified.clear()
            self._apply_active_account(result.account)
            self._finish_operation()
            if auto_restart:
                self.tray_switch_done.emit(result, True)
                self.restart_client()
            elif silent:
                self.tray_switch_done.emit(result, False)
                self.refresh_async(manual=False)
            else:
                self.switch_succeeded.emit(result)
                self.refresh_async(manual=False)

        def on_error(exc: BaseException) -> None:
            self._finish_operation()
            self._fail("切换账号失败", exc)

        self.cli_runner.submit(lambda: service.switch(account_key), on_success, on_error)
        return True

    def switch_previous_account(self) -> bool:
        if not self._begin_operation("正在切回上一个账号…"):
            return False
        service = self.service
        assert service is not None

        def on_success(result: SwitchResult) -> None:
            self._auto_switch_cycle_keys.clear()
            self._auto_switch_unavailable_notified.clear()
            self._apply_active_account(result.account)
            self._finish_operation()
            self.switch_succeeded.emit(result)
            self.refresh_async(manual=False)

        def on_error(exc: BaseException) -> None:
            self._finish_operation()
            self._fail("切回上一个账号失败", exc)

        self.cli_runner.submit(service.switch_previous, on_success, on_error)
        return True

    # -- 修改昵称 ---------------------------------------------------------

    def rename_account(self, account: Account, new_alias: str | None) -> bool:
        if not self._begin_operation("正在修改账号昵称…"):
            return False
        service = self.service
        assert service is not None
        alias = (new_alias or "").strip()

        def task():
            if alias:
                service.set_alias(account.account_key, alias)
            else:
                service.clear_alias(account.account_key)

        def on_success(_result) -> None:
            normalized_alias = alias or None
            accounts = self.state.accounts
            if accounts is not None:
                updated = tuple(
                    replace(item, alias=normalized_alias) if item.account_key == account.account_key else item
                    for item in accounts.accounts
                )
                self.state.accounts = replace(accounts, accounts=updated)
            self._finish_operation()
            self.account_renamed.emit(account, normalized_alias)

        def on_error(exc: BaseException) -> None:
            self._finish_operation()
            self._fail("修改昵称失败", exc)

        self.cli_runner.submit(task, on_success, on_error)
        return True

    # -- 移除账号 ---------------------------------------------------------

    def remove_account(self, account: Account) -> bool:
        if not self._begin_operation("正在移除账号…"):
            return False
        service = self.service
        assert service is not None

        def on_success(result: RemoveResult) -> None:
            accounts = self.state.accounts
            if accounts is not None:
                key = account.account_key
                remaining = []
                for item in accounts.accounts:
                    if item.account_key == key:
                        continue
                    if result.new_active_account_key is not None:
                        item = replace(item, active=(item.account_key == result.new_active_account_key))
                    remaining.append(item)
                new_active_key = result.new_active_account_key if result.new_active_account_key is not None else accounts.active_account_key
                if new_active_key == key:
                    new_active_key = None
                self.state.accounts = replace(accounts, accounts=tuple(remaining), active_account_key=new_active_key)
            self._finish_operation()
            self.account_removed.emit(account, result)
            self.refresh_async(manual=False)

        def on_error(exc: BaseException) -> None:
            self._finish_operation()
            self._fail("移除账号失败", exc)

        self.cli_runner.submit(lambda: service.remove(account.account_key), on_success, on_error)
        return True

    # -- 手动使用重置额度 ---------------------------------------------------

    def reset_account(self, account: Account) -> bool:
        """消费该账号最早过期的 1 张重置额度卡；由手动确认后调用。"""
        if not self._begin_operation("正在使用重置额度…"):
            return False
        service = self.service
        assert service is not None

        def on_success(result: ResetResult) -> None:
            self._finish_operation()
            self.reset_succeeded.emit(account, result)
            self.refresh_async(manual=False)

        def on_error(exc: BaseException) -> None:
            self._finish_operation()
            self._fail("使用重置额度失败", exc)

        self.cli_runner.submit(lambda: service.reset(account.account_key), on_success, on_error)
        return True

    # -- 登录流程独占锁 ---------------------------------------------------

    def begin_exclusive(self) -> None:
        self._exclusive_count += 1
        self._refresh_timer.stop()
        self.state.operation = "正在进行账号登录…"
        self.emit_state()

    def end_exclusive(self, refresh: bool = True) -> None:
        self._exclusive_count = max(0, self._exclusive_count - 1)
        if self._exclusive_count == 0:
            self.state.operation = None
            self._configure_refresh_timer()
            self.emit_state()
            if refresh:
                self.refresh_async(manual=False)

    # -- Codex 客户端联动 -------------------------------------------------

    def start_client(self) -> None:
        if self.state.client_running:
            self.client_action_done.emit("start", True, "Codex 客户端已在运行")
            return
        self.state.operation = "正在启动 Codex 客户端…"
        self.emit_state()

        def task():
            return self.client.launch()

        def on_success(payload) -> None:
            ok, message = payload  # type: ignore[misc]
            self.state.operation = None
            self.state.client_running = self.client.is_running()
            self.emit_state()
            self.client_action_done.emit("start", bool(ok), str(message))

        def on_error(exc: BaseException) -> None:
            self.state.operation = None
            self.emit_state()
            self.client_action_done.emit("start", False, f"启动 Codex 客户端失败：{friendly_message(exc)}")

        self.client_runner.submit(task, on_success, on_error)

    def restart_client(self) -> None:
        self.state.operation = "正在重启 Codex 客户端…"
        self.emit_state()

        def task():
            return self.client.restart()

        def on_success(payload) -> None:
            ok, message = payload  # type: ignore[misc]
            self.state.operation = None
            self.state.client_running = self.client.is_running()
            self.emit_state()
            self.client_action_done.emit("restart", bool(ok), str(message))

        def on_error(exc: BaseException) -> None:
            self.state.operation = None
            self.emit_state()
            self.client_action_done.emit("restart", False, f"重启 Codex 客户端失败：{friendly_message(exc)}")

        self.client_runner.submit(task, on_success, on_error)

    # -- 备份（由备份页面直接通过 backup_runner / backup_manager 调度） ----

    def update_backup_root(self, new_dir: str) -> None:
        self.update_settings(backup_dir=new_dir)

"""codex-auth JSON 数据结构模型与展示格式化工具。

字段语义遵循 Loongphy/codex-auth docs/json-api.md（schema_version = 1）。
解析时忽略未知字段，对缺失字段返回 None / 空值，界面显示为“未知”。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# 基础解析与格式化
# ---------------------------------------------------------------------------

def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _as_str(value: Any) -> str | None:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return None


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


PLAN_LABELS: dict[str, str] = {
    "plus": "Plus",
    "pro": "Pro",
    "free": "Free",
    "business": "Business",
    "business_premium": "Business Premium",
    "enterprise": "Enterprise",
    "enterprise_automation": "Enterprise Automation",
    "edu": "Edu",
    "edu_plus": "Edu Plus",
    "edu_pro": "Edu Pro",
}


def format_plan(plan: str | None) -> str:
    """把 CLI 已归一化的 plan 标签转换为展示文本。"""
    if not plan:
        return "未知"
    key = plan.strip().lower()
    if key in PLAN_LABELS:
        return PLAN_LABELS[key]
    return key.replace("_", " ").replace("-", " ").title()


def format_percent(value: float | None) -> str:
    if value is None:
        return "未知"
    if abs(value - round(value)) < 0.05:
        return f"{round(value):.0f}%"
    return f"{value:.1f}%"


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days} 天 {hours} 小时" if hours else f"{days} 天"
    if hours:
        return f"{hours} 小时 {minutes} 分" if minutes else f"{hours} 小时"
    if minutes:
        return f"{minutes} 分钟"
    return f"{secs} 秒"


def format_local(ts: int | float | None, fmt: str = "%m-%d %H:%M") -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(ts).strftime(fmt)
    except (OverflowError, OSError, ValueError):
        return None


def format_timestamp(ts: int | float | None) -> str:
    """完整本地时间，未知时返回“未知”。"""
    result = format_local(ts, "%Y-%m-%d %H:%M:%S") if ts is not None else None
    return result or "未知"


def format_reset_at(resets_at: int | None) -> str:
    result = format_local(resets_at, "%m-%d %H:%M")
    return result or "未知"


def format_countdown(resets_at: int | None, now: float) -> str:
    if resets_at is None:
        return "未知"
    delta = resets_at - now
    if delta <= 0:
        return "已到重置时间"
    return f"{format_duration(delta)}后重置"


def format_plan_expiry(plan_expires_at: int | None, now: float) -> str:
    if plan_expires_at is None:
        return "未知"
    if plan_expires_at <= now:
        return "已过期"
    return format_local(plan_expires_at, "%Y-%m-%d") or "未知"


def format_source(source: str | None) -> str:
    return {
        "api": "接口刷新",
        "local": "本地数据",
        "cache": "缓存数据",
        "none": "无数据",
    }.get(source or "", "未知")


REFRESH_ERROR_LABELS: dict[str, str] = {
    "TimedOut": "请求超时，请检查网络或代理设置",
    "RequestFailed": "网络请求失败，请检查网络或代理设置",
    "Canceled": "请求已取消",
    "MissingAuth": "登录凭证缺失或已失效，请重新登录",
    "ParseError": "接口返回数据无法解析",
    "InvalidResponse": "接口返回数据异常",
    "UnexpectedResponse": "接口返回数据异常",
}


def format_refresh_error_code(code: str | None) -> str:
    """把 codex-auth 返回的英文错误名转换为中文说明。"""
    if not code:
        return "用量刷新失败，请稍后重试"
    return REFRESH_ERROR_LABELS.get(code, "用量刷新失败，请稍后重试")


def parse_iso_timestamp(value: Any) -> float | None:
    """解析 ISO 8601 时间戳（如 2026-11-01T00:00:00Z）为 Unix 秒；失败返回 None。"""
    text = _as_str(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        return parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def format_reset_count(count: int | None) -> str:
    """可用重置额度数量：未知不显示为 0。"""
    if count is None:
        return "未知"
    return f"{count} 次"


def format_reset_credit_expiry(expires_at: str | None, now: float) -> str:
    """把重置额度卡的 ISO 到期时间格式化为本地时间 + 相对剩余时长。"""
    ts = parse_iso_timestamp(expires_at)
    if ts is None:
        return "未知"
    local = format_local(ts, "%Y-%m-%d %H:%M") or "未知"
    if ts <= now:
        return f"{local}（已过期，数据待刷新）"
    return f"{local}（{format_duration(ts - now)}后到期）"


def quota_level(remaining: float | None) -> str:
    """额度等级：good（充足）/ low（较低）/ critical（即将用尽）/ unknown。"""
    if remaining is None:
        return "unknown"
    if remaining >= 50:
        return "good"
    if remaining >= 20:
        return "low"
    return "critical"


def window_title(window: "UsageWindow | None", fallback: str) -> str:
    """根据 window_minutes 给出额度窗口名称。"""
    if window is not None and window.window_minutes:
        minutes = window.window_minutes
        if minutes == 300:
            return "5 小时额度"
        if minutes == 10080:
            return "每周额度"
        if minutes % 1440 == 0:
            return f"{minutes // 1440} 天额度"
        if minutes % 60 == 0:
            return f"{minutes // 60} 小时额度"
        return f"{minutes} 分钟额度"
    return fallback


# ---------------------------------------------------------------------------
# 用量数据
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageWindow:
    used_percent: float | None = None
    window_minutes: int | None = None
    resets_at: int | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "UsageWindow | None":
        if not isinstance(data, dict):
            return None
        return cls(
            used_percent=_as_float(data.get("used_percent")),
            window_minutes=_as_int(data.get("window_minutes")),
            resets_at=_as_int(data.get("resets_at")),
        )

    @property
    def remaining_percent(self) -> float | None:
        """剩余百分比 = 100 - used_percent，限制在 0..100；缺失时返回 None。"""
        if self.used_percent is None:
            return None
        return _clamp(100.0 - self.used_percent)

    def is_stale(self, now: float) -> bool:
        """resets_at 已经过去：快照已过期，不应假定额度已回满。"""
        return self.resets_at is not None and self.resets_at <= now


@dataclass(frozen=True)
class UsageRefresh:
    requested: bool = False
    method: str | None = None
    status: str | None = None
    http_status: int | None = None
    error_code: str | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "UsageRefresh":
        if not isinstance(data, dict):
            return cls()
        return cls(
            requested=bool(data.get("requested", False)),
            method=_as_str(data.get("method")),
            status=_as_str(data.get("status")),
            http_status=_as_int(data.get("http_status")),
            error_code=_as_str(data.get("error_code")),
        )

    @property
    def failed(self) -> bool:
        return self.status in ("http_error", "missing_auth", "error")

    def summary(self) -> str | None:
        """本次刷新的失败说明；非失败返回 None。"""
        if not self.failed:
            return None
        if self.status == "http_error":
            if self.http_status == 401:
                return "登录可能已过期（状态码 401），请尝试重新登录"
            if self.http_status == 403:
                return "访问被拒绝（状态码 403）"
            if self.http_status == 429:
                return "请求过于频繁（状态码 429），请稍后再试"
            if self.http_status:
                return f"网络请求失败（状态码 {self.http_status}）"
            return "网络请求失败，请检查网络连接"
        if self.status == "missing_auth":
            return "登录凭证缺失或已失效，请重新登录"
        if self.error_code:
            return format_refresh_error_code(self.error_code)
        return "用量刷新失败，请稍后重试"


@dataclass(frozen=True)
class ResetCreditCard:
    """一张重置额度卡（reset credit）。expires_at 为 CLI 返回的 ISO 8601 字符串。"""

    id: str | None = None
    status: str | None = None
    expires_at: str | None = None
    title: str | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "ResetCreditCard | None":
        if not isinstance(data, dict):
            return None
        return cls(
            id=_as_str(data.get("id")),
            status=_as_str(data.get("status")),
            expires_at=_as_str(data.get("expires_at")),
            title=_as_str(data.get("title")),
        )

    @property
    def is_available(self) -> bool:
        return (self.status or "").strip().lower() == "available"

    @property
    def expires_timestamp(self) -> float | None:
        return parse_iso_timestamp(self.expires_at)


@dataclass(frozen=True)
class UsageInfo:
    source: str = "none"
    updated_at: int | None = None
    primary: UsageWindow | None = None
    secondary: UsageWindow | None = None
    credits_balance: float | None = None
    has_credits: bool | None = None
    unlimited_credits: bool | None = None
    reset_credits: int | None = None
    reset_credit_cards: tuple[ResetCreditCard, ...] | None = None
    refresh: UsageRefresh = field(default_factory=UsageRefresh)

    @classmethod
    def from_dict(cls, data: Any) -> "UsageInfo":
        if not isinstance(data, dict):
            return cls()
        credits = data.get("credits") if isinstance(data.get("credits"), dict) else {}
        raw_cards = data.get("reset_credit")
        reset_credit_cards: tuple[ResetCreditCard, ...] | None = None
        if isinstance(raw_cards, list):
            parsed_cards: list[ResetCreditCard] = []
            for item in raw_cards:
                card = ResetCreditCard.from_dict(item)
                if card is not None:
                    parsed_cards.append(card)
            reset_credit_cards = tuple(parsed_cards)
        return cls(
            source=_as_str(data.get("source")) or "none",
            updated_at=_as_int(data.get("updated_at")),
            primary=UsageWindow.from_dict(data.get("primary")),
            secondary=UsageWindow.from_dict(data.get("secondary")),
            credits_balance=_as_float(credits.get("balance")),
            has_credits=bool(credits.get("has_credits")) if isinstance(credits.get("has_credits"), bool) else None,
            unlimited_credits=bool(credits.get("unlimited")) if isinstance(credits.get("unlimited"), bool) else None,
            reset_credits=_as_int(data.get("reset_credits")),
            reset_credit_cards=reset_credit_cards,
            refresh=UsageRefresh.from_dict(data.get("refresh")),
        )

    @property
    def available_reset_cards(self) -> tuple[ResetCreditCard, ...]:
        if not self.reset_credit_cards:
            return ()
        return tuple(card for card in self.reset_credit_cards if card.is_available)

    @property
    def available_reset_count(self) -> int | None:
        """可用重置数量：优先使用服务端计数，其次统计可用卡片；都没有时为 None（未知）。"""
        if self.reset_credits is not None:
            return max(0, self.reset_credits)
        if self.reset_credit_cards is not None:
            return len(self.available_reset_cards)
        return None

    @property
    def next_reset_credit(self) -> ResetCreditCard | None:
        """最早到期的可用重置卡（仅考虑带有效到期时间的卡）。"""
        dated: list[tuple[float, ResetCreditCard]] = []
        for card in self.available_reset_cards:
            ts = card.expires_timestamp
            if ts is not None:
                dated.append((ts, card))
        if not dated:
            return None
        return min(dated, key=lambda pair: pair[0])[1]

    @property
    def has_any_snapshot(self) -> bool:
        return self.source != "none" and (self.primary is not None or self.secondary is not None)


# ---------------------------------------------------------------------------
# 账号与列表
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Account:
    number: int = 0
    account_key: str = ""
    email: str | None = None
    alias: str | None = None
    account_name: str | None = None
    plan: str = ""
    auth_mode: str | None = None
    access_token_expires_at: int | None = None
    plan_expires_at: int | None = None
    active: bool = False
    created_at: int | None = None
    last_used_at: int | None = None
    usage: UsageInfo = field(default_factory=UsageInfo)

    @classmethod
    def from_dict(cls, data: Any) -> "Account":
        if not isinstance(data, dict):
            raise ValueError("account object is not a dict")
        return cls(
            number=_as_int(data.get("number")) or 0,
            account_key=_as_str(data.get("account_key")) or "",
            email=_as_str(data.get("email")),
            alias=_as_str(data.get("alias")),
            account_name=_as_str(data.get("account_name")),
            plan=_as_str(data.get("plan")) or "",
            auth_mode=_as_str(data.get("auth_mode")),
            access_token_expires_at=_as_int(data.get("access_token_expires_at")),
            plan_expires_at=_as_int(data.get("plan_expires_at")),
            active=bool(data.get("active", False)),
            created_at=_as_int(data.get("created_at")),
            last_used_at=_as_int(data.get("last_used_at")),
            usage=UsageInfo.from_dict(data.get("usage")),
        )

    @property
    def display_name(self) -> str:
        """优先昵称（alias），其次账号名称，再其次邮箱。"""
        return self.alias or self.account_name or self.email or "未知账号"

    @property
    def plan_label(self) -> str:
        return format_plan(self.plan)

    @property
    def identity_label(self) -> str:
        """用于提示消息的“昵称(email)”形式。"""
        if self.alias and self.email:
            return f"{self.alias} ({self.email})"
        return self.alias or self.email or self.account_name or "未知账号"

    @property
    def initial(self) -> str:
        name = self.alias or self.account_name or self.email or "?"
        return name[:1].upper()

    def login_warning(self) -> str | None:
        """根据用量刷新状态推断登录异常提示。"""
        refresh = self.usage.refresh
        if refresh.failed:
            return refresh.summary()
        return None


@dataclass(frozen=True)
class AccountList:
    schema_version: int
    active_account_key: str | None
    accounts: tuple[Account, ...]
    fetched_at: float
    source_mode: str = "api"  # api | local

    @classmethod
    def from_dict(cls, doc: Any, fetched_at: float, source_mode: str = "api") -> "AccountList":
        if not isinstance(doc, dict):
            raise ValueError("list document is not a dict")
        raw_accounts = doc.get("accounts")
        if not isinstance(raw_accounts, list):
            raw_accounts = []
        accounts: list[Account] = []
        for item in raw_accounts:
            try:
                accounts.append(Account.from_dict(item))
            except ValueError:
                continue
        return cls(
            schema_version=_as_int(doc.get("schema_version")) or 0,
            active_account_key=_as_str(doc.get("active_account_key")),
            accounts=tuple(accounts),
            fetched_at=fetched_at,
            source_mode=source_mode,
        )

    @property
    def active_account(self) -> Account | None:
        for account in self.accounts:
            if account.active:
                return account
        if self.active_account_key:
            for account in self.accounts:
                if account.account_key == self.active_account_key:
                    return account
        return None

    def find(self, account_key: str) -> Account | None:
        for account in self.accounts:
            if account.account_key == account_key:
                return account
        return None


# ---------------------------------------------------------------------------
# 额度耗尽自动切换
# ---------------------------------------------------------------------------

def window_exhausted(window: UsageWindow | None, now: float) -> bool:
    """额度窗口是否已用尽；已过重置时间的旧快照按未知处理。"""
    if window is None or window.remaining_percent is None:
        return False
    if window.is_stale(now):
        return False
    return window.remaining_percent <= 0.0


def account_quota_exhausted(account: Account, now: float) -> bool:
    """5 小时或每周任一额度窗口用尽即视为当前账号额度用尽。"""
    return window_exhausted(account.usage.primary, now) or window_exhausted(account.usage.secondary, now)


def account_remaining_score(account: Account, now: float) -> float | None:
    """候选账号的剩余额度评分：取已知且未过期窗口中的最低剩余百分比。"""
    values: list[float] = []
    for window in (account.usage.primary, account.usage.secondary):
        if window is None or window.remaining_percent is None or window.is_stale(now):
            continue
        values.append(window.remaining_percent)
    if not values:
        return None
    return min(values)


def choose_auto_switch_candidate(
    accounts: AccountList,
    active_account_key: str,
    now: float,
    exclude_keys: set[str] | None = None,
) -> Account | None:
    """选择剩余额度最多的可切换账号；未知或已用尽的账号跳过。"""
    excluded = exclude_keys or set()
    best: Account | None = None
    best_score = -1.0
    for account in accounts.accounts:
        if account.account_key == active_account_key or account.account_key in excluded:
            continue
        if account_quota_exhausted(account, now):
            continue
        score = account_remaining_score(account, now)
        if score is None or score <= 0:
            continue
        if score > best_score:
            best_score = score
            best = account
    return best


# ---------------------------------------------------------------------------
# 切换 / 移除 / 登录状态
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SwitchResult:
    account: Account
    daemon: str | None = None
    was_previous: bool = False


@dataclass(frozen=True)
class RemoveResult:
    removed: tuple[Account, ...]
    new_active_account_key: str | None = None


@dataclass(frozen=True)
class ResetResult:
    """`codex-auth reset <selector> --json` 返回文档。"""

    account: Account | None = None
    outcome: str = ""
    remaining_credits: int | None = None
    next_expires_at: str | None = None

    @classmethod
    def from_dict(cls, doc: Any) -> "ResetResult":
        if not isinstance(doc, dict):
            return cls()
        raw_account = doc.get("redeemed")
        account: Account | None = None
        if isinstance(raw_account, dict) and raw_account:
            try:
                account = Account.from_dict(raw_account)
            except ValueError:
                account = None
        return cls(
            account=account,
            outcome=_as_str(doc.get("outcome")) or "",
            remaining_credits=_as_int(doc.get("remaining_credits")),
            next_expires_at=_as_str(doc.get("next_expires_at")),
        )


@dataclass(frozen=True)
class LoginStatus:
    logged_in: bool | None = None
    label: str = "未知"


def parse_login_status(output: str, exit_code: int = 0) -> LoginStatus:
    """解析 `codex login status` 的输出。"""
    low = (output or "").lower()
    if "not logged in" in low:
        return LoginStatus(False, "未登录")
    if "logged in" in low:
        if "chatgpt" in low:
            return LoginStatus(True, "已登录（ChatGPT）")
        if "api key" in low or "apikey" in low:
            return LoginStatus(True, "已登录（API Key）")
        return LoginStatus(True, "已登录")
    if exit_code != 0:
        return LoginStatus(None, "未知")
    return LoginStatus(None, "未知")


# ---------------------------------------------------------------------------
# 额度恢复检测（用于系统托盘通知）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class QuotaRecovery:
    account_key: str
    account_label: str
    window_label: str
    previous_remaining: float | None
    current_remaining: float


def _window_recovered(prev: UsageWindow | None, curr: UsageWindow | None, now: float) -> bool:
    if prev is None or curr is None:
        return False
    current = curr.remaining_percent
    if current is None:
        return False
    previous = prev.remaining_percent
    if previous is None:
        previous = 0.0
    if prev.resets_at is not None and curr.resets_at is not None and curr.resets_at > prev.resets_at:
        if current > previous + 10:
            return True
    if prev.resets_at is not None and prev.resets_at <= now and current >= 90 and current > previous + 10:
        return True
    return False


def detect_quota_recovery(
    previous: AccountList | None,
    current: AccountList,
    now: float,
) -> list[QuotaRecovery]:
    """比较前后两次快照，找出刚刚重置恢复的额度窗口。"""
    if previous is None:
        return []
    recovered: list[QuotaRecovery] = []
    for account in current.accounts:
        old = previous.find(account.account_key)
        if old is None:
            continue
        for prev_win, curr_win, fallback in (
            (old.usage.primary, account.usage.primary, "5 小时额度"),
            (old.usage.secondary, account.usage.secondary, "每周额度"),
        ):
            if _window_recovered(prev_win, curr_win, now):
                label = window_title(curr_win, fallback)
                recovered.append(
                    QuotaRecovery(
                        account_key=account.account_key,
                        account_label=account.display_name,
                        window_label=label,
                        previous_remaining=prev_win.remaining_percent if prev_win else None,
                        current_remaining=curr_win.remaining_percent or 0.0,
                    )
                )
    return recovered


# ---------------------------------------------------------------------------
# 重置额度临期提醒（用于系统托盘通知）
# ---------------------------------------------------------------------------

DEFAULT_RESET_REMINDER_HOURS = 24.0


@dataclass(frozen=True)
class ResetCreditReminder:
    account_key: str
    account_label: str
    card_id: str | None
    expires_at: float
    remaining_seconds: float
    card_count: int = 1

    @property
    def dedupe_key(self) -> str:
        return f"{self.account_key}|{self.card_id or int(self.expires_at)}"


def detect_expiring_reset_credits(
    accounts: AccountList | None,
    now: float,
    within_hours: float = DEFAULT_RESET_REMINDER_HOURS,
) -> list[ResetCreditReminder]:
    """找出将在指定小时数内到期的可用重置额度，每个账号返回最早到期的一张。"""
    if accounts is None:
        return []
    deadline = now + max(0.0, float(within_hours)) * 3600.0
    reminders: list[ResetCreditReminder] = []
    for account in accounts.accounts:
        expiring: list[tuple[float, ResetCreditCard]] = []
        for card in account.usage.available_reset_cards:
            ts = card.expires_timestamp
            if ts is not None and now < ts <= deadline:
                expiring.append((ts, card))
        if not expiring:
            continue
        expiring.sort(key=lambda pair: pair[0])
        ts, card = expiring[0]
        reminders.append(
            ResetCreditReminder(
                account_key=account.account_key,
                account_label=account.display_name,
                card_id=card.id,
                expires_at=ts,
                remaining_seconds=ts - now,
                card_count=len(expiring),
            )
        )
    return reminders


# ---------------------------------------------------------------------------
# 多账号筛选与排序
# ---------------------------------------------------------------------------

ACCOUNT_SORT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("default", "默认顺序"),
    ("primary", "5 小时剩余从高到低"),
    ("secondary", "每周剩余从高到低"),
    ("reset", "可用重置从多到少"),
)


def filter_accounts(accounts: list[Account], query: str) -> list[Account]:
    """按昵称、账号名、邮箱或订阅类型筛选账号。"""
    keyword = (query or "").strip().lower()
    if not keyword:
        return list(accounts)

    def haystack(account: Account) -> str:
        parts = (account.alias, account.account_name, account.email, account.plan_label, account.plan)
        return " ".join(part for part in parts if part).lower()

    return [account for account in accounts if keyword in haystack(account)]


def sort_accounts(accounts: list[Account], sort_key: str = "default") -> list[Account]:
    """按剩余额度或可用重置数量排序；缺失数据排在最后，保持稳定顺序。"""
    items = list(accounts)
    if sort_key == "primary":
        items.sort(
            key=lambda a: a.usage.primary.remaining_percent
            if a.usage.primary is not None and a.usage.primary.remaining_percent is not None
            else -1.0,
            reverse=True,
        )
    elif sort_key == "secondary":
        items.sort(
            key=lambda a: a.usage.secondary.remaining_percent
            if a.usage.secondary is not None and a.usage.secondary.remaining_percent is not None
            else -1.0,
            reverse=True,
        )
    elif sort_key == "reset":
        items.sort(
            key=lambda a: a.usage.available_reset_count
            if a.usage.available_reset_count is not None
            else -1,
            reverse=True,
        )
    return items

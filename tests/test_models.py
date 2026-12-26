"""数据模型与格式化工具测试。"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from app.core.models import (
    Account,
    AccountList,
    ResetResult,
    UsageInfo,
    UsageRefresh,
    UsageWindow,
    account_quota_exhausted,
    choose_auto_switch_candidate,
    detect_expiring_reset_credits,
    detect_quota_recovery,
    filter_accounts,
    format_countdown,
    format_duration,
    format_percent,
    format_plan,
    format_plan_expiry,
    format_reset_at,
    format_reset_count,
    format_reset_credit_expiry,
    format_timestamp,
    parse_iso_timestamp,
    parse_login_status,
    quota_level,
    sort_accounts,
    window_title,
)
from tests.conftest import make_account_doc


def test_usage_window_remaining_and_stale():
    w = UsageWindow(used_percent=25.0, window_minutes=300, resets_at=1000)
    assert w.remaining_percent == 75.0
    assert w.is_stale(999) is False
    assert w.is_stale(1000) is True
    assert UsageWindow(used_percent=130).remaining_percent == 0.0
    assert UsageWindow(used_percent=-10).remaining_percent == 100.0
    assert UsageWindow(used_percent=None).remaining_percent is None
    assert UsageWindow.from_dict(None) is None
    assert UsageWindow.from_dict({"used_percent": "abc"}).used_percent is None


def test_quota_exhaustion_and_auto_switch_candidate():
    now = 1_800_000_000

    def account(key: str, primary_used: float | None, secondary_used: float | None, *, active: bool = False) -> Account:
        doc = make_account_doc(key, f"{key}@example.com", key, "plus", active)
        doc["usage"]["primary"] = (
            {"used_percent": primary_used, "window_minutes": 300, "resets_at": now + 3600}
            if primary_used is not None
            else None
        )
        doc["usage"]["secondary"] = (
            {"used_percent": secondary_used, "window_minutes": 10080, "resets_at": now + 86400}
            if secondary_used is not None
            else None
        )
        return Account.from_dict(doc)

    exhausted = account("active", 100, 20, active=True)
    assert account_quota_exhausted(exhausted, now) is True
    assert account_quota_exhausted(account("ok", 50, 20), now) is False
    assert account_quota_exhausted(account("unknown", None, None), now) is False
    stale = UsageWindow(used_percent=100, window_minutes=300, resets_at=now - 10)
    assert account_quota_exhausted(
        Account.from_dict(
            {
                **make_account_doc("stale", "stale@example.com", None, "plus", True),
                "usage": {**make_account_doc()["usage"], "primary": {"used_percent": 100, "window_minutes": 300, "resets_at": now - 10}},
            }
        ),
        now,
    ) is False
    assert stale.is_stale(now) is True

    accounts = AccountList(
        schema_version=1,
        active_account_key="active",
        accounts=(
            exhausted,
            account("best", 10, 20),
            account("mid", 30, 40),
            account("exhausted2", 50, 100),
            account("unknown", None, None),
        ),
        fetched_at=now,
    )
    assert choose_auto_switch_candidate(accounts, "active", now).account_key == "best"
    assert choose_auto_switch_candidate(accounts, "active", now, exclude_keys={"best"}).account_key == "mid"


def test_quota_levels():
    assert quota_level(None) == "unknown"
    assert quota_level(100) == "good"
    assert quota_level(50) == "good"
    assert quota_level(49.9) == "low"
    assert quota_level(20) == "low"
    assert quota_level(19.9) == "critical"
    assert quota_level(0) == "critical"


def test_window_titles():
    assert window_title(UsageWindow(window_minutes=300), "x") == "5 小时额度"
    assert window_title(UsageWindow(window_minutes=10080), "x") == "每周额度"
    assert window_title(UsageWindow(window_minutes=1440), "x") == "1 天额度"
    assert window_title(UsageWindow(window_minutes=90), "x") == "90 分钟额度"
    assert window_title(None, "每周额度") == "每周额度"


def test_format_helpers():
    assert format_percent(None) == "未知"
    assert format_percent(87.5) == "87.5%"
    assert format_percent(69.0) == "69%"
    assert format_duration(0) == "0 秒"
    assert format_duration(59) == "59 秒"
    assert format_duration(60) == "1 分钟"
    assert format_duration(3660) == "1 小时 1 分"
    assert format_duration(90000) == "1 天 1 小时"
    now = 1_800_000_000
    assert format_countdown(None, now) == "未知"
    assert format_countdown(now - 5, now) == "已到重置时间"
    assert "后重置" in format_countdown(now + 3600, now)
    assert format_timestamp(None) == "未知"
    assert format_reset_at(None) == "未知"
    assert format_plan_expiry(None, now) == "未知"
    assert format_plan_expiry(now - 1, now) == "已过期"
    assert format_plan_expiry(now + 86400, now) != "未知"
    assert format_plan("plus") == "Plus"
    assert format_plan("business_premium") == "Business Premium"
    assert format_plan("unknown_plan") == "Unknown Plan"
    assert format_plan("") == "未知"


def test_usage_refresh_summary():
    ok = UsageRefresh(requested=True, method="api", status="ok")
    assert ok.failed is False
    assert ok.summary() is None
    assert "401" in UsageRefresh(status="http_error", http_status=401).summary()
    assert "403" in UsageRefresh(status="http_error", http_status=403).summary()
    assert "429" in UsageRefresh(status="http_error", http_status=429).summary()
    assert "503" in UsageRefresh(status="http_error", http_status=503).summary()
    assert "登录凭证" in UsageRefresh(status="missing_auth").summary()
    timeout_summary = UsageRefresh(status="error", error_code="TimedOut").summary()
    assert "超时" in timeout_summary and "TimedOut" not in timeout_summary
    failed_summary = UsageRefresh(status="error", error_code="RequestFailed").summary()
    assert "网络" in failed_summary and "RequestFailed" not in failed_summary
    unknown_summary = UsageRefresh(status="error", error_code="KeyError").summary()
    assert "KeyError" not in unknown_summary and "刷新失败" in unknown_summary
    assert UsageRefresh(status="no_data").failed is False


def test_account_parsing_and_properties():
    doc = make_account_doc("k1", "a@example.com", "工作号", "plus", True)
    doc["unknown_future_field"] = {"x": 1}
    account = Account.from_dict(doc)
    assert account.display_name == "工作号"
    assert account.plan_label == "Plus"
    assert account.identity_label == "工作号 (a@example.com)"
    assert account.initial == "工"
    assert account.usage.primary.remaining_percent == 75.0
    assert account.usage.credits_balance == 0.0
    assert account.login_warning() is None

    no_alias = Account.from_dict(make_account_doc("k2", "b@example.com", None))
    assert no_alias.display_name == "b@example.com"
    assert no_alias.identity_label == "b@example.com"


def test_account_list_from_document():
    docs = [
        make_account_doc("k1", "a@example.com", "A", "plus", True, number=1),
        make_account_doc("k2", "b@example.com", None, "pro", False, number=2),
    ]
    # 模拟 CLI 中 active 字段缺失，由 active_account_key 推断
    docs[0].pop("active")
    doc = {"schema_version": 1, "command": "list", "active_account_key": "k1", "accounts": docs}
    listing = AccountList.from_dict(doc, fetched_at=123.0, source_mode="api")
    assert len(listing.accounts) == 2
    assert listing.active_account.account_key == "k1"
    assert listing.find("k2").email == "b@example.com"
    assert listing.find("missing") is None
    assert listing.fetched_at == 123.0
    assert listing.source_mode == "api"


def test_reset_credit_parsing_and_availability():
    usage = UsageInfo.from_dict(
        {
            "source": "api",
            "reset_credits": None,
            "reset_credit": [
                {"id": "late", "status": "available", "expires_at": "2026-11-05T00:00:00Z", "title": "later"},
                {"id": "spent", "status": "redeemed", "expires_at": "2026-10-01T00:00:00Z", "title": "spent"},
                {"id": "soon", "status": "available", "expires_at": "2026-11-01T00:00:00Z", "title": "soon"},
                {"id": "undated", "status": "available", "expires_at": None, "title": "undated"},
            ],
        }
    )
    assert usage.available_reset_count == 3
    assert [card.id for card in usage.available_reset_cards] == ["late", "soon", "undated"]
    earliest = usage.next_reset_credit
    assert earliest is not None and earliest.id == "soon"

    # 优先使用服务端计数；缺少卡片明细时仍能显示数量，但到期时间为未知
    count_only = UsageInfo.from_dict({"source": "api", "reset_credits": 2, "reset_credit": None})
    assert count_only.available_reset_count == 2
    assert count_only.available_reset_cards == ()
    assert count_only.next_reset_credit is None

    # 空列表表示明确没有可用重置额度
    zero = UsageInfo.from_dict({"source": "api", "reset_credits": None, "reset_credit": []})
    assert zero.available_reset_count == 0
    assert zero.next_reset_credit is None

    # 字段缺失时必须是未知，而不是 0
    unknown = UsageInfo.from_dict({"source": "none"})
    assert unknown.available_reset_count is None
    assert unknown.next_reset_credit is None
    assert UsageInfo.from_dict(None).available_reset_count is None


def test_reset_credit_formatting_and_timestamp():
    assert parse_iso_timestamp("2026-11-01T00:00:00Z") == datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp()
    assert parse_iso_timestamp("2026-11-01T08:00:00+08:00") == datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp()
    assert parse_iso_timestamp("not a time") is None
    assert parse_iso_timestamp(None) is None
    assert format_reset_count(None) == "未知"
    assert format_reset_count(0) == "0 次"
    assert format_reset_count(2) == "2 次"
    now = datetime(2026, 10, 31, tzinfo=timezone.utc).timestamp()
    assert format_reset_credit_expiry(None, now) == "未知"
    future = format_reset_credit_expiry("2026-11-01T00:00:00Z", now)
    assert "后到期" in future
    past = format_reset_credit_expiry("2026-10-01T00:00:00Z", now)
    assert "已过期" in past


def test_reset_result_parsing():
    doc = {
        "schema_version": 1,
        "command": "reset",
        "redeemed": make_account_doc("k1", "a@example.com", "工作号"),
        "outcome": "reset",
        "remaining_credits": 1,
        "next_expires_at": "2026-11-01T00:00:00Z",
    }
    result = ResetResult.from_dict(doc)
    assert result.account is not None and result.account.account_key == "k1"
    assert result.outcome == "reset"
    assert result.remaining_credits == 1
    assert result.next_expires_at == "2026-11-01T00:00:00Z"
    empty = ResetResult.from_dict({})
    assert empty.account is None
    assert empty.outcome == ""
    assert empty.remaining_credits is None
    assert empty.next_expires_at is None


def test_parse_login_status():
    assert parse_login_status("Logged in using ChatGPT").logged_in is True
    assert "ChatGPT" in parse_login_status("Logged in using ChatGPT").label
    assert parse_login_status("Not logged in").logged_in is False
    assert parse_login_status("", exit_code=1).logged_in is None
    assert parse_login_status("unexpected", exit_code=0).logged_in is None


def test_detect_quota_recovery():
    now = time.time()
    prev_usage = {
        "source": "api",
        "updated_at": int(now - 60),
        "primary": {"used_percent": 100, "window_minutes": 300, "resets_at": int(now - 30)},
        "secondary": {"used_percent": 70, "window_minutes": 10080, "resets_at": int(now + 86400)},
        "refresh": {"requested": True, "method": "api", "status": "ok"},
    }
    curr_usage = {
        "source": "api",
        "updated_at": int(now),
        "primary": {"used_percent": 5, "window_minutes": 300, "resets_at": int(now + 18000)},
        "secondary": {"used_percent": 70, "window_minutes": 10080, "resets_at": int(now + 86400)},
        "refresh": {"requested": True, "method": "api", "status": "ok"},
    }
    prev = AccountList.from_dict(
        {"schema_version": 1, "active_account_key": "k1", "accounts": [make_account_doc("k1", usage=prev_usage)]}, now - 60
    )
    curr = AccountList.from_dict(
        {"schema_version": 1, "active_account_key": "k1", "accounts": [make_account_doc("k1", usage=curr_usage)]}, now
    )
    recovered = detect_quota_recovery(prev, curr, now)
    assert len(recovered) == 1
    assert recovered[0].window_label == "5 小时额度"
    assert recovered[0].current_remaining == 95.0
    assert detect_quota_recovery(prev, prev, now) == []
    assert detect_quota_recovery(None, curr, now) == []


def test_detect_expiring_reset_credits():
    now = 1_800_000_000.0
    usage = {
        "source": "api",
        "updated_at": int(now),
        "reset_credits": 3,
        "reset_credit": [
            {"id": "soon", "status": "available", "expires_at": "2027-01-15T10:00:00Z"},
            {"id": "later", "status": "available", "expires_at": "2027-01-15T16:00:00Z"},
            {"id": "far", "status": "available", "expires_at": "2027-01-17T08:00:00Z"},
            {"id": "spent", "status": "redeemed", "expires_at": "2027-01-15T09:00:00Z"},
        ],
    }
    listing = AccountList.from_dict(
        {
            "schema_version": 1,
            "active_account_key": "k1",
            "accounts": [
                make_account_doc("k1", "a@example.com", "工作号", "plus", True, usage=usage),
                make_account_doc("k2", "b@example.com", "个人号", "plus", False),
            ],
        },
        now,
    )
    reminders = detect_expiring_reset_credits(listing, now, within_hours=24.0)
    assert len(reminders) == 1
    reminder = reminders[0]
    assert reminder.account_key == "k1"
    assert reminder.account_label == "工作号"
    assert reminder.card_id == "soon"
    assert reminder.card_count == 2
    assert reminder.remaining_seconds == 7200.0
    assert reminder.dedupe_key == "k1|soon"
    assert detect_expiring_reset_credits(listing, now, within_hours=1.0) == []
    assert detect_expiring_reset_credits(None, now) == []


def test_filter_and_sort_accounts():
    docs = [
        make_account_doc(
            "k1", "work@example.com", "工作号", "plus", True,
            usage={"source": "api", "primary": {"used_percent": 25, "window_minutes": 300}, "reset_credits": 1},
        ),
        make_account_doc(
            "k2", "personal@example.com", None, "pro", False,
            usage={"source": "api", "primary": {"used_percent": 10, "window_minutes": 300}, "reset_credits": 3},
        ),
        make_account_doc(
            "k3", "backup@example.com", "备用", "business", False,
            usage={"source": "none", "primary": None, "secondary": None, "reset_credits": None},
        ),
    ]
    listing = AccountList.from_dict({"schema_version": 1, "accounts": docs}, 1.0)
    accounts = list(listing.accounts)
    assert [a.account_key for a in filter_accounts(accounts, "")] == ["k1", "k2", "k3"]
    assert [a.account_key for a in filter_accounts(accounts, "WORK@")] == ["k1"]
    assert [a.account_key for a in filter_accounts(accounts, "Pro")] == ["k2"]
    assert [a.account_key for a in filter_accounts(accounts, "备用")] == ["k3"]
    assert filter_accounts(accounts, "不存在") == []

    assert [a.account_key for a in sort_accounts(accounts, "default")] == ["k1", "k2", "k3"]
    assert [a.account_key for a in sort_accounts(accounts, "primary")] == ["k2", "k1", "k3"]
    assert [a.account_key for a in sort_accounts(accounts, "reset")] == ["k2", "k1", "k3"]
    assert [a.account_key for a in sort_accounts(accounts, "secondary")] == ["k1", "k2", "k3"]

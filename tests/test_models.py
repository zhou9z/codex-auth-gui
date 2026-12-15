"""数据模型与格式化工具测试。"""

from __future__ import annotations

import time

from app.core.models import (
    Account,
    AccountList,
    UsageRefresh,
    UsageWindow,
    detect_quota_recovery,
    format_countdown,
    format_duration,
    format_percent,
    format_plan,
    format_plan_expiry,
    format_reset_at,
    format_timestamp,
    parse_login_status,
    quota_level,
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
    assert "KeyError" in UsageRefresh(status="error", error_code="KeyError").summary()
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

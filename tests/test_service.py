"""账号服务层测试。"""

from __future__ import annotations

import pytest

from app.core.errors import CliExecutionError
from app.core.service import AccountService


def test_list_api_falls_back_to_local_when_curl_missing(fake_cli):
    fake_cli.update_behavior(list_api_error="curl_unavailable")
    service = AccountService(fake_cli.client)
    outcome = service.list_accounts("api")
    assert outcome.account_list.source_mode == "local"
    assert outcome.warning and "curl" in outcome.warning
    assert len(outcome.account_list.accounts) == 3


def test_list_local_does_not_fallback_or_warn(fake_cli):
    fake_cli.update_behavior(list_api_error="curl_unavailable")
    service = AccountService(fake_cli.client)
    outcome = service.list_accounts("local")
    assert outcome.warning is None
    assert outcome.account_list.source_mode == "local"


def test_list_other_error_is_raised(fake_cli):
    fake_cli.update_behavior(list_api_error="registry_error")
    service = AccountService(fake_cli.client)
    with pytest.raises(CliExecutionError) as exc_info:
        service.list_accounts("api")
    assert exc_info.value.code == "registry_error"


def test_service_proxy_operations(fake_cli):
    service = AccountService(fake_cli.client)
    result = service.switch("user-2::acct-2")
    assert result.account.account_key == "user-2::acct-2"
    back = service.switch_previous()
    assert back.account.account_key == "user-1::acct-1"
    service.set_alias("user-1::acct-1", "新昵称")
    assert fake_cli.read_state()["accounts"][0]["alias"] == "新昵称"
    service.clear_alias("user-1::acct-1")
    assert "alias" not in fake_cli.read_state()["accounts"][0]
    reset = service.reset("user-1::acct-1")
    assert reset.outcome == "reset"
    assert reset.remaining_credits == 1
    removed = service.remove("user-3::acct-3")
    assert len(removed.removed) == 1


def test_login_status_unknown_without_codex_cli(fake_cli, monkeypatch):
    monkeypatch.setattr("app.core.service.find_codex_cli", lambda: None)
    service = AccountService(fake_cli.client)
    status = service.login_status()
    assert status.logged_in is None
    assert status.label == "未知"

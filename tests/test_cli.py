"""codex-auth CLI 封装与 JSON 契约测试（使用模拟 CLI，不接触真实账号）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from app.core.cli import (
    CliClient,
    _probe_version,
    detect_cli,
    find_codex_auth,
    strip_ansi,
)
from app.core.errors import (
    CliExecutionError,
    CliTimeoutError,
    VersionIncompatibleError,
)


def test_list_accounts_json(fake_cli):
    listing, result = fake_cli.client.list_accounts(mode="api")
    assert result.exit_code == 0
    assert len(listing.accounts) == 3
    assert listing.active_account.account_key == "user-1::acct-1"
    assert listing.active_account.alias == "工作号"
    assert listing.active_account.usage.primary.remaining_percent == 75.0
    assert listing.source_mode == "api"
    assert fake_cli.client.json_api_verified is True


def test_list_accounts_local_mode(fake_cli):
    fake_cli.update_behavior(list_api_error="curl_unavailable")
    # 本地模式下不会触发 API 错误
    listing, _ = fake_cli.client.list_accounts(mode="local")
    assert listing.source_mode == "local"
    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.list_accounts(mode="api")
    assert exc_info.value.code == "curl_unavailable"


def test_list_accounts_active_only_adds_active_flag(fake_cli, monkeypatch):
    captured: list[list[str]] = []
    original = fake_cli.client.run_json

    def spy(args, *a, **kwargs):
        captured.append(list(args))
        return original(args, *a, **kwargs)

    monkeypatch.setattr(fake_cli.client, "run_json", spy)
    listing, _ = fake_cli.client.list_accounts(mode="api", active_only=True)
    assert captured == [["list", "--json", "--active"]]
    assert len(listing.accounts) == 3
    fake_cli.client.list_accounts(mode="local", active_only=True)
    assert captured[-1] == ["list", "--json", "--active", "--skip-api"]


def test_schema_version_mismatch(fake_cli):
    fake_cli.update_behavior(schema_version=2)
    with pytest.raises(VersionIncompatibleError) as exc_info:
        fake_cli.client.list_accounts()
    assert "版本" in exc_info.value.user_message()
    assert fake_cli.client.json_api_verified is False


def test_non_json_output_and_usage_error(fake_cli):
    fake_cli.update_behavior(garbage_stdout=True)
    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.list_accounts()
    assert exc_info.value.code == "invalid_json"

    fake_cli.update_behavior(garbage_stdout=False, usage_error=True)
    with pytest.raises(VersionIncompatibleError):
        fake_cli.client.list_accounts()

    fake_cli.update_behavior(usage_error=False, crash=True)
    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.list_accounts()
    assert exc_info.value.code == "process_error"


def test_timeout(fake_cli):
    fake_cli.update_behavior(sleep=3)
    with pytest.raises(CliTimeoutError):
        fake_cli.client.list_accounts(timeout=0.4)


def test_switch_and_previous(fake_cli):
    result = fake_cli.client.switch_account("user-2::acct-2")
    assert result.account.account_key == "user-2::acct-2"
    assert result.account.active is True
    assert result.daemon == "reloaded"
    state = fake_cli.read_state()
    assert state["active_account_key"] == "user-2::acct-2"
    assert state["previous_account_key"] == "user-1::acct-1"

    back = fake_cli.client.switch_previous()
    assert back.was_previous is True
    assert back.account.account_key == "user-1::acct-1"
    assert fake_cli.read_state()["active_account_key"] == "user-1::acct-1"


def test_switch_errors(fake_cli):
    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.switch_previous()
    assert exc_info.value.code == "no_previous_account"
    assert "上一个账号" in exc_info.value.user_message()

    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.switch_account("missing")
    assert exc_info.value.code == "account_not_found"
    assert "未找到匹配的账号" in exc_info.value.user_message()


def test_remove_accounts(fake_cli):
    result = fake_cli.client.remove_account("user-3::acct-3")
    assert len(result.removed) == 1
    assert result.removed[0].email == "backup@example.com"
    assert result.new_active_account_key == "user-1::acct-1"

    active_removed = fake_cli.client.remove_account("user-1::acct-1")
    assert active_removed.new_active_account_key == "user-2::acct-2"
    assert len(fake_cli.read_state()["accounts"]) == 1

    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.remove_account("missing")
    assert exc_info.value.code == "selector_resolution_failed"


def test_reset_account_json(fake_cli):
    result = fake_cli.client.reset_account("user-1::acct-1")
    assert result.outcome == "reset"
    assert result.remaining_credits == 1
    assert result.account is not None
    assert result.account.account_key == "user-1::acct-1"
    assert result.next_expires_at is not None
    state = fake_cli.read_state()
    # 使用稳定的 account_key，并由 CLI 选择最早到期的可用卡
    assert state["last_reset"] == {
        "selector": "user-1::acct-1",
        "credit_id": "credit-soon",
        "outcome": "reset",
    }
    account = next(a for a in state["accounts"] if a["account_key"] == "user-1::acct-1")
    assert account["usage"]["reset_credits"] == 1
    assert [c["id"] for c in account["usage"]["reset_credit"]] == ["credit-late"]


def test_reset_already_redeemed_counts_as_success(fake_cli):
    fake_cli.update_behavior(reset_outcome="already_redeemed")
    result = fake_cli.client.reset_account("user-1::acct-1")
    assert result.outcome == "already_redeemed"
    assert fake_cli.read_state()["last_reset"]["outcome"] == "already_redeemed"


def test_reset_errors_are_mapped(fake_cli):
    for code, expected in (
        ("no_reset_credit", "没有可用的重置额度"),
        ("reset_credit_not_found", "未找到指定的重置额度卡片"),
        ("nothing_to_reset", "无需重置"),
        ("reset_failed", "重置额度请求失败"),
    ):
        fake_cli.update_behavior(reset_error=code)
        with pytest.raises(CliExecutionError) as exc_info:
            fake_cli.client.reset_account("user-1::acct-1")
        assert exc_info.value.code == code
        assert expected in exc_info.value.user_message()


def test_alias_set_and_clear(fake_cli):
    output = fake_cli.client.set_alias("user-2::acct-2", "个人号")
    assert "Alias set" in output
    assert fake_cli.read_state()["accounts"][1]["alias"] == "个人号"
    fake_cli.client.clear_alias("user-2::acct-2")
    assert "alias" not in fake_cli.read_state()["accounts"][1]

    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.set_alias("user-2::acct-2", "123")
    assert exc_info.value.code == "alias_failed"
    with pytest.raises(CliExecutionError) as exc_info:
        fake_cli.client.clear_alias("nobody")
    assert exc_info.value.code == "alias_failed"


def test_login_args():
    assert CliClient.login_args(False) == ["login"]
    assert CliClient.login_args(True) == ["login", "--device-auth"]


def test_find_codex_auth_with_override(tmp_path):
    exe = tmp_path / "codex-auth.exe"
    exe.write_bytes(b"")
    found, source = find_codex_auth(str(exe))
    assert found == str(exe)
    assert source == "setting"


def test_find_codex_auth_npm_layout(tmp_path, monkeypatch):
    import app.core.cli as cli_module

    cli_module._npm_global_root.cache_clear()
    fake_exe = (
        tmp_path
        / "npm"
        / "node_modules"
        / "@loongphy"
        / "codex-auth"
        / "node_modules"
        / "@loongphy"
        / "codex-auth-win32-x64"
        / "bin"
        / "codex-auth.exe"
    )
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(cli_module.shutil, "which", lambda name: None)
    try:
        found, source = find_codex_auth(None)
        assert found == str(fake_exe)
        assert source == "npm-global"
    finally:
        cli_module._npm_global_root.cache_clear()


def test_detect_cli_probes_version(tmp_path):
    if os.name != "nt":
        pytest.skip("cmd shim test is Windows-only")
    shim = tmp_path / "codex-auth.cmd"
    shim.write_text("@echo off\r\necho codex-auth 0.4.1\r\n", encoding="utf-8")
    client, info = detect_cli(str(shim))
    assert client is not None
    assert info.available is True
    assert info.version == "0.4.1"
    assert info.source == "setting"


def test_probe_version_missing_executable(tmp_path):
    assert _probe_version(str(tmp_path / "missing.exe"), timeout=2) is None


def test_strip_ansi_and_parse_json_helpers():
    assert strip_ansi("\x1b[31mred\x1b[0m") == "red"
    assert CliClient._parse_json('warning\n{"schema_version": 1}\n') == {"schema_version": 1}
    assert CliClient._parse_json("not json") is None
    assert CliClient._parse_json("") is None

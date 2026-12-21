"""账号服务层：对 CliClient 的高层封装，供 GUI 与测试调用。"""

from __future__ import annotations

from dataclasses import dataclass

from .cli import CliClient, find_codex_cli, query_codex_login_status
from .errors import CliExecutionError
from .models import AccountList, LoginStatus, RemoveResult, ResetResult, SwitchResult


@dataclass(frozen=True)
class ListOutcome:
    account_list: AccountList
    warning: str | None = None


class AccountService:
    """所有账号操作都通过已验证的 codex-auth 命令完成。"""

    def __init__(self, client: CliClient):
        self.client = client
        self._codex_exe: str | None = None
        self._codex_exe_resolved = False

    def list_accounts(self, mode: str = "api", active_only: bool = False) -> ListOutcome:
        """读取账号与用量。API 刷新不可用（缺少 curl）时自动回退到本地数据并给出提示。"""
        try:
            accounts, _ = self.client.list_accounts(mode=mode, active_only=active_only)
        except CliExecutionError as exc:
            if mode == "api" and exc.code == "curl_unavailable":
                accounts, _ = self.client.list_accounts(mode="local", active_only=active_only)
                return ListOutcome(
                    account_list=accounts,
                    warning="未找到 curl，无法执行 API 刷新，已改用本地数据（可能滞后）",
                )
            raise
        return ListOutcome(account_list=accounts)

    def switch(self, account_key: str) -> SwitchResult:
        return self.client.switch_account(account_key)

    def switch_previous(self) -> SwitchResult:
        return self.client.switch_previous()

    def remove(self, account_key: str) -> RemoveResult:
        return self.client.remove_account(account_key)

    def reset(self, account_key: str) -> ResetResult:
        return self.client.reset_account(account_key)

    def set_alias(self, account_key: str, alias: str) -> str:
        return self.client.set_alias(account_key, alias)

    def clear_alias(self, account_key: str) -> str:
        return self.client.clear_alias(account_key)

    def login_status(self) -> LoginStatus:
        if not self._codex_exe_resolved:
            self._codex_exe = find_codex_cli()
            self._codex_exe_resolved = True
        if not self._codex_exe:
            return LoginStatus(None, "未知")
        return query_codex_login_status(self._codex_exe)

"""统一异常类型与错误码中文映射。"""

from __future__ import annotations

# codex-auth JSON 错误码 / 本应用错误码 -> 面向用户的中文提示
ERROR_MESSAGES: dict[str, str] = {
    "account_not_found": "未找到匹配的账号",
    "ambiguous_query": "匹配到多个账号，请更精确地选择目标账号",
    "no_previous_account": "没有可切回的上一个账号",
    "selector_resolution_failed": "无法解析账号选择器，未对账号做任何修改",
    "no_reset_credit": "该账号没有可用的重置额度",
    "reset_credit_not_found": "未找到指定的重置额度卡片",
    "nothing_to_reset": "该账号当前用量无需重置",
    "reset_failed": "重置额度请求失败",
    "curl_unavailable": "未找到 curl，无法执行 API 刷新；请安装 curl 或在设置中切换为“仅本地数据”模式",
    "registry_error": "读取本地账号状态失败（registry.json）",
    "state_uncertain": "状态写入结果不确定，请先刷新账号列表确认当前状态",
    "usage": "命令参数无效，当前 codex-auth 版本可能不兼容",
    "cli_not_found": "未找到 codex-auth，请先安装：npm install -g @loongphy/codex-auth",
    "cli_timeout": "命令执行超时，请检查网络连接后重试",
    "version_incompatible": "当前 codex-auth 版本不支持图形界面所需的 JSON 接口，请升级：npm install -g @loongphy/codex-auth",
    "process_error": "调用 codex-auth 失败",
    "invalid_json": "codex-auth 返回了无法解析的数据",
    "backup_error": "工作区备份操作失败",
    "restore_blocked": "恢复操作被安全策略阻止",
    "alias_failed": "修改账号昵称失败",
}


class CodexAuthGuiError(Exception):
    """应用内可预期的错误基类。"""

    def __init__(self, code: str, message: str | None = None, detail: str | None = None):
        self.code = code
        self.detail = detail or ""
        self.message = message or ERROR_MESSAGES.get(code, "操作失败")
        super().__init__(self.message)

    def user_message(self) -> str:
        """返回适合直接展示给用户的中文信息。"""
        return self.message

    def technical_detail(self) -> str:
        """返回折叠展示的原始细节（已由调用方负责脱敏）。"""
        return self.detail


class CliNotFoundError(CodexAuthGuiError):
    def __init__(self, detail: str | None = None):
        super().__init__("cli_not_found", detail=detail)


class CliTimeoutError(CodexAuthGuiError):
    def __init__(self, detail: str | None = None):
        super().__init__("cli_timeout", detail=detail)


class VersionIncompatibleError(CodexAuthGuiError):
    def __init__(self, message: str | None = None, detail: str | None = None):
        super().__init__("version_incompatible", message=message, detail=detail)


class CliExecutionError(CodexAuthGuiError):
    """codex-auth 返回错误文档或非零退出码。"""

    def __init__(self, code: str, raw_message: str | None = None, detail: str | None = None):
        friendly = ERROR_MESSAGES.get(code)
        if friendly:
            message = friendly
            if raw_message and raw_message.strip() and raw_message.strip() != code:
                message = f"{friendly}（{raw_message.strip()}）"
        else:
            message = raw_message.strip() if raw_message and raw_message.strip() else f"操作失败（{code}）"
        super().__init__(code, message=message, detail=detail or raw_message or "")
        self.raw_message = raw_message or ""


class BackupError(CodexAuthGuiError):
    def __init__(self, message: str, code: str = "backup_error", detail: str | None = None):
        super().__init__(code, message=message, detail=detail)


class BackupCancelled(CodexAuthGuiError):
    def __init__(self):
        super().__init__("backup_cancelled", message="已取消备份")


def friendly_message(exc: BaseException) -> str:
    """把任意异常转换成用户可读的中文提示。"""
    if isinstance(exc, CodexAuthGuiError):
        return exc.user_message()
    if isinstance(exc, FileNotFoundError):
        return "未找到所需文件或程序"
    if isinstance(exc, PermissionError):
        return "没有访问权限，请检查文件或目录权限"
    if isinstance(exc, TimeoutError):
        return ERROR_MESSAGES["cli_timeout"]
    text = str(exc).strip()
    return f"发生未预期的错误：{text}" if text else "发生未预期的错误"

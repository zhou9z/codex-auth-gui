"""统一异常类型与错误码中文映射。"""

from __future__ import annotations

import re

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
    "curl_unavailable": "未找到 curl，无法执行接口刷新；请安装 curl 或在设置中切换为“仅本地数据”模式",
    "registry_error": "读取本地账号状态失败（registry.json）",
    "state_uncertain": "状态写入结果不确定，请先刷新账号列表确认当前状态",
    "usage": "命令参数无效，当前 codex-auth 版本可能不兼容",
    "cli_not_found": "未找到 codex-auth，请先安装：npm install -g @loongphy/codex-auth",
    "cli_timeout": "命令执行超时，请检查网络连接后重试",
    "version_incompatible": "当前 codex-auth 版本不支持图形界面所需的 JSON 接口，请升级：npm install -g @loongphy/codex-auth",
    "process_error": "调用 codex-auth 失败，请稍后重试",
    "invalid_json": "codex-auth 返回了无法解析的数据",
    "backup_error": "工作区备份操作失败",
    "restore_blocked": "恢复操作被安全策略阻止",
    "alias_failed": "修改账号昵称失败",
    "unknown_error": "操作失败，请稍后重试",
}

# codex-auth 的原始英文错误信息 -> 中文
_RAW_MESSAGE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"no account matches", re.I), "未找到匹配的账号"),
    (re.compile(r"matches multiple accounts", re.I), "匹配到多个账号，请更精确地选择目标账号"),
    (re.compile(r"no previous account", re.I), "没有可切回的上一个账号"),
    (re.compile(r"no available reset credit", re.I), "该账号没有可用的重置额度"),
    (re.compile(r"reset credit .*not.*available", re.I), "该账号没有可用的重置额度"),
    (re.compile(r"does not need a reset|nothing to reset", re.I), "该账号当前用量无需重置"),
    (re.compile(r"unknown option|unknown flag|unexpected argument|unrecognized|invalid option|unknown command|unexpected value|missing value|duplicate", re.I), "命令参数无效，可能是 codex-auth 版本不兼容"),
    (re.compile(r"not logged in", re.I), "账号未登录"),
    (re.compile(r"timed? ?out|timeout", re.I), "请求超时，请检查网络连接后重试"),
    (re.compile(r"could not connect|failed to connect|connection (reset|refused)|network is unreachable", re.I), "网络连接失败，请检查网络或代理设置"),
    (re.compile(r"operation timed out", re.I), "操作超时，请稍后重试"),
)


def translate_cli_message(raw: str | None) -> str | None:
    """尝试把 codex-auth 的英文原始错误转换为中文；无法识别时返回 None。"""
    text = (raw or "").strip()
    if not text:
        return None
    if re.search(r"[\u4e00-\u9fff]", text):
        return text
    for pattern, label in _RAW_MESSAGE_PATTERNS:
        if pattern.search(text):
            return label
    return None


def _contains_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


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
        raw = (raw_message or "").strip()
        friendly = ERROR_MESSAGES.get(code)
        if friendly:
            translated = translate_cli_message(raw)
            if code == "process_error" and translated and not _contains_cjk(raw):
                message = translated
            else:
                message = friendly
                if raw and raw != code and _contains_cjk(raw) and raw not in friendly:
                    message = f"{friendly}（{raw}）"
        else:
            translated = translate_cli_message(raw)
            message = translated or "操作失败，请稍后重试"
        super().__init__(code, message=message, detail=detail or raw or code)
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
    translated = translate_cli_message(text)
    if translated:
        return translated
    if text and _contains_cjk(text):
        return f"发生未预期的错误：{text}"
    return "发生未预期的错误，请查看日志了解详情"

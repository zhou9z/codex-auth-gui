"""codex-auth CLI 自动探测与调用封装。

- 调用本机已安装的 codex-auth 完成账号管理、切换与重置等操作。
- 结构化数据统一使用官方 `--json` 接口（schema_version = 1）。
- 本模块独立于 Qt，便于单元测试。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from .errors import (
    CliExecutionError,
    CliNotFoundError,
    CliTimeoutError,
    VersionIncompatibleError,
)
from .logging_setup import get_logger
from .models import (
    Account,
    AccountList,
    LoginStatus,
    RemoveResult,
    ResetResult,
    SwitchResult,
    parse_login_status,
)

logger = get_logger("cli")

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_VERSION_RE = re.compile(r"codex-auth\s+([0-9]+\.[0-9A-Za-z.\-+]+)")
_USAGE_ERROR_HINTS = (
    "unknown option",
    "unexpected argument",
    "unrecognized",
    "invalid option",
    "unknown command",
    "unexpected value",
)


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def decode_output(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    for encoding in ("utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


@dataclass(frozen=True)
class CliInfo:
    executable: str | None = None
    version: str | None = None
    source: str = "not_found"
    available: bool = False


@dataclass(frozen=True)
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str
    duration: float

    @property
    def combined(self) -> str:
        return f"{self.stdout}\n{self.stderr}".strip()


# ---------------------------------------------------------------------------
# 路径探测
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _npm_global_root() -> Path | None:
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        return None
    try:
        proc = subprocess.run(
            [npm, "root", "-g"],
            capture_output=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode == 0:
            text = decode_output(proc.stdout).strip().splitlines()
            if text:
                return Path(text[-1].strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _find_binary_under(node_modules_root: Path, exe_name: str) -> Path | None:
    """在 node_modules/@loongphy 下查找 codex-auth 平台二进制。"""
    loongphy = Path(node_modules_root) / "@loongphy"
    if not loongphy.is_dir():
        return None
    try:
        for candidate in sorted(loongphy.glob(f"**/{exe_name}")):
            if candidate.is_file():
                return candidate
    except OSError:
        return None
    return None


def _candidate_node_modules_roots(shim_path: str | None) -> list[Path]:
    roots: list[Path] = []
    if shim_path:
        shim_dir = Path(shim_path).parent
        roots.append(shim_dir / "node_modules")
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(Path(appdata) / "npm" / "node_modules")
    localappdata = os.environ.get("LOCALAPPDATA")
    if localappdata:
        pnpm_global = Path(localappdata) / "pnpm" / "global"
        if pnpm_global.is_dir():
            try:
                for child in pnpm_global.iterdir():
                    roots.append(child / "node_modules")
            except OSError:
                pass
    npm_root = _npm_global_root()
    if npm_root is not None:
        roots.append(npm_root)
    # 去重并保持顺序
    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        key = str(root).lower()
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def find_codex_auth(override: str | None = None) -> tuple[str | None, str]:
    """返回 (可执行文件路径, 来源说明)。"""
    if override:
        path = Path(override)
        if path.is_file():
            return str(path), "setting"
        logger.warning("设置中的 codex-auth 路径不存在：%s", override)

    exe_name = "codex-auth.exe" if os.name == "nt" else "codex-auth"

    # 1) PATH 中的真实可执行文件
    direct = shutil.which(exe_name)
    if direct:
        return direct, "path"

    # 2) PATH 中的 npm 包装脚本（.cmd/.ps1/无扩展名）
    shim_candidates = ["codex-auth.cmd", "codex-auth.bat", "codex-auth"] if os.name == "nt" else ["codex-auth"]
    shim: str | None = None
    for name in shim_candidates:
        found = shutil.which(name)
        if found:
            shim = found
            break

    # 3) 在 npm 全局目录中寻找真正的平台二进制（优先，避免 shell 包装）
    for root in _candidate_node_modules_roots(shim):
        binary = _find_binary_under(root, exe_name)
        if binary is not None:
            return str(binary), "npm-global"

    # 4) 回退到 PATH 中的包装脚本
    if shim:
        return shim, "path-shim"

    return None, "not_found"


def find_codex_cli() -> str | None:
    """定位官方 codex CLI（用于读取 `codex login status`）。"""
    exe_name = "codex.exe" if os.name == "nt" else "codex"
    direct = shutil.which(exe_name)
    if direct:
        return direct
    shim: str | None = None
    for name in (["codex.cmd", "codex.bat", "codex"] if os.name == "nt" else ["codex"]):
        found = shutil.which(name)
        if found:
            shim = found
            break
    roots = _candidate_node_modules_roots(shim)
    for root in roots:
        openai_dir = Path(root) / "@openai"
        if not openai_dir.is_dir():
            continue
        try:
            for candidate in sorted(openai_dir.glob(f"**/{exe_name}")):
                if candidate.is_file():
                    return str(candidate)
        except OSError:
            continue
    return shim


def _probe_version(executable: str, timeout: float = 10.0) -> str | None:
    for flag in ("--version", "-V"):
        try:
            proc = subprocess.run(
                [executable, flag],
                capture_output=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        output = strip_ansi(decode_output(proc.stdout) + "\n" + decode_output(proc.stderr))
        match = _VERSION_RE.search(output)
        if match:
            return match.group(1)
    return None


def process_command(executable: str, args: list[str]) -> tuple[str, list[str]]:
    """把可执行文件 + 参数转换为 QProcess 可启动的 (program, arguments)。"""
    if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return comspec, ["/d", "/c", executable, *args]
    return executable, list(args)


# ---------------------------------------------------------------------------
# CLI 客户端
# ---------------------------------------------------------------------------

class CliClient:
    """同步调用 codex-auth；异步与串行化由上层负责。"""

    def __init__(
        self,
        executable: str,
        version: str | None = None,
        base_args: list[str] | None = None,
        default_timeout: float = 45.0,
        env: dict[str, str] | None = None,
    ):
        self.executable = executable
        self.version = version
        self.base_args = list(base_args or [])
        self.default_timeout = default_timeout
        self.env = env
        self._json_api_verified: bool | None = None

    @property
    def json_api_verified(self) -> bool | None:
        return self._json_api_verified

    def _run_raw(self, args: list[str], timeout: float | None = None) -> tuple[subprocess.CompletedProcess, float]:
        cmd = [self.executable, *self.base_args, *args]
        effective_timeout = timeout if timeout is not None else self.default_timeout
        start = time.monotonic()
        logger.info("执行 CLI：%s", " ".join(args))
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=effective_timeout,
                creationflags=CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
                env=self.env,
            )
        except subprocess.TimeoutExpired as exc:
            duration = time.monotonic() - start
            logger.warning("CLI 超时（%.1fs）：%s", duration, " ".join(args))
            raise CliTimeoutError(detail=f"命令超时（{effective_timeout:.0f} 秒）：{' '.join(args)}") from exc
        except FileNotFoundError as exc:
            raise CliNotFoundError(detail=f"未找到可执行文件：{self.executable}") from exc
        except OSError as exc:
            raise CliNotFoundError(detail=f"无法启动 codex-auth：{exc}") from exc
        return proc, time.monotonic() - start

    def run(self, args: list[str], timeout: float | None = None) -> CommandResult:
        proc, duration = self._run_raw(args, timeout)
        result = CommandResult(
            exit_code=proc.returncode,
            stdout=decode_output(proc.stdout),
            stderr=decode_output(proc.stderr),
            duration=duration,
        )
        if result.exit_code != 0:
            logger.info("CLI 退出码 %s（%.2fs）：%s", result.exit_code, duration, " ".join(args))
        return result

    @staticmethod
    def _parse_json(stdout: str) -> dict | None:
        text = strip_ansi(stdout).strip()
        if not text:
            return None
        try:
            doc = json.loads(text)
            return doc if isinstance(doc, dict) else None
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                try:
                    doc = json.loads(text[start : end + 1])
                    return doc if isinstance(doc, dict) else None
                except json.JSONDecodeError:
                    return None
            return None

    def run_json(
        self,
        args: list[str],
        timeout: float | None = None,
        *,
        allow_nonzero_success: bool = False,
    ) -> tuple[dict, CommandResult]:
        result = self.run(args, timeout)
        doc = self._parse_json(result.stdout)

        if doc is None:
            raw = strip_ansi(result.stderr or result.stdout).strip()
            if result.exit_code != 0:
                lower = raw.lower()
                if any(hint in lower for hint in _USAGE_ERROR_HINTS):
                    raise VersionIncompatibleError(detail=raw[:800])
                raise CliExecutionError("process_error", raw_message=_shorten(raw), detail=raw[:800])
            raise CliExecutionError("invalid_json", raw_message="退出码为 0 但未返回 JSON 文档", detail=result.stdout[:800])

        schema = doc.get("schema_version")
        if schema != 1:
            self._json_api_verified = False
            raise VersionIncompatibleError(
                message=f"codex-auth 返回的 JSON 接口版本为 {schema!r}（本程序支持版本 1），请升级 codex-auth",
                detail=result.stdout[:800],
            )

        error = doc.get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or "process_error")
            raw_message = str(error.get("message") or "")
            raise CliExecutionError(code, raw_message=raw_message, detail=json.dumps(doc, ensure_ascii=False)[:1200])

        if result.exit_code != 0 and not allow_nonzero_success:
            raw = strip_ansi(result.stderr or result.stdout).strip()
            raise CliExecutionError("process_error", raw_message=_shorten(raw) or f"退出码 {result.exit_code}", detail=raw[:800])

        self._json_api_verified = True
        return doc, result

    # -- 高层操作 ---------------------------------------------------------

    def list_accounts(
        self,
        mode: str = "api",
        timeout: float | None = None,
        active_only: bool = False,
    ) -> tuple[AccountList, CommandResult]:
        args = ["list", "--json"]
        if active_only:
            args.append("--active")
        if mode == "local":
            args.append("--skip-api")
        doc, result = self.run_json(args, timeout=timeout if timeout is not None else 45.0)
        if doc.get("command") != "list":
            raise VersionIncompatibleError(
                message="codex-auth 返回了非预期的文档类型，可能版本不兼容",
                detail=str(doc)[:400],
            )
        fetched_at = time.time()
        return AccountList.from_dict(doc, fetched_at, source_mode=mode), result

    def _parse_switch_doc(self, doc: dict, was_previous: bool = False) -> SwitchResult:
        raw_account = doc.get("switched_to")
        if not isinstance(raw_account, dict) or not raw_account:
            raise CliExecutionError("process_error", raw_message="切换结果缺少账号信息", detail=str(doc)[:600])
        try:
            account = Account.from_dict(raw_account)
        except ValueError as exc:
            raise CliExecutionError("process_error", raw_message="切换结果无法解析", detail=str(exc)) from exc
        if not account.active:
            account = replace(account, active=True)
        daemon = doc.get("daemon") if isinstance(doc.get("daemon"), str) else None
        return SwitchResult(account=account, daemon=daemon, was_previous=was_previous)

    def switch_account(self, account_key: str, timeout: float | None = None) -> SwitchResult:
        # --no-restart-daemon：非破坏性重载凭证，保留正在运行的守护进程与已连接会话
        doc, _ = self.run_json(
            ["switch", account_key, "--json", "--no-restart-daemon"],
            timeout=timeout if timeout is not None else 30.0,
            allow_nonzero_success=True,
        )
        return self._parse_switch_doc(doc)

    def switch_previous(self, timeout: float | None = None) -> SwitchResult:
        doc, _ = self.run_json(
            ["-", "--json", "--no-restart-daemon"],
            timeout=timeout if timeout is not None else 30.0,
            allow_nonzero_success=True,
        )
        return self._parse_switch_doc(doc, was_previous=True)

    def remove_account(self, account_key: str, timeout: float | None = None) -> RemoveResult:
        doc, _ = self.run_json(
            ["remove", account_key, "--json"],
            timeout=timeout if timeout is not None else 30.0,
        )
        removed: list[Account] = []
        raw_removed = doc.get("removed")
        if isinstance(raw_removed, list):
            for item in raw_removed:
                try:
                    removed.append(Account.from_dict(item))
                except ValueError:
                    continue
        new_active = doc.get("new_active_account_key")
        return RemoveResult(
            removed=tuple(removed),
            new_active_account_key=new_active if isinstance(new_active, str) else None,
        )

    def reset_account(self, account_key: str, timeout: float | None = None) -> ResetResult:
        """手动使用最早过期的 1 张重置额度卡（唯一会修改服务端状态的调用）。"""
        doc, _ = self.run_json(
            ["reset", account_key, "--json"],
            timeout=timeout if timeout is not None else 45.0,
        )
        if doc.get("command") != "reset":
            raise VersionIncompatibleError(
                message="codex-auth 返回了非预期的文档类型，可能版本不兼容",
                detail=str(doc)[:400],
            )
        return ResetResult.from_dict(doc)

    def _run_plain(self, args: list[str], timeout: float, error_code: str) -> str:
        result = self.run(args, timeout=timeout)
        output = strip_ansi(f"{result.stdout}\n{result.stderr}").strip()
        if result.exit_code != 0:
            raise CliExecutionError(error_code, raw_message=_shorten(output), detail=output[:800])
        return output

    def set_alias(self, account_key: str, alias: str, timeout: float | None = None) -> str:
        return self._run_plain(
            ["alias", "set", account_key, alias],
            timeout=timeout if timeout is not None else 15.0,
            error_code="alias_failed",
        )

    def clear_alias(self, account_key: str, timeout: float | None = None) -> str:
        return self._run_plain(
            ["alias", "clear", account_key],
            timeout=timeout if timeout is not None else 15.0,
            error_code="alias_failed",
        )

    @staticmethod
    def login_args(device_auth: bool = False) -> list[str]:
        return ["login", "--device-auth"] if device_auth else ["login"]


def _shorten(text: str, limit: int = 160) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# 探测与登录状态
# ---------------------------------------------------------------------------

def detect_cli(override_path: str | None = None, timeout: float = 15.0) -> tuple[CliClient | None, CliInfo]:
    executable, source = find_codex_auth(override_path)
    if not executable:
        return None, CliInfo()
    version = _probe_version(executable, timeout=timeout)
    info = CliInfo(executable=executable, version=version, source=source, available=True)
    logger.info("检测到 codex-auth：%s（版本 %s，来源 %s）", executable, version, source)
    return CliClient(executable, version=version), info


def query_codex_login_status(codex_executable: str | None = None, timeout: float = 10.0) -> LoginStatus:
    """调用官方 codex CLI 读取当前登录状态；失败时返回“未知”，不猜测。"""
    exe = codex_executable or find_codex_cli()
    if not exe:
        return LoginStatus(None, "未知")
    try:
        proc = subprocess.run(
            [exe, "login", "status"],
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return LoginStatus(None, "未知")
    output = strip_ansi(decode_output(proc.stdout) + "\n" + decode_output(proc.stderr))
    return parse_login_status(output, proc.returncode)

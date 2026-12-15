"""官方 Codex 客户端（Windows 上的 OpenAI.Codex / ChatGPT App）探测、启动与重启。

不修改官方客户端文件；只做进程检测、启动与（经用户确认后）重启。
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .logging_setup import get_logger
from .cli import CREATE_NO_WINDOW

logger = get_logger("codex_client")

try:
    import psutil
except ImportError:  # pragma: no cover - psutil 是必需依赖，这里仅做兜底
    psutil = None  # type: ignore[assignment]

CLIENT_PROCESS_NAME = "chatgpt.exe"
MSIX_NAME = "OpenAI.Codex"


@dataclass(frozen=True)
class CodexClientInfo:
    found: bool = False
    package_family: str | None = None
    app_id: str | None = None
    install_location: str | None = None
    exe_path: str | None = None
    source: str = "not_found"  # msix | exe | not_found

    @property
    def launch_target(self) -> str | None:
        """`explorer.exe` 可识别的启动目标。"""
        if self.package_family and self.app_id:
            return f"shell:AppsFolder\\{self.package_family}!{self.app_id}"
        if self.exe_path:
            return self.exe_path
        return None

    def describe(self) -> str:
        if not self.found:
            return "未检测到官方 Codex 客户端"
        if self.source == "msix":
            return f"OpenAI Codex（MSIX 应用 · {self.package_family}）"
        return f"ChatGPT / Codex（{self.exe_path or '未知路径'}）"


def parse_appx_discovery(text: str) -> dict | None:
    """解析 PowerShell 返回的 MSIX 包信息 JSON。"""
    text = (text or "").strip().lstrip("\ufeff")
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # 兼容输出前后夹带其他文本的情况
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    if not isinstance(data, dict):
        return None
    family = data.get("package_family")
    if not isinstance(family, str) or not family.strip():
        return None
    return data


def build_info_from_appx(data: dict) -> CodexClientInfo:
    family = str(data.get("package_family") or "").strip() or None
    app_id = str(data.get("app_id") or "App").strip() or "App"
    install_location = str(data.get("install_location") or "").strip() or None
    exe_path = None
    if install_location:
        candidate = Path(install_location) / "app" / "ChatGPT.exe"
        exe_path = str(candidate)
    return CodexClientInfo(
        found=True,
        package_family=family,
        app_id=app_id,
        install_location=install_location,
        exe_path=exe_path,
        source="msix",
    )


def _query_appx_package() -> dict | None:
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"$pkg = Get-AppxPackage -Name '{MSIX_NAME}' | Sort-Object Version -Descending | Select-Object -First 1;"
        "if ($null -ne $pkg) {"
        "  $appId = $null;"
        "  try { $appId = (Get-AppxPackageManifest $pkg).Package.Applications.Application"
        "    | Where-Object { $_.Executable -match 'ChatGPT\\.exe$' } | Select-Object -First 1 -ExpandProperty Id } catch {};"
        "  if (-not $appId) { $appId = 'App' };"
        "  [PSCustomObject]@{ package_family = $pkg.PackageFamilyName; app_id = $appId;"
        "    install_location = $pkg.InstallLocation } | ConvertTo-Json -Compress"
        "}"
    )
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            timeout=20,
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("查询 MSIX 包信息失败：%s", exc)
        return None
    if proc.returncode != 0:
        return None
    for encoding in ("utf-8", "mbcs"):
        try:
            text = proc.stdout.decode(encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    else:
        text = proc.stdout.decode("utf-8", errors="replace")
    return parse_appx_discovery(text)


def discover_codex_client() -> CodexClientInfo:
    """自动探测官方 Codex 客户端安装信息。"""
    data = _query_appx_package()
    if data:
        info = build_info_from_appx(data)
        if info.found:
            logger.info("检测到 Codex 客户端：%s", info.describe())
            return info

    # 回退：在 WindowsApps 中直接查找可执行文件
    try:
        matches = sorted(glob.glob(r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\ChatGPT.exe"))
    except OSError:
        matches = []
    if matches:
        info = CodexClientInfo(found=True, exe_path=matches[-1], source="exe")
        logger.info("检测到 Codex 客户端可执行文件：%s", matches[-1])
        return info
    return CodexClientInfo()


def matches_client_process(name: str | None, exe: str | None, info: CodexClientInfo | None = None) -> bool:
    """判断一个进程是否属于官方 Codex 客户端。"""
    if not name or name.lower() != CLIENT_PROCESS_NAME:
        return False
    if exe:
        low = exe.lower().replace("/", "\\")
        if "openai.codex" in low:
            return True
        if info and info.install_location:
            base = info.install_location.lower().replace("/", "\\").rstrip("\\")
            if low.startswith(base):
                return True
        return False
    # 无法读取路径时，仅当已知存在 MSIX 安装时按进程名匹配
    return bool(info and info.package_family)


class CodexClientController:
    """负责 Codex 客户端状态检测、启动与重启。"""

    def __init__(self, info: CodexClientInfo | None = None):
        self.info: CodexClientInfo | None = info
        self._discovered = info is not None

    def discover(self, force: bool = False) -> CodexClientInfo:
        if not self._discovered or force:
            self.info = discover_codex_client()
            self._discovered = True
        return self.info or CodexClientInfo()

    def processes(self) -> list:
        if psutil is None:
            return []
        info = self.info or self.discover()
        matched = []
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                data = proc.info or {}
                if matches_client_process(data.get("name"), data.get("exe"), info):
                    matched.append(proc)
            except (psutil.Error, OSError):
                continue
        return matched

    def is_running(self) -> bool:
        return bool(self.processes())

    def _wait_until_running(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.is_running():
                return True
            time.sleep(0.4)
        return self.is_running()

    def launch(self, wait_timeout: float = 15.0) -> tuple[bool, str]:
        """启动官方 Codex 客户端。返回 (是否成功, 说明)。"""
        info = self.info or self.discover()
        target = info.launch_target
        if not info.found or not target:
            return False, "未检测到官方 Codex 客户端，无法启动"
        if self.is_running():
            return True, "Codex 客户端已在运行"
        try:
            if info.package_family and info.app_id:
                subprocess.Popen(
                    ["explorer.exe", target],
                    creationflags=CREATE_NO_WINDOW,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                subprocess.Popen(
                    [info.exe_path or target],
                    cwd=str(Path(info.exe_path or target).parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except OSError as exc:
            logger.warning("启动 Codex 客户端失败：%s", exc)
            return False, f"启动 Codex 客户端失败：{exc}"
        if self._wait_until_running(wait_timeout):
            logger.info("Codex 客户端已启动")
            return True, "Codex 客户端已启动"
        return False, "已发送启动请求，但未检测到客户端进程（可能仍在启动）"

    def stop(self, timeout: float = 8.0) -> tuple[bool, str]:
        """关闭 Codex 客户端进程（不删除任何数据）。"""
        procs = self.processes()
        if not procs:
            return True, "Codex 客户端未在运行"
        logger.info("正在关闭 Codex 客户端（%d 个进程）", len(procs))
        for proc in procs:
            try:
                proc.terminate()
            except (psutil.Error if psutil else OSError):
                continue
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = self.processes()
            if not remaining:
                return True, "Codex 客户端已关闭"
            time.sleep(0.3)
        for proc in self.processes():
            try:
                proc.kill()
            except (psutil.Error if psutil else OSError):
                continue
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if not self.is_running():
                return True, "Codex 客户端已关闭"
            time.sleep(0.3)
        return False, "无法关闭 Codex 客户端，请手动退出后重试"

    def restart(self) -> tuple[bool, str]:
        """关闭并重新启动 Codex 客户端（仅在用户明确确认后调用）。"""
        was_running = self.is_running()
        if was_running:
            ok, message = self.stop()
            if not ok:
                return False, message
            time.sleep(0.6)
        ok, message = self.launch()
        return ok, message

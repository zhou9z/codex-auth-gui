"""浏览器检测与启动：登录时可用其他浏览器打开登录页面。"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping


@dataclass(frozen=True)
class BrowserInfo:
    name: str
    executable: str


_BROWSER_EXE_NAMES: dict[str, tuple[str, ...]] = {
    "Edge": ("msedge.exe",),
    "Chrome": ("chrome.exe",),
    "Firefox": ("firefox.exe",),
    "Brave": ("brave.exe",),
}


def _candidate_paths(name: str, env: Mapping[str, str]) -> list[str]:
    pf = env.get("ProgramFiles") or r"C:\Program Files"
    pf86 = env.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    local = env.get("LOCALAPPDATA") or ""
    if name == "Edge":
        return [
            os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        ]
    if name == "Chrome":
        return [
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else "",
        ]
    if name == "Firefox":
        return [
            os.path.join(pf, "Mozilla Firefox", "firefox.exe"),
            os.path.join(pf86, "Mozilla Firefox", "firefox.exe"),
        ]
    if name == "Brave":
        return [
            os.path.join(pf, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(pf86, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(local, "BraveSoftware", "Brave-Browser", "Application", "brave.exe") if local else "",
        ]
    return []


def _registry_app_path(exe_name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:  # pragma: no cover - 非 Windows 环境
        return None
    subkeys = (
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"),
    )
    for hive, subkey in subkeys:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, None)
        except OSError:
            continue
        if isinstance(value, str):
            path = value.strip().strip('"')
            if path:
                return path
    return None


def detect_browsers(
    env: Mapping[str, str] | None = None,
    file_check: Callable[[str], bool] | None = None,
    registry_lookup: Callable[[str], str | None] | None = None,
) -> list[BrowserInfo]:
    """检测本机已安装的 Edge / Chrome / Firefox / Brave，按固定顺序返回。"""
    env = os.environ if env is None else env
    file_check = file_check or (lambda path: Path(path).is_file())
    registry_lookup = registry_lookup or _registry_app_path
    found: list[BrowserInfo] = []
    seen: set[str] = set()
    for name, exe_names in _BROWSER_EXE_NAMES.items():
        executable: str | None = None
        for exe_name in exe_names:
            candidate = registry_lookup(exe_name)
            if candidate and file_check(candidate):
                executable = candidate
                break
        if executable is None:
            for candidate in _candidate_paths(name, env):
                if candidate and file_check(candidate):
                    executable = candidate
                    break
        if executable is None:
            continue
        key = os.path.normcase(os.path.normpath(executable))
        if key in seen:
            continue
        seen.add(key)
        found.append(BrowserInfo(name=name, executable=executable))
    return found


def launch_browser(executable: str, url: str) -> bool:
    """用指定浏览器打开链接；浏览器进程独立运行，不阻塞当前程序。"""
    if not executable or not url:
        return False
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    try:
        subprocess.Popen([executable, url], **kwargs)
    except OSError:
        return False
    return True

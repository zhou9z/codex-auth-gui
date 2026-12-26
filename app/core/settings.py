"""应用设置持久化、路径约定与开机自启动（Windows 注册表）。"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

APP_DIR_NAME = "CodexAuthGUI"
AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "CodexAuthGUI"

THEME_VALUES = ("dark", "light", "system")
REFRESH_MODES = ("api", "local")
MIN_REFRESH_INTERVAL = 60
MAX_REFRESH_INTERVAL = 3600
DEFAULT_REFRESH_INTERVAL = 300
DEFAULT_PRICE_REFRESH_INTERVAL = 300


def app_data_dir() -> Path:
    """本应用的数据目录（设置、日志、默认备份），可用环境变量覆盖。"""
    override = os.environ.get("CODEX_AUTH_GUI_HOME", "").strip()
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    return Path(base) / APP_DIR_NAME


def default_backup_dir(data_dir: Path | None = None) -> str:
    return str((data_dir or app_data_dir()) / "backups")


def default_log_dir(data_dir: Path | None = None) -> Path:
    return (data_dir or app_data_dir()) / "logs"


def codex_home_dir() -> Path:
    """Codex 工作区目录：优先 CODEX_HOME 环境变量，否则 ~/.codex。"""
    override = os.environ.get("CODEX_HOME", "").strip()
    if override:
        return Path(override)
    return Path(os.path.expanduser("~")) / ".codex"


@dataclass
class AppSettings:
    theme: str = "dark"                    # dark | light | system
    auto_refresh_enabled: bool = True
    auto_refresh_interval: int = DEFAULT_REFRESH_INTERVAL  # 秒，60..3600
    refresh_mode: str = "api"              # api | local
    daily_price_enabled: bool = False
    daily_price_interval: int = DEFAULT_PRICE_REFRESH_INTERVAL  # 秒，60..3600
    minimize_to_tray: bool = True
    autostart: bool = False
    notifications_enabled: bool = False
    reset_reminder_enabled: bool = True
    auto_switch_enabled: bool = False
    backup_dir: str = ""
    codex_auth_path: str = ""

    def normalized(self) -> "AppSettings":
        theme = self.theme if self.theme in THEME_VALUES else "dark"
        refresh_mode = self.refresh_mode if self.refresh_mode in REFRESH_MODES else "api"
        try:
            interval = int(self.auto_refresh_interval)
        except (TypeError, ValueError):
            interval = DEFAULT_REFRESH_INTERVAL
        interval = max(MIN_REFRESH_INTERVAL, min(MAX_REFRESH_INTERVAL, interval))
        try:
            price_interval = int(self.daily_price_interval)
        except (TypeError, ValueError):
            price_interval = DEFAULT_PRICE_REFRESH_INTERVAL
        price_interval = max(MIN_REFRESH_INTERVAL, min(MAX_REFRESH_INTERVAL, price_interval))
        return replace(
            self,
            theme=theme,
            refresh_mode=refresh_mode,
            auto_refresh_interval=interval,
            daily_price_enabled=bool(self.daily_price_enabled),
            daily_price_interval=price_interval,
            auto_refresh_enabled=bool(self.auto_refresh_enabled),
            minimize_to_tray=bool(self.minimize_to_tray),
            autostart=bool(self.autostart),
            notifications_enabled=bool(self.notifications_enabled),
            reset_reminder_enabled=bool(self.reset_reminder_enabled),
            auto_switch_enabled=bool(self.auto_switch_enabled),
            backup_dir=str(self.backup_dir or "").strip(),
            codex_auth_path=str(self.codex_auth_path or "").strip(),
        )

    def effective_backup_dir(self, data_dir: Path | None = None) -> str:
        return self.backup_dir or default_backup_dir(data_dir)


class SettingsStore:
    """JSON 设置文件读写；文件损坏时回退默认值，不中断启动。"""

    def __init__(self, path: Path, data_dir: Path | None = None):
        self.path = Path(path)
        self.data_dir = data_dir or self.path.parent
        self.load_error: str | None = None

    def load(self) -> AppSettings:
        self.load_error = None
        if not self.path.exists():
            return AppSettings()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("settings root is not an object")
            allowed = {f for f in AppSettings.__dataclass_fields__}
            data = {k: v for k, v in raw.items() if k in allowed}
            return AppSettings(**data).normalized()
        except Exception as exc:  # noqa: BLE001 - 损坏文件需回退默认值
            self.load_error = str(exc)
            return AppSettings()

    def save(self, settings: AppSettings) -> None:
        settings = settings.normalized()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


# ---------------------------------------------------------------------------
# 开机自启动（HKCU\Software\Microsoft\Windows\CurrentVersion\Run）
# ---------------------------------------------------------------------------

def build_autostart_command(
    frozen: bool | None = None,
    executable: str | None = None,
    entry_script: str | None = None,
) -> str:
    """生成写入注册表的启动命令（启动后最小化到托盘）。"""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if executable is None:
        executable = sys.executable
    if frozen:
        return f'"{executable}" --minimized'
    exe_path = Path(executable)
    pythonw = exe_path.with_name("pythonw.exe")
    launcher = str(pythonw if pythonw.exists() else exe_path)
    if entry_script is None:
        entry_script = str(Path(__file__).resolve().parents[2] / "run.py")
    return f'"{launcher}" "{entry_script}" --minimized'


def is_autostart_enabled() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY) as key:
            value, _ = winreg.QueryValueEx(key, AUTOSTART_VALUE_NAME)
            return bool(str(value).strip())
    except OSError:
        return False


def set_autostart(enabled: bool, command: str | None = None) -> None:
    if os.name != "nt":
        raise OSError("开机自启动仅支持 Windows")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, command or build_autostart_command())
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass

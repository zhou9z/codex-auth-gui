"""资源与数据路径辅助。"""

from __future__ import annotations

import sys
from pathlib import Path

from .core.settings import app_data_dir, default_backup_dir, default_log_dir

APP_ROOT = Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """打包后（PyInstaller --onefile）与源码运行时的资源目录。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "app" / "resources"
        if candidate.is_dir():
            return candidate
        return Path(meipass) / "resources"
    return Path(__file__).resolve().parent / "resources"


def resource_path(*parts: str) -> Path:
    return resource_dir().joinpath(*parts)


def resource_url(*parts: str) -> str:
    """QSS url() 可用的路径（使用正斜杠）。"""
    return str(resource_path(*parts)).replace("\\", "/")


def app_home() -> Path:
    return app_data_dir()


def backup_default_dir() -> str:
    return default_backup_dir()


def log_default_dir() -> Path:
    return default_log_dir()

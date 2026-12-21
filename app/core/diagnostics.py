"""诊断信息导出：把日志、设置与运行环境摘要打包为 ZIP，便于排查问题。"""

from __future__ import annotations

import platform
import zipfile
from datetime import datetime
from pathlib import Path

from .. import APP_NAME, __version__


def build_diagnostics_text(controller) -> str:
    """生成不包含账号凭证的运行环境摘要。"""
    state = controller.state
    info = state.cli_info
    client = state.client_info
    accounts = state.accounts.accounts if state.accounts is not None else ()
    lines = [
        f"应用：{APP_NAME} v{__version__}",
        f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"系统：{platform.system()} {platform.release()} ({platform.version()})",
        f"Python：{platform.python_version()}",
        f"应用数据目录：{controller.data_dir}",
        f"codex-auth 可用：{info.available}",
        f"codex-auth 版本：{info.version or '未知'}",
        f"codex-auth 路径：{info.executable or '未检测到'}",
        f"Codex 客户端：{client.describe()}",
        f"客户端运行中：{state.client_running}",
        f"账号数量：{len(accounts)}",
        f"当前状态：{state.status_text}",
        f"最近刷新失败：{state.last_refresh_error or '无'}",
        f"刷新警告：{state.refresh_warning or '无'}",
    ]
    return "\n".join(lines) + "\n"


def export_diagnostics(controller, target: str | Path) -> Path:
    """导出诊断包：diagnostics.txt、已脱敏日志与设置文件。"""
    target_path = Path(target)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    log_dir = Path(controller.data_dir) / "logs"
    settings_path = getattr(controller.settings_store, "path", None)
    with zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.txt", build_diagnostics_text(controller))
        if log_dir.is_dir():
            for path in sorted(log_dir.glob("app.log*")):
                if path.is_file():
                    archive.write(path, f"logs/{path.name}")
        if settings_path is not None:
            settings_file = Path(settings_path)
            if settings_file.is_file():
                archive.write(settings_file, "settings.json")
    return target_path

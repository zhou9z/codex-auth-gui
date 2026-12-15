"""应用入口。"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, __version__
from .controller import AppController
from .core.logging_setup import get_logger, setup_logging
from .core.redaction import redact_text
from .core.settings import SettingsStore, app_data_dir, default_log_dir
from .ui import icons, theme as theme_mod
from .ui.main_window import MainWindow
from .ui.tray import TrayController


def _configure_font(app: QApplication) -> None:
    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"])
    font.setPointSize(10)
    app.setFont(font)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    minimized = "--minimized" in args[1:]
    debug = "--debug" in args[1:]

    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:  # noqa: BLE001
        pass

    app = QApplication(args)
    app.setApplicationName("CodexAuthGUI")
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("CodexAuthGUI")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    _configure_font(app)

    data_dir = app_data_dir()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    logger = setup_logging(default_log_dir(data_dir), debug_console=debug)
    logger.info("启动 %s v%s", APP_NAME, __version__)

    def _excepthook(exc_type, exc_value, exc_tb):
        logger.error("未捕获异常", exc_info=(exc_type, exc_value, exc_tb))
        try:
            QMessageBox.warning(None, "发生错误", f"程序遇到未预期的错误：\n{redact_text(str(exc_value))}")
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = _excepthook

    store = SettingsStore(data_dir / "settings.json", data_dir=data_dir)
    settings = store.load()
    if store.load_error:
        logger.warning("设置文件读取失败，已回退默认设置：%s", store.load_error)

    controller = AppController(store, settings)
    theme_manager = theme_mod.ThemeManager(app)
    theme_manager.apply(controller.settings.theme)
    window = MainWindow(controller, store, theme_manager)
    tray = TrayController(controller, window)
    window.attach_tray(tray)
    if tray.available:
        tray.show()

    if not (minimized and tray.available):
        window.show()
    else:
        logger.info("以最小化到托盘模式启动")

    controller.initialize()
    exit_code = app.exec()
    logger.info("应用退出，代码 %s", exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())

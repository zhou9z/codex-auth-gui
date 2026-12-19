"""应用入口。"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, __version__
from .controller import AppController
from .core.logging_setup import get_logger, setup_logging
from .core.redaction import redact_text
from .core.settings import SettingsStore, app_data_dir, default_log_dir
from .single_instance import SingleInstance
from .ui import icons, theme as theme_mod
from .ui.dialogs import AlreadyRunningDialog
from .ui.main_window import MainWindow
from .ui.tray import TrayController


def _configure_font(app: QApplication) -> None:
    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"])
    font.setPointSize(10)
    app.setFont(font)


def _install_qt_translations(app: QApplication) -> QTranslator | None:
    """加载 Qt 自带的中文翻译，让标准按钮/文件对话框也显示中文。"""
    try:
        QLocale.setDefault(QLocale(QLocale.Language.Chinese, QLocale.Country.China))
    except Exception:  # noqa: BLE001
        pass
    dirs: list[str] = []
    try:
        dirs.append(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    except Exception:  # noqa: BLE001
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(os.path.join(meipass, "PySide6", "translations"))
        dirs.append(os.path.join(meipass, "translations"))
    search_dirs = [path for path in dict.fromkeys(dirs) if path and os.path.isdir(path)]
    for name in ("qtbase_zh_CN", "qt_zh_CN"):
        for path in search_dirs:
            translator = QTranslator(app)
            if translator.load(name, path):
                app.installTranslator(translator)
                return translator
    return None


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
    _install_qt_translations(app)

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

    theme_manager = theme_mod.ThemeManager(app)
    theme_manager.apply(settings.theme)

    instance = SingleInstance()
    if not instance.try_become_primary():
        logger.info("检测到已有窗口正在运行，显示提示")
        dialog = AlreadyRunningDialog()
        dialog.exec()
        if dialog.open_requested:
            if instance.notify_existing():
                logger.info("已请求打开原有窗口")
            else:
                logger.warning("请求打开原有窗口失败")
        return 0

    controller = AppController(store, settings)
    window = MainWindow(controller, store, theme_manager)
    tray = TrayController(controller, window)
    window.attach_tray(tray)
    if tray.available:
        tray.show()

    def _activate_existing_window() -> None:
        window.show_main()
        window.show_toast("已有窗口正在运行，已切换到当前窗口")

    instance.activation_requested.connect(_activate_existing_window)

    if not (minimized and tray.available):
        window.show()
    else:
        logger.info("以最小化到托盘模式启动")

    controller.initialize()
    exit_code = app.exec()
    instance.close()
    logger.info("应用退出，代码 %s", exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())

"""对话框：重命名、移除确认、切换成功、添加账号登录、恢复预览、进度等。"""

from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QProcess, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..core.backup import RestorePreview, format_size
from ..core.browser import BrowserInfo, detect_browsers, launch_browser
from ..core.cli import CliClient, decode_output, process_command, strip_ansi
from ..core.diagnostics import export_diagnostics
from ..core.models import (
    Account,
    SwitchResult,
    format_local,
    format_plan,
    format_reset_count,
    format_reset_credit_expiry,
)
from ..core import privacy
from ..core.privacy import mask_text
from ..core.redaction import redact_text
from . import icons
from .privacy_ui import apply_mosaic
from .widgets import (
    Avatar,
    Badge,
    Banner,
    Card,
    LinearProgress,
    Separator,
    make_button,
    make_label,
)


def _dialog_title_bar(dialog: QDialog, title: str) -> None:
    dialog.setWindowTitle(f"{title} - {APP_NAME}")


def _masked_label(text: str | None, role: str | None = None, wrap: bool = False) -> QLabel:
    """可能被打码的标签；开启打码时随机替换文本并叠加马赛克。"""
    label = make_label(mask_text(text) or "", role, wrap=wrap)
    apply_mosaic(label)
    return label


def _masked_avatar(name: str, size: int) -> Avatar:
    avatar = Avatar(mask_text(name) or "?", size)
    apply_mosaic(avatar)
    return avatar


def show_error(parent: QWidget | None, title: str, message: str, detail: str = "") -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText(message)
    if detail:
        box.setDetailedText(detail)
    box.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    box.exec()


def show_info(parent: QWidget | None, title: str, message: str, detail: str = "") -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Information)
    box.setText(message)
    if detail:
        box.setDetailedText(detail)
    box.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    box.exec()


# ---------------------------------------------------------------------------
# 修改昵称
# ---------------------------------------------------------------------------

class RenameDialog(QDialog):
    def __init__(self, account: Account, parent: QWidget | None = None):
        super().__init__(parent)
        _dialog_title_bar(self, "修改账号昵称")
        self.setModal(True)
        self.setMinimumWidth(420)
        self._account = account

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        avatar = _masked_avatar(account.display_name, 36)
        header.addWidget(avatar)
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(_masked_label(account.display_name, "cardTitle"))
        info.addWidget(_masked_label(account.email or "（无邮箱）", "small"))
        header.addLayout(info, 1)
        layout.addLayout(header)

        layout.addWidget(make_label("账号昵称", "secondary"))
        self.input = QLineEdit(account.alias or "")
        if privacy.is_enabled():
            self.input.setEchoMode(QLineEdit.EchoMode.Password)
        self.input.setPlaceholderText("例如：工作号、个人号")
        self.input.setMaxLength(40)
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(self._on_save)
        layout.addWidget(self.input)
        layout.addWidget(make_label("留空并保存将清除昵称。昵称不能全是数字，也不能以 “-” 或 “:” 开头。", "muted", wrap=True))

        self.error_label = make_label("", "small")
        self.error_label.setStyleSheet("color: #f0614f;")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = make_button("取消", variant="ghost", on_click=self.reject)
        self.save_btn = make_button("保存", variant="primary", on_click=self._on_save)
        self.save_btn.setDefault(True)
        buttons.addWidget(cancel)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

    def _on_save(self) -> None:
        text = self.input.text().strip()
        if text:
            if text.startswith("-") or text.startswith(":"):
                self._show_error("昵称不能以 “-” 或 “:” 开头")
                return
            if text.isdigit():
                self._show_error("昵称不能全部是数字（数字会被当作账号序号）")
                return
            if any(ord(ch) < 32 for ch in text):
                self._show_error("昵称不能包含控制字符")
                return
        self.accept()

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def value(self) -> str | None:
        text = self.input.text().strip()
        return text or None


# ---------------------------------------------------------------------------
# 移除账号确认（需勾选确认，二次确认）
# ---------------------------------------------------------------------------

class RemoveConfirmDialog(QDialog):
    def __init__(self, account: Account, parent: QWidget | None = None):
        super().__init__(parent)
        _dialog_title_bar(self, "移除账号")
        self.setModal(True)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        title = make_label(f"确定要移除 {mask_text(account.display_name)} 吗？", "cardTitle")
        layout.addWidget(title)

        card = Card(padding=12, spacing=4)
        email_label = _masked_label(account.email or "（无邮箱）", "secondary")
        if not privacy.is_enabled():
            email_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.vbox.addWidget(email_label)
        card.vbox.addWidget(make_label(f"订阅类型：{format_plan(account.plan)}", "muted"))
        layout.addWidget(card)

        warn_text = (
            "移除后，该账号保存在本机的登录凭证快照会被删除，之后需要重新登录才能再次添加此账号。"
            "Codex 的历史对话与工作区数据保留在原处。"
        )
        if account.active:
            warn_text += "\n\n该账号当前正在使用中：移除后请重启 Codex 客户端，新激活的账号才会生效。"
        banner = Banner(warn_text, tone="warning")
        layout.addWidget(banner)

        self.checkbox = QCheckBox("我确认要移除该账号及其本地凭证快照")
        layout.addWidget(self.checkbox)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = make_button("取消", variant="ghost", on_click=self.reject)
        self.remove_btn = make_button("移除账号", icon_name="trash", variant="danger", on_click=self._confirm)
        self.remove_btn.setEnabled(False)
        self.checkbox.toggled.connect(self.remove_btn.setEnabled)
        buttons.addWidget(cancel)
        buttons.addWidget(self.remove_btn)
        layout.addLayout(buttons)

    def _confirm(self) -> None:
        if self.checkbox.isChecked():
            self.accept()


# ---------------------------------------------------------------------------
# 使用重置额度确认（需勾选确认，二次确认）
# ---------------------------------------------------------------------------

class ResetCreditConfirmDialog(QDialog):
    """手动使用重置额度前的二次确认；不勾选确认项无法继续。"""

    def __init__(self, account: Account, parent: QWidget | None = None):
        super().__init__(parent)
        _dialog_title_bar(self, "使用重置额度")
        self.setModal(True)
        self.setMinimumWidth(480)
        self._account = account

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(_masked_avatar(account.display_name, 36))
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(_masked_label(account.display_name, "cardTitle"))
        info.addWidget(_masked_label(account.email or "（无邮箱）", "small"))
        header.addLayout(info, 1)
        layout.addLayout(header)

        count = account.usage.available_reset_count
        can_redeem = count is not None and count > 0
        now = time.time()
        card = Card(padding=12, spacing=4)
        count_label = make_label(f"可用重置额度：{format_reset_count(count)}", "secondary")
        count_label.setProperty("color", "warning" if can_redeem else "muted")
        card.vbox.addWidget(count_label)
        earliest = account.usage.next_reset_credit
        expiry_text = format_reset_credit_expiry(earliest.expires_at, now) if earliest is not None else "未知"
        card.vbox.addWidget(make_label(f"最早到期：{expiry_text}", "muted", wrap=True))
        card.vbox.addWidget(make_label(f"订阅类型：{format_plan(account.plan)}", "muted"))
        layout.addWidget(card)

        warn_text = (
            f"将调用 codex-auth reset，为 {mask_text(account.display_name)} 消耗 1 张最早过期的重置额度卡，"
            "以重置该账号的用量限制。\n"
            "该操作会修改服务端账号状态，消耗后通常不可撤销，请确认确实需要后再继续。\n"
            "只影响该账号；当前账号、历史对话与工作区数据保持原样。"
        )
        layout.addWidget(Banner(warn_text, tone="warning"))

        self.checkbox = QCheckBox("我确认消耗 1 次重置额度（不可撤销）")
        self.checkbox.setEnabled(can_redeem)
        layout.addWidget(self.checkbox)
        if not can_redeem:
            hint = "没有可用或状态未知的重置额度，无法执行重置。请先刷新数据。"
            layout.addWidget(make_label(hint, "muted", wrap=True))

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = make_button("取消", variant="ghost", on_click=self.reject)
        self.confirm_btn = make_button(
            "确认使用重置额度", icon_name="reset", variant="danger", on_click=self._confirm
        )
        self.confirm_btn.setEnabled(False)
        self.checkbox.toggled.connect(self.confirm_btn.setEnabled)
        buttons.addWidget(cancel)
        buttons.addWidget(self.confirm_btn)
        layout.addLayout(buttons)
        self._can_redeem = can_redeem

    def _confirm(self) -> None:
        if self._can_redeem and self.checkbox.isChecked():
            self.accept()


# ---------------------------------------------------------------------------
# 切换成功：提示重启客户端 + 账号隔离说明
# ---------------------------------------------------------------------------

class SwitchSuccessDialog(QDialog):
    def __init__(
        self,
        account: Account,
        client_running: bool,
        headline: str = "账号已切换",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        _dialog_title_bar(self, headline)
        self.setModal(True)
        self.setMinimumWidth(500)
        self.choice = "none"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(_masked_avatar(account.display_name, 40))
        info = QVBoxLayout()
        info.setSpacing(3)
        info.addWidget(make_label(headline, "cardTitle"))
        identity = account.email or account.display_name
        identity_label = account.alias or account.identity_label
        info.addWidget(make_label(f"当前账号：{mask_text(identity_label)}", "secondary"))
        if account.alias and account.email:
            info.addWidget(_masked_label(account.email, "muted"))
        header.addLayout(info, 1)
        header.addWidget(Badge(format_plan(account.plan), "outline"), 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        if client_running:
            banner = Banner(
                "Codex 客户端正在运行。账号切换后需要重启客户端才会生效。\n"
                "重启前请先保存正在进行或尚未完成的任务与编辑内容，重启会中断当前正在运行的会话。",
                tone="warning",
            )
        else:
            banner = Banner("Codex 客户端当前未在运行。下次启动客户端时将自动使用新账号。", tone="info")
        layout.addWidget(banner)

        isolation = Banner(
            "提示：Codex 的历史对话按账号隔离显示。如果切换后看不到原有对话，这是账号隔离机制，"
            "原历史数据保留在原处；切换回原账号即可查看。",
            tone="info",
            icon_name="shield",
        )
        layout.addWidget(isolation)

        buttons = QHBoxLayout()
        buttons.addSpacing(2)
        if client_running:
            later = make_button("稍后手动重启", variant="ghost", on_click=lambda: self._choose("none"))
            restart = make_button("立即重启客户端", icon_name="refresh", variant="primary", on_click=lambda: self._choose("restart"))
            restart.setDefault(True)
            buttons.addWidget(later)
            buttons.addStretch(1)
            buttons.addWidget(restart)
        else:
            done = make_button("完成", variant="ghost", on_click=lambda: self._choose("none"))
            launch = make_button("启动 Codex 客户端", icon_name="play", variant="primary", on_click=lambda: self._choose("launch"))
            buttons.addWidget(done)
            buttons.addStretch(1)
            buttons.addWidget(launch)
        layout.addLayout(buttons)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()


# ---------------------------------------------------------------------------
# 添加账号（login 流程）
# ---------------------------------------------------------------------------

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_ANSI_STRIP_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class LoginDialog(QDialog):
    """运行 codex-auth login [--device-auth]，实时显示输出与登录链接。"""

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(parent)
        _dialog_title_bar(self, "添加账号")
        self.controller = controller
        self.setModal(True)
        self.setMinimumSize(560, 470)
        self.succeeded = False
        self._process: QProcess | None = None
        self._exclusive_held = False
        self._started = False
        self._cancelled = False
        self._login_url: str | None = None
        self._output_buffer = ""
        self._custom_browser: BrowserInfo | None = None
        self._login_browser: BrowserInfo | None = None
        self._browser_opened = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        layout.addWidget(make_label("添加账号", "cardTitle"))
        desc = make_label(
            "通过官方 codex-auth 登录命令添加新的 ChatGPT 账号。登录成功后账号会被保存到本机，"
            "并自动设为当前账号。登录过程在后台运行。",
            "secondary",
            wrap=True,
        )
        layout.addWidget(desc)

        method_row = QHBoxLayout()
        method_row.setSpacing(10)
        method_row.addWidget(make_label("登录方式", "secondary"))
        self.method_combo = QComboBox()
        self.method_combo.addItem("设备码登录（推荐，在浏览器输入设备码）", "device")
        self.method_combo.addItem("浏览器登录（由 codex 登录命令自动打开浏览器）", "browser")
        self.method_combo.setMinimumWidth(300)
        method_row.addWidget(self.method_combo, 1)
        layout.addLayout(method_row)

        self.status_card = Card(padding=14, spacing=8)
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status_label = make_label("尚未开始登录", "value")
        self.status_label.setWordWrap(True)
        status_row.addWidget(self.status_label, 1)
        self.progress = LinearProgress()
        self.progress.set_percent(None)
        self.status_card.vbox.addLayout(status_row)
        self.status_card.vbox.addWidget(self.progress)
        self.hint_label = make_label("点击下方“使用默认浏览器开始登录”后，请按提示在浏览器中完成 OpenAI 账号登录。", "small", wrap=True)
        self.status_card.vbox.addWidget(self.hint_label)

        link_row = QHBoxLayout()
        link_row.setSpacing(8)
        self.open_link_btn = make_button(
            "打开登录页面",
            icon_name="external",
            size="sm",
            tooltip="使用系统默认浏览器打开登录页面",
            on_click=self._open_link,
        )
        self.copy_link_btn = make_button("复制链接/代码", size="sm", on_click=self._copy_link)
        self.open_link_btn.setEnabled(False)
        self.copy_link_btn.setEnabled(False)
        link_row.addWidget(self.open_link_btn)
        link_row.addWidget(self.copy_link_btn)
        link_row.addStretch(1)
        self.status_card.vbox.addLayout(link_row)
        layout.addWidget(self.status_card)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(400)
        self.log_view.setPlaceholderText("登录输出将显示在这里…")
        self.log_view.setMinimumHeight(120)
        layout.addWidget(self.log_view, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addStretch(1)
        self.cancel_btn = make_button("取消", variant="ghost", on_click=self.reject)
        self.start_btn = make_button(
            "使用默认浏览器开始登录",
            icon_name="play",
            variant="primary",
            tooltip="使用系统默认浏览器打开登录页面并开始登录",
            on_click=self._start,
        )
        self.start_btn.setDefault(True)
        self.start_menu_btn = QToolButton()
        self.start_menu_btn.setObjectName("splitArrow")
        self.start_menu_btn.setFixedSize(30, 34)
        self.start_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_menu_btn.setToolTip("选择其他浏览器开始登录")
        icons.bind_icon(self.start_menu_btn, "chevron_down", "secondary", 12)
        self.start_menu_btn.clicked.connect(self._show_browser_menu)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.start_menu_btn)
        layout.addLayout(buttons)

    # -- 流程控制 ---------------------------------------------------------

    def _selected_device(self) -> bool:
        return self.method_combo.currentData() == "device"

    def _start(self) -> None:
        self._start_with_browser(None)

    def _start_with_browser(self, browser: BrowserInfo | None) -> None:
        if self._started:
            return
        cli = self.controller.cli
        if cli is None:
            self._set_status("未找到可用的 codex-auth，无法开始登录", error=True)
            return
        if not self._exclusive_held:
            self.controller.begin_exclusive()
            self._exclusive_held = True
        self._started = True
        self._output_buffer = ""
        self._login_url = None
        self._login_browser = browser
        self._browser_opened = False
        self.log_view.clear()
        self.open_link_btn.setEnabled(False)
        self.copy_link_btn.setEnabled(False)
        self.method_combo.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.start_menu_btn.setEnabled(False)
        self.start_btn.setText("登录中…")
        if browser is None:
            self._set_status("正在启动登录流程…")
        else:
            self._set_status(f"正在启动登录流程，将使用 {browser.name} 打开登录页面…")
        self.progress.set_percent(None)

        args = CliClient.login_args(self._selected_device())
        program, arguments = process_command(cli.executable, args)
        process = QProcess(self)
        self._process = process
        process.setProgram(program)
        process.setArguments(arguments)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._on_ready_read)
        process.finished.connect(self._on_finished)
        process.errorOccurred.connect(self._on_process_error)
        process.start()

    def _on_ready_read(self) -> None:
        if self._process is None:
            return
        raw = bytes(self._process.readAllStandardOutput())
        text = strip_ansi(decode_output(raw))
        if not text:
            return
        self._output_buffer += text
        self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
        self.log_view.insertPlainText(text)
        self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
        urls = _URL_RE.findall(text)
        if urls:
            self._login_url = urls[-1].rstrip(".,);")
            self.open_link_btn.setEnabled(True)
            self.copy_link_btn.setEnabled(True)
            self._update_status_from_output()
            if self._login_browser is not None and not self._browser_opened:
                self._browser_opened = True
                self._open_link_with(self._login_browser)
            return
        self._update_status_from_output()

    def _update_status_from_output(self) -> None:
        low = self._output_buffer.lower()
        if "device" in low or "code" in low or "enter" in low:
            self._set_status("等待登录完成…请按上方输出中的提示在浏览器打开链接并输入设备码/确认登录")
        elif self.login_url:
            self._set_status("等待登录完成…请在浏览器中完成授权")
        elif self._output_buffer.strip():
            self._set_status("登录流程运行中，请按下方输出提示操作…")

    def _set_status(self, text: str, error: bool = False) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet("color: #f0614f;" if error else "")
        self.hint_label.setVisible(not error and not self._login_url)
        self.hint_label.setText("提示：若浏览器未自动打开，可点击“打开登录页面”或复制链接到浏览器。")

    @property
    def login_url(self) -> str | None:
        return self._login_url

    def _current_login_url(self) -> str | None:
        urls = _URL_RE.findall(self._output_buffer)
        return self._login_url or (urls[-1] if urls else None)

    def _open_link(self) -> None:
        url = self._current_login_url()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _build_browser_menu(self) -> QMenu:
        menu = QMenu(self)
        browsers = detect_browsers()
        known = {os.path.normcase(os.path.normpath(b.executable)) for b in browsers}
        if self._custom_browser is not None:
            key = os.path.normcase(os.path.normpath(self._custom_browser.executable))
            if key not in known:
                browsers.append(self._custom_browser)
        for browser in browsers:
            action = menu.addAction(f"使用 {browser.name} 开始登录")
            action.triggered.connect(lambda checked=False, b=browser: self._start_with_browser(b))
        if not browsers:
            empty = menu.addAction("未检测到 Edge / Chrome / Firefox / Brave")
            empty.setEnabled(False)
        menu.addSeparator()
        custom_action = menu.addAction("选择其他浏览器…")
        custom_action.triggered.connect(self._choose_browser_and_start)
        return menu

    def _show_browser_menu(self) -> None:
        if self._started:
            return
        menu = self._build_browser_menu()
        menu.exec(self.start_menu_btn.mapToGlobal(self.start_menu_btn.rect().bottomLeft()))

    def _choose_browser_and_start(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "选择浏览器程序",
            "",
            "可执行文件 (*.exe);;所有文件 (*)",
        )
        if not path:
            return
        name = os.path.splitext(os.path.basename(path))[0] or "自定义浏览器"
        browser = BrowserInfo(name=name, executable=path)
        self._custom_browser = browser
        self._start_with_browser(browser)

    def _open_link_with(self, browser: BrowserInfo) -> None:
        url = self._current_login_url()
        if not url:
            return
        if launch_browser(browser.executable, url):
            self._set_status(f"已用 {browser.name} 打开登录页面，请在浏览器中完成登录")
        else:
            show_error(
                self,
                "无法打开浏览器",
                f"未能启动 {browser.name}，请确认程序仍然可用，或选择其他浏览器。",
            )

    def _copy_link(self) -> None:
        if self._output_buffer.strip():
            QGuiApplication.clipboard().setText(self._output_buffer.strip())

    def _on_process_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._started = False
            self._set_status("无法启动登录进程，请检查 codex-auth 是否可正常执行", error=True)
            self.start_btn.setEnabled(True)
            self.start_menu_btn.setEnabled(True)
            self.start_btn.setText("重新开始登录")
            self.method_combo.setEnabled(True)
            self.progress.set_percent(None)

    def _on_finished(self, exit_code: int, _exit_status) -> None:
        if self._cancelled:
            return
        self._on_ready_read()
        self._process = None
        self.progress.set_percent(None)
        if exit_code == 0:
            self.succeeded = True
            self._set_status("登录成功，账号已添加")
            self.progress.set_percent(100)
            self.accept()
            return
        tail = "\n".join(self._output_buffer.strip().splitlines()[-4:])
        self._started = False
        self._set_status(f"登录未完成（退出码 {exit_code}）。请查看下方输出，完成后可重试。", error=True)
        if tail:
            self.log_view.appendPlainText("")
            self.log_view.appendPlainText(f"[退出码 {exit_code}] {tail}")
        self.start_btn.setEnabled(True)
        self.start_menu_btn.setEnabled(True)
        self.start_btn.setText("重新开始登录")
        self.method_combo.setEnabled(True)

    def _kill_process(self) -> None:
        self._cancelled = True
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            pid = int(process.processId() or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5,
                    creationflags=0x08000000 if os.name == "nt" else 0,
                )
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            process.kill()
            process.waitForFinished(1500)
        except RuntimeError:
            pass

    def _release_exclusive(self) -> None:
        if self._exclusive_held:
            self._exclusive_held = False
            self.controller.end_exclusive(refresh=False)

    def done(self, result: int) -> None:
        if not (result == QDialog.DialogCode.Accepted and self.succeeded):
            self._kill_process()
            self._release_exclusive()
        super().done(result)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# 恢复预览与确认
# ---------------------------------------------------------------------------

class RestorePreviewDialog(QDialog):
    def __init__(
        self,
        preview: RestorePreview,
        client_running: bool,
        client_checker: Callable[[], bool],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        _dialog_title_bar(self, "恢复备份")
        self.setModal(True)
        self.setMinimumSize(700, 600)
        self.preview = preview
        self.client_checker = client_checker

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        layout.addWidget(make_label("恢复备份预览", "cardTitle"))
        created = format_local(preview.created_at, "%Y-%m-%d %H:%M:%S") if preview.created_at else "未知"
        summary = (
            f"备份时间：{created}　|　目标工作区：{preview.target_home}\n"
            f"将新增 {preview.to_add} 个文件，覆盖 {preview.to_overwrite} 个文件，"
            f"跳过 {preview.unchanged} 个内容相同的文件，共约 {format_size(preview.total_bytes)}"
        )
        summary_label = make_label(summary, "secondary", wrap=True)
        layout.addWidget(summary_label)

        self.client_banner = Banner("", tone="warning" if client_running else "success")
        layout.addWidget(self.client_banner)
        self._update_client_banner(client_running)

        notes = [
            "恢复只补齐或覆盖备份中列出的工作区数据，工作区中额外的历史文件会保留。",
            "登录凭证（auth.json、accounts/、registry.json、.sandbox-secrets 等）不在备份与恢复范围内。",
            "恢复前会自动为当前工作区创建一份安全备份，以便需要时回退。",
        ]
        notes.extend(preview.warnings)
        note_text = "\n".join(f"• {n}" for n in notes)
        layout.addWidget(Banner(note_text, tone="info", icon_name="shield"))

        header = QHBoxLayout()
        header.addWidget(make_label("文件变更明细", "sectionTitle"))
        header.addStretch(1)
        header.addWidget(make_label("操作", "muted"))
        layout.addLayout(header)

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["操作", "文件（相对工作区）", "大小"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setDefaultSectionSize(26)
        layout.addWidget(self.table, 1)

        limit = 200
        action_names = {"new": "新增", "overwrite": "覆盖", "unchanged": "相同（跳过）"}
        entries = preview.entries[:limit]
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            action_item = QTableWidgetItem(action_names.get(entry.action, entry.action))
            self.table.setItem(row, 0, action_item)
            self.table.setItem(row, 1, QTableWidgetItem(entry.relpath))
            size_item = QTableWidgetItem(format_size(entry.size))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 2, size_item)
        if len(preview.entries) > limit:
            layout.addWidget(make_label(f"仅显示前 {limit} 条，共 {len(preview.entries)} 条", "muted"))
        elif not preview.entries:
            layout.addWidget(make_label("备份中没有可恢复的文件", "muted"))

        self.checkbox = QCheckBox("确认恢复：恢复会覆盖目标工作区中的同名文件，且已退出 Codex 客户端")
        self.checkbox.setEnabled(not client_running)
        layout.addWidget(self.checkbox)

        buttons = QHBoxLayout()
        self.recheck_btn = make_button("重新检测客户端", size="sm", on_click=self._recheck_client)
        buttons.addWidget(self.recheck_btn)
        buttons.addStretch(1)
        cancel = make_button("取消", variant="ghost", on_click=self.reject)
        self.confirm_btn = make_button("确认恢复", icon_name="restore", variant="danger", on_click=self._confirm)
        self.confirm_btn.setEnabled(False)
        self.checkbox.toggled.connect(self.confirm_btn.setEnabled)
        buttons.addWidget(cancel)
        buttons.addWidget(self.confirm_btn)
        layout.addLayout(buttons)

        self._client_running = client_running

    def _update_client_banner(self, running: bool) -> None:
        self._client_running = running
        if running:
            self.client_banner.setProperty("tone", "warning")
            self.client_banner.label.setText(
                "检测到 Codex 客户端正在运行。恢复工作区数据库前请先完全退出 Codex 客户端（包括系统托盘中的进程），"
                "退出后点击“重新检测客户端”。"
            )
        else:
            self.client_banner.setProperty("tone", "success")
            self.client_banner.label.setText("Codex 客户端当前未在运行，可以安全执行恢复。")
        style = self.client_banner.style()
        style.unpolish(self.client_banner)
        style.polish(self.client_banner)
        self.client_banner.update()

    def _recheck_client(self) -> None:
        running = bool(self.client_checker())
        self._update_client_banner(running)
        self.checkbox.setEnabled(not running)
        if running:
            self.checkbox.setChecked(False)
        self.confirm_btn.setEnabled((not running) and self.checkbox.isChecked())

    def _confirm(self) -> None:
        if self._client_running or not self.checkbox.isChecked():
            return
        self.accept()


# ---------------------------------------------------------------------------
# 进度对话框
# ---------------------------------------------------------------------------

class ProgressDialog(QDialog):
    def __init__(self, title: str, heading: str, parent: QWidget | None = None, cancellable: bool = True):
        super().__init__(parent)
        _dialog_title_bar(self, title)
        self.setModal(True)
        self.setMinimumWidth(480)
        self.cancelled = False
        self.on_cancel: Callable[[], None] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(make_label(heading, "cardTitle"))
        self.detail_label = make_label("正在准备…", "secondary", wrap=True)
        layout.addWidget(self.detail_label)
        self.progress = LinearProgress()
        self.progress.set_percent(0)
        layout.addWidget(self.progress)
        self.sub_label = make_label("", "muted")
        layout.addWidget(self.sub_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = make_button("取消", variant="ghost", on_click=self._on_cancel)
        self.cancel_btn.setVisible(cancellable)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

    def _on_cancel(self) -> None:
        self.cancelled = True
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("正在取消…")
        if self.on_cancel is not None:
            self.on_cancel()

    def set_progress(self, percent: float | None, detail: str | None = None, sub: str | None = None) -> None:
        if percent is None:
            self.progress.set_percent(None)
        else:
            self.progress.set_percent(percent)
        if detail is not None:
            self.detail_label.setText(detail)
        if sub is not None:
            self.sub_label.setText(sub)

    def reject(self) -> None:  # 禁止 Esc 直接关闭（取消走按钮回调清理）
        if self.cancel_btn.isVisible():
            self._on_cancel()
        else:
            super().reject()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self.cancel_btn.isVisible():
                self._on_cancel()
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# 添加账号成功/备份结果等辅助
# ---------------------------------------------------------------------------

class BackupResultDialog(QDialog):
    def __init__(
        self,
        title: str,
        heading: str,
        summary: str,
        backup_path: str | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        _dialog_title_bar(self, title)
        self.setModal(True)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(12)
        icon_label = QLabel()
        icons.bind_icon(icon_label, "check", "success", 26)
        top.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        text_col.addWidget(make_label(heading, "cardTitle"))
        text_col.addWidget(make_label(summary, "secondary", wrap=True))
        top.addLayout(text_col, 1)
        layout.addLayout(top)

        if backup_path:
            path_label = make_label(backup_path, "muted", wrap=True)
            path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            card = Card(padding=12, spacing=4)
            card.vbox.addWidget(make_label("存放路径", "muted"))
            card.vbox.addWidget(path_label)
            layout.addWidget(card)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        if backup_path:
            open_btn = make_button("打开所在文件夹", icon_name="folder", on_click=lambda: self._open_folder(backup_path))
            buttons.addWidget(open_btn)
        close_btn = make_button("完成", variant="primary", on_click=self.accept)
        close_btn.setDefault(True)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    @staticmethod
    def _open_folder(path: str) -> None:
        try:
            if os.path.isdir(path):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                os.startfile(os.path.dirname(path))  # type: ignore[attr-defined]
        except OSError:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


# ---------------------------------------------------------------------------
# 已有多窗口提示
# ---------------------------------------------------------------------------

class AlreadyRunningDialog(QDialog):
    """重复启动时的提示：点击按钮后切换到已有窗口，不再新开程序。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        _dialog_title_bar(self, "已有窗口正在运行")
        self.setModal(True)
        self.setMinimumWidth(460)
        self.open_requested = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        layout.addWidget(make_label("检测到已有窗口正在运行", "cardTitle"))
        layout.addWidget(
            make_label(
                "本机已有一个 Codex Auth GUI 窗口正在运行。点击“打开已有窗口”会切换到原来的窗口，本次不会新开一个程序。",
                "secondary",
                wrap=True,
            )
        )

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = make_button("关闭", variant="ghost", on_click=self.reject)
        self.open_btn = make_button(
            "打开已有窗口", icon_name="overview", variant="primary", on_click=self._open_existing
        )
        self.open_btn.setDefault(True)
        buttons.addWidget(close_btn)
        buttons.addWidget(self.open_btn)
        layout.addLayout(buttons)

    def _open_existing(self) -> None:
        self.open_requested = True
        self.accept()


# ---------------------------------------------------------------------------
# 设置二级界面：高级与诊断
# ---------------------------------------------------------------------------

class AdvancedSettingsDialog(QDialog):
    """设置页的二级界面：codex-auth 路径、打开日志目录与导出诊断。"""

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.applied = False
        _dialog_title_bar(self, "高级与诊断")
        self.setModal(True)
        self.setMinimumWidth(580)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(make_label("高级与诊断", "cardTitle"))

        path_card = Card(padding=14, spacing=8)
        path_card.vbox.addWidget(make_label("codex-auth 路径", "sectionTitle"))
        path_card.vbox.addWidget(
            make_label(
                "留空则自动探测 npm 全局目录与 PATH。也可以手动指定 codex-auth 可执行文件或命令脚本。",
                "small",
                wrap=True,
            )
        )
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.path_edit = QLineEdit(str(controller.settings.codex_auth_path or ""))
        self.path_edit.setPlaceholderText("留空则自动检测")
        path_row.addWidget(self.path_edit, 1)
        self.browse_btn = make_button("浏览…", icon_name="folder", size="sm", on_click=self._browse_path)
        path_row.addWidget(self.browse_btn)
        path_card.vbox.addLayout(path_row)
        self.detected_label = make_label("", "muted", wrap=True)
        path_card.vbox.addWidget(self.detected_label)
        path_actions = QHBoxLayout()
        path_actions.setSpacing(8)
        self.reset_path_btn = make_button(
            "恢复自动检测", variant="ghost", size="sm", on_click=self._reset_path
        )
        path_actions.addWidget(self.reset_path_btn)
        path_actions.addStretch(1)
        self.apply_path_btn = make_button(
            "保存并重新检测", variant="primary", size="sm", on_click=self._apply_path
        )
        path_actions.addWidget(self.apply_path_btn)
        path_card.vbox.addLayout(path_actions)
        layout.addWidget(path_card)

        diag_card = Card(padding=14, spacing=8)
        diag_card.vbox.addWidget(make_label("日志与诊断", "sectionTitle"))
        log_dir = str(controller.data_dir / "logs")
        self.log_dir_label = make_label(f"日志目录：{log_dir}", "small", wrap=True)
        self.log_dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        diag_card.vbox.addWidget(self.log_dir_label)
        diag_card.vbox.addWidget(
            make_label(
                "诊断包包含运行环境摘要、已脱敏日志与设置文件，不包含账号凭证。",
                "muted",
                wrap=True,
            )
        )
        diag_actions = QHBoxLayout()
        diag_actions.setSpacing(8)
        self.open_log_btn = make_button(
            "打开日志目录", icon_name="folder", size="sm", on_click=self._open_log_dir
        )
        self.export_btn = make_button(
            "导出诊断…", icon_name="archive", size="sm", on_click=self._export_diagnostics
        )
        diag_actions.addWidget(self.open_log_btn)
        diag_actions.addWidget(self.export_btn)
        diag_actions.addStretch(1)
        diag_card.vbox.addLayout(diag_actions)
        layout.addWidget(diag_card)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = make_button("关闭", variant="ghost", on_click=self.reject)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        controller.state_changed.connect(self._sync_runtime)
        self._sync_runtime()

    def _sync_runtime(self) -> None:
        info = self.controller.state.cli_info
        if info.available:
            self.detected_label.setText(f"当前检测到：{info.executable or '未知'}（版本 {info.version or '未知'}）")
        else:
            self.detected_label.setText("当前未检测到可用的 codex-auth")

    def _browse_path(self) -> None:
        current = self.path_edit.text().strip()
        start_dir = os.path.dirname(current) if current and os.path.isdir(os.path.dirname(current)) else ""
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "选择 codex-auth 可执行文件",
            start_dir,
            "可执行文件 (*.exe *.cmd *.bat);;所有文件 (*)",
        )
        if path:
            self.path_edit.setText(path)

    def _reset_path(self) -> None:
        self.path_edit.setText("")

    def _apply_path(self) -> None:
        path = self.path_edit.text().strip()
        if path and not os.path.isfile(path):
            show_error(self, "路径无效", "指定的 codex-auth 路径不存在或不是文件，请重新选择。")
            return
        self.controller.update_settings(codex_auth_path=path)
        self.controller.redetect()
        self.applied = True
        self.accept()

    def _open_log_dir(self) -> None:
        log_dir = self.controller.data_dir / "logs"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            show_error(self, "无法打开日志目录", f"无法创建日志目录：{exc}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir))):
            show_error(self, "无法打开日志目录", "系统未能打开日志目录，请手动前往查看。")

    def _export_diagnostics(self) -> None:
        default_name = f"CodexAuthGUI-诊断-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
        target, _selected = QFileDialog.getSaveFileName(
            self,
            "导出诊断信息",
            os.path.join(os.path.expanduser("~"), default_name),
            "ZIP 压缩包 (*.zip)",
        )
        if not target:
            return
        if not target.lower().endswith(".zip"):
            target += ".zip"
        try:
            export_diagnostics(self.controller, target)
        except OSError as exc:
            show_error(self, "导出失败", f"无法写入诊断文件：{exc}")
            return
        show_info(self, "导出成功", f"诊断信息已导出到：\n{target}")

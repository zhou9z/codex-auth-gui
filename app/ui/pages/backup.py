"""工作区备份页：新建备份、备份历史、完整性校验、恢复预览与确认。"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...controller import AppController
from ...core.backup import (
    CATEGORY_DEFS,
    CATEGORY_BY_ID,
    BackupRecord,
    CategoryInfo,
    OperationProgress,
    RestoreResult,
    VerificationResult,
    WorkspaceBackupManager,
    format_size,
)
from ...core.errors import BackupCancelled, CodexAuthGuiError, friendly_message
from ...core.models import format_local
from ...core.redaction import redact_text
from ..dialogs import (
    BackupResultDialog,
    ProgressDialog,
    RestorePreviewDialog,
    show_error,
)
from .. import icons
from ..widgets import (
    Badge,
    Banner,
    Card,
    ElidedLabel,
    LinearProgress,
    make_button,
    make_label,
)
from . import BasePage
from .overview import clear_layout


class ProgressBridge(QObject):
    progress = Signal(object)


def _category_names(ids: tuple[str, ...]) -> str:
    names = [CATEGORY_BY_ID[i].label for i in ids if i in CATEGORY_BY_ID]
    return "、".join(names) if names else "未知类别"


def _progress_text(p: OperationProgress) -> tuple[int | None, str, str]:
    """把 OperationProgress 转换成 (百分比, 主说明, 副说明)。"""
    if p.bytes_total and p.bytes_total > 0:
        percent = min(100.0, p.bytes_done / p.bytes_total * 100.0)
    elif p.files_total and p.files_total > 0:
        percent = min(100.0, p.files_done / p.files_total * 100.0)
    else:
        percent = None
    phase = p.phase
    name = p.current_file or ""
    if phase == "backup":
        detail = "正在准备备份…"
    elif phase == "copy":
        detail = f"正在复制：{name}" if name else "正在复制文件…"
    elif phase == "sqlite":
        detail = f"正在备份数据库：{name}" if name else "正在备份数据库…"
    elif phase == "verify":
        detail = f"正在校验：{name}" if name else "正在校验备份完整性…"
    elif phase == "preview":
        detail = f"正在分析：{name}" if name else "正在分析备份内容…"
    elif phase == "restore":
        detail = f"正在恢复：{name}" if name else "正在恢复工作区…"
    elif phase == "done":
        detail = "已完成"
    else:
        detail = name or "处理中…"
    if p.files_total:
        sub = f"{p.files_done} / {p.files_total} 个文件"
        if p.bytes_total:
            sub += f" · {format_size(p.bytes_done)} / {format_size(p.bytes_total)}"
    else:
        sub = ""
    return percent, detail, sub


class BackupRow(Card):
    def __init__(
        self,
        record: BackupRecord,
        verify_result: VerificationResult | None,
        on_verify,
        on_restore,
        on_open,
        parent: QWidget | None = None,
    ):
        super().__init__(parent, padding=14, spacing=8)
        top = QHBoxLayout()
        top.setSpacing(8)
        icon_label = make_label("")
        icons.bind_icon(icon_label, "archive", "secondary", 18)
        top.addWidget(icon_label)
        created = format_local(record.created_at, "%Y-%m-%d %H:%M:%S") or "时间未知"
        top.addWidget(make_label(created, "cardTitle"))
        top.addWidget(Badge(_category_names(record.categories), "outline"))
        top.addStretch(1)
        if verify_result is not None:
            if verify_result.ok:
                top.addWidget(Badge("校验通过", "success"))
            else:
                top.addWidget(Badge("校验失败", "danger"))
        else:
            top.addWidget(Badge("未校验", "default"))
        self.vbox.addLayout(top)

        meta = f"{format_size(record.size_bytes)} · {record.file_count} 个文件"
        if record.app_version:
            meta += f" · 由 v{record.app_version} 创建"
        if record.notes:
            meta += f" · {record.notes}"
        self.vbox.addWidget(make_label(meta, "small", wrap=True))
        path_label = make_label(record.path, "muted", wrap=True)
        path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.vbox.addWidget(path_label)

        if verify_result is not None and not verify_result.ok:
            issues = verify_result.issues[:4]
            text = "\n".join(f"• {issue}" for issue in issues)
            if len(verify_result.issues) > len(issues):
                text += f"\n… 还有 {len(verify_result.issues) - len(issues)} 个问题"
            issue_label = make_label(text, "small", wrap=True)
            issue_label.setProperty("color", "danger")
            self.vbox.addWidget(issue_label)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        verify_btn = make_button("校验完整性", icon_name="shield", size="sm", on_click=lambda: on_verify(record))
        restore_btn = make_button("恢复…", icon_name="restore", size="sm", on_click=lambda: on_restore(record))
        open_btn = make_button("打开文件夹", icon_name="folder", variant="ghost", size="sm", on_click=lambda: on_open(record.path))
        actions.addWidget(verify_btn)
        actions.addWidget(restore_btn)
        actions.addWidget(open_btn)
        actions.addStretch(1)
        self.vbox.addLayout(actions)


class BackupPage(BasePage):
    def __init__(self, controller: AppController, main_window, parent: QWidget | None = None):
        super().__init__(controller, main_window, parent)
        self._categories: list[CategoryInfo] | None = None
        self._selected_ids: set[str] | None = None
        self._checkboxes: dict[str, QCheckBox] = {}
        self._backups: list[BackupRecord] = []
        self._verify_results: dict[str, VerificationResult] = {}
        self._known_root = str(controller.backup_manager.backup_root)
        self._scanning = False

        refresh_btn = make_button("刷新", icon_name="refresh", on_click=self.reload_all)
        open_dir_btn = make_button("打开备份目录", icon_name="folder", on_click=self._open_backup_root)
        self.root_layout.addWidget(
            self.build_header(
                "工作区备份",
                "本地备份与恢复 Codex 工作区数据，默认排除登录凭证",
                [open_dir_btn, refresh_btn],
            )
        )

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName("scrollContent")
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(0, 0, 6, 4)
        content_layout.setSpacing(14)

        content_layout.addWidget(
            Banner(
                "为什么切换账号后看不到原有对话？Codex 会按登录账号隔离显示历史对话与工作区数据，这是账号隔离机制。"
                "切换账号不会删除原有数据，切换回原账号即可查看。本工具不会修改会话归属、历史对话、账号权限或工作区数据库；"
                "如需保留当前工作区状态，可先在此创建一份本地备份。",
                tone="info",
                icon_name="shield",
            )
        )

        # -- 新建备份卡片 ---------------------------------------------------
        create_card = Card(padding=18, spacing=12)
        title_row = QHBoxLayout()
        title_row.addWidget(make_label("新建备份", "sectionTitle"))
        title_row.addStretch(1)
        self.selection_label = make_label("正在分析可备份内容…", "small")
        title_row.addWidget(self.selection_label)
        create_card.vbox.addLayout(title_row)

        source_label = make_label(f"数据来源：{controller.codex_home}", "muted", wrap=True)
        source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        create_card.vbox.addWidget(source_label)

        self.cat_holder = QWidget()
        self.cat_layout = QVBoxLayout(self.cat_holder)
        self.cat_layout.setContentsMargins(0, 0, 0, 0)
        self.cat_layout.setSpacing(8)
        create_card.vbox.addWidget(self.cat_holder)

        safety_row = QHBoxLayout()
        safety_row.setSpacing(8)
        lock_icon = make_label("")
        icons.bind_icon(lock_icon, "lock", "muted", 14)
        safety_row.addWidget(lock_icon)
        safety_row.addWidget(
            make_label(
                "默认排除登录凭证与敏感数据：auth.json、accounts/、registry.json、.sandbox-secrets/ 等；"
                "备份仅保存在本机，不会上传。",
                "muted",
                wrap=True,
            ),
            1,
        )
        create_card.vbox.addLayout(safety_row)

        self.progress_bar = LinearProgress()
        self.progress_bar.set_percent(None)
        self.progress_bar.hide()
        self.progress_label = make_label("", "small")
        self.progress_label.hide()
        create_card.vbox.addWidget(self.progress_bar)
        create_card.vbox.addWidget(self.progress_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.rescan_btn = make_button("重新扫描", icon_name="refresh", variant="ghost", size="sm", on_click=self.reload_all)
        btn_row.addWidget(self.rescan_btn)
        btn_row.addStretch(1)
        self.backup_btn = make_button("开始备份", icon_name="archive", variant="primary", on_click=self._start_backup)
        self.backup_btn.setEnabled(False)
        btn_row.addWidget(self.backup_btn)
        create_card.vbox.addLayout(btn_row)
        content_layout.addWidget(create_card)

        # -- 备份历史 -------------------------------------------------------
        history_card = Card(padding=18, spacing=12)
        hist_row = QHBoxLayout()
        hist_row.setSpacing(8)
        hist_row.addWidget(make_label("备份历史", "sectionTitle"))
        self.backups_count_label = make_label("", "muted")
        hist_row.addWidget(self.backups_count_label)
        hist_row.addStretch(1)
        self.backup_root_label = ElidedLabel(self._known_root, "muted")
        self.backup_root_label.setMaximumWidth(280)
        self.backup_root_label.setMinimumWidth(120)
        hist_row.addWidget(self.backup_root_label, 1)
        change_btn = make_button("更改目录", variant="ghost", size="sm", on_click=self._change_backup_dir)
        hist_row.addWidget(change_btn)
        history_card.vbox.addLayout(hist_row)

        self.backups_holder = QWidget()
        self.backups_layout = QVBoxLayout(self.backups_holder)
        self.backups_layout.setContentsMargins(0, 0, 0, 0)
        self.backups_layout.setSpacing(8)
        history_card.vbox.addWidget(self.backups_holder)

        self.empty_label = make_label(
            "还没有备份。调整上方选项后点击“开始备份”，即可创建第一份工作区备份。", "muted", wrap=True
        )
        history_card.vbox.addWidget(self.empty_label)
        content_layout.addWidget(history_card)
        content_layout.addStretch(1)

        self.scroll.setWidget(self.content)
        self.root_layout.addWidget(self.scroll, 1)

        controller.state_changed.connect(self._on_state_changed)
        self._rebuild_backups()
        self._load_backups_sync()

    # -- 数据加载 ---------------------------------------------------------

    @property
    def manager(self) -> WorkspaceBackupManager:
        return self.controller.backup_manager

    def on_show(self) -> None:
        self.reload_all()

    def _on_state_changed(self) -> None:
        new_root = str(self.controller.backup_manager.backup_root)
        if new_root != self._known_root:
            self._known_root = new_root
            self.backup_root_label.set_full_text(new_root)
            self._verify_results.clear()
            self._load_backups_sync()
            self._rebuild_backups()

    def reload_all(self) -> None:
        self._load_backups_sync()
        self._rebuild_backups()
        self._scan_categories_async()

    def _load_backups_sync(self) -> None:
        try:
            self._backups = self.manager.list_backups()
        except Exception:  # noqa: BLE001
            self._backups = []

    def _scan_categories_async(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self.selection_label.setText("正在分析可备份内容…")
        self.backup_btn.setEnabled(False)
        self.backup_runner().submit(
            lambda: self.manager.scan_categories(),
            self._on_scan_done,
            self._on_scan_error,
        )

    def backup_runner(self):
        return self.controller.backup_runner

    def _on_scan_done(self, infos) -> None:
        self._scanning = False
        self._categories = list(infos)
        if self._selected_ids is None:
            self._selected_ids = {info.id for info in self._categories if info.default_selected}
        else:
            available_ids = {info.id for info in self._categories if info.available}
            self._selected_ids &= available_ids
        self._rebuild_categories()

    def _on_scan_error(self, exc: BaseException) -> None:
        self._scanning = False
        self.selection_label.setText("扫描可备份内容失败")
        clear_layout(self.cat_layout)
        self.cat_layout.addWidget(make_label(f"扫描失败：{friendly_message(exc)}", "small"))
        self.backup_btn.setEnabled(False)

    # -- 新建备份 UI ------------------------------------------------------

    def _rebuild_categories(self) -> None:
        clear_layout(self.cat_layout)
        self._checkboxes.clear()
        if not self._categories:
            return
        for info in self._categories:
            frame = QFrame()
            frame.setObjectName("innerCard")
            box = QVBoxLayout(frame)
            box.setContentsMargins(12, 10, 12, 10)
            box.setSpacing(4)
            row = QHBoxLayout()
            row.setSpacing(8)
            checkbox = QCheckBox(info.label)
            checkbox.setStyleSheet("font-weight: 600;")
            checkbox.setEnabled(info.available)
            checkbox.setChecked(info.id in (self._selected_ids or set()))
            checkbox.toggled.connect(lambda checked, cid=info.id: self._on_category_toggled(cid, checked))
            self._checkboxes[info.id] = checkbox
            row.addWidget(checkbox)
            row.addStretch(1)
            meta = (
                f"{info.file_count} 个文件 · {format_size(info.total_bytes)}"
                if info.available
                else "未找到文件"
            )
            row.addWidget(make_label(meta, "muted"))
            box.addLayout(row)
            box.addWidget(make_label(info.description, "small", wrap=True))
            if info.warning:
                warn = make_label(info.warning, "small", wrap=True)
                warn.setProperty("color", "warning" if info.contains_secrets else "muted")
                box.addWidget(warn)
            self.cat_layout.addWidget(frame)
        self._update_selection_summary()

    def _on_category_toggled(self, category_id: str, checked: bool) -> None:
        if self._selected_ids is None:
            self._selected_ids = set()
        if checked:
            self._selected_ids.add(category_id)
        else:
            self._selected_ids.discard(category_id)
        self._update_selection_summary()

    def _update_selection_summary(self) -> None:
        if not self._categories:
            return
        selected = [info for info in self._categories if info.id in (self._selected_ids or set()) and info.available]
        files = sum(info.file_count for info in selected)
        total = sum(info.total_bytes for info in selected)
        if selected:
            self.selection_label.setText(f"已选 {len(selected)} 类 · {files} 个文件 · 约 {format_size(total)}")
        else:
            self.selection_label.setText("未选择任何备份类别")
        self.backup_btn.setEnabled(bool(selected) and not self._scanning)

    def _start_backup(self) -> None:
        if not self._categories or not self._selected_ids:
            return
        ids = [info.id for info in self._categories if info.id in self._selected_ids and info.available]
        if not ids:
            return
        cancel_event = threading.Event()
        bridge = ProgressBridge(self)
        dialog = ProgressDialog("新建备份", "正在备份 Codex 工作区", self.window(), cancellable=True)
        dialog.on_cancel = cancel_event.set
        bridge.progress.connect(lambda p: dialog.set_progress(*_progress_text(p)))
        outcome: dict[str, object] = {}

        def task():
            return self.manager.create_backup(
                category_ids=ids,
                progress=bridge.progress.emit,
                cancel_event=cancel_event,
            )

        def on_success(record) -> None:
            outcome["record"] = record
            dialog.accept()

        def on_error(exc: BaseException) -> None:
            outcome["error"] = exc
            dialog.accept()

        self.backup_runner().submit(task, on_success, on_error)
        dialog.exec()
        record = outcome.get("record")
        error = outcome.get("error")
        if isinstance(record, BackupRecord):
            self._load_backups_sync()
            self._rebuild_backups()
            self._scan_categories_async()
            summary = (
                f"已备份 {record.file_count} 个文件，共 {format_size(record.size_bytes)}。"
                f"类别：{_category_names(record.categories)}。"
            )
            result_dialog = BackupResultDialog(
                "备份完成",
                "工作区备份已完成",
                summary,
                backup_path=record.path,
                parent=self.window(),
            )
            result_dialog.exec()
        elif isinstance(error, BaseException):
            if isinstance(error, BackupCancelled):
                self.main_window.show_toast("已取消备份")
            else:
                message = friendly_message(error)
                detail = redact_text(error.technical_detail()) if isinstance(error, CodexAuthGuiError) else ""
                show_error(self.window(), "备份失败", message, detail)

    # -- 备份历史 UI ------------------------------------------------------

    def _rebuild_backups(self) -> None:
        clear_layout(self.backups_layout)
        count = len(self._backups)
        self.backups_count_label.setText(f"共 {count} 份" if count else "")
        self.empty_label.setVisible(count == 0)
        for record in self._backups:
            row = BackupRow(
                record,
                self._verify_results.get(record.id),
                self._verify_backup,
                self._restore_backup,
                self._open_folder,
                self.backups_holder,
            )
            self.backups_layout.addWidget(row)

    def _verify_backup(self, record: BackupRecord) -> None:
        bridge = ProgressBridge(self)
        dialog = ProgressDialog("校验备份完整性", f"正在校验备份：{record.id}", self.window(), cancellable=False)
        bridge.progress.connect(lambda p: dialog.set_progress(*_progress_text(p)))
        outcome: dict[str, object] = {}

        def task():
            return self.manager.verify_backup(record.path, progress=bridge.progress.emit)

        def on_success(result: VerificationResult) -> None:
            outcome["result"] = result
            dialog.accept()

        def on_error(exc: BaseException) -> None:
            outcome["error"] = exc
            dialog.accept()

        self.backup_runner().submit(task, on_success, on_error)
        dialog.exec()
        result = outcome.get("result")
        error = outcome.get("error")
        if isinstance(result, VerificationResult):
            self._verify_results[record.id] = result
            self._rebuild_backups()
            if result.ok:
                self.main_window.show_toast(f"校验通过：{result.checked_files} 个文件完整无损")
            else:
                detail = "\n".join(result.issues[:20])
                show_error(
                    self.window(),
                    "校验未通过",
                    f"备份 {record.id} 完整性校验失败，发现 {len(result.issues)} 个问题。",
                    detail,
                )
        elif isinstance(error, BaseException):
            show_error(
                self.window(),
                "校验失败",
                friendly_message(error),
                redact_text(error.technical_detail()) if isinstance(error, CodexAuthGuiError) else "",
            )

    def _restore_backup(self, record: BackupRecord) -> None:
        # 1) 预览（后台线程计算文件哈希，避免界面卡死）
        bridge = ProgressBridge(self)
        preview_dialog = ProgressDialog("恢复预览", f"正在分析备份：{record.id}", self.window(), cancellable=False)
        bridge.progress.connect(lambda p: preview_dialog.set_progress(*_progress_text(p)))
        outcome: dict[str, object] = {}

        def preview_task():
            return self.manager.preview_restore(record.path, progress=bridge.progress.emit)

        def on_preview(result) -> None:
            outcome["preview"] = result
            preview_dialog.accept()

        def on_preview_error(exc: BaseException) -> None:
            outcome["error"] = exc
            preview_dialog.accept()

        self.backup_runner().submit(preview_task, on_preview, on_preview_error)
        preview_dialog.exec()
        preview = outcome.get("preview")
        error = outcome.get("error")
        if isinstance(error, BaseException):
            show_error(
                self.window(),
                "无法恢复",
                friendly_message(error),
                redact_text(error.technical_detail()) if isinstance(error, CodexAuthGuiError) else "",
            )
            return
        if preview is None:
            show_error(self.window(), "无法恢复", "未能生成恢复预览")
            return

        # 2) 预览与显式确认
        client_running = self.controller.refresh_client_status()
        confirm = RestorePreviewDialog(
            preview,
            client_running=client_running,
            client_checker=self.controller.refresh_client_status,
            parent=self.window(),
        )
        if confirm.exec() != QDialog.DialogCode.Accepted:
            return

        # 3) 执行恢复前再次确认客户端已退出
        if self.controller.refresh_client_status():
            show_error(self.window(), "无法恢复", "检测到 Codex 客户端正在运行，请先完全退出后再恢复。")
            return

        restore_bridge = ProgressBridge(self)
        restore_dialog = ProgressDialog(
            "恢复备份", f"正在恢复工作区：{record.id}", self.window(), cancellable=False
        )
        restore_bridge.progress.connect(lambda p: restore_dialog.set_progress(*_progress_text(p)))
        restore_outcome: dict[str, object] = {}

        def restore_task() -> RestoreResult:
            return self.manager.restore_backup(record.path, progress=restore_bridge.progress.emit, create_safety_backup=True)

        def on_restore(result: RestoreResult) -> None:
            restore_outcome["result"] = result
            restore_dialog.accept()

        def on_restore_error(exc: BaseException) -> None:
            restore_outcome["error"] = exc
            restore_dialog.accept()

        self.backup_runner().submit(restore_task, on_restore, on_restore_error)
        restore_dialog.exec()
        result = restore_outcome.get("result")
        err = restore_outcome.get("error")
        if isinstance(result, RestoreResult):
            self._load_backups_sync()
            self._rebuild_backups()
            self._scan_categories_async()
            summary = f"已恢复 {result.restored_files} 个文件"
            if result.skipped_files:
                summary += f"，跳过 {result.skipped_files} 个内容相同的文件"
            summary += "。恢复完成后请重新打开 Codex 客户端以加载恢复的工作区数据。"
            if result.safety_backup_path:
                summary += "\n恢复前已自动为当前工作区创建安全备份。"
            BackupResultDialog(
                "恢复完成",
                "工作区恢复完成",
                summary,
                backup_path=result.safety_backup_path,
                parent=self.window(),
            ).exec()
        elif isinstance(err, BaseException):
            show_error(
                self.window(),
                "恢复失败",
                friendly_message(err),
                redact_text(err.technical_detail()) if isinstance(err, CodexAuthGuiError) else "",
            )

    # -- 目录操作 ---------------------------------------------------------

    def _open_backup_root(self) -> None:
        root = Path(self._known_root)
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            show_error(self.window(), "打开失败", f"无法创建备份目录：{exc}")
            return
        self._open_folder(str(root))

    def _open_folder(self, path: str) -> None:
        try:
            if os.path.isdir(path):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                os.startfile(os.path.dirname(path))  # type: ignore[attr-defined]
        except OSError as exc:
            show_error(self.window(), "打开失败", f"无法打开文件夹：{exc}")

    def _change_backup_dir(self) -> None:
        current = self._known_root
        chosen = QFileDialog.getExistingDirectory(self.window(), "选择备份存放目录", current)
        if chosen:
            self.controller.update_settings(backup_dir=chosen)
            self.main_window.show_toast("已更新备份目录")

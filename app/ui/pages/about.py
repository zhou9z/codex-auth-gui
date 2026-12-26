"""关于页：应用信息、运行环境、实现与使用说明、致谢与相关链接。"""

from __future__ import annotations

import platform

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ... import APP_NAME, __version__
from ...controller import AppController
from ...core.priceai import PRICEAI_PRODUCT_URL, PRICEAI_REPO_URL
from .. import icons
from ..widgets import Card, make_label
from . import BasePage


class AboutPage(BasePage):
    def __init__(self, controller: AppController, main_window, parent: QWidget | None = None):
        super().__init__(controller, main_window, parent)
        self.root_layout.addWidget(self.build_header("关于", "应用信息、致谢与相关链接"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 4)
        layout.setSpacing(14)

        # -- 应用信息 --------------------------------------------------------
        hero = Card(padding=20, spacing=12)
        top = QHBoxLayout()
        top.setSpacing(14)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(56))
        logo.setFixedSize(56, 56)
        top.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_row.addWidget(make_label(APP_NAME, "heroName"))
        name_row.addWidget(make_label(f"v{__version__}", "muted"))
        name_row.addStretch(1)
        col.addLayout(name_row)
        col.addWidget(
            make_label(
                "轻量化、现代化的 Windows 桌面图形管理工具。用图形界面管理本机 codex-auth 的账号与额度，"
                "并为 Codex 工作区提供本地备份与恢复。",
                "secondary",
                wrap=True,
            )
        )
        top.addLayout(col, 1)
        hero.vbox.addLayout(top)
        layout.addWidget(hero)

        # -- 运行环境 --------------------------------------------------------
        env = Card(padding=18, spacing=10)
        env.vbox.addWidget(make_label("运行环境", "sectionTitle"))
        self.env_labels: dict[str, QLabel] = {}
        for key, title in (
            ("app_version", "应用版本"),
            ("cli_version", "codex-auth 版本"),
            ("cli_path", "codex-auth 路径"),
            ("cli_api", "接口状态"),
            ("client", "Codex 客户端"),
            ("data_dir", "应用数据目录"),
            ("log_dir", "日志目录"),
            ("python", "运行环境"),
        ):
            row = QHBoxLayout()
            row.setSpacing(12)
            title_label = make_label(title, "secondary")
            title_label.setFixedWidth(130)
            row.addWidget(title_label, 0, Qt.AlignmentFlag.AlignTop)
            value_label = make_label("—", "small", wrap=True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if key in ("cli_path", "data_dir", "log_dir"):
                value_label.setProperty("role", "muted")
            row.addWidget(value_label, 1)
            env.vbox.addLayout(row)
            self.env_labels[key] = value_label
        layout.addWidget(env)

        # -- 实现与使用说明 --------------------------------------------------
        safety = Card(padding=18, spacing=8)
        safety.vbox.addWidget(make_label("实现与使用说明", "sectionTitle"))
        bullets = [
            "所有账号操作（列表、切换、添加、重命名、移除、切回上一个账号、使用重置额度）均通过本机已安装的 codex-auth 命令完成，登录凭证由 codex-auth 管理。",
            "使用重置额度需在界面中点击并在确认框勾选确认；该操作会消耗最早过期的 1 张重置额度卡并修改服务端状态，通常不可撤销。",
            "切换账号时使用 --no-restart-daemon 重载凭证，保留正在运行的守护进程与已连接会话；切换或登录后重启 Codex 客户端生效。",
            "启动与重启操作通过官方 Codex 客户端入口完成；日志中的敏感信息会自动脱敏。",
            "工作区备份保存在本机，备份范围包含历史会话、会话索引、工作区配置与状态数据库；恢复前会展示预览并创建安全备份，会话归属、历史对话与账号权限保持原样。",
            "用量刷新默认使用 codex-auth 的接口方式向 OpenAI 读取最新额度；也可以在设置中切换为“仅本地数据”，或使用“仅刷新当前”更新当前账号。",
            "添加账号页面右下角的“使用默认浏览器开始登录”默认使用系统默认浏览器；按钮右侧三角菜单可选择本机其他浏览器或自定义 exe 开始登录。",
            "总览与账号管理支持按昵称、邮箱、订阅筛选，并按剩余额度排序；自动刷新时原地更新账号卡片。",
            "设置中可开启“自动切换账号”：当前账号额度用完后自动切换到仍有可用额度的其他账号，并提醒任务未完成、请手动继续未完成的任务。",
            "主页日抛账号最低价来自 PriceAI 的公开快照接口，点击价格卡片可打开 PriceAI 查看实时报价。",
            "设置中的“高级与诊断”二级界面可手动指定 codex-auth 路径、打开日志目录并导出诊断包。",
        ]
        for text in bullets:
            row = QHBoxLayout()
            row.setSpacing(8)
            dot_icon = QLabel()
            icons.bind_icon(dot_icon, "check", "muted", 14)
            row.addWidget(dot_icon, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(make_label(text, "small", wrap=True), 1)
            safety.vbox.addLayout(row)
        layout.addWidget(safety)

        # -- 相关链接 --------------------------------------------------------
        links = Card(padding=18, spacing=10)
        links.vbox.addWidget(make_label("相关链接", "sectionTitle"))
        for title, url in (
            ("原项目：Loongphy/codex-auth", "https://github.com/Loongphy/codex-auth"),
            ("接口文档", "https://github.com/Loongphy/codex-auth/blob/main/docs/json-api.md"),
            ("日抛价格数据来源：PriceAI", PRICEAI_PRODUCT_URL),
            ("特别感谢：PriceAI 开源仓库（dimthink/PriceAI）", PRICEAI_REPO_URL),
        ):
            label = QLabel(f'<a href="{url}">{title}</a>')
            label.setOpenExternalLinks(True)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setProperty("role", "secondary")
            links.vbox.addWidget(label)
        links.vbox.addWidget(
            make_label(
                "主页的日抛账号最低价来自 PriceAI 的公开报价与 Price Radar 接口，感谢 dimthink/PriceAI 项目提供的公开数据与工具。",
                "muted",
                wrap=True,
            )
        )
        layout.addWidget(links)
        layout.addStretch(1)

        scroll.setWidget(content)
        self.root_layout.addWidget(scroll, 1)

        controller.state_changed.connect(self._sync_state)
        self._sync_state()

    def on_show(self) -> None:
        self._sync_state()

    def _sync_state(self) -> None:
        state = self.controller.state
        info = state.cli_info
        self.env_labels["app_version"].setText(f"v{__version__}")
        self.env_labels["cli_version"].setText(info.version or ("未知" if info.available else "未检测到"))
        self.env_labels["cli_path"].setText(info.executable or "未检测到 codex-auth")
        if state.cli_error is not None and state.cli_error.code == "version_incompatible":
            self.env_labels["cli_api"].setText("不兼容（请升级 codex-auth）")
        elif info.available:
            client = self.controller.cli
            verified = client.json_api_verified if client is not None else None
            self.env_labels["cli_api"].setText(
                "已验证（接口版本 1）" if verified else ("不可用" if verified is False else "待刷新验证")
            )
        else:
            self.env_labels["cli_api"].setText("未检测到 codex-auth")
        self.env_labels["client"].setText(state.client_info.describe())
        self.env_labels["data_dir"].setText(str(self.controller.data_dir))
        log_dir = self.controller.data_dir / "logs"
        self.env_labels["log_dir"].setText(str(log_dir))
        try:
            from PySide6.QtCore import qVersion

            qt_version = qVersion()
        except Exception:  # noqa: BLE001
            qt_version = "未知"
        self.env_labels["python"].setText(
            f"Python {platform.python_version()} · Qt {qt_version} · {platform.system()} {platform.release()}"
        )

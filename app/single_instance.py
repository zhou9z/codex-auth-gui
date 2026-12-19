"""单实例检测：本机已有窗口运行时提示并激活原窗口，不再新开程序。"""

from __future__ import annotations

import getpass
import hashlib
import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .core.logging_setup import get_logger

logger = get_logger("single_instance")


def server_name() -> str:
    """按当前用户生成独立的本地服务名，避免多用户冲突。"""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    digest = hashlib.sha1(user.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"CodexAuthGUI-single-{digest}"


class SingleInstance(QObject):
    """本地套接字单实例守卫。

    - 第一个实例 `try_become_primary()` 返回 True 并开始监听；
    - 后续实例返回 False；用户确认后调用 `notify_existing()` 激活原窗口。
    """

    activation_requested = Signal()

    def __init__(self, name: str | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.name = name or server_name()
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_new_connection)

    def _connect(self, timeout_ms: int = 250) -> QLocalSocket | None:
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(timeout_ms):
            return socket
        socket.deleteLater()
        return None

    def _existing_running(self) -> bool:
        socket = self._connect()
        if socket is None:
            return False
        socket.disconnectFromServer()
        socket.deleteLater()
        return True

    def try_become_primary(self) -> bool:
        if self._existing_running():
            return False
        # 清理上次异常退出可能遗留的本地套接字
        QLocalServer.removeServer(self.name)
        if self._server.listen(self.name):
            return True
        # 极短时间内可能被另一个实例抢先监听，再探测一次
        if self._existing_running():
            return False
        logger.warning("无法创建单实例本地服务：%s", self.name)
        return True

    def notify_existing(self) -> bool:
        socket = self._connect()
        if socket is None:
            return False
        socket.write(b"activate\n")
        socket.flush()
        socket.waitForBytesWritten(300)
        # 保持连接对象存活一小段时间，确保本地套接字数据送达后再关闭
        socket.disconnectFromServer()
        socket.deleteLater()
        return True

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            data = b""
            if socket.waitForReadyRead(300):
                data = bytes(socket.readAll())
            socket.disconnectFromServer()
            socket.deleteLater()
            if data.strip() == b"activate":
                self.activation_requested.emit()

    def close(self) -> None:
        if self._server.isListening():
            self._server.close()
        QLocalServer.removeServer(self.name)

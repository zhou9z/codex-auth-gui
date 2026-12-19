"""多窗口单实例检测测试。"""

from __future__ import annotations

import time
import uuid

import pytest
from PySide6.QtWidgets import QApplication

from app.single_instance import SingleInstance


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_second_instance_detects_primary_and_activates_it(qapp):
    name = f"CodexAuthGUI-test-{uuid.uuid4().hex}"
    primary = SingleInstance(name)
    secondary = SingleInstance(name)
    third = SingleInstance(name)
    try:
        assert primary.try_become_primary() is True
        assert secondary.try_become_primary() is False

        events: list[str] = []
        primary.activation_requested.connect(lambda: events.append("activate"))
        assert secondary.notify_existing() is True
        deadline = time.time() + 2.0
        while not events and time.time() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert events == ["activate"]

        # 主实例关闭后，新实例可以正常成为主实例
        primary.close()
        assert third.try_become_primary() is True
    finally:
        primary.close()
        secondary.close()
        third.close()

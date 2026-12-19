"""敏感信息打码与中文错误提示测试。"""

from __future__ import annotations

from app.core import privacy
from app.core.errors import CliExecutionError, friendly_message, translate_cli_message


def test_mask_text_randomizes_and_caches():
    original = "工作号 tester@example.com"
    privacy.set_enabled(False)
    try:
        assert privacy.mask_text(original) == original
        privacy.set_enabled(True)
        masked = privacy.mask_text(original)
        assert masked is not None
        assert masked != original
        assert len(masked) == len(original)
        assert "工作号" not in masked
        assert "tester@example.com" not in masked
        assert masked[3] == " "  # 空白字符位置保留
        # 同一次开启期间同一原文保持稳定
        assert privacy.mask_text(original) == masked
    finally:
        privacy.set_enabled(False)
    assert privacy.mask_text(original) == original


def test_cli_errors_are_localized():
    assert translate_cli_message('no account matches "work"') == "未找到匹配的账号"
    assert translate_cli_message("no available reset credits for user") == "该账号没有可用的重置额度"
    assert translate_cli_message("backend timed out") == "请求超时，请检查网络连接后重试"
    assert translate_cli_message("unknown flag `--bad`") == "命令参数无效，可能是 codex-auth 版本不兼容"
    assert translate_cli_message("totally unknown english failure") is None
    assert translate_cli_message("中文错误说明") == "中文错误说明"

    known = CliExecutionError("no_reset_credit", raw_message="no available reset credits for x")
    assert "没有可用的重置额度" in known.user_message()
    assert "no available reset credits" not in known.user_message()

    unknown = CliExecutionError("some_future_code", raw_message="something went wrong")
    assert "操作失败" in unknown.user_message()
    assert "something went wrong" not in unknown.user_message()

    translated = CliExecutionError("process_error", raw_message="connection reset by peer")
    assert "网络连接失败" in translated.user_message()
    assert "connection reset" not in translated.user_message()

    assert "未预期的错误" in friendly_message(RuntimeError("some english error"))
    assert "some english error" not in friendly_message(RuntimeError("some english error"))
    assert "中文说明" in friendly_message(RuntimeError("中文说明"))

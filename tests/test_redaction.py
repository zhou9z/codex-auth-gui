"""敏感信息脱敏测试。"""

from __future__ import annotations

from app.core.redaction import mask_email, redact_text


def test_mask_email():
    assert mask_email("happy.user@example.com") == "ha***@example.com"
    assert mask_email("a@b.com") == "a***@b.com"
    assert mask_email("") == ""
    assert mask_email(None) == ""


def test_redact_tokens_and_keys():
    jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnopqrstuv"
    text = f"token={jwt} Authorization: Bearer abcdefgh12345678 sk-1234567890abcdef"
    redacted = redact_text(text)
    assert jwt not in redacted
    assert "abcdefgh12345678" not in redacted
    assert "sk-1234567890abcdef" not in redacted
    assert "[REDACTED_JWT]" in redacted
    assert "[REDACTED]" in redacted
    assert "[REDACTED_KEY]" in redacted


def test_redact_key_value_and_email():
    text = '{"access_token": "supersecretvalue", "email": "user@example.com"}'
    redacted = redact_text(text)
    assert "supersecretvalue" not in redacted
    assert "user@example.com" not in redacted
    assert "us***@example.com" in redacted
    assert "access_token" in redacted


def test_redact_keeps_normal_text():
    text = "codex-auth 0.4.1 list --json exit=0"
    assert redact_text(text) == text
    assert redact_text("") == ""

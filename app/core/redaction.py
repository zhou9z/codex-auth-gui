"""日志与提示文本中的敏感信息脱敏。"""

from __future__ import annotations

import re

_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/=\-]{8,})")
_KV_RE = re.compile(
    r"(?i)([\"']?(?:access_token|refresh_token|id_token|auth_token|api_key|apikey|password|secret|authorization|token)[\"']?"
    r"\s*[:=]\s*[\"']?)(?!\[REDACTED)([^\"'\s,;}]+)"
)
_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+\-]+)@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")


def mask_email(email: str | None) -> str:
    """把邮箱本地部分打码，例如 ha***@example.com。"""
    if not email or "@" not in email:
        return email or ""
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked = local[0] + "***" if local else "***"
    else:
        masked = local[:2] + "***"
    return f"{masked}@{domain}"


def redact_text(text: str) -> str:
    """对任意文本做敏感信息脱敏，用于写日志与展示原始错误。"""
    if not text:
        return text
    out = _JWT_RE.sub("[REDACTED_JWT]", text)
    out = _SK_RE.sub("[REDACTED_KEY]", out)
    out = _BEARER_RE.sub(r"\1[REDACTED]", out)
    out = _KV_RE.sub(r"\1[REDACTED]", out)
    out = _EMAIL_RE.sub(lambda m: mask_email(m.group(0)), out)
    return out

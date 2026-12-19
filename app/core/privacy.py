"""界面敏感信息打码：先随机替换为其他字符，再由界面叠加马赛克遮罩。"""

from __future__ import annotations

import random
import string

# 随机替换使用的字符集：字母、数字与符号混合，避免被直接读回原文
_RANDOM_CHARS = string.ascii_letters + string.digits + "#%&@"
_rng = random.SystemRandom()
_enabled = False
_cache: dict[str, str] = {}


def set_enabled(enabled: bool) -> None:
    global _enabled
    _enabled = bool(enabled)
    # 每次切换状态都清空缓存，重新生成一批随机字符
    _cache.clear()


def is_enabled() -> bool:
    return _enabled


def randomize_text(text: str) -> str:
    """把文本逐字符替换为随机字符，保留空白字符位置。"""
    if not text:
        return text
    return "".join(" " if ch.isspace() else _rng.choice(_RANDOM_CHARS) for ch in text)


def mask_text(text: str | None) -> str | None:
    """启用打码时返回随机替换后的文本；同一原文在本次开启期间保持稳定。"""
    if text is None or not _enabled:
        return text
    masked = _cache.get(text)
    if masked is None:
        masked = randomize_text(text)
        _cache[text] = masked
    return masked


def reset_cache() -> None:
    _cache.clear()

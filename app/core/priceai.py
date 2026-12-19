"""PriceAI Price Radar 客户端：读取 ChatGPT Plus 试用订阅（日抛账号）最低价。

数据来源：https://priceai.cc 的公开快照接口（PriceAI Price Radar）。
遵循其使用约定：缓存快照、约 5 分钟更新一次。
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from typing import Any, Callable

from .. import __version__
from .logging_setup import get_logger

logger = get_logger("priceai")

PRICE_RADAR_LATEST_URL = "https://data.priceai.cc/latest.json"
PRICE_RADAR_ALLOWED_PREFIX = "https://data.priceai.cc/"
PRICEAI_PRODUCT_URL = "https://priceai.cc/products/chatgpt-plus"
PRICEAI_REPO_URL = "https://github.com/dimthink/PriceAI"
PRICEAI_PRODUCT_SLUG = "chatgpt-plus"
PRICEAI_PRODUCT_LABEL = "ChatGPT Plus 试用订阅（日抛）"
PRICEAI_DEFAULT_MIN_INTERVAL = 60.0
PRICEAI_DEFAULT_TIMEOUT = 8.0
PRICEAI_MAX_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class DailyAccountPrice:
    """日抛账号当前参考最低价。"""

    lowest_price: float | None = None
    currency: str | None = None
    offer_title: str | None = None
    generated_at: str | None = None
    stale: bool = False
    error: str | None = None

    @property
    def available(self) -> bool:
        return self.lowest_price is not None


def format_price(price: float | None, currency: str | None = "CNY") -> str:
    """格式化价格；未知时返回“未知”。"""
    if price is None:
        return "未知"
    code = (currency or "CNY").strip().upper()
    symbol = {"CNY": "¥", "USD": "$", "EUR": "€", "GBP": "£"}.get(code)
    if symbol:
        return f"{symbol}{price:.2f}"
    text = f"{price:.2f}"
    return f"{text} {code}".strip()


def _default_fetch_json(url: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": f"CodexAuthGUI/{__version__} (+https://github.com/zhou9z/codex-auth-gui)",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(PRICEAI_MAX_BYTES + 1)
    if len(raw) > PRICEAI_MAX_BYTES:
        raise ValueError("response too large")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("response is not a JSON object")
    return data


class PriceRadarClient:
    """读取 PriceAI Price Radar 公开快照，带缓存与频率限制。"""

    def __init__(
        self,
        fetch_json: Callable[[str], dict[str, Any]] | None = None,
        clock: Callable[[], float] | None = None,
        min_interval: float = PRICEAI_DEFAULT_MIN_INTERVAL,
        timeout: float = PRICEAI_DEFAULT_TIMEOUT,
    ):
        self._custom_fetch = fetch_json
        self._clock = clock or time.time
        self._min_interval = max(0.0, float(min_interval))
        self._timeout = float(timeout)
        self._last_attempt = 0.0
        self._last_result: DailyAccountPrice | None = None
        self._snapshot_id: str | None = None
        self._snapshot: dict[str, Any] | None = None

    def _fetch(self, url: str) -> dict[str, Any]:
        if self._custom_fetch is not None:
            return self._custom_fetch(url)
        return _default_fetch_json(url, self._timeout)

    def fetch_latest(self) -> DailyAccountPrice:
        now = self._clock()
        if (
            self._last_result is not None
            and self._last_result.available
            and self._last_attempt
            and (now - self._last_attempt) < self._min_interval
        ):
            return self._last_result
        self._last_attempt = now
        try:
            result = self._fetch_from_radar()
        except Exception as exc:  # noqa: BLE001 - 网络异常转为中文提示，不阻塞界面
            logger.warning("获取 PriceAI 日抛价格失败：%s", exc)
            if self._last_result is not None and self._last_result.available:
                return self._last_result
            message = "获取价格超时，请检查网络连接" if _is_timeout_error(exc) else "暂时无法获取日抛账号价格"
            result = DailyAccountPrice(error=message)
            self._last_result = result
            return result
        self._last_result = result
        return result

    def _fetch_from_radar(self) -> DailyAccountPrice:
        latest = self._fetch(PRICE_RADAR_LATEST_URL)
        if not isinstance(latest, dict):
            raise ValueError("latest.json is not an object")
        snapshot_id = str(latest.get("snapshot_id") or "").strip()
        snapshot_url = str(latest.get("snapshot_url") or "").strip()
        if not snapshot_url.startswith(PRICE_RADAR_ALLOWED_PREFIX) or not snapshot_url.lower().endswith(".json"):
            raise ValueError("unsafe snapshot_url")

        if snapshot_id and snapshot_id == self._snapshot_id and self._snapshot is not None:
            snapshot = self._snapshot
        else:
            snapshot = self._fetch(snapshot_url)
            if not isinstance(snapshot, dict):
                raise ValueError("snapshot is not an object")
            if snapshot_id:
                self._snapshot_id = snapshot_id
            self._snapshot = snapshot

        products = snapshot.get("products")
        if not isinstance(products, list):
            raise ValueError("snapshot has no products")
        product: dict[str, Any] | None = None
        for item in products:
            if not isinstance(item, dict):
                continue
            if item.get("slug") == PRICEAI_PRODUCT_SLUG or item.get("id") == PRICEAI_PRODUCT_SLUG:
                product = item
                break
        if product is None:
            raise ValueError("chatgpt-plus product not found")

        price_raw = product.get("lowest_price")
        price: float | None
        if isinstance(price_raw, bool) or not isinstance(price_raw, (int, float)):
            price = None
        else:
            price = float(price_raw)

        offer = product.get("lowest_offer") if isinstance(product.get("lowest_offer"), dict) else {}
        currency = offer.get("currency") if isinstance(offer.get("currency"), str) else "CNY"
        title = offer.get("title") if isinstance(offer.get("title"), str) else None
        generated_at = snapshot.get("generated_at") or latest.get("generated_at")
        return DailyAccountPrice(
            lowest_price=price,
            currency=currency,
            offer_title=title,
            generated_at=str(generated_at) if generated_at else None,
            stale=bool(snapshot.get("stale") or latest.get("stale")),
            error=None if price is not None else "暂无可用报价",
        )


def _is_timeout_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        return isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower()
    return "timed out" in str(exc).lower() or "timeout" in str(exc).lower()

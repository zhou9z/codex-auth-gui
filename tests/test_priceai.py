"""PriceAI Price Radar 价格读取测试（使用模拟响应，不访问网络）。"""

from __future__ import annotations

from app.core.priceai import (
    PRICE_RADAR_LATEST_URL,
    PriceRadarClient,
    format_price,
)


def _latest(snapshot_id: str = "snap-1") -> dict:
    return {
        "schema_version": "price-radar.v1",
        "snapshot_id": snapshot_id,
        "generated_at": "2026-12-19T14:40:41.195Z",
        "stale": False,
        "snapshot_url": f"https://data.priceai.cc/v1/snapshots/{snapshot_id}.json",
    }


def _snapshot(snapshot_id: str = "snap-1") -> dict:
    return {
        "schema_version": "price-radar.v1",
        "snapshot_id": snapshot_id,
        "generated_at": "2026-12-19T14:40:41.195Z",
        "stale": False,
        "products": [
            {"id": "chatgpt-free-account", "slug": "chatgpt-free-account", "lowest_price": 0.02},
            {
                "id": "chatgpt-plus",
                "slug": "chatgpt-plus",
                "lowest_price": 7.3,
                "lowest_offer": {"currency": "CNY", "title": "日抛账号示例报价"},
            },
        ],
    }


def test_format_price():
    assert format_price(None, "CNY") == "未知"
    assert format_price(7.3, "CNY") == "¥7.30"
    assert format_price(12, "USD") == "$12.00"
    assert format_price(9.5, None) == "¥9.50"
    assert format_price(3.2, "JPY") == "3.20 JPY"


def test_price_client_parses_and_respects_interval_and_snapshot_cache():
    clock = [1000.0]
    calls: list[str] = []

    def fetch(url: str) -> dict:
        calls.append(url)
        if url == PRICE_RADAR_LATEST_URL:
            return _latest()
        return _snapshot()

    client = PriceRadarClient(fetch_json=fetch, clock=lambda: clock[0], min_interval=60.0)
    result = client.fetch_latest()
    assert result.available is True
    assert result.lowest_price == 7.3
    assert result.currency == "CNY"
    assert result.offer_title == "日抛账号示例报价"
    assert result.stale is False
    assert result.generated_at == "2026-12-19T14:40:41.195Z"
    assert calls == [PRICE_RADAR_LATEST_URL, "https://data.priceai.cc/v1/snapshots/snap-1.json"]

    # 60 秒内不会重复请求
    clock[0] += 30
    assert client.fetch_latest().lowest_price == 7.3
    assert len(calls) == 2

    # 超过 60 秒后只重新拉取 latest；snapshot_id 未变则复用快照
    clock[0] += 40
    assert client.fetch_latest().lowest_price == 7.3
    assert len(calls) == 3
    assert calls[-1] == PRICE_RADAR_LATEST_URL

    # snapshot_id 变化后才重新下载快照
    def fetch_v2(url: str) -> dict:
        calls.append(url)
        if url == PRICE_RADAR_LATEST_URL:
            return _latest("snap-2")
        return _snapshot("snap-2")

    client2 = PriceRadarClient(fetch_json=fetch_v2, clock=lambda: clock[0], min_interval=60.0)
    client2.fetch_latest()
    assert calls[-2:] == [PRICE_RADAR_LATEST_URL, "https://data.priceai.cc/v1/snapshots/snap-2.json"]


def test_price_client_rejects_unsafe_snapshot_url():
    calls: list[str] = []

    def fetch(url: str) -> dict:
        calls.append(url)
        return {
            "snapshot_id": "bad",
            "snapshot_url": "https://evil.example/snapshot.json",
            "stale": False,
        }

    client = PriceRadarClient(fetch_json=fetch, clock=lambda: 1.0, min_interval=0.0)
    result = client.fetch_latest()
    assert result.lowest_price is None
    assert result.error
    assert all("evil.example" not in url for url in calls)


def test_price_client_handles_timeout_and_missing_product_in_chinese():
    def timeout_fetch(url: str) -> dict:
        raise TimeoutError("timed out")

    client = PriceRadarClient(fetch_json=timeout_fetch, clock=lambda: 1.0, min_interval=0.0)
    result = client.fetch_latest()
    assert result.lowest_price is None
    assert result.error and "超时" in result.error
    assert "timed out" not in result.error

    def missing_product(url: str) -> dict:
        if url == PRICE_RADAR_LATEST_URL:
            return _latest()
        return {"snapshot_id": "snap-1", "stale": False, "products": []}

    client2 = PriceRadarClient(fetch_json=missing_product, clock=lambda: 1.0, min_interval=0.0)
    result2 = client2.fetch_latest()
    assert result2.lowest_price is None
    assert result2.error and "无法获取" in result2.error

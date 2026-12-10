"""数据层离线契约测试：不访问网络，全部用 mock 验证路由、PIT 与降级。"""

from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest

from astockagent.datasource import (
    AStockDataSource,
    FileCache,
    MootdxPlusAdapter,
    load_skill,
    pit_filter,
    require_announce_date,
    valuation_percentiles,
)
from astockagent.datasource.skill_loader import (
    REQUIRED_CALLABLES,
    SKILL_SHA256,
    SKILL_VERSION,
)


@pytest.fixture(scope="module")
def source() -> AStockDataSource:
    return AStockDataSource(tdx=None)  # 不启用 TDX，避免测试触发网络探测


def test_loader_pins_upstream_version(source):
    assert SKILL_VERSION == "V3.10.5"
    assert len(SKILL_SHA256) == 64
    missing = [n for n in REQUIRED_CALLABLES if not callable(getattr(source.skill, n, None))]
    assert missing == []
    # 教程用法中的 df/data 不能泄漏进命名空间（否则 import 会触发网络请求）
    assert "df" not in vars(source.skill)
    assert "data" not in vars(source.skill)


def test_code_normalization_and_ambiguity(source):
    assert source.digits("SH600519") == "600519"
    assert source.digits("600519.XSHG") == "600519"
    assert source.routed("000001") == "sz000001"
    assert source.routed("sh000001") == "sh000001"
    with pytest.raises(ValueError):
        source.digits("SH000001.SZ")


def test_realtime_quote_keeps_caller_keys(source):
    source.skill.tencent_quote = MagicMock(return_value={
        "sh600519": {"price": 1700.0, "is_stale": False},
        "sz000001": {"price": 11.2, "is_stale": False},
    })
    out = source.realtime_quote(["600519", "000001"])
    assert set(out) == {"600519", "000001"}
    assert out["600519"]["price"] == 1700.0


def test_daily_bars_adds_volume_unit(source):
    frame = pd.DataFrame({
        "code": ["688017", "688017"], "date": ["2026-12-08", "2026-12-09"],
        "open": [10, 10], "high": [11, 11], "low": [9, 9], "close": [10.5, 10.6],
        "volume": [100, 120],
    })
    source.skill.tencent_kline = MagicMock(return_value=frame)
    out = source.daily_bars("688017.XSHG", count=2)
    assert set(out["volume_unit"]) == {"shares"}
    assert out.attrs["dataview"] == "unadjusted"
    assert source.daily_bars("600519", count=2)["volume_unit"].iloc[0] == "lots"


def test_bse_kline_rejected_with_guidance(source):
    source.skill.tencent_kline = MagicMock(side_effect=AssertionError("must not call"))
    with pytest.raises(ValueError, match="market_daily"):
        source.daily_bars("920982")


def test_pit_filter_excludes_future_announcements():
    frame = pd.DataFrame({
        "code": ["A", "B"],
        "announce_date": ["2026-09-10", "2026-09-20"],
        "value": [1, 2],
    })
    out = pit_filter(frame, "2026-09-15")
    assert out.code.tolist() == ["A"]
    assert out.attrs["pit_as_of"] == "2026-09-15"
    with pytest.raises(ValueError, match="announce_date"):
        pit_filter(pd.DataFrame({"report_date": ["2026-09-10"]}), "2026-09-15")


def test_require_announce_date_guard():
    with pytest.raises(ValueError, match="cninfo_announcements"):
        require_announce_date(pd.DataFrame({"报告期": ["2026-09-30"]}))
    ok = pd.DataFrame({"announce_date": ["2026-10-25"]})
    assert require_announce_date(ok) is ok


def test_dragon_tiger_decision_date_is_next_trading_day():
    days = ["2026-12-09", "2026-12-10", "2026-12-11"]
    assert source_decision("2026-12-09", days) == "2026-12-10"
    with pytest.raises(ValueError):
        source_decision("2026-12-11", days)


def source_decision(trade_date, days):
    from astockagent.datasource.pit import dragon_tiger_decision_date
    return dragon_tiger_decision_date(trade_date, days)


def test_valuation_percentiles_ignore_negative_pe():
    history = pd.DataFrame({
        "date": ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"],
        "peTTM": [10.0, -5.0, 12.0, 15.0],
        "pbMRQ": [1.0, 1.1, 1.2, 1.3],
    })
    out = valuation_percentiles(history, fields=("peTTM", "pbMRQ"), window=10, min_periods=2)
    assert "peTTM_pct" in out.columns and "pbMRQ_pct" in out.columns
    assert pd.isna(out.peTTM_pct.iloc[1])  # 负 PE 不参与分位
    assert 0 < out.pbMRQ_pct.iloc[-1] <= 1


def test_events_pit_filter_uses_notice_date(source):
    source.skill.earnings_forecast = MagicMock(return_value=pd.DataFrame({
        "code": ["600519", "000001"],
        "notice_date": ["2026-10-01", "2026-10-20"],
        "report_date": ["2026-09-30", "2026-09-30"],
    }))
    out = source.pit_events("forecast", "2026-10-10")
    assert out.code.tolist() == ["600519"]
    kwargs = source.skill.earnings_forecast.call_args.kwargs
    assert kwargs == {}


def test_financial_snapshot_falls_back_to_skill_tdx(source):
    tdx = MagicMock(spec=MootdxPlusAdapter)
    tdx.financial_snapshot.side_effect = RuntimeError("TDX down")
    client = MagicMock()
    client.finance.return_value = pd.DataFrame({"eps": [1.2]})
    source.skill.tdx_client = MagicMock(return_value=client)
    source.tdx = tdx
    out = source.financial_snapshot("600519")
    assert out.eps.tolist() == [1.2]
    source.skill.tdx_client.assert_called_once_with(check="finance")
    source.tdx = None


def test_capabilities_cover_required_tables_and_pit_rules():
    caps = AStockDataSource.capabilities()
    for name in ("daily_bars", "valuation_history", "dragon_tiger", "block_trade",
                 "events", "announcements", "st_list", "fund_holding"):
        assert name in caps
        assert caps[name].target_table
    assert "公告日" in caps["fund_holding"].pit_rule
    assert "T+1" in caps["dragon_tiger"].pit_rule


def test_file_cache_roundtrip(tmp_path):
    cache = FileCache(tmp_path)
    key = FileCache.make_key("daily_bars", "600519", "2026-12-10")
    calls = []

    def producer():
        calls.append(1)
        return pd.DataFrame({"close": [1700.0]})

    first = cache.fetch(key, producer)
    second = cache.fetch(key, producer)
    assert len(calls) == 1
    pd.testing.assert_frame_equal(first, second)

"""研究行汇聚：把数据源能力整理为策略输入，每个字段可追溯到真实接口。

缺失项保留 None，由策略输出「证据不足」；所有财报数据先经 announce_date
映射再按 as_of 过滤，资金信号只输出增强/警示，不构成买入理由。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable

import pandas as pd

from ..datasource.financial_pit import (
    annotate_statements,
    build_announce_map,
    filter_as_of,
)
from ..datasource.source import AStockDataSource
from ..storage.store import PITStore


def _float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(value)
        return result if result == result else None
    except (TypeError, ValueError):
        return None


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


class ResearchCollector:
    def __init__(self, source: AStockDataSource, store: PITStore | None = None):
        self.source = source
        self.store = store
        self._memo: dict[tuple, Any] = {}

    def _memoize(self, key: tuple, producer: Callable[[], Any]) -> Any:
        if key not in self._memo:
            try:
                self._memo[key] = producer()
            except Exception:  # noqa: BLE001 - 上游失败时降级为证据不足
                self._memo[key] = None
        return self._memo[key]

    def _financial(self, code: str, as_of: str, *, price: float | None,
                   mcap_yi: float | None) -> dict[str, Any]:
        digits = self.source.digits(code)
        announcements = self._memoize(
            ("ann", digits), lambda: self.source.announcements(digits, page_size=200)
        ) or []
        announce_map = build_announce_map(announcements)

        def statements(kind: str) -> list[dict[str, Any]]:
            raw = self._memoize(
                ("stmt", digits, kind),
                lambda: self.source.financial_statements(digits, kind, 4),
            ) or []
            return filter_as_of(annotate_statements(raw, announce_map), as_of)

        lrb, llb = statements("lrb"), statements("llb")
        income = lrb[0] if lrb else {}
        cash = llb[0] if llb else {}
        full = self._memoize(("full", digits), lambda: self.source.full_valuation(digits)) or {}

        revenue_growth = _float(income.get("营业总收入_同比"))
        profit_growth = _float(
            income.get("归属于母公司所有者的净利润_同比")
            if income.get("归属于母公司所有者的净利润_同比") is not None
            else income.get("净利润_同比")
        )
        gross_now = None
        if _float(income.get("营业收入")) and _float(income.get("营业成本")) is not None:
            revenue_value = _float(income.get("营业收入")) or 0
            cost_value = _float(income.get("营业成本")) or 0
            if revenue_value:
                gross_now = 1 - cost_value / revenue_value
        gross_prev = None
        if len(lrb) > 1:
            previous = lrb[1]
            if _float(previous.get("营业收入")) and _float(previous.get("营业成本")) is not None:
                revenue_value = _float(previous.get("营业收入")) or 0
                cost_value = _float(previous.get("营业成本")) or 0
                if revenue_value:
                    gross_prev = 1 - cost_value / revenue_value
        gross_trend = None if gross_now is None or gross_prev is None else gross_now - gross_prev

        roe = None
        pe = _float(full.get("pe_ttm"))
        pb = _float(full.get("pb"))
        if pe and pe > 0 and pb and pb > 0:
            roe = pb / pe  # 净资产收益率 = PB / PE，两个值均来自同一实时快照

        fcf_yield = None
        mcap = (_float(full.get("mcap_yi")) or 0) * 1e8
        ocf = _float(cash.get("经营活动产生的现金流量净额"))
        capex = _float(cash.get("购建固定资产、无形资产和其他长期资产所支付的现金"))
        if ocf is not None and capex is not None and mcap > 0:
            report_date = str(cash.get("报告期") or "")
            months = int(report_date[5:7]) if len(report_date) >= 7 else 12
            annualizer = 12 / months if months else 1
            fcf_yield = ((ocf - capex) * annualizer) / mcap

        dividend_yield = None
        dividends = self._memoize(("div", digits), lambda: self.source.dividends(digits)) or []
        if price and price > 0:
            cutoff = (datetime.strptime(as_of, "%Y-%m-%d") - timedelta(days=365)).date().isoformat()
            paid = sum(
                (_float(item.get("bonus_rmb")) or 0) / 10
                for item in dividends if str(item.get("date") or "") >= cutoff
            )
            if paid:
                dividend_yield = paid / price

        pledge_ratio = None
        pledge = self._memoize(
            ("pledge", digits),
            lambda: self.source.skill.equity_pledge(digits),
        )
        if isinstance(pledge, pd.DataFrame) and not pledge.empty:
            eligible = pledge[
                (pledge["code"].astype(str) == digits)
                & (pledge["date"].astype(str) <= as_of)
            ]
            if not eligible.empty:
                pledge_ratio = (_float(eligible.iloc[0]["pledge_ratio_pct"]) or 0) / 100

        consensus = self._memoize(
            ("consensus", digits), lambda: self.source.consensus_forecast(digits)
        )
        eps_mean, eps_next, analysts = None, None, None
        if isinstance(consensus, pd.DataFrame) and not consensus.empty:
            target_year = int(as_of[:4])
            chosen = consensus[consensus["年度"] == target_year]
            if chosen.empty:
                chosen = consensus.sort_values("年度").tail(1)
            row = chosen.iloc[0]
            eps_mean = _float(row.get("均值"))
            analysts = int(row.get("预测机构数") or 0)
            following = consensus[consensus["年度"] == target_year + 1]
            if not following.empty:
                eps_next = _float(following.iloc[0].get("均值"))

        expectation_upgrade = None
        if self.store is not None and eps_mean is not None:
            self.store.save_consensus(
                as_of, digits, analyst_count=analysts, eps_mean=eps_mean,
                eps_next=eps_next, source="ths",
            )
            history = self.store.consensus_as_of(digits, as_of)
            previous = history[history["trade_date"].astype(str) < as_of]
            if not previous.empty and previous.iloc[0]["eps_mean"]:
                expectation_upgrade = (
                    eps_mean - float(previous.iloc[0]["eps_mean"])
                ) / abs(float(previous.iloc[0]["eps_mean"]))

        quality_parts = [
            _clamp(roe / 0.20) if roe is not None else None,
            _clamp(fcf_yield / 0.08) if fcf_yield is not None else None,
            _clamp(1 - pledge_ratio) if pledge_ratio is not None else None,
        ]
        growth_parts = [
            _clamp((revenue_growth or 0) / 0.30) if revenue_growth is not None else None,
            _clamp((profit_growth or 0) / 0.40) if profit_growth is not None else None,
            _clamp(0.5 + (gross_trend or 0) * 10) if gross_trend is not None else None,
            _clamp(1 - (_float(full.get("peg")) or 2) / 2) if full.get("peg") is not None else None,
        ]

        return {
            "roe": roe, "fcf_yield": fcf_yield, "dividend_yield": dividend_yield,
            "pledge_ratio": pledge_ratio, "revenue_growth": revenue_growth,
            "profit_growth": profit_growth, "gross_margin_trend": gross_trend,
            "peg": _float(full.get("peg")), "expectation_upgrade": expectation_upgrade,
            "analyst_count": analysts, "eps_mean": eps_mean, "eps_next": eps_next,
            "quality_score": (sum(p for p in quality_parts if p is not None)
                              / sum(1 for p in quality_parts if p is not None)
                              if any(p is not None for p in quality_parts) else None),
            "growth_score": (sum(p for p in growth_parts if p is not None)
                             / sum(1 for p in growth_parts if p is not None)
                             if any(p is not None for p in growth_parts) else None),
            "financial_announce_map": announce_map,
        }

    def _flow(self, code: str, as_of: str, *, mcap: float,
              fund_change: float | None) -> dict[str, Any]:
        digits = self.source.digits(code)
        flows = self._memoize(
            ("flow", digits), lambda: self.source.fund_flow_120d(digits)
        ) or []
        recent = [f for f in flows[-20:] if f.get("main_net") is not None]
        fund_flow_score = (
            sum(1 for f in recent if float(f["main_net"]) > 0) / len(recent) if recent else None
        )

        dragon = self._memoize(
            ("dragon", digits, as_of),
            lambda: self.source.dragon_tiger(digits, as_of),
        ) or {}
        institution = dragon.get("institution", {}) if isinstance(dragon, dict) else {}
        net = _float(institution.get("net_amt"))
        buy = _float(institution.get("buy_amt")) or 0
        sell = _float(institution.get("sell_amt")) or 0
        dragon_signal = None if net is None or (buy + sell) <= 0 else _clamp(
            0.5 + net / (buy + sell))

        blocks = self._memoize(("block", digits), lambda: self.source.block_trades(digits)) or []
        premiums = [_float(b.get("premium_pct")) for b in blocks[:20]]
        premiums = [p for p in premiums if p is not None]
        block_quality = _clamp(0.5 + sum(premiums) / len(premiums) / 20) if premiums else None

        bars = self._memoize(
            ("bars", digits),
            lambda: self.source.daily_bars(digits, count=80),
        )
        price_volume_health = None
        if isinstance(bars, pd.DataFrame) and len(bars) >= 21:
            close = pd.to_numeric(bars["close"], errors="coerce").dropna()
            volume = pd.to_numeric(bars["volume"], errors="coerce").dropna()
            if len(close) >= 21 and len(volume) >= 60:
                ret20 = float(close.iloc[-1] / close.iloc[-21] - 1)
                vol_ratio = float(volume.iloc[-5:].mean() / volume.iloc[-60:].mean())
                drawdown = float(close.iloc[-1] / close.iloc[-60:].max() - 1)
                price_volume_health = _clamp(
                    0.5 + ret20 * 2 - max(0.0, vol_ratio - 1.5) * 0.3 + drawdown * 0.5
                )

        return {
            "fund_flow_score": fund_flow_score,
            "dragon_signal": dragon_signal,
            "block_quality": block_quality,
            "price_volume_health": price_volume_health,
            "north_signal": None,  # 北向只有市场级分钟数据，不能冒充个股信号
            "fund_holding_change": fund_change,
            "fund_holding_signal": (None if fund_change is None else
                                    _clamp(0.5 + fund_change / 2)),
            "high_volume_spike": (price_volume_health is not None
                                  and price_volume_health < 0.2),
            "regulatory_flag": None,
        }

    def build_row(self, code: str, *, as_of: str, fund_period: str,
                  fund_codes: tuple[str, ...] = ()) -> dict[str, Any]:
        digits = self.source.digits(code)
        quote = self.source.realtime_quote([code]).get(code, {})
        price = _float(quote.get("price"))
        full = self._memoize(("full", digits), lambda: self.source.full_valuation(digits)) or {}
        mcap_yi = _float(full.get("mcap_yi")) or 0
        mcap = mcap_yi * 1e8

        start = f"{int(as_of[:4]) - 10}-01-01"
        history = self._memoize(
            ("hist", digits), lambda: self.source.valuation_history(digits, start, as_of)
        )
        percentiles = (self.source.valuation_percentiles(history)
                       if isinstance(history, pd.DataFrame) and not history.empty
                       else pd.DataFrame())
        last = percentiles.iloc[-1].to_dict() if not percentiles.empty else {}

        def pct_value(key: str) -> float | None:
            value = last.get(key)
            return float(value) if value is not None and value == value else None

        holding = self._memoize(
            ("holding", fund_period, as_of),
            lambda: self.source.fund_holding(fund_period, as_of=as_of),
        )
        if isinstance(holding, pd.DataFrame) and not holding.empty:
            match = holding[holding["stock_code"].astype(str).str.zfill(6) == digits]
            change_pct = _float(match.iloc[0]["change_pct"]) if not match.empty else None
        else:
            change_pct = None
        fund_change = None if change_pct is None else change_pct / 100

        details = []
        for fund_code in fund_codes:
            detail = self._memoize(
                ("fund_detail", fund_code, fund_period),
                lambda fc=fund_code: self.source.fund_holding_detail(fc, fund_period),
            )
            if isinstance(detail, pd.DataFrame) and not detail.empty:
                row = detail[detail["stock_code"].astype(str).str.zfill(6) == digits]
                details.append(row.to_dict("records")[0] if not row.empty else None)
        holding_change = (fund_change if not details else
                          _float(details[0].get("change_pct")) if details[0] else fund_change)

        financial = self._financial(digits, as_of, price=price, mcap_yi=mcap_yi)
        flow = self._flow(digits, as_of, mcap=mcap, fund_change=fund_change)
        pe_pct = pct_value("peTTM_pct")
        stats = (self.store.signal_statistics(digits, as_of=as_of)
                 if self.store is not None else
                 {"samples": 0, "wins": 0, "payoff_ratio": 0.0})

        return {
            "stock_code": digits,
            "name": quote.get("name"),
            "price": price,
            "mcap_yi": mcap_yi,
            "industry": quote.get("industry") or "未知",
            "avg_daily_amount": (_float(quote.get("amount_wan")) or 0) * 1e4,
            "pe_pct": pe_pct,
            "pb_pct": pct_value("pbMRQ_pct"),
            "is_st": str(last.get("isST", "0")) == "1" or bool(quote.get("is_stale")),
            "stale_quote": bool(quote.get("is_stale")),
            "liquidity_ok": None if mcap <= 0 else bool(quote.get("amount_wan")),
            "technical_score": flow["price_volume_health"],
            "valuation_score": (None if pe_pct is None else _clamp(1 - pe_pct)),
            "signal_samples": stats["samples"],
            "signal_wins": stats["wins"],
            "payoff_ratio": stats["payoff_ratio"],
            "sample_source": stats.get("sample_source", "none"),
            "real_samples": stats.get("real_samples", 0),
            "backtest_samples": stats.get("backtest_samples", 0),
            "confidence_cap": stats.get("confidence_cap", 1.0),
            "target_weight": 0.05,
            "fund_detail": details,
            **financial,
            **flow,
            "fund_holding_change": holding_change,
        }

    def build_rows(self, codes: list[str], *, as_of: str, fund_period: str,
                   fund_codes: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        return [
            self.build_row(code, as_of=as_of, fund_period=fund_period,
                           fund_codes=fund_codes)
            for code in codes
        ]


__all__ = ["ResearchCollector"]

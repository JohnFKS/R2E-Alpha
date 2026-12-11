"""最近 30 个交易日复盘：不需要真实成交样本，也能在第一次使用时做有证据的回顾。

规则：
- 指标预热使用更早的数据，但只在最后 30 个交易日内触发信号；
- 信号只用 T 日及之前数据，T+1 收盘入场，杜绝未来函数；
- 计入佣金、印花税与双边滑点；
- 输出标记为 review_30d / is_paper=true，不充当真实成交，也不降低实盘统计门槛。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from ..datasource.source import AStockDataSource
from .coldstart import ColdStartConfig


@dataclass
class Review30DReport:
    stock_code: str
    strategy: str
    as_of: str
    window_days: int
    evaluated_signals: int
    trades: int
    wins: int
    win_rate: float
    payoff_ratio: float
    avg_ret: float
    cumulative_ret: float
    trades_detail: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_signal(index: int, bars: pd.DataFrame, strategy: str, warmup: int) -> bool:
    if index < warmup:
        return False
    close = float(bars["close"].iloc[index])
    high_max = float(bars["high"].iloc[index - 20:index].max())
    volume = float(bars["volume"].iloc[index])
    avg_volume = float(bars["volume"].iloc[index - 20:index].mean())
    if strategy in ("multi_factor", "growth_momentum"):
        return close > high_max and volume > avg_volume * 1.1
    if strategy == "buffett_value":
        moving_average = float(bars["close"].iloc[index - 60:index].mean())
        return close <= moving_average * 0.95
    return False  # 资金策略不单独开仓


def review_last_30d(
    source: AStockDataSource,
    code: str,
    strategy: str = "multi_factor",
    *,
    as_of: str,
    window: int = 30,
    config: ColdStartConfig | None = None,
) -> Review30DReport:
    cfg = config or ColdStartConfig()
    warmup = max(cfg.warmup, window + 20)
    start = f"{int(as_of[:4]) - 1}-01-01"
    bars = source.daily_bars(
        code, start=start, end=as_of, adjust="",
        count=warmup + window + 20,
    )
    if not isinstance(bars, pd.DataFrame) or bars.empty:
        empty = Review30DReport(
            source.digits(code), strategy, as_of, 0, 0, 0, 0, 0.0, 0.0, 0.0, 0.0, [])
        return empty
    bars = bars.copy()
    bars["date"] = pd.to_datetime(bars["date"], errors="coerce")
    bars = bars[bars["date"] <= pd.Timestamp(as_of)].sort_values("date").reset_index(drop=True)
    if len(bars) < warmup + 2:
        empty = Review30DReport(
            source.digits(code), strategy, as_of, len(bars), 0, 0, 0, 0.0, 0.0, 0.0, 0.0, [])
        return empty

    review_start = max(warmup, len(bars) - window)
    trades: list[dict[str, Any]] = []
    evaluated = 0
    index = review_start
    while index < len(bars) - 2:
        if not _is_signal(index, bars, strategy, warmup):
            index += 1
            continue
        evaluated += 1
        entry = float(bars["close"].iloc[index + 1]) * (1 + cfg.slippage)
        exit_price = None
        exit_index = None
        for j in range(index + 1, min(index + 1 + cfg.max_hold, len(bars))):
            low = float(bars["low"].iloc[j])
            high = float(bars["high"].iloc[j])
            if low <= entry * (1 - cfg.stop_loss):
                exit_price = entry * (1 - cfg.stop_loss)
                exit_index = j
                break
            if high >= entry * (1 + cfg.take_profit):
                exit_price = entry * (1 + cfg.take_profit)
                exit_index = j
                break
        if exit_price is None:
            exit_index = len(bars) - 1
            exit_price = float(bars["close"].iloc[exit_index])
        net_exit = exit_price * (1 - cfg.stamp_duty) * (1 - cfg.slippage)
        ret = net_exit / (entry * (1 + cfg.commission)) - 1
        trades.append({
            "signal_date": str(bars["date"].iloc[index].date()),
            "entry_date": str(bars["date"].iloc[index + 1].date()),
            "exit_date": str(bars["date"].iloc[exit_index].date()),
            "entry_price": round(entry, 3), "exit_price": round(net_exit, 3),
            "ret": round(ret, 6), "held_days": int(exit_index - index - 1),
            "source": "review_30d", "is_paper": True,
        })
        index = exit_index + 1

    wins = sum(1 for t in trades if t["ret"] > 0)
    losses = sum(1 for t in trades if t["ret"] < 0)
    avg_win = sum(t["ret"] for t in trades if t["ret"] > 0) / wins if wins else 0.0
    avg_loss = abs(sum(t["ret"] for t in trades if t["ret"] < 0) / losses) if losses else 0.0
    cumulative = 1.0
    for trade in trades:
        cumulative *= 1 + trade["ret"]
    return Review30DReport(
        stock_code=source.digits(code), strategy=strategy, as_of=as_of,
        window_days=len(bars) - review_start,
        evaluated_signals=evaluated, trades=len(trades), wins=wins,
        win_rate=wins / len(trades) if trades else 0.0,
        payoff_ratio=avg_win / avg_loss if avg_loss > 0 else 0.0,
        avg_ret=sum(t["ret"] for t in trades) / len(trades) if trades else 0.0,
        cumulative_ret=cumulative - 1,
        trades_detail=trades,
    )


__all__ = ["Review30DReport", "review_last_30d"]

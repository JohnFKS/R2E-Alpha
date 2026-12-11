"""冷启动样本生成器：用 PIT 回测产生「历史模拟成交」，解决首日没有 30 个真实样本的问题。

严格规则：
- 信号只用 T 日及以前的数据，T+1 收盘入场，杜绝未来函数；
- 计入佣金、印花税与双边滑点；
- 输出标记为 source=backtest / is_paper=true，永远不能冒充真实成交；
- 机构资金策略不产生开仓样本，只做其他策略的验证因子。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from ..datasource.source import AStockDataSource
from ..storage.store import PITStore


@dataclass
class ColdStartConfig:
    stop_loss: float = 0.10
    take_profit: float = 0.20
    max_hold: int = 20
    commission: float = 0.0003
    stamp_duty: float = 0.0005
    slippage: float = 0.0005
    warmup: int = 60


def _signal(row_index: int, bars: pd.DataFrame, strategy: str, warmup: int) -> bool:
    if row_index < warmup:
        return False
    close = bars["close"].iloc[row_index]
    window_high = bars["high"].iloc[row_index - 20:row_index].max()
    volume = bars["volume"].iloc[row_index]
    avg_volume = bars["volume"].iloc[row_index - 20:row_index].mean()
    if strategy in ("multi_factor", "growth_momentum"):
        return bool(close > window_high and volume > avg_volume * 1.1)
    if strategy == "buffett_value":
        moving_average = bars["close"].iloc[row_index - 60:row_index].mean()
        return bool(close <= moving_average * 0.95)
    return False  # 机构资金策略不单独开仓


class ColdStartEngine:
    def __init__(self, source: AStockDataSource, store: PITStore | None = None,
                 config: ColdStartConfig | None = None):
        self.source = source
        self.store = store
        self.config = config or ColdStartConfig()

    def generate(self, code: str, strategy: str = "multi_factor", *,
                 start: str = "2018-01-01", end: str = "2026-12-10") -> list[dict[str, Any]]:
        if strategy == "institutional_flow":
            return []
        bars = self.source.daily_bars(
            code, start=start, end=end, adjust="",
            count=max(self.config.warmup + self.config.max_hold + 10, 320),
        )
        if not isinstance(bars, pd.DataFrame) or len(bars) < self.config.warmup + 5:
            return []
        bars = bars.sort_values("date").reset_index(drop=True)
        cfg = self.config
        outcomes: list[dict[str, Any]] = []
        index = cfg.warmup

        while index < len(bars) - 2:
            if not _signal(index, bars, strategy, cfg.warmup):
                index += 1
                continue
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
                exit_index = min(index + cfg.max_hold, len(bars) - 1)
                exit_price = float(bars["close"].iloc[exit_index])
            net_exit = exit_price * (1 - cfg.stamp_duty) * (1 - cfg.slippage)
            net_entry = entry * (1 + cfg.commission)
            ret = net_exit / net_entry - 1
            trade_date = str(bars["date"].iloc[index + 1])[:10]
            outcome = {
                "trade_date": trade_date, "code": self.source.digits(code),
                "strategy_id": strategy, "entry_price": round(entry, 3),
                "exit_price": round(net_exit, 3), "ret": round(ret, 6),
                "held_days": int(exit_index - index - 1),
                "source": "backtest", "is_paper": True,
            }
            outcomes.append(outcome)
            index = exit_index + 1

        if self.store is not None:
            for item in outcomes:
                self.store.save_signal_outcome(
                    item["trade_date"], item["code"], item["strategy_id"],
                    item["entry_price"], item["exit_price"], item["held_days"],
                    source="backtest", is_paper=True,
                )
        return outcomes


__all__ = ["ColdStartConfig", "ColdStartEngine"]

"""真实账户台账：用户每日上报持仓、可用资金与成交，系统只记录不交易。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AccountLedger:
    cash: float
    positions: dict[str, dict[str, Any]] = field(default_factory=dict)
    fills: list[dict[str, Any]] = field(default_factory=list)
    peak_equity: float | None = None

    def snapshot(self, mark_prices: dict[str, float] | None = None) -> dict[str, Any]:
        mark_prices = mark_prices or {}
        market_value = 0.0
        industry_weights: dict[str, float] = {}
        details: dict[str, dict[str, Any]] = {}
        for code, position in self.positions.items():
            shares = float(position.get("shares", 0))
            price = float(mark_prices.get(code, position.get("last_price", 0.0)) or 0.0)
            value = shares * price
            market_value += value
            industry = position.get("industry", "未知")
            industry_weights[industry] = industry_weights.get(industry, 0.0) + value
            details[code] = {
                **position, "last_price": price, "market_value": value,
            }
        total = self.cash + market_value
        peak = max(self.peak_equity or total, total)
        self.peak_equity = peak
        drawdown = (total / peak - 1) if peak else 0.0
        return {
            "cash": self.cash, "total_equity": total, "market_value": market_value,
            "drawdown": drawdown, "positions": details,
            "industry_weights": {k: v / total for k, v in industry_weights.items()} if total else {},
        }

    def report_fill(self, code: str, direction: str, quantity: int, price: float,
                    trade_date: str, industry: str = "未知") -> None:
        """上报成交：buy 增仓扣现金，sell 减仓回现金，数量按 A 股 100 股整数倍。"""
        if direction not in ("buy", "sell"):
            raise ValueError(f"未知成交方向 {direction!r}")
        if quantity <= 0 or quantity % 100 != 0:
            raise ValueError("成交数量必须是 100 的正整数倍")
        amount = quantity * price
        position = dict(self.positions.get(code, {"shares": 0, "cost": 0.0, "industry": industry}))
        if industry == "未知" and position.get("industry", "未知") != "未知":
            industry = position["industry"]
        old_shares = int(position["shares"])
        if direction == "buy":
            if amount > self.cash:
                raise ValueError("现金不足，无法完成买入上报")
            self.cash -= amount
            position["shares"] = old_shares + quantity
            position["cost"] = (position.get("cost", 0.0) * old_shares + amount) / position["shares"]
        else:
            if quantity > old_shares:
                raise ValueError("卖出数量超过持仓")
            self.cash += amount
            position["shares"] = old_shares - quantity
        position["last_price"] = price
        position["industry"] = industry
        self.positions[code] = position
        self.fills.append({
            "trade_date": trade_date, "code": code, "direction": direction,
            "quantity": quantity, "price": price, "amount": amount,
        })

    def to_json(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps({"cash": self.cash, "positions": self.positions,
                        "fills": self.fills, "peak_equity": self.peak_equity},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "AccountLedger":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**data)


def record_fill(ledger: AccountLedger, *, code: str, direction: str, quantity: int,
                price: float, trade_date: str, industry: str = "未知",
                store: Any | None = None, order_date: str | None = None) -> dict[str, Any]:
    """统一的成交上报入口：更新台账，并把买入成交回填到对应条件单。

    order_date 是条件单生成日（不是成交日）；不传时自动匹配最近一条待成交单。
    """
    code = str(code).zfill(6)
    ledger.report_fill(code, direction, quantity, price, trade_date, industry)
    updated = 0
    if store is not None and direction == "buy":
        if order_date:
            updated = store.update_order_status(order_date, code, "filled")
        else:
            updated = store.mark_order_filled(code)
    return {
        "code": code, "direction": direction, "quantity": quantity,
        "price": price, "trade_date": trade_date,
        "order_status_updated": updated,
        "cash": ledger.cash,
        "positions": ledger.positions,
    }


__all__ = ["AccountLedger", "record_fill"]

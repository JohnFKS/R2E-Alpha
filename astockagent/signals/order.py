"""条件单生成：只输出可手工录入同花顺的参数，不自动下单。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from ..risk.agent import RiskResult


@dataclass
class ConditionalOrder:
    stock_code: str
    direction: str
    trigger_price: float
    limit_price: float
    quantity: int
    stop_loss: float
    take_profit: float
    valid_date: str
    strategy_source: str
    confidence: float
    evidence: list[str]
    risk_note: str
    status: str = "pending"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _round_lot(quantity: int) -> int:
    return max(0, int(quantity // 100) * 100)


def generate_order(
    signal: dict[str, Any],
    account: dict[str, Any],
    risk: RiskResult,
    ctx: dict[str, Any] | None = None,
    *, paper: bool = False,
) -> ConditionalOrder | None:
    """执行门控：研究层 + 信号层 + 账户层 + 风控层全部通过才生成实盘条件单。

    paper=True 用于首日模拟盘：跳过统计门槛，但硬风控（黑名单、仓位、行业、
    回撤、流动性）仍然一票否决，且输出明确标记为模拟候选。
    """
    ctx = ctx or {}
    if not risk.passed:
        return None
    if not paper and (not signal.get("research_passed", False)
                      or not signal.get("signal_stats_passed", False)):
        return None
    price = float(signal.get("price", 0.0))
    if price <= 0:
        return None

    equity = float(account.get("total_equity", 0.0))
    positions = account.get("positions", {}) or {}
    code = str(signal.get("stock_code", signal.get("code", "")))
    current = float(positions.get(code, {}).get("market_value", 0.0)) / max(equity, 1)
    target = min(float(signal.get("target_weight", 0.0)), risk.max_weight)
    gap = target - current
    if gap <= 0.005:
        return None
    cash = float(account.get("cash", 0.0))
    affordable = min(equity * gap, cash)
    quantity = _round_lot(int(affordable / price))
    if quantity <= 0:
        return None

    strategy = str(signal.get("strategy_id", "multi_factor"))
    if strategy == "buffett_value":
        trigger = price * 0.99
        stop_ratio, take_ratio = 0.12, 0.20
        source = "巴菲特价值（低吸）"
    elif strategy == "growth_momentum":
        trigger = float(signal.get("breakout_price", price * 1.01))
        stop_ratio, take_ratio = 0.10, 0.25
        source = "景气成长（突破/回踩）"
    else:
        trigger = price
        stop_ratio, take_ratio = 0.10, 0.20
        source = "多因子复合"

    return ConditionalOrder(
        stock_code=code, direction="buy",
        trigger_price=round(trigger, 3), limit_price=round(trigger * 1.002, 3),
        quantity=quantity,
        stop_loss=round(trigger * (1 - stop_ratio), 3),
        take_profit=round(trigger * (1 + take_ratio), 3),
        valid_date=str(ctx.get("next_trade_date", "")),
        strategy_source=source,
        confidence=round(float(signal.get("confidence", 0.0)), 4),
        evidence=list(signal.get("evidence", [])),
        risk_note=("首日模拟：无历史样本，禁止直接实盘录入；" if paper else "")
                  + ("；".join(risk.warnings) or "风控硬规则通过"),
        status="paper_candidate" if paper else "pending",
    )


__all__ = ["ConditionalOrder", "generate_order"]

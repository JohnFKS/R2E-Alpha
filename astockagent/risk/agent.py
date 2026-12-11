"""独立风控 Agent：拥有最高否决权，任何硬规则失败都禁止生成开仓条件单。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any


def wilson_lower_bound(wins: int, samples: int, z: float = 1.96) -> float:
    """胜率 Wilson 置信下界；样本不足或无效时返回 0。"""
    if samples <= 0 or wins < 0 or wins > samples:
        return 0.0
    p = wins / samples
    denom = 1 + z * z / samples
    center = p + z * z / (2 * samples)
    margin = z * math.sqrt(p * (1 - p) / samples + z * z / (4 * samples * samples))
    return max(0.0, (center - margin) / denom)


@dataclass
class RiskLimits:
    max_position_weight: float = 0.20
    buffett_cap: float = 0.10
    growth_cap: float = 0.07
    max_industry_weight: float = 0.30
    drawdown_warn: float = -0.08
    drawdown_halt: float = -0.12
    max_new_orders: int = 3
    min_samples: int = 30
    wilson_min: float = 0.50
    payoff_min: float = 1.30
    liquidity_fraction: float = 0.01
    min_confidence: float = 0.60


@dataclass
class RiskResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    max_weight: float = 0.0


class RiskAgent:
    """按硬规则逐条检查；策略自身更严格时取更严格者。"""

    def __init__(self, limits: RiskLimits | None = None):
        self.limits = limits or RiskLimits()

    def check(self, signal: dict[str, Any], account: dict[str, Any],
              ctx: dict[str, Any] | None = None,
              *, statistical_gates: bool = True) -> RiskResult:
        ctx = ctx or {}
        limits = self.limits
        reasons: list[str] = []
        warnings: list[str] = []
        code = str(signal.get("stock_code", signal.get("code", "")))
        industry = signal.get("industry", "未知")
        strategy = signal.get("strategy_id", "multi_factor")
        confidence = float(signal.get("confidence", 0.0))

        for flag in signal.get("risk_flags", []):
            if any(word in str(flag) for word in ("ST", "退市", "非标", "出货", "黑名单", "监管", "流动性")):
                reasons.append(f"风险否决：{flag}")
        if signal.get("is_st") or signal.get("suspended"):
            reasons.append("ST/停牌标的一票否决")
        if float(signal.get("limit_up_distance", 1)) <= 0 or float(signal.get("limit_down_distance", 1)) <= 0:
            reasons.append("涨跌停无法成交")

        if statistical_gates:
            if confidence < limits.min_confidence:
                reasons.append(f"置信分 {confidence:.2f} 低于阈值 {limits.min_confidence:.2f}")
            samples = int(signal.get("signal_samples", 0))
            wins = int(signal.get("signal_wins", 0))
            if samples < limits.min_samples:
                reasons.append(f"信号样本 {samples} < {limits.min_samples}，仅观察")
            else:
                lower = wilson_lower_bound(wins, samples)
                if lower < limits.wilson_min:
                    reasons.append(f"胜率 Wilson 下界 {lower:.2f} < {limits.wilson_min:.2f}")
            payoff = float(signal.get("payoff_ratio", 0.0))
            if payoff < limits.payoff_min:
                reasons.append(f"盈亏比 {payoff:.2f} < {limits.payoff_min:.2f}")

        drawdown = float(account.get("drawdown", 0.0))
        if drawdown <= limits.drawdown_halt:
            reasons.append(f"账户回撤 {drawdown:.1%} 触及熔断线")
        elif drawdown <= limits.drawdown_warn:
            warnings.append(f"账户回撤 {drawdown:.1%} 触及警戒线，仓位减半")
        if int(ctx.get("new_orders_today", 0)) >= limits.max_new_orders:
            reasons.append(f"当日新增条件单已达上限 {limits.max_new_orders}")

        cap = limits.max_position_weight
        if signal.get("sample_source") in ("backtest", "mixed") or float(
                signal.get("confidence_cap", 1.0)) < 1:
            warnings.append(
                f"样本含回测数据（真实 {signal.get('real_samples', 0)} / "
                f"回测 {signal.get('backtest_samples', 0)}），未经实盘验证，仓位减半")
            cap *= 0.5
        if strategy == "buffett_value":
            cap = min(cap, limits.buffett_cap)
        elif strategy == "growth_momentum":
            cap = min(cap, limits.growth_cap)
        equity = float(account.get("total_equity", 0.0)) or 1.0
        positions = account.get("positions", {}) or {}
        current_weight = float(positions.get(code, {}).get("market_value", 0.0)) / equity
        target_weight = float(signal.get("target_weight", cap))
        target_weight = min(target_weight, cap)
        if current_weight + target_weight > cap:
            reasons.append(f"买入后单票权重 {current_weight + target_weight:.1%} 超过上限 {cap:.1%}")
        industry_weight = float(account.get("industry_weights", {}).get(industry, 0.0))
        if industry_weight + target_weight > limits.max_industry_weight:
            reasons.append(f"行业权重 {industry_weight + target_weight:.1%} 超过 {limits.max_industry_weight:.1%}")

        order_amount = equity * target_weight
        daily_amount = float(signal.get("avg_daily_amount", 0.0))
        if daily_amount > 0 and order_amount > daily_amount * limits.liquidity_fraction:
            reasons.append("委托金额超过个股成交额 1%，冲击成本过高")
        elif daily_amount <= 0:
            reasons.append("缺少成交额数据，无法做流动性校验")

        return RiskResult(
            passed=not reasons, reasons=reasons, warnings=warnings,
            max_weight=cap if drawdown > limits.drawdown_warn else cap / 2,
        )

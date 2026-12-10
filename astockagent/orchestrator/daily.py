"""每日编排：研究评分 → 风控 → 条件单 → 日报，四条输出线一次生成。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..account.ledger import AccountLedger
from ..datasource.source import AStockDataSource
from ..risk.agent import RiskAgent, RiskResult, wilson_lower_bound
from ..signals.order import ConditionalOrder, generate_order
from ..strategies.registry import fuse, run_plugins
from ..storage.store import PITStore


@dataclass
class DailyBundle:
    trade_date: str
    signal_cards: list[dict[str, Any]] = field(default_factory=list)
    watchlist: list[dict[str, Any]] = field(default_factory=list)
    orders: list[ConditionalOrder] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    risk_log: list[dict[str, Any]] = field(default_factory=list)


class DailyRunner:
    def __init__(self, source: AStockDataSource | None = None,
                 risk: RiskAgent | None = None, store: PITStore | None = None):
        self.source = source
        self.risk = risk or RiskAgent()
        self.store = store

    def _primary_strategy(self, fused: dict[str, Any], row: dict[str, Any]) -> str:
        preferred = str(row.get("strategy_id", ""))
        if preferred in ("buffett_value", "growth_momentum", "multi_factor"):
            return preferred
        candidates = {
            key: value for key, value in fused["strategy_scores"].items()
            if key in ("buffett_value", "growth_momentum", "multi_factor")
        }
        return max(candidates, key=candidates.get) if candidates else "multi_factor"

    def _signal(self, row: dict[str, Any], fused: dict[str, Any], strategy: str) -> dict[str, Any]:
        limits = self.risk.limits
        samples = int(row.get("signal_samples", 0))
        wins = int(row.get("signal_wins", 0))
        payoff = float(row.get("payoff_ratio", 0.0))
        lower = wilson_lower_bound(wins, samples)
        stats_passed = (samples >= limits.min_samples and lower >= limits.wilson_min
                        and payoff >= limits.payoff_min)
        signal = dict(row)
        signal.update({
            "stock_code": str(row.get("stock_code", row.get("code", ""))),
            "strategy_id": strategy,
            "confidence": fused["confidence"],
            "risk_flags": fused["risk_flags"],
            "evidence": fused["evidence"],
            "composite_score": fused["composite_score"],
            "strategy_scores": fused["strategy_scores"],
            "signal_samples": samples, "signal_wins": wins,
            "payoff_ratio": payoff, "wilson_lower": lower,
            "research_passed": (fused["confidence"] >= limits.min_confidence
                                and not fused["risk_flags"]),
            "signal_stats_passed": stats_passed,
            "target_weight": float(row.get("target_weight", 0.05)),
        })
        return signal

    def run(self, research_rows: list[dict[str, Any]], trade_date: str,
            account: AccountLedger, *, mark_prices: dict[str, float] | None = None,
            ctx: dict[str, Any] | None = None) -> DailyBundle:
        ctx = ctx or {}
        snapshot = account.snapshot(mark_prices)
        bundle = DailyBundle(trade_date=trade_date)
        new_orders = 0

        for row in research_rows:
            outputs = run_plugins(row, {"trade_date": trade_date})
            fused = fuse(outputs)
            strategy = self._primary_strategy(fused, row)
            signal = self._signal(row, fused, strategy)
            risk: RiskResult = self.risk.check(signal, snapshot, {
                **ctx, "new_orders_today": new_orders,
            })
            card = {
                "stock_code": signal["stock_code"],
                "name": row.get("name", ""),
                "strategy_id": strategy,
                "composite_score": fused["composite_score"],
                "confidence": fused["confidence"],
                "strategy_scores": fused["strategy_scores"],
                "evidence": fused["evidence"],
                "risk_flags": fused["risk_flags"],
                "risk_reasons": risk.reasons,
                "risk_warnings": risk.warnings,
                "status": "待交易评估" if risk.passed and signal["research_passed"]
                          and signal["signal_stats_passed"] else "仅观察",
            }
            bundle.signal_cards.append(card)

            flow = next((o for o in outputs if o.strategy_id == "institutional_flow"), None)
            if flow and (any("出货" in f for f in flow.risk_flags) or flow.raw_score < 0.3):
                bundle.alerts.append({
                    "stock_code": signal["stock_code"],
                    "alert_type": "资金风险预警",
                    "evidence": flow.evidence,
                    "action": "禁止生成买入条件单，已有持仓触发减仓/止损检查",
                })

            if card["status"] != "待交易评估":
                bundle.watchlist.append({
                    "stock_code": signal["stock_code"],
                    "reasons": (risk.reasons or [])
                    + ([] if signal["research_passed"] else ["研究得分/置信分不足"])
                    + ([] if signal["signal_stats_passed"] else [
                        f"信号样本 {signal['signal_samples']}，Wilson 下界 {signal['wilson_lower']:.2f}，"
                        f"盈亏比 {signal['payoff_ratio']:.2f}"]),
                })
                bundle.risk_log.append({
                    "stock_code": signal["stock_code"], "passed": False,
                    "reasons": risk.reasons,
                })
                continue

            order = generate_order(signal, snapshot, risk, {
                **ctx, "next_trade_date": ctx.get("next_trade_date", ""),
            })
            if order is None:
                bundle.watchlist.append({
                    "stock_code": signal["stock_code"],
                    "reasons": ["目标仓位缺口不足或现金不足，未生成条件单"],
                })
            else:
                bundle.orders.append(order)
                new_orders += 1
                bundle.risk_log.append({
                    "stock_code": signal["stock_code"], "passed": True,
                    "reasons": [], "warnings": risk.warnings,
                })

        if self.store is not None:
            for card in bundle.signal_cards:
                self.store.save_scores(trade_date, [{
                    "stock_code": card["stock_code"], "strategy_id": card["strategy_id"],
                    "raw_score": card["composite_score"], "confidence": card["confidence"],
                    "evidence": card["evidence"], "risk_flags": card["risk_flags"],
                }])
            for order in bundle.orders:
                self.store.save_order(trade_date, order.to_dict())
        return bundle


__all__ = ["DailyBundle", "DailyRunner"]

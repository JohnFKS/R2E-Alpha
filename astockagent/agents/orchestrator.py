"""Agent 编排：固定顺序、明确预算、状态 patch，所有节点共享同一个证据白名单。"""

from __future__ import annotations

from typing import Any

from ..orchestrator.daily import DailyBundle
from ..storage.store import PITStore
from .evidence import register_from_cards
from .llm import LLMClient
from .nodes import (
    InvestmentDirector,
    ReviewEvolution,
    RiskOfficer,
    StrategyDispatcher,
    Verifier,
)
from .state import AgentState


class AgentOrchestrator:
    def __init__(self, *, llm: LLMClient | None = None, store: PITStore | None = None,
                 config: dict[str, Any] | None = None):
        self.llm = llm or LLMClient()
        self.store = store
        self.config = config

    def run(self, bundle: DailyBundle, *, signal_stats: dict[str, Any] | None = None,
            research_rows: list[dict[str, Any]] | None = None) -> AgentState:
        state = AgentState(
            trade_date=bundle.trade_date,
            research_rows=research_rows or [],
            signal_cards=[card for card in bundle.signal_cards],
            orders=[order.to_dict() if hasattr(order, "to_dict") else order
                    for order in bundle.orders],
            alerts=[alert for alert in bundle.alerts],
            risk_log=[log for log in bundle.risk_log],
        )
        if signal_stats is not None:
            state.outputs["signal_stats"] = signal_stats
        elif self.store is not None and bundle.signal_cards:
            code = bundle.signal_cards[0]["stock_code"]
            state.outputs["signal_stats"] = self.store.signal_statistics(
                code, as_of=bundle.trade_date)
        register_from_cards(state)

        nodes = [
            StrategyDispatcher(self.llm, config=self.config),
            InvestmentDirector(self.llm),
            RiskOfficer(self.llm),
            ReviewEvolution(self.llm),
            Verifier(),
        ]
        for node in nodes:
            patch = node(state)
            for key, value in patch.items():
                if key == "outputs":
                    state.outputs.update(value)
                else:
                    setattr(state, key, value)
        return state


__all__ = ["AgentOrchestrator"]

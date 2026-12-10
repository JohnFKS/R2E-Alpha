"""Agent 运行态：所有节点只读 state、返回 patch，禁止隐式修改全局状态。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Evidence:
    evidence_id: str
    source: str
    value: Any
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id, "source": self.source,
            "value": self.value, "note": self.note,
        }


@dataclass
class AgentState:
    trade_date: str
    research_rows: list[dict[str, Any]] = field(default_factory=list)
    signal_cards: list[dict[str, Any]] = field(default_factory=list)
    orders: list[dict[str, Any]] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    risk_log: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    action_history: list[str] = field(default_factory=list)
    revision_count: int = 0
    max_revisions: int = 2

    @property
    def evidence_ids(self) -> set[str]:
        return {item.evidence_id for item in self.evidence}

    def snapshot(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "cards": len(self.signal_cards), "orders": len(self.orders),
            "alerts": len(self.alerts), "revisions": self.revision_count,
        }

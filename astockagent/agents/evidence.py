"""证据白名单与引用校验：LLM 只能引用工具层已登记的 evidence_id。"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .state import AgentState, Evidence

_CITE = re.compile(r"\[EV:[A-Za-z0-9_:-]+\]")


def register(state: AgentState, evidence_id: str, source: str, value: Any,
             note: str = "") -> None:
    """登记证据；同一 id 重复登记时以后者覆盖，避免同一事实多版本。"""
    state.evidence = [e for e in state.evidence if e.evidence_id != evidence_id]
    state.evidence.append(Evidence(evidence_id, source, value, note))


def register_from_cards(state: AgentState) -> None:
    """把策略卡里的分数、置信、证据与风控结果登记为可引用证据。"""
    for card in state.signal_cards:
        code = card.get("stock_code", "unknown")
        for strategy, score in card.get("strategy_scores", {}).items():
            register(state, f"EV:{code}:{strategy}:score", "strategy_plugin", score,
                     f"{strategy} 原始得分")
        register(state, f"EV:{code}:composite", "fusion", card.get("composite_score"),
                 "综合研究得分")
        register(state, f"EV:{code}:confidence", "fusion", card.get("confidence"),
                 "综合置信分")
        for index, text in enumerate(card.get("evidence", [])[:8]):
            register(state, f"EV:{code}:evidence:{index}", "strategy_plugin", text,
                     "策略证据链")
        for index, reason in enumerate(card.get("risk_reasons", [])[:8]):
            register(state, f"EV:{code}:risk:{index}", "risk_agent", reason,
                     "风控否决原因")
    for order in state.orders:
        code = order.get("stock_code", "unknown")
        register(state, f"EV:{code}:order", "order_engine", order.get("trigger_price"),
                 "条件单触发价")


def validate_citations(text: str, allowed: set[str]) -> tuple[str, list[str]]:
    """过滤非法引用，返回清理后文本与被移除的引用。"""
    removed: list[str] = []

    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token[1:-1] in allowed:
            return token
        removed.append(token)
        return ""

    return _CITE.sub(replace, text), removed


def collect_values(state: AgentState, ids: Iterable[str]) -> dict[str, Any]:
    lookup = {e.evidence_id: e.value for e in state.evidence}
    return {key: lookup.get(key) for key in ids if key in lookup}

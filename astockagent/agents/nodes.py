"""Agent 节点：每个节点 state -> patch，结论必须引用已登记证据。"""

from __future__ import annotations

from typing import Any, Callable

from ..prompts import LLM_SYSTEM_PROMPT
from .evidence import validate_citations
from .llm import LLMClient, validate_output
from .state import AgentState

Node = Callable[[AgentState], dict[str, Any]]

REQUIRED_KEYS = ("conclusion", "evidence", "risk", "confidence")


class StrategyDispatcher:
    """策略调度：按研究得分与策略上限分配目标仓位，资金策略不单独占仓。"""

    name = "strategy_dispatcher"

    def __init__(self, llm: LLMClient, config: dict[str, Any] | None = None):
        self.llm = llm
        self.config = config or {}

    def __call__(self, state: AgentState) -> dict[str, Any]:
        risk = self.config.get("risk", {})
        caps = {
            "buffett_value": float(risk.get("buffett_cap", 0.10)),
            "growth_momentum": float(risk.get("growth_cap", 0.06)),
            "multi_factor": min(float(risk.get("max_position_weight", 0.20)), 0.08),
        }
        allocations = []
        for card in state.signal_cards:
            strategy = card.get("strategy_id", "multi_factor")
            score = float(card.get("composite_score") or 0)
            confidence = float(card.get("confidence") or 0)
            weight = 0.0
            if strategy in caps and card.get("status") == "待交易评估":
                weight = min(caps[strategy], confidence * caps[strategy])
            allocations.append({
                "stock_code": card.get("stock_code"), "strategy_id": strategy,
                "target_weight": round(weight, 4),
            })
        payload = {
            "trade_date": state.trade_date, "allocations": allocations,
            "cards": len(state.signal_cards), "orders": len(state.orders),
            "alerts": len(state.alerts),
        }
        text = self.llm.explain("你是策略调度 Agent。只能使用给定字段。", payload)
        output = {
            "conclusion": text,
            "evidence": [f"EV:{a['stock_code']}:composite" for a in allocations],
            "risk": "机构资金策略不单独开仓；资金出货直接否决",
            "confidence": max([float(c.get("confidence") or 0)
                               for c in state.signal_cards] or [0.0]),
            "allocations": allocations,
        }
        return {"outputs": {self.name: output},
                "action_history": state.action_history + [self.name]}


class InvestmentDirector:
    """投资总监：汇总研究、调度与风控，输出结构化结论，不直接给买入指令。"""

    name = "investment_director"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def __call__(self, state: AgentState) -> dict[str, Any]:
        snapshot = {
            "trade_date": state.trade_date,
            "cards": len(state.signal_cards), "orders": len(state.orders),
            "alerts": len(state.alerts),
            "signal_cards": state.signal_cards[:5],
            "orders": [o.to_dict() if hasattr(o, "to_dict") else o for o in state.orders[:5]],
            "allocations": state.outputs.get("strategy_dispatcher", {}).get("allocations", []),
        }
        text = self.llm.explain("你是投资总监 Agent。" + LLM_SYSTEM_PROMPT, snapshot)
        cleaned, removed = validate_citations(
            text, state.evidence_ids | {f"EV:{c.get('stock_code')}:composite"
                                        for c in state.signal_cards})
        output = {
            "conclusion": cleaned,
            "evidence": sorted(state.evidence_ids)[:20],
            "risk": "；".join(sorted({r for log in state.risk_log
                                     for r in log.get("reasons", [])})[:5]) or "无硬规则否决",
            "confidence": max([float(c.get("confidence") or 0)
                               for c in state.signal_cards] or [0.0]),
        }
        return {
            "outputs": {self.name: output},
            "revision_count": state.revision_count + (1 if removed else 0),
            "action_history": state.action_history + [self.name],
        }


class RiskOfficer:
    """风控终审：只有否决权，不能放大仓位或绕过任何硬规则。"""

    name = "risk_officer"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def __call__(self, state: AgentState) -> dict[str, Any]:
        verdicts = []
        for log in state.risk_log:
            reasons = log.get("reasons", [])
            verdicts.append({
                "stock_code": log.get("stock_code"),
                "verdict": "veto" if not log.get("passed", False) else "conditional_pass",
                "reasons": reasons,
            })
        output = {
            "conclusion": "；".join(
                f"{v['stock_code']}={v['verdict']}" for v in verdicts
            ) or "无待审信号",
            "evidence": sorted(state.evidence_ids)[:20],
            "risk": "；".join(sorted({r for v in verdicts for r in v["reasons"]})[:8]),
            "confidence": 1.0 if all(v["verdict"] == "conditional_pass" for v in verdicts) else 0.0,
            "verdicts": verdicts,
        }
        return {"outputs": {self.name: output},
                "action_history": state.action_history + [self.name]}


class ReviewEvolution:
    """复盘进化：基于真实成交样本给出因子观察建议，不自动修改策略参数。"""

    name = "review_evolution"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def __call__(self, state: AgentState) -> dict[str, Any]:
        stats = state.outputs.get("signal_stats", {})
        text = self.llm.explain("你是复盘进化 Agent。只允许引用给定统计值。", {
            "trade_date": state.trade_date, "stats": stats,
            "cards": len(state.signal_cards), "orders": len(state.orders),
            "alerts": len(state.alerts),
        })
        output = {
            "conclusion": text,
            "evidence": [f"EV:review:{key}" for key in stats],
            "risk": "样本不足 30 时不得据此调整线上策略",
            "confidence": min(1.0, float(stats.get("samples", 0)) / 30),
            "suggestions": [],
        }
        if float(stats.get("samples", 0)) >= 30:
            output["suggestions"] = [
                "检查资金增强前后胜率差异，确认是否保留资金因子权重",
                "按行业分组复盘盈亏比，必要时收紧行业集中度",
            ]
        return {"outputs": {self.name: output},
                "action_history": state.action_history + [self.name]}


class Verifier:
    """验证节点：检查结构、引用合法性与循环预算，不改写结论。"""

    name = "verifier"

    def __init__(self):
        pass

    def __call__(self, state: AgentState) -> dict[str, Any]:
        issues: list[str] = []
        for name, output in state.outputs.items():
            if name in (self.name, "signal_stats"):
                continue
            issues.extend(f"{name}:{key}" for key in validate_output(output, REQUIRED_KEYS))
            confidence = float(output.get("confidence", 0))
            if not 0 <= confidence <= 1:
                issues.append(f"{name}:confidence_out_of_range")
        if state.revision_count > state.max_revisions:
            issues.append("revision_budget_exceeded")
        result = {
            "passed": not issues, "issues": issues,
            "conclusion": "Agent 输出校验通过" if not issues else "Agent 输出需要复核",
            "evidence": [], "risk": "；".join(issues[:5]),
            "confidence": 1.0 if not issues else 0.0,
        }
        return {"outputs": {self.name: result},
                "action_history": state.action_history + [self.name]}


__all__ = [
    "InvestmentDirector", "Node", "ReviewEvolution", "RiskOfficer",
    "StrategyDispatcher", "Verifier",
]

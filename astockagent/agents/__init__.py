"""Agent 层：投资总监、风控终审、复盘进化、策略调度与验证。"""

from .evidence import register, register_from_cards, validate_citations
from .llm import LLMClient, deterministic_explanation, validate_output
from .nodes import (
    InvestmentDirector,
    ReviewEvolution,
    RiskOfficer,
    StrategyDispatcher,
    Verifier,
)
from .orchestrator import AgentOrchestrator
from .state import AgentState, Evidence

__all__ = [
    "AgentOrchestrator", "AgentState", "Evidence", "InvestmentDirector",
    "LLMClient", "register", "register_from_cards", "deterministic_explanation",
    "ReviewEvolution", "RiskOfficer", "StrategyDispatcher", "validate_citations",
    "validate_output", "Verifier",
]

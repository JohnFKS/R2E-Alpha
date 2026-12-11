"""策略插件统一契约：所有策略只输出结构化证据与分数，不输出买卖指令。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


DEFAULT_BLACKLIST = ["ST", "*ST", "退市预警", "财报非标", "流动性不足", "监管重大处罚"]


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


@dataclass
class StrategyOutput:
    strategy_id: str
    name: str
    category: list[str]
    core_thesis: str
    raw_score: float
    confidence: float
    evidence: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    precondition_passed: bool = True
    execution_mode: str = "watchlist"
    signal_entry_rules: list[str] = field(default_factory=list)
    signal_exit_rules: list[str] = field(default_factory=list)
    precondition: str = "数据完整且未触发黑名单"
    filter_blacklist: list[str] = field(default_factory=lambda: list(DEFAULT_BLACKLIST))
    data_dependencies: list[str] = field(default_factory=list)
    known_bias_and_limit: str = "因子可能在特定市场阶段失效，需样本外验证"
    risk_constraint: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class StrategyPlugin(ABC):
    strategy_id: str = ""
    name: str = ""
    category: list[str] = []
    thesis: str = ""
    execution_mode: str = "watchlist"
    entry_rules: list[str] = []
    exit_rules: list[str] = []
    precondition: str = "数据完整且未触发黑名单"
    blacklist: list[str] = []
    data_dependencies: list[str] = []
    known_bias: str = "因子可能在特定市场阶段失效，需样本外验证"
    risk_constraint: dict[str, float] = {}

    @abstractmethod
    def score(self, row: dict[str, Any], ctx: dict[str, Any] | None = None) -> StrategyOutput:
        """对单只标的打分；row 中的数据缺失一律降级为证据不足，不得编造数值。"""

    def build(self, raw_score: float, confidence: float, evidence: list[str],
              risk_flags: list[str] | None = None, passed: bool = True) -> StrategyOutput:
        return StrategyOutput(
            strategy_id=self.strategy_id, name=self.name, category=list(self.category),
            core_thesis=self.thesis, raw_score=clamp(raw_score), confidence=clamp(confidence),
            evidence=evidence, risk_flags=risk_flags or [], precondition_passed=passed,
            execution_mode=self.execution_mode,
            signal_entry_rules=list(self.entry_rules), signal_exit_rules=list(self.exit_rules),
            precondition=self.precondition,
            filter_blacklist=list(self.blacklist) or list(DEFAULT_BLACKLIST),
            data_dependencies=list(self.data_dependencies),
            known_bias_and_limit=self.known_bias,
            risk_constraint=dict(self.risk_constraint),
        )


def strategy_weights(ctx: dict[str, Any] | None, strategy_id: str,
                     defaults: dict[str, float]) -> dict[str, float]:
    """从运行上下文读取配置化因子权重；未提供配置时保持类默认值。"""
    config = (ctx or {}).get("config") or {}
    overrides = config.get("strategies", {}).get(strategy_id, {}) \
        if isinstance(config, dict) else {}
    weights = dict(defaults)
    if isinstance(overrides, dict):
        for key, value in overrides.items():
            if key in weights and isinstance(value, (int, float)) and not isinstance(value, bool):
                weights[key] = max(0.0, float(value))
    return weights


def number(row: dict[str, Any], key: str, default: float | None = None) -> float | None:
    value = row.get(key)
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


__all__ = ["StrategyOutput", "StrategyPlugin", "clamp", "number", "strategy_weights"]

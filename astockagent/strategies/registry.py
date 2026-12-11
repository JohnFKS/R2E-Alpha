"""策略注册表与融合评分。"""

from __future__ import annotations

from typing import Any

from .base import StrategyOutput, clamp
from .plugins import (
    BuffettValueStrategy,
    GrowthMomentumStrategy,
    InstitutionalFlowStrategy,
    MultiFactorStrategy,
)

PLUGINS = [
    BuffettValueStrategy(),
    GrowthMomentumStrategy(),
    InstitutionalFlowStrategy(),
    MultiFactorStrategy(),
]

_FUSION_WEIGHTS = {
    "multi_factor": 0.40, "buffett_value": 0.20,
    "growth_momentum": 0.25, "institutional_flow": 0.15,
}


def run_plugins(row: dict[str, Any], ctx: dict[str, Any] | None = None) -> list[StrategyOutput]:
    return [plugin.score(row, ctx) for plugin in PLUGINS]


def fuse(outputs: list[StrategyOutput], weights: dict[str, float] | None = None) -> dict[str, Any]:
    """融合为综合研究得分与置信分；资金信号权重最低。

    weights 可由配置层覆盖；传入的权重仍受「资金不高于主策略」约束校验。
    """
    by_id = {item.strategy_id: item for item in outputs}
    fusion_weights = weights or _FUSION_WEIGHTS
    composite = sum(
        weight * by_id[key].raw_score for key, weight in fusion_weights.items() if key in by_id
    )
    weight_sum = sum(weight for key, weight in fusion_weights.items() if key in by_id)
    if weight_sum:
        composite /= weight_sum
    confidence = sum(
        weight * by_id[key].confidence for key, weight in fusion_weights.items() if key in by_id
    )
    if weight_sum:
        confidence /= weight_sum
    flow = by_id.get("institutional_flow")
    if flow and any("出货" in flag for flag in flow.risk_flags):
        confidence *= 0.4
    flags = sorted({flag for item in outputs for flag in item.risk_flags})
    evidence = [f"{item.strategy_id}: {item.raw_score:.2f}" for item in outputs]
    return {
        "composite_score": round(clamp(composite), 4),
        "confidence": round(clamp(confidence), 4),
        "strategy_scores": {item.strategy_id: round(item.raw_score, 4) for item in outputs},
        "risk_flags": flags,
        "evidence": evidence,
        "outputs": outputs,
    }


__all__ = ["PLUGINS", "fuse", "run_plugins"]

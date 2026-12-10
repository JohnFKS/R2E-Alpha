"""策略插件层。"""

from .base import StrategyOutput, StrategyPlugin
from .plugins import (
    BuffettValueStrategy,
    GrowthMomentumStrategy,
    InstitutionalFlowStrategy,
    MultiFactorStrategy,
)
from .registry import PLUGINS, fuse, run_plugins

__all__ = [
    "PLUGINS", "BuffettValueStrategy", "GrowthMomentumStrategy",
    "InstitutionalFlowStrategy", "MultiFactorStrategy", "StrategyOutput",
    "StrategyPlugin", "fuse", "run_plugins",
]

"""R2E-Alpha：A 股日频智能投研交易辅助系统。

数据层 → PIT 仓库 → 策略插件 → 全局风控 → 条件单 → 复盘迭代。
本系统只做投研辅助，不构成投资建议，不自动下单。
"""

from .account import AccountLedger
from .backtest import evaluate_signals
from .datasource import AStockDataSource, FundHoldingSource
from .storage import PITStore
from .orchestrator import DailyRunner, ResearchCollector, render_bundle
from .risk import RiskAgent
from .strategies import fuse, run_plugins

__version__ = "0.2.0"

__all__ = [
    "AccountLedger", "AStockDataSource", "DailyRunner", "FundHoldingSource",
    "PITStore", "ResearchCollector", "RiskAgent", "evaluate_signals", "fuse",
    "render_bundle", "run_plugins",
]

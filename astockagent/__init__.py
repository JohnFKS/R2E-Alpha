"""R2E-Alpha：A 股日频智能投研交易辅助系统。

数据层 → PIT 仓库 → 策略插件 → 全局风控 → 条件单 → 复盘迭代。
本系统只做投研辅助，不构成投资建议，不自动下单。
"""

from .account import AccountLedger
from .agents import AgentOrchestrator, AgentState
from .config import apply_preset, default_config, load_config, save_config, validate_config
from .backtest import ColdStartEngine, evaluate_signals, review_last_30d
from .guides import readiness, render_guide
from .datasource import AStockDataSource, FundHoldingSource
from .storage import PITStore
from .orchestrator import DailyRunner, ResearchCollector, render_bundle
from .risk import RiskAgent
from .strategies import fuse, run_plugins
from .web import render_html, save_html, serve

__version__ = "0.4.0"

__all__ = [
    "AccountLedger", "AgentOrchestrator", "AgentState", "AStockDataSource",
    "ColdStartEngine", "DailyRunner", "FundHoldingSource", "PITStore",
    "apply_preset", "default_config", "load_config", "save_config", "validate_config",
    "ResearchCollector", "RiskAgent", "evaluate_signals", "fuse",
    "readiness", "render_bundle", "render_guide", "render_html",
    "review_last_30d", "run_plugins", "save_html", "serve",
]

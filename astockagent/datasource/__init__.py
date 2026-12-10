"""统一数据源层。

上游项目（vendored）：
- third_party/a-stock-data：SKILL.md V3.10.5，15 层 87 端点
- third_party/mootdxPlus：通达信协议客户端，仅取财务/F10/本地档案
"""

from .cache import FileCache
from .financial_pit import annotate_statements, build_announce_map, filter_as_of
from .fund_holding import (
    FundHoldingSource,
    aggregate_announce_date,
    period_from_date,
    period_from_title,
    report_period_end,
)
from .mootdx_adapter import MootdxPlusAdapter
from .pit import (
    dragon_tiger_decision_date,
    next_trading_day,
    pit_filter,
    require_announce_date,
    valuation_percentiles,
)
from .skill_loader import SKILL_SHA256, SKILL_VERSION, load_skill
from .source import CAPABILITIES, AStockDataSource, build_default_source

__all__ = [
    "AStockDataSource", "CAPABILITIES", "FileCache", "FundHoldingSource",
    "MootdxPlusAdapter", "SKILL_SHA256", "SKILL_VERSION", "build_default_source",
    "aggregate_announce_date", "annotate_statements", "build_announce_map",
    "filter_as_of", "period_from_date", "period_from_title", "report_period_end",
    "dragon_tiger_decision_date", "next_trading_day", "pit_filter",
    "require_announce_date", "valuation_percentiles", "load_skill",
]

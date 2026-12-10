"""A 股投研系统统一数据源门面。

把 a-stock-data（HTTP/多源，87 端点）与 mootdxPlus（TDX 协议 + 本地财务档案）
收敛为一套能力接口，并在此层强制执行：
- 代码归一化与歧义段消歧（000001 是平安银行还是上证指数）；
- 数据源优先级与降级（腾讯/官方优先，东财只取独有数据且统一走 em_get 限流）；
- PIT 语义标注（报告期 ≠ 公告日，龙虎榜 T+1）；
- 北交所能力缺口显式暴露，不被静默空表掩盖。

本模块只负责数据，不输出买卖结论。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable

import pandas as pd

from .cache import FileCache
from .fund_holding import FundHoldingSource
from .mootdx_adapter import MootdxPlusAdapter
from .pit import dragon_tiger_decision_date, pit_filter, valuation_percentiles
from .skill_loader import load_skill


@dataclass(frozen=True)
class Capability:
    name: str
    target_table: str
    providers: tuple[str, ...]
    pit_rule: str
    note: str = ""


CAPABILITIES: dict[str, Capability] = {
    "realtime_quote": Capability("realtime_quote", "realtime_snapshot", ("tencent",),
        "仅当日快照；is_stale=True 的僵尸报价必须剔除", "PB 是 f46，不是 f43"),
    "daily_bars": Capability("daily_bars", "daily_bar", ("tencent", "tdx_daily_package"),
        "按交易日对齐；不复权视为默认口径", "科创板成交量单位是股，其余是手；北交所不支持"),
    "market_daily": Capability("market_daily", "daily_bar", ("tdx_daily_package",),
        "盘后包收盘后数小时发布；仅指定交易日", "沪深北全覆盖，含成交额"),
    "adjust_factor": Capability("adjust_factor", "adjust_factor", ("sina",),
        "因子按生效日阶梯取值", "qfq 是除数、hfq 是乘数；北交所 404"),
    "valuation_history": Capability("valuation_history", "valuation_daily", ("baostock",),
        "逐日估值，可直接用于历史分位与 PIT", "不支持北交所；负 PE 不参与分位"),
    "financial_statements": Capability("financial_statements", "financial_report", ("sina",),
        "仅有报告期，必须补 announce_date 后才能入回测", "财报三表"),
    "financial_snapshot": Capability("financial_snapshot", "financial_snapshot", ("mootdxPlus", "tdx"),
        "季报快照按报告期归档", "TDX TCP 财务命令仍可用；行情命令已失效"),
    "dragon_tiger": Capability("dragon_tiger", "dragon_tiger", ("eastmoney", "exchange_backup"),
        "T 日盘后披露，最早 T+1 交易日可用于决策", "资金信号只做验证，不可单独开仓"),
    "northbound": Capability("northbound", "north_holding", ("ths", "hkex"),
        "分钟级当日流向；历史为本地自缓存，不可回填", "sgt 自 2024-08 后不可靠"),
    "block_trade": Capability("block_trade", "block_trade", ("eastmoney",),
        "成交当日盘后可得", "折溢价需结合次日抛压验证"),
    "fund_flow": Capability("fund_flow", "fund_flow_daily", ("eastmoney", "sina_backup"),
        "日级净流入，次日决策", "主力净流入不可单独作为买入理由"),
    "sector_fund_flow": Capability("sector_fund_flow", "sector_flow", ("eastmoney",),
        "当日/5日/10日板块净流入", "板块共振是资金验证的辅助证据"),
    "events": Capability("events", "corporate_event", ("eastmoney",),
        "start/end 与 notice_date 对齐，report_date 不是可用日", "预告/调研/增减持/回购/质押"),
    "announcements": Capability("announcements", "announcement", ("cninfo", "exchange_backup"),
        "以公告日为可用日", "巨潮主源，备胎带 PDF 直链"),
    "industry_history": Capability("industry_history", "industry_membership", ("sw",),
        "sw_industry_as_of(code, as_of) 消除前视偏差", "只有行业代码，没有中文名"),
    "st_list": Capability("st_list", "blacklist", ("eastmoney", "baostock"),
        "当日快照；历史 ST 用估值历史 isST 列", "沪深京覆盖，兜底仅沪深"),
    "calendar": Capability("calendar", "trade_calendar", ("szse",),
        "整月必须完整，未发布直接报错", "禁止用自然日推断休市"),
    "consensus": Capability("consensus", "consensus_forecast", ("ths",),
        "研报发布后才可用", "无机构覆盖返回空表"),
    "fund_holding": Capability("fund_holding", "fund_holding", ("external",),
        "必须按公告日 PIT 对齐，不能用报告期", "两个上游项目均无公募持仓端点，需外接数据源"),
}


class AStockDataSource:
    """统一数据源门面。所有方法只返回数据，不产生交易建议。"""

    def __init__(
        self,
        *,
        skill: Any | None = None,
        tdx: MootdxPlusAdapter | None = None,
        cache: FileCache | None = None,
        skill_path: str | None = None,
        enable_tdx: bool = True,
        fund_source: FundHoldingSource | None = None,
    ):
        self.skill = skill if skill is not None else load_skill(skill_path)
        self.tdx = tdx if tdx is not None and enable_tdx else None
        self.cache = cache if cache is not None else FileCache(enabled=False)
        self.fund_source = fund_source

    # ---------- 代码与调用辅助 ----------
    def digits(self, code: str) -> str:
        """任意写法 → 纯 6 位；解析失败抛错，绝不静默返回空。"""
        return self.skill.norm_ticker(code)

    def routed(self, code: str) -> str:
        """带市场前缀的写法，供腾讯 K 线/行情路由；000 段歧义依赖显式前缀消歧。"""
        return f"{self.skill.get_prefix(code)}{self.digits(code)}"

    def _cached(self, name: str, producer: Callable[[], Any], *args: Any, **kwargs: Any) -> Any:
        key = FileCache.make_key(name, *args, **kwargs)
        return self.cache.fetch(key, producer)

    @staticmethod
    def _with_meta(df: Any, **attrs: Any) -> Any:
        if hasattr(df, "attrs"):
            df.attrs.update(attrs)
        return df

    # ---------- 行情 ----------
    def realtime_quote(self, codes: Iterable[str]) -> dict[str, dict]:
        """批量实时快照；返回键保持调用方原始写法。"""
        originals = list(codes)
        routed = [self.routed(c) for c in originals]
        raw = self.skill.tencent_quote(routed)
        return {
            original: raw.get(key, {})
            for original, key in zip(originals, routed)
        }

    def daily_bars(
        self,
        code: str,
        *,
        start: str | None = None,
        end: str | None = None,
        count: int = 320,
        adjust: str | None = None,
        period: str = "day",
    ) -> pd.DataFrame:
        """个股 K 线。默认不复权，跨除权日必须显式指定 adjust 或用 adjust_factors()。"""
        target = self.routed(code)
        if self.skill.get_prefix(target) == "bj":
            raise ValueError(
                f"{code} 是北交所标的：腾讯 K 线不支持。请用 market_daily(trade_date) "
                "按交易日取全市场包后筛选。"
            )

        def produce():
            return self.skill.tencent_kline(
                target, period=period, adjust=adjust,
                start=start, end=end, count=count,
            )

        df = self._cached("daily_bars", produce, target, start, end, count, adjust, period)
        if not getattr(df, "empty", True):
            digits = self.digits(code)
            unit = "shares" if digits.startswith(("688", "689")) else "lots"
            df = df.copy()
            df["volume_unit"] = unit
        return self._with_meta(df, dataview="unadjusted" if not adjust else adjust)

    def market_daily(self, trade_date: str) -> pd.DataFrame:
        """某交易日沪深北全市场日线，含成交额（盘后包）。"""
        return self._cached(
            "market_daily", lambda: self.skill.tdx_daily_package(trade_date), trade_date
        )

    def adjust_factors(self, code: str, kind: str = "qfq") -> list[dict]:
        return self.skill.sina_adjust_factor(self.routed(code), kind)

    def apply_adjust(self, bars: Any, factors: list[dict], kind: str = "qfq") -> Any:
        return self.skill.apply_adjust(bars, factors, kind)

    # ---------- 财务与估值 ----------
    def valuation_history(self, code: str, start: str, end: str) -> pd.DataFrame:
        """日频 PE/PB/PS/PCF + 换手率 + 停牌 + ST；可回溯至 2016。"""
        digits = self.digits(code)

        def produce():
            return self.skill.baostock_valuation_history(digits, start, end)

        df = self._cached("valuation_history", produce, digits, start, end)
        return self._with_meta(df, pit_ready=True)

    def valuation_percentiles(
        self, history: pd.DataFrame, *, fields: tuple[str, ...] = ("peTTM", "pbMRQ", "psTTM"),
        window: int = 2520,
    ) -> pd.DataFrame:
        return valuation_percentiles(history, fields=fields, window=window)

    def financial_statements(self, code: str, report_type: str = "lrb", num: int = 8) -> list[dict]:
        """财报三表：lrb=利润表 / fzb=资产负债表 / llb=现金流量表。"""
        digits = self.digits(code)
        def produce():
            return self.skill.sina_financial_report(digits, report_type, num)
        return self._cached("financial_statements", produce, digits, report_type, num)

    def financial_snapshot(self, code: str) -> Any:
        """季报快照 37 字段；优先 mootdxPlus，失败退回 a-stock-data 的 tdx_client。"""
        digits = self.digits(code)
        if self.tdx is not None:
            try:
                frame = self.tdx.financial_snapshot(digits)
                if frame is not None and not getattr(frame, "empty", not bool(frame)):
                    return self._with_meta(frame, provider="mootdxPlus")
            except Exception as exc:  # noqa: BLE001 - 降级必须捕获所有上游异常
                self._with_meta(pd.DataFrame(), tdx_error=str(exc))
        client = self.skill.tdx_client(check="finance")
        return client.finance(symbol=digits)

    def consensus_forecast(self, code: str) -> pd.DataFrame:
        return self.skill.ths_eps_forecast(self.digits(code))

    def full_valuation(self, code: str) -> dict:
        return self.skill.full_valuation(self.digits(code))

    # ---------- 资金与事件 ----------
    def dragon_tiger(self, code: str, trade_date: str, look_back: int = 30) -> dict:
        """个股龙虎榜。结果附 PIT 决策日（T+1），不得在 T 日盘中使用。"""
        result = self.skill.dragon_tiger_board(self.digits(code), trade_date, look_back)
        if isinstance(result, dict):
            result.setdefault("pit_rule", "T 日盘后披露，最早 T+1 交易日可用于决策")
        return result

    def dragon_tiger_decision_date(
        self, trade_date: str, trading_days: list[str] | pd.DataFrame
    ) -> str:
        return dragon_tiger_decision_date(trade_date, trading_days)

    def market_dragon_tiger(self, trade_date: str | None = None, min_net_buy: float | None = None) -> dict:
        return self.skill.daily_dragon_tiger(trade_date, min_net_buy)

    def dragon_tiger_backup(self, trade_date: str) -> dict:
        """东财被封时的交易所官方备胎。"""
        return self.skill.dragon_tiger_backup(trade_date)

    def northbound_intraday(self) -> pd.DataFrame:
        return self._with_meta(
            self.skill.hsgt_realtime(),
            warning="sgt 自 2024-08 后不可靠；历史为本地自缓存，不可回填",
        )

    def block_trades(self, code: str) -> list[dict]:
        return self.skill.block_trade(self.digits(code))

    def fund_flow_120d(self, code: str) -> list[dict]:
        return self.skill.stock_fund_flow_120d(self.digits(code))

    def sector_fund_flow(self, board_type: str = "industry", period: str = "today") -> dict:
        return self.skill.board_fund_flow(board_type, period)

    def corporate_events(self, kind: str, **kwargs: Any) -> Any:
        """事件驱动统一入口：forecast/survey/holder_trade/buyback/pledge/ipo。"""
        dispatch = {
            "forecast": self.skill.earnings_forecast,
            "survey": self.skill.institution_survey,
            "holder_trade": self.skill.holder_trades,
            "buyback": self.skill.share_buyback,
            "pledge": self.skill.equity_pledge,
            "ipo": self.skill.ipo_calendar,
        }
        if kind not in dispatch:
            raise ValueError(f"未知事件类型 {kind!r}；可选: {', '.join(dispatch)}")
        return dispatch[kind](**kwargs)

    def pit_events(self, kind: str, as_of: str, **kwargs: Any) -> Any:
        """按公告日做 PIT 过滤的事件查询；适用于 survey/holder_trade/forecast。"""
        frame = self.corporate_events(kind, **kwargs)
        if not hasattr(frame, "columns"):
            raise TypeError(f"{kind} 返回类型不支持 PIT 过滤: {type(frame)}")
        return pit_filter(frame, as_of, date_field="notice_date")

    # ---------- 基础数据 ----------
    def announcements(self, code: str, page_size: int = 30) -> list[dict]:
        return self.skill.cninfo_announcements(self.digits(code), page_size=page_size)

    def announcements_backup(self, code: str) -> list[dict]:
        return self.skill.announcements_backup(self.digits(code))

    def industry_as_of(self, code: str, as_of: str) -> dict | None:
        """历史时点申万行业归属，避免用当前行业回测过去。"""
        history = self.skill.sw_industry_history()
        return self.skill.sw_industry_as_of(history, self.digits(code), as_of)

    def st_list(self) -> pd.DataFrame:
        return self.skill.st_stock_list()

    def trading_calendar(self, year: int, month: int) -> pd.DataFrame:
        return self._cached("trading_calendar", lambda: self.skill.trading_calendar(year, month), year, month)

    # ---------- 公募持仓（外接源 + PIT） ----------
    def _fund_source(self) -> FundHoldingSource:
        if self.fund_source is None:
            self.fund_source = FundHoldingSource()
        return self.fund_source

    def fund_holding(self, period: str, *, as_of: str | None = None) -> pd.DataFrame:
        """个股级公募持仓汇总，按 announce_date 做 PIT 过滤。

        period 形如 2026-Q2；as_of=None 时返回全量（供落库），传入日期时只返回
        当时已披露的数据。汇总行使用保守法定截止日作为 announce_date。
        """
        def produce():
            return self._fund_source().aggregate(period)
        frame = self._cached("fund_holding", produce, period)
        return pit_filter(frame, as_of, date_field="announce_date") if as_of else frame

    def fund_holding_detail(self, fund_code: str, period: str, *, as_of: str | None = None) -> pd.DataFrame:
        """逐基金持仓明细，announce_date 来自该基金定期报告真实公告日。"""
        frame = self._fund_source().fund_detail(fund_code, period)
        return pit_filter(frame, as_of, date_field="announce_date") if as_of and not frame.empty else frame

    def research_reports(self, code: str) -> list[dict]:
        return self.skill.eastmoney_reports(self.digits(code))

    def margin_trading(self, code: str) -> list[dict]:
        return self.skill.margin_trading(self.digits(code))

    def holder_count(self, code: str) -> list[dict]:
        return self.skill.holder_num_change(self.digits(code))

    def dividends(self, code: str) -> list[dict]:
        return self.skill.dividend_history(self.digits(code))

    def lockup_expiry(self, code: str, trade_date: str) -> dict:
        return self.skill.lockup_expiry(self.digits(code), trade_date)

    def health(self) -> dict[str, Any]:
        """数据源自检：上游加载状态与 TDX 能力边界。"""
        report: dict[str, Any] = {
            "skill_loaded": True,
            "skill_endpoints": len([n for n in dir(self.skill) if callable(getattr(self.skill, n))]),
            "tdx": None,
            "fund_holding": "akshare 外接源已接入（汇总按保守公告日、逐基金按真实公告日）",
            "unsupported": [
                "逐基金全市场明细默认不抓取（按 fund_codes 显式指定）",
                "index_constituents 历史时点回填",
            ],
        }
        if self.tdx is not None:
            report["tdx"] = self.tdx.health_check(probe_bars=False)
        return report

    @classmethod
    def capabilities(cls) -> dict[str, Capability]:
        return dict(CAPABILITIES)


def build_default_source(*, cache_dir: str | None = None, enable_tdx: bool = True) -> AStockDataSource:
    cache = FileCache(cache_dir) if cache_dir else FileCache(enabled=False)
    return AStockDataSource(
        cache=cache,
        tdx=MootdxPlusAdapter() if enable_tdx else None,
    )


__all__ = ["AStockDataSource", "CAPABILITIES", "Capability", "build_default_source"]

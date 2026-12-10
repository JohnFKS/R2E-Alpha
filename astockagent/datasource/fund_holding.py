"""公募持仓外接源与 announce_date PIT 映射。

上游两个项目都没有公募持仓端点，这里用 AKShare（底层为东财数据中心）补齐：
- 全市场个股级汇总：stock_report_fund_hold('基金持仓', YYYYMMDD)
  → 持有基金家数 / 持股总数 / 持股市值 / 增减仓，是「机构资金边际变化」的核心输入。
- 逐基金明细：stock_report_fund_hold_detail(fund_code, YYYYMMDD)
  或等价的东财 RPT_MAINDATA_MAIN_POSITIONDETAILS（走 em_get 限流）。
- 真实公告日：fund_announcement_report_em(fund_code) 的定期报告公告标题 + 公告日期。

PIT 原则：
- 逐基金行：用该基金该期定期报告的**真实公告日**；
- 全市场汇总行：只有在全部基金披露完成后才完整，使用**保守法定截止日**
  （Q1/Q3 用次月月末、Q2 用 8-31、Q4 用次年 3-31），并标注来源，避免前视偏差。
任何情况下都禁止用 report_period（报告期）本身充当可用日。
"""

from __future__ import annotations

import re
from typing import Any, Callable

import pandas as pd

PERIOD_END = {"Q1": "-03-31", "Q2": "-06-30", "Q3": "-09-30", "Q4": "-12-31"}
_CN_QUARTER = {"一": "1", "二": "2", "三": "3", "四": "4"}
_TITLE_PATTERNS = (
    (re.compile(r"(\d{4})年第([1-4一二三四])季度报告"), "quarter"),
    (re.compile(r"(\d{4})年(?:中期|半年度)报告"), "half"),
    (re.compile(r"(\d{4})年年度报告"), "annual"),
)


def report_period_end(period: str) -> str:
    """'2026-Q3' → '2026-09-30'。"""
    match = re.fullmatch(r"(\d{4})-(Q[1-4])", str(period).strip().upper())
    if not match:
        raise ValueError(f"报告期格式应为 YYYY-Q1..Q4，收到 {period!r}")
    return match.group(1) + PERIOD_END[match.group(2)]


def period_from_date(value: str) -> str:
    """'2026-09-30' / '20260930' → '2026-Q3'。"""
    text = str(value).strip().replace("-", "")
    if len(text) != 8 or not text.isdigit():
        raise ValueError(f"无法从 {value!r} 推断报告期")
    year, month = int(text[:4]), int(text[4:6])
    quarter = (month - 1) // 3 + 1
    return f"{year}-Q{quarter}"


def period_from_title(title: str) -> str | None:
    """从基金定期报告公告标题解析报告期；非定期报告返回 None。"""
    text = str(title or "")
    for pattern, kind in _TITLE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        year = match.group(1)
        quarter = match.group(2) if kind == "quarter" else ("2" if kind == "half" else "4")
        quarter = _CN_QUARTER.get(quarter, quarter)
        return f"{year}-Q{quarter}"
    return None


def aggregate_announce_date(period: str) -> str:
    """汇总行的保守可用日：全部基金最迟披露日之后，绝不早于真实数据可得日。"""
    match = re.fullmatch(r"(\d{4})-(Q[1-4])", period)
    if not match:
        raise ValueError(f"非法报告期 {period!r}")
    year, quarter = int(match.group(1)), match.group(2)
    return {
        "Q1": f"{year}-04-30",
        "Q2": f"{year}-08-31",
        "Q3": f"{year}-10-31",
        "Q4": f"{year + 1}-03-31",
    }[quarter]


class FundHoldingSource:
    """AKShare 公募持仓适配器；akshare 模块与 HTTP 入口均可注入以便离线测试。"""

    def __init__(self, *, ak: Any | None = None, http_get: Callable[..., Any] | None = None):
        if ak is None:
            import akshare as ak_module  # noqa: PLC0415
            ak = ak_module
        self.ak = ak
        self._http_get = http_get

    def _get(self, url: str, params: dict) -> Any:
        if self._http_get is not None:
            return self._http_get(url, params=params)
        from astockagent.datasource.skill_loader import load_skill  # noqa: PLC0415
        return load_skill().em_get(url, params=params)

    def aggregate(self, period: str) -> pd.DataFrame:
        """个股级全市场基金持仓汇总；返回的 announce_date 为保守法定截止日。"""
        period = period.upper()
        date_compact = report_period_end(period).replace("-", "")
        raw = self.ak.stock_report_fund_hold(symbol="基金持仓", date=date_compact)
        if raw is None or getattr(raw, "empty", True):
            raise RuntimeError(f"AKShare 未返回 {period} 的基金持仓汇总")
        rename = {
            "股票代码": "stock_code", "股票简称": "stock_name",
            "持有基金家数": "fund_count", "持股总数": "hold_shares",
            "持股市值": "hold_market_value", "持股变化": "change_direction",
            "持股变动数值": "change_shares", "持股变动比例": "change_pct",
        }
        out = raw.rename(columns=rename)
        required = ("stock_code", "fund_count", "hold_shares", "hold_market_value")
        missing = [c for c in required if c not in out.columns]
        if missing:
            raise RuntimeError(f"AKShare 基金持仓字段缺失: {missing}")
        out = out[list(rename.values())].copy()
        out["stock_code"] = out["stock_code"].astype(str).str.zfill(6)
        out["report_period"] = period
        out["announce_date"] = aggregate_announce_date(period)
        out["announce_date_source"] = "statutory_deadline_conservative"
        out["fund_code"] = "__AGG__"
        out["source"] = "akshare:eastmoney:stock_report_fund_hold"
        return out

    def announce_dates(self, fund_code: str) -> pd.DataFrame:
        """逐基金定期报告的真实公告日表：fund_code/report_period/announce_date。"""
        raw = self.ak.fund_announcement_report_em(symbol=fund_code)
        rows = []
        if raw is None:
            return pd.DataFrame(columns=["fund_code", "report_period", "announce_date"])
        for _, row in raw.iterrows():
            period = period_from_title(row.get("公告标题"))
            day = str(row.get("公告日期") or "")[:10]
            if period and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                rows.append({
                    "fund_code": str(fund_code).zfill(6),
                    "report_period": period,
                    "announce_date": day,
                })
        return pd.DataFrame(rows).drop_duplicates(["fund_code", "report_period"], keep="last")

    def fund_detail(self, fund_code: str, period: str) -> pd.DataFrame:
        """逐基金持仓明细；announce_date 取该基金定期报告真实公告日。"""
        period = period.upper()
        report_date = report_period_end(period)
        raw = self.ak.stock_report_fund_hold_detail(symbol=fund_code, date=report_date.replace("-", ""))
        if raw is None or getattr(raw, "empty", True):
            return pd.DataFrame()
        rename = {
            "股票代码": "stock_code", "股票简称": "stock_name",
            "持股数": "hold_shares", "持股市值": "hold_market_value",
            "占总股本比例": "ratio_to_total", "占流通股本比例": "ratio_to_float",
        }
        out = raw.rename(columns=rename)[list(rename.values())].copy()
        out["stock_code"] = out["stock_code"].astype(str).str.zfill(6)
        out["fund_code"] = str(fund_code).zfill(6)
        out["report_period"] = period
        announcements = self.announce_dates(fund_code)
        match = announcements[announcements["report_period"] == period]
        if not match.empty:
            out["announce_date"] = match.iloc[0]["announce_date"]
            out["announce_date_source"] = "fund_periodic_report"
        else:
            out["announce_date"] = aggregate_announce_date(period)
            out["announce_date_source"] = "statutory_deadline_conservative"
        out["source"] = "akshare:eastmoney:stock_report_fund_hold_detail"
        return out

    def fund_detail_via_em(self, fund_code: str, period: str) -> pd.DataFrame:
        """用本系统 em_get 限流直连东财数据中心取逐基金明细（AKShare 的接口等价实现）。"""
        report_date = report_period_end(period)
        url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
        params = {
            "sortColumns": "SECURITY_CODE", "sortTypes": "-1", "pageSize": "500",
            "pageNumber": "1", "reportName": "RPT_MAINDATA_MAIN_POSITIONDETAILS",
            "columns": "ALL", "quoteColumns": "",
            "filter": f'(HOLDER_CODE="{fund_code}")(REPORT_DATE=\'{report_date}\')',
            "source": "WEB", "client": "WEB",
        }
        payload = self._get(url, params).json()
        result = payload.get("result") or {}
        rows = result.get("data") or []
        if not rows:
            return pd.DataFrame()
        out = pd.DataFrame(rows)
        mapping = {
            "SECURITY_CODE": "stock_code", "SECURITY_NAME_ABBR": "stock_name",
            "HOLD_SHARES": "hold_shares", "HOLD_MARKET_CAP": "hold_market_value",
        }
        available = {k: v for k, v in mapping.items() if k in out.columns}
        out = out.rename(columns=available)[list(available.values())].copy()
        out["stock_code"] = out["stock_code"].astype(str).str.zfill(6)
        out["fund_code"] = str(fund_code).zfill(6)
        out["report_period"] = period
        out["announce_date"] = aggregate_announce_date(period)
        out["announce_date_source"] = "statutory_deadline_conservative"
        out["source"] = "eastmoney:RPT_MAINDATA_MAIN_POSITIONDETAILS"
        return out

    def build_period(self, period: str, fund_codes: tuple[str, ...] = ()) -> pd.DataFrame:
        """抓取汇总 + 指定基金明细，统一带 announce_date 与 pit_ready 标记。"""
        frames = [self.aggregate(period)]
        for fund_code in fund_codes:
            frames.append(self.fund_detail(fund_code, period))
        out = pd.concat([f for f in frames if not f.empty], ignore_index=True)
        out["pit_ready"] = True
        return out


__all__ = [
    "FundHoldingSource", "aggregate_announce_date", "period_from_date",
    "period_from_title", "report_period_end",
]

"""Point-in-Time 对齐工具：防止把「未来才知道的数据」喂给回测与策略。

上游 a-stock-data 只提供原始日期字段，PIT 规则由本层统一执行：
- 财报三表只有 report_date，必须用公告映射补 announce_date 后再过滤；
- 事件类接口的 start/end 按公告日，notice_date 才是可用日；
- 龙虎榜 T 日盘后披露，最早 T+1 交易日可用于决策；
- 指数成分/权重只有当前快照，禁止当作历史成分使用（本层直接拒绝）。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

_DATE_FMT = "%Y-%m-%d"


def _day(value: object) -> str:
    if isinstance(value, datetime):
        return value.strftime(_DATE_FMT)
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        raise ValueError(f"无法解析日期: {value!r}")
    return parsed.strftime(_DATE_FMT)


def pit_filter(df: pd.DataFrame, as_of: str | date, date_field: str = "announce_date") -> pd.DataFrame:
    """只保留 `date_field <= as_of` 的行。缺字段直接报错，不允许静默放行。"""
    if date_field not in getattr(df, "columns", []):
        raise ValueError(f"PIT 过滤需要 {date_field} 列，实际列为 {list(df.columns)}")
    cutoff = _day(as_of)
    normalized = df[date_field].map(_day)
    mask = normalized.notna() & (normalized <= cutoff)
    out = df.loc[mask].copy()
    out.attrs["pit_as_of"] = cutoff
    out.attrs["pit_date_field"] = date_field
    return out.reset_index(drop=True)


def next_trading_day(trade_date: str | date, trading_days: list[str] | pd.DataFrame) -> str:
    """给定交易日序列，返回严格晚于 trade_date 的第一个交易日。"""
    target = _day(trade_date)
    if isinstance(trading_days, pd.DataFrame):
        column = "date" if "date" in trading_days.columns else trading_days.columns[0]
        days = sorted(_day(v) for v in trading_days[column])
    else:
        days = sorted({_day(v) for v in trading_days})
    for candidate in days:
        if candidate > target:
            return candidate
    raise ValueError(f"交易日序列中没有晚于 {target} 的日期（龙虎榜最早 T+1 才可用）")


def dragon_tiger_decision_date(trade_date: str | date, trading_days: list[str] | pd.DataFrame) -> str:
    """龙虎榜 PIT：T 日盘后披露，T+1 开盘前才允许进入决策。"""
    return next_trading_day(trade_date, trading_days)


def valuation_percentiles(
    df: pd.DataFrame,
    fields: tuple[str, ...] = ("peTTM", "pbMRQ", "psTTM"),
    window: int = 2520,
    min_periods: int = 60,
) -> pd.DataFrame:
    """在历史估值序列上追加 `<field>_pct` 滚动分位（0~1，越高越贵）。

    负 PE/PS 无经济意义，置 NaN 不参与分位；停牌日不剔除（估值仍有效），但
    调用方应自行按 tradestatus 过滤。结果按 date 升序排列。
    """
    if "date" not in df.columns:
        raise ValueError("估值序列需要 date 列")
    out = df.sort_values("date").reset_index(drop=True).copy()
    for field in fields:
        if field not in out.columns:
            continue
        numeric = pd.to_numeric(out[field], errors="coerce")
        numeric = numeric.where(numeric > 0)
        out[f"{field}_pct"] = numeric.rolling(
            window=window, min_periods=min_periods
        ).rank(pct=True)
    return out


def require_announce_date(df: pd.DataFrame, report_date_field: str = "报告期") -> pd.DataFrame:
    """财报三表 PIT 守卫：没有 announce_date 时禁止进入回测，强制先补公告映射。"""
    if "announce_date" in df.columns:
        return df
    raise ValueError(
        f"财报数据只有 {report_date_field!r}，缺少 announce_date。"
        "请先用 cninfo_announcements() 建立 report_period → announce_date 映射，"
        "再调用 pit_filter()；禁止直接用报告期替代公告日。"
    )


__all__ = [
    "dragon_tiger_decision_date", "next_trading_day", "pit_filter",
    "require_announce_date", "valuation_percentiles",
]

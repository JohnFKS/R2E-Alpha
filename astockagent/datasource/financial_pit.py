"""财报三表 PIT 映射：报告期 → 真实公告日。

新浪财报接口只给 report_date，直接用于回测会前视。这里用巨潮定期报告公告
建立映射；公告未覆盖时退回保守法定截止日，并明确标注来源。
"""

from __future__ import annotations

from typing import Any, Iterable

from .fund_holding import aggregate_announce_date, period_from_title, report_period_end


def build_announce_map(announcements: Iterable[dict[str, Any]]) -> dict[str, str]:
    """return: {报告期结束日 YYYY-MM-DD: 公告日}。摘要与正文同日，取最早公告日。"""
    mapping: dict[str, str] = {}
    for item in announcements:
        period = period_from_title(item.get("title"))
        day = str(item.get("date") or "")[:10]
        if not period or len(day) != 10:
            continue
        key = report_period_end(period)
        if key not in mapping or day < mapping[key]:
            mapping[key] = day
    return mapping


def annotate_statements(
    statements: Iterable[dict[str, Any]],
    announce_map: dict[str, str],
) -> list[dict[str, Any]]:
    """给每条财报补 announce_date 与 announce_date_source。"""
    out = []
    for item in statements:
        row = dict(item)
        report_date = str(row.get("报告期") or "")[:10]
        if not report_date:
            continue
        period = f"{report_date[:4]}-Q{(int(report_date[5:7]) - 1) // 3 + 1}"
        announced = announce_map.get(report_date)
        if announced:
            row["announce_date"] = announced
            row["announce_date_source"] = "cninfo_periodic_report"
        else:
            row["announce_date"] = aggregate_announce_date(period)
            row["announce_date_source"] = "statutory_deadline_conservative"
        row["report_period"] = period
        out.append(row)
    return out


def filter_as_of(rows: Iterable[dict[str, Any]], as_of: str) -> list[dict[str, Any]]:
    """只返回 as_of 当天已经公开的财报；没有 announce_date 直接跳过。"""
    return [row for row in rows if str(row.get("announce_date") or "") <= as_of]


__all__ = ["annotate_statements", "build_announce_map", "filter_as_of"]

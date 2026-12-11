"""30 日复盘 HTML 报告：表格 + 累计收益曲线，独立单文件。"""

from __future__ import annotations

import base64
import html
import io
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from ..backtest.review import Review30DReport  # noqa: E402


def _chart(reports: list[Review30DReport]) -> str:
    if not reports or not any(report.trades_detail for report in reports):
        return ""
    fig, ax = plt.subplots(figsize=(9, 3.5))
    for report in reports:
        equity = [1.0]
        for trade in report.trades_detail:
            equity.append(equity[-1] * (1 + trade["ret"]))
        ax.plot(equity, label=report.stock_code)
    ax.axhline(1.0, color="#9ca3af", linestyle="--")
    ax.set_title("Last 30 Trading Days Review (net of costs)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=120)
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_review_html(reports: list[Review30DReport]) -> str:
    summary = _table(
        ["标的", "策略", "复盘窗口", "触发", "交易", "胜率", "盈亏比", "累计收益"],
        [[r.stock_code, r.strategy, f"{r.as_of} / {r.window_days}日",
          r.evaluated_signals, r.trades, f"{r.win_rate:.1%}",
          f"{r.payoff_ratio:.2f}", f"{r.cumulative_ret:.2%}"] for r in reports],
    )
    detail = _table(
        ["标的", "信号日", "入场", "出场", "收益率", "持有天数"],
        [[r.stock_code, t["signal_date"], t["entry_price"], t["exit_date"],
          f"{t['ret']:.2%}", t["held_days"]] for r in reports for t in r.trades_detail],
    )
    chart = _chart(reports)
    chart_html = (f'<img class="chart" src="data:image/png;base64,{chart}" alt="review chart">'
                  if chart else "")
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>R2E-Alpha 30日复盘</title><style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:2rem;background:#f8fafc;color:#1f2937}}
h2{{border-left:4px solid #2563eb;padding-left:.5rem}}table{{border-collapse:collapse;width:100%;background:white;font-size:.9rem}}
th,td{{border:1px solid #e5e7eb;padding:.45rem;text-align:left}}th{{background:#eff6ff}}
.chart{{max-width:100%;background:white;border:1px solid #e5e7eb}}
.note{{color:#b91c1c;font-size:.85rem;margin-top:2rem}}</style></head><body>
<h1>R2E-Alpha 最近 30 个交易日复盘</h1>{chart_html}
<h2>汇总</h2>{summary}<h2>逐笔明细</h2>{detail}
<p class="note">复盘数据为历史模拟，含成本与滑点，不构成投资建议；不能替代真实成交样本与实盘验证。</p>
</body></html>"""


def save_review_html(reports: list[Review30DReport], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_review_html(reports), encoding="utf-8")
    return destination


__all__ = ["render_review_html", "save_review_html"]

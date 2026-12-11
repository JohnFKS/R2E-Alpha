"""单文件 HTML 日报：内嵌 matplotlib 图表（base64），无需外部 CDN。"""

from __future__ import annotations

import base64
import html
import io
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from ..orchestrator.daily import DailyBundle  # noqa: E402


def _chart_strategy_scores(bundle: DailyBundle) -> str:
    cards = bundle.signal_cards[:8]
    if not cards:
        return ""
    names = [c.get("stock_code", "") for c in cards]
    strategies = ["buffett_value", "growth_momentum", "institutional_flow", "multi_factor"]
    fig, ax = plt.subplots(figsize=(9, 3.5))
    width = 0.2
    for index, strategy in enumerate(strategies):
        values = [float(c.get("strategy_scores", {}).get(strategy, 0) or 0) for c in cards]
        ax.bar([i + index * width for i in range(len(names))], values,
               width=width, label=strategy)
    ax.set_xticks([i + 0.3 for i in range(len(names))])
    ax.set_xticklabels(names)
    ax.set_ylim(0, 1)
    ax.set_ylabel("score")
    ax.legend(fontsize=8)
    ax.set_title("Strategy Scores")
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=120)
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _chart_factors(bundle: DailyBundle) -> str:
    row = (bundle.agent_state.research_rows[:1] if bundle.agent_state
           and bundle.agent_state.research_rows else [])
    if not row:
        return ""
    keys = ["quality_score", "valuation_score", "growth_score",
            "fund_flow_score", "technical_score"]
    labels = ["Quality", "Value", "Growth", "Flow", "Tech"]
    values = [float(row[0].get(k) or 0) for k in keys]
    fig = plt.figure(figsize=(4.2, 4.2))
    ax = fig.add_subplot(111, polar=True)
    angles = [i / len(keys) * 2 * 3.14159265 for i in range(len(keys))]
    ax.plot(angles + angles[:1], values + values[:1], linewidth=2)
    ax.fill(angles + angles[:1], values + values[:1], alpha=0.2)
    ax.set_xticks(angles)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 1)
    ax.set_title("Factor Radar")
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=120)
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _chart_samples(sample_stats: dict[str, Any] | None) -> str:
    if not sample_stats:
        return ""
    real = int(sample_stats.get("real_samples", 0))
    backtest = int(sample_stats.get("backtest_samples", 0))
    returns = [float(r) for r in sample_stats.get("returns", [])]
    fig, axes = plt.subplots(1, 2 if returns else 1, figsize=(9, 3.2))
    if not isinstance(axes, (list, tuple)) and not hasattr(axes, "__len__"):
        axes = [axes]
    axes[0].bar(["Real", "Backtest", "Target"], [real, backtest, 30],
                color=["#2563eb", "#93c5fd", "#e5e7eb"])
    axes[0].set_title("Sample Progress")
    if returns:
        equity = [1.0]
        for value in returns:
            equity.append(equity[-1] * (1 + value))
        axes[1].plot(equity, color="#16a34a")
        axes[1].axhline(1.0, color="#9ca3af", linestyle="--")
        axes[1].set_title("Cumulative Return (net of costs)")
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


def render_html(bundle: DailyBundle, *, title: str = "R2E-Alpha 研究日报",
                sample_stats: dict[str, Any] | None = None) -> str:
    cards = bundle.signal_cards
    card_table = _table(
        ["标的", "综合分", "置信分", "状态", "策略分", "风控原因"],
        [[c.get("stock_code"), c.get("composite_score"), c.get("confidence"),
          c.get("status"),
          ", ".join(f"{k}={v:.2f}" for k, v in c.get("strategy_scores", {}).items()),
          "; ".join(c.get("risk_reasons", [])[:3])] for c in cards],
    )
    order_table = _table(
        ["标的", "触发价", "限价", "数量", "止损", "止盈", "有效期", "置信", "状态"],
        [[o.stock_code, o.trigger_price, o.limit_price, o.quantity,
          o.stop_loss, o.take_profit, o.valid_date, o.confidence, o.status]
         for o in bundle.orders],
    )
    watch_table = _table(
        ["标的", "原因"], [[w.get("stock_code"), "; ".join(w.get("reasons", [])[:4])]
                          for w in bundle.watchlist],
    )
    alert_table = _table(
        ["标的", "类型", "动作"],
        [[a.get("stock_code"), a.get("alert_type"), a.get("action")]
         for a in bundle.alerts],
    )
    agent_rows = []
    if bundle.agent_state is not None:
        for name, output in bundle.agent_state.outputs.items():
            if name == "signal_stats" or "conclusion" not in output:
                continue
            agent_rows.append([name, str(output.get("conclusion", ""))[:300],
                               output.get("confidence")])
    agent_table = _table(["Agent", "结论", "置信"], agent_rows)
    charts = [c for c in (
        _chart_strategy_scores(bundle), _chart_factors(bundle),
        _chart_samples(sample_stats),
    ) if c]
    chart_html = "".join(
        f'<img class="chart" src="data:image/png;base64,{c}" alt="chart">' for c in charts
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(title)} {html.escape(bundle.trade_date)}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:2rem;color:#1f2937;background:#f8fafc}}
h1{{font-size:1.6rem}} h2{{font-size:1.15rem;margin-top:2rem;border-left:4px solid #2563eb;padding-left:.5rem}}
table{{border-collapse:collapse;width:100%;background:white;font-size:.9rem}}
th,td{{border:1px solid #e5e7eb;padding:.45rem;text-align:left;vertical-align:top}}
th{{background:#eff6ff}} .chart{{max-width:100%;background:white;border:1px solid #e5e7eb}}
.note{{color:#b91c1c;font-size:.85rem;margin-top:2rem}}
</style></head><body>
<h1>{html.escape(title)} · {html.escape(bundle.trade_date)}</h1>
{chart_html}
<h2>策略信号卡</h2>{card_table}
<h2>次日条件单候选（非投资建议）</h2>{order_table}
<h2>观察池</h2>{watch_table}
<h2>资金预警</h2>{alert_table}
<h2>Agent 结论</h2>{agent_table}
<p class="note">本日报为投研辅助输出，不构成荐股或收益承诺；所有条件单须人工复核。资金流只做验证，风控决定能不能交易。</p>
</body></html>"""


def save_html(bundle: DailyBundle, path: str | Path, *,
              sample_stats: dict[str, Any] | None = None) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_html(bundle, sample_stats=sample_stats), encoding="utf-8")
    return destination


__all__ = ["render_html", "save_html"]

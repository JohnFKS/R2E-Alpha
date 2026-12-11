"""日报渲染：策略信号卡、观察池、条件单表、资金预警。"""

from __future__ import annotations

from typing import Any

from .daily import DailyBundle


def render_card(card: dict[str, Any]) -> str:
    lines = [
        f"【策略信号卡】{card['stock_code']} {card.get('name', '')}",
        f"综合得分：{card['composite_score']:.3f}  置信分：{card['confidence']:.3f}  状态：{card['status']}",
        "策略分：" + "  ".join(f"{k}={v:.2f}" for k, v in card["strategy_scores"].items()),
    ]
    if card["evidence"]:
        lines.append("证据：" + "；".join(card["evidence"][:6]))
    if card.get("cold_start"):
        lines.append(f"冷启动提示：样本来源 {card.get('sample_source')}，置信分已封顶，仓位减半")
    if card["risk_flags"]:
        lines.append("风险标记：" + "、".join(card["risk_flags"]))
    if card["risk_reasons"]:
        lines.append("风控否决：" + "；".join(card["risk_reasons"]))
    return "\n".join(lines)


def render_bundle(bundle: DailyBundle) -> str:
    sections = [f"# R2E-Alpha 研究日报 {bundle.trade_date}", ""]
    sections.append("## 策略信号卡")
    sections.extend(render_card(card) for card in bundle.signal_cards)
    sections.append("")
    sections.append("## 观察池")
    if not bundle.watchlist:
        sections.append("（空）")
    for item in bundle.watchlist:
        sections.append(f"- {item['stock_code']}：" + "；".join(item["reasons"]))
    sections.append("")
    sections.append("## 次日条件单（手动录入，不构成投资建议）")
    if not bundle.orders:
        sections.append("（空）")
    for order in bundle.orders:
        sections.append(
            f"- {order.stock_code} {order.direction} 触发价 {order.trigger_price} "
            f"限价 {order.limit_price} 数量 {order.quantity} "
            f"止盈 {order.take_profit} 止损 {order.stop_loss} "
            f"有效期 {order.valid_date} 置信 {order.confidence:.2f} 状态 {order.status}"
        )
    sections.append("")
    sections.append("## 资金风险预警")
    if not bundle.alerts:
        sections.append("（空）")
    for alert in bundle.alerts:
        sections.append(f"- {alert['stock_code']} {alert['alert_type']}：{alert['action']}")
    if bundle.agent_state is not None:
        sections.append("")
        sections.append("## Agent 结论（仅引用工具层证据）")
        for name, output in bundle.agent_state.outputs.items():
            if name == "signal_stats" or "conclusion" not in output:
                continue
            conclusion = str(output.get("conclusion", "")).replace("\n", " ")
            sections.append(
                f"- **{name}**：{conclusion[:400]}（置信 {output.get('confidence', 0):.2f}）"
            )
        verifier = bundle.agent_state.outputs.get("verifier", {})
        sections.append(f"- 验证节点：{'通过' if verifier.get('passed') else verifier.get('risk')}")
    sections.append("")
    sections.append("> 本日报为投研辅助输出，不构成荐股或收益承诺；实盘须人工复核并遵守程序化交易监管要求。")
    return "\n".join(sections)


__all__ = ["render_bundle", "render_card"]

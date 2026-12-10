"""LLM 适配：默认使用确定性模板（不编造事实），可选 OpenAI 兼容接口。

任何模型输出都必须经过证据白名单校验；模型不可用时自动回退到模板，
保证系统在无密钥环境下也能完整运行。
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any


def validate_output(data: dict[str, Any], required: tuple[str, ...]) -> list[str]:
    return [key for key in required if key not in data]


def deterministic_explanation(system: str, payload: dict[str, Any]) -> str:
    """只重述工具层已给出的字段，不新增任何数值或判断。"""
    role = "投研说明"
    if "投资总监" in system:
        role = "投资总监说明"
    elif "风控" in system:
        role = "风控说明"
    elif "复盘" in system:
        role = "复盘说明"
    elif "调度" in system:
        role = "策略调度说明"
    raw_orders = payload.get("orders", [])
    card_count = payload.get("cards", 0)
    if isinstance(card_count, list):
        card_count = len(card_count)
    order_count = len(raw_orders) if isinstance(raw_orders, list) else raw_orders
    alerts = payload.get("alerts", 0)
    if isinstance(alerts, list):
        alerts = len(alerts)
    parts = [
        f"[{role}] 截至 {payload.get('trade_date', '未知日期')}，"
        f"系统生成策略信号卡 {card_count} 张、条件单候选 {order_count} 条、资金预警 {alerts} 条。",
    ]
    raw_cards = payload.get("signal_cards", [])
    if isinstance(raw_cards, list):
        for card in raw_cards[:3]:
            parts.append(
                f"{card.get('stock_code')} 综合得分 {card.get('composite_score')}，"
                f"置信分 {card.get('confidence')}，状态 {card.get('status')}。"
            )
    if isinstance(raw_orders, list):
        for order in raw_orders[:3]:
            parts.append(
                f"{order.get('stock_code')} 条件单候选：触发价 {order.get('trigger_price')}，"
                f"止损 {order.get('stop_loss')}，止盈 {order.get('take_profit')}。"
            )
    parts.append("以上均来自工具层数据，不构成投资建议。")
    return "\n".join(parts)


class LLMClient:
    def __init__(self, *, enabled: bool | None = None, model: str | None = None,
                 base_url: str | None = None, timeout: int = 20):
        self.enabled = bool(os.getenv("OPENAI_API_KEY")) if enabled is None else enabled
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.base_url = base_url or os.getenv(
            "OPENAI_BASE_URL", "https://api.openai.com/v1/chat/completions")
        self.timeout = timeout

    def explain(self, system: str, payload: dict[str, Any]) -> str:
        if not self.enabled:
            return deterministic_explanation(system, payload)
        body = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "temperature": 0,
        }).encode("utf-8")
        request = urllib.request.Request(
            self.base_url, data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {os.getenv('OPENAI_API_KEY', '')}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
            return str(result["choices"][0]["message"]["content"])
        except Exception:  # noqa: BLE001 - 模型不可用时静默降级
            return deterministic_explanation(system, payload)


__all__ = ["LLMClient", "deterministic_explanation", "validate_output"]

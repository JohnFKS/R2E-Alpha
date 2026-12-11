"""新手引导：第一次使用系统该做什么，只给流程与风控规则，不推荐任何个股。"""

from __future__ import annotations

from typing import Any

from ..storage.store import PITStore

CHECKLIST = [
    {"step": 1, "title": "先看懂系统输出", "action": "阅读日报中的证据链、风险标记和置信分，确认自己能解释每一条信号的来源。"},
    {"step": 2, "title": "先做最近30日复盘", "action": "没有历史数据时，直接运行 review 命令回顾最近30个交易日；再按需用 cold-start 生成更长的带成本模拟样本。"},
    {"step": 3, "title": "只用模拟盘", "action": "在至少 30 笔模拟成交之前，禁止实盘录入条件单；每笔都用 settle 上报结果。"},
    {"step": 4, "title": "单笔风险不超过 1%", "action": "模拟阶段按账户权益 1% 承担单笔最大亏损，先练习止损纪律。"},
    {"step": 5, "title": "检查真实样本", "action": "用 newcomer --check 查看真实样本数；未达 30 笔前，系统会把仓位上限减半并降低置信。"},
    {"step": 6, "title": "人工复核后实盘", "action": "满足样本要求且连续模拟盘稳定后，仍需人工复核条件单并手动录入，不自动下单。"},
]


def readiness(store: PITStore) -> dict[str, Any]:
    overview = store.sample_overview()
    real = overview["real_samples"]
    return {
        **overview,
        "stage": ("模拟盘阶段" if real < 30 else "可进入人工复核实盘阶段"),
        "next_action": (
            f"还需 {overview['remaining_real_samples']} 笔真实成交样本；"
            "继续用 settle 上报模拟或真实成交结果。"
            if real < 30 else
            "真实样本已达标，仍需逐条人工复核条件单。"
        ),
    }


def render_guide(state: dict[str, Any]) -> str:
    lines = [
        "# 新手使用流程（不构成投资建议）",
        "",
        f"当前阶段：{state['stage']}",
        f"真实样本：{state['real_samples']} / 30；回测样本：{state['backtest_samples']}",
        f"下一步：{state['next_action']}",
        "",
    ]
    for item in CHECKLIST:
        lines.append(f"{item['step']}. **{item['title']}**：{item['action']}")
    lines.append("")
    lines.append("> 第一笔交易前请先问自己：能否解释为什么买、错了在哪里退出、最多亏多少。")
    lines.append("> A 股没有稳定盈利策略，系统只做投研辅助，不荐股、不承诺收益。")
    return "\n".join(lines)


__all__ = ["CHECKLIST", "readiness", "render_guide"]

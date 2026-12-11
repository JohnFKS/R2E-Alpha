"""四大策略插件：巴菲特价值、景气成长、机构资金验证、多因子复合。"""

from __future__ import annotations

from typing import Any

from .base import StrategyOutput, StrategyPlugin, clamp, number, strategy_weights


def _completeness(row: dict[str, Any], keys: tuple[str, ...]) -> float:
    present = sum(1 for key in keys if row.get(key) is not None)
    return present / len(keys) if keys else 0.0


def _graded(value: float | None, thresholds: tuple[float, float, float]) -> float:
    """越大越好的分段打分：低于 t0=0，t0~t1 线性 0~0.6，t1~t2 线性 0.6~1。"""
    if value is None:
        return 0.0
    low, mid, high = thresholds
    if value <= low:
        return 0.0
    if value <= mid:
        return 0.6 * (value - low) / (mid - low)
    return clamp(0.6 + 0.4 * (value - mid) / (high - mid))


class BuffettValueStrategy(StrategyPlugin):
    strategy_id = "buffett_value"
    name = "巴菲特式价值投资（A股改良）"
    category = ["value"]
    thesis = "以合理价格买入有护城河与稳定自由现金流的企业，用安全边际控制下行"
    execution_mode = "watchlist + paper_trade，实盘需人工深度复核"
    entry_rules = ["商业模式可解释", "经营现金流稳健", "ROE 长期高于行业中枢",
                   "估值处于历史低分位", "财报标准无保留", "行业政策无颠覆性利空"]
    exit_rules = ["护城河消失", "自由现金流持续恶化", "估值严重泡沫", "组合风控触发"]
    data_dependencies = ["年报季报", "现金流量表", "估值历史", "分红", "商誉", "监管公告"]
    known_bias = "熊市可能长期低估不修复；政策或技术路线突变可能摧毁价值；周期股易误判永续盈利"
    risk_constraint = {"max_position_weight": 0.10, "max_drawdown_per_trade": 0.15}

    KEYS = ("roe", "fcf_yield", "pe_pct", "pb_pct", "dividend_yield", "pledge_ratio")

    def score(self, row: dict[str, Any], ctx: dict[str, Any] | None = None) -> StrategyOutput:
        evidence: list[str] = []
        flags: list[str] = []
        for label, key in (("ROE", "roe"), ("FCF收益率", "fcf_yield"),
                           ("PE分位", "pe_pct"), ("PB分位", "pb_pct"), ("股息率", "dividend_yield")):
            value = number(row, key)
            evidence.append(f"证据不足：缺少{label}" if value is None else f"{label}={value:.4g}")

        roe = _graded(number(row, "roe"), (0.05, 0.12, 0.20))
        fcf = _graded(number(row, "fcf_yield"), (0.0, 0.04, 0.10))
        pe_pct, pb_pct = number(row, "pe_pct"), number(row, "pb_pct")
        safety = (clamp(1 - (pe_pct or 1)) + clamp(1 - (pb_pct or 1))) / 2 if pe_pct is not None or pb_pct is not None else 0.0
        dividend = _graded(number(row, "dividend_yield"), (0.0, 0.02, 0.05))
        pledge = number(row, "pledge_ratio")
        governance = 1.0 if pledge is None else clamp(1 - pledge)

        weights = strategy_weights(ctx, self.strategy_id, {
            "roe": 0.30, "fcf": 0.25, "safety": 0.25,
            "dividend": 0.10, "governance": 0.10,
        })
        raw = (weights["roe"] * roe + weights["fcf"] * fcf
               + weights["safety"] * safety + weights["dividend"] * dividend
               + weights["governance"] * governance)
        complete = _completeness(row, self.KEYS)
        if row.get("audit_clean") is False:
            flags.append("财报非标")
        if row.get("is_st"):
            flags.append("ST/退市风险")
        if row.get("policy_shock"):
            flags.append("行业政策颠覆性变化")
        if row.get("liquidity_ok") is False:
            flags.append("流动性不足")
        if flags:
            evidence.append("一票否决项触发，仅观察")
        confidence = raw * complete * (0.2 if flags else 1.0)
        return self.build(raw, confidence, evidence, flags, passed=not flags)


class GrowthMomentumStrategy(StrategyPlugin):
    strategy_id = "growth_momentum"
    name = "景气成长预期差策略"
    category = ["growth", "momentum"]
    thesis = "买入业绩景气上行、预期尚未充分定价且估值未透支的成长公司"
    execution_mode = "watchlist + 人工复核"
    entry_rules = ["营收/扣非利润/订单改善", "一致预期有上调空间", "毛利率或ROE趋势向上",
                   "PEG/PB-ROE 与成长匹配", "机构持仓边际提升", "无强政策利空"]
    exit_rules = ["景气拐点确认", "业绩连续不及预期", "估值显著透支", "风控止损"]
    data_dependencies = ["财报", "一致预期", "行业数据", "公募持仓", "估值"]
    known_bias = "景气可能突然反转；成长股杀估值幅度大；预期容易被舆情操纵"
    risk_constraint = {"max_position_weight": 0.07, "max_drawdown_per_trade": 0.18}

    KEYS = ("revenue_growth", "profit_growth", "gross_margin_trend", "peg",
            "expectation_upgrade", "fund_holding_change")

    def score(self, row: dict[str, Any], ctx: dict[str, Any] | None = None) -> StrategyOutput:
        evidence: list[str] = []
        flags: list[str] = []
        for label, key in (("营收增速", "revenue_growth"), ("扣非增速", "profit_growth"),
                           ("毛利率趋势", "gross_margin_trend"), ("PEG", "peg"),
                           ("预期上调", "expectation_upgrade"), ("基金持仓变化", "fund_holding_change")):
            value = number(row, key)
            evidence.append(f"证据不足：缺少{label}" if value is None else f"{label}={value:.4g}")

        revenue = _graded(number(row, "revenue_growth"), (0.0, 0.15, 0.40))
        profit = _graded(number(row, "profit_growth"), (0.0, 0.20, 0.60))
        margin = _graded(number(row, "gross_margin_trend"), (-0.02, 0.0, 0.03))
        peg = number(row, "peg")
        peg_score = 0.0 if peg is None else clamp(1.0 - peg / 2.0) if peg > 0 else 0.5
        expectation = _graded(number(row, "expectation_upgrade"), (0.0, 0.05, 0.20))
        fund_change = _graded(number(row, "fund_holding_change"), (-0.05, 0.0, 0.15))

        weights = strategy_weights(ctx, self.strategy_id, {
            "revenue": 0.25, "profit": 0.25, "margin": 0.15,
            "peg": 0.15, "expectation": 0.10, "fund_change": 0.10,
        })
        raw = (weights["revenue"] * revenue + weights["profit"] * profit
               + weights["margin"] * margin + weights["peg"] * peg_score
               + weights["expectation"] * expectation
               + weights["fund_change"] * fund_change)
        if number(row, "pe_pct", 0) and number(row, "pe_pct", 0) > 0.95:
            raw *= 0.7
            flags.append("估值极端高位")
        if row.get("is_st") or row.get("goodwill_risk"):
            flags.append("ST 或高商誉风险")
        if row.get("liquidity_ok") is False:
            flags.append("流动性不足")
        confidence = raw * _completeness(row, self.KEYS) * (0.2 if flags else 1.0)
        return self.build(raw, confidence, evidence, flags, passed=not flags)


class InstitutionalFlowStrategy(StrategyPlugin):
    strategy_id = "institutional_flow"
    name = "机构资金交叉验证追踪"
    category = ["institutional_flow"]
    thesis = "多源资金一致性验证；资金只做增强证据与风险预警，不单独开仓"
    execution_mode = "signal_only"
    entry_rules = ["多源一致净增持", "发生在低位或横盘区", "高位放量脉冲降置信",
                   "量价结构健康", "基本面同步验证", "板块共振"]
    exit_rules = ["机构连续净流出", "利好兑现", "高位放量滞涨", "出货特征", "基本面暴雷"]
    data_dependencies = ["公募持仓", "北向资金", "龙虎榜", "大宗交易", "量价", "行业景气"]
    known_bias = "机构也会错；量化拆单伪装资金；龙虎榜滞后；资金信号本身不创造价值"
    blacklist = ["流动性差小盘庄股", "频繁异常异动", "监管重点监控标的", "ST"]
    risk_constraint = {"max_position_weight": 0.0}

    def score(self, row: dict[str, Any], ctx: dict[str, Any] | None = None) -> StrategyOutput:
        evidence: list[str] = []
        weights = strategy_weights(ctx, self.strategy_id, {
            "long_term": 0.25, "north": 0.20, "dragon": 0.15,
            "block": 0.20, "price_volume": 0.20,
        })
        parts = {
            "长线机构持仓变化": (weights["long_term"], number(row, "fund_holding_signal")),
            "北向/龙虎榜机构": (weights["north"], number(row, "north_signal")),
            "龙虎榜机构席位": (weights["dragon"], number(row, "dragon_signal")),
            "大宗交易质量": (weights["block"], number(row, "block_quality")),
            "量价结构健康": (weights["price_volume"], number(row, "price_volume_health")),
        }
        score = 0.0
        for label, (weight, value) in parts.items():
            if value is None:
                evidence.append(f"证据不足：缺少{label}")
                continue
            normalized = value / 100 if abs(value) > 1 else value
            score += weight * clamp(normalized) * 100
            evidence.append(f"{label}={value:.4g}")

        if row.get("high_volume_spike"):
            score *= 0.6
            evidence.append("惩罚：高位放量")
        if row.get("single_day_pulse"):
            score *= 0.6
            evidence.append("惩罚：单日脉冲")
        if row.get("hot_money_dominant"):
            score *= 0.5
            evidence.append("惩罚：游资占比过高")
        if row.get("fundamental_support") is False:
            score *= 0.4
            evidence.append("惩罚：基本面不匹配")
        if row.get("regulatory_flag"):
            score *= 0.2
            evidence.append("惩罚：监管异动")

        label = "资金增强" if score >= 70 else "资金中性" if score >= 50 else "资金警示" if score >= 30 else "资金出货"
        evidence.insert(0, f"资金共识分={score:.1f}（{label}）")
        flags: list[str] = []
        if row.get("distribution_signature"):
            flags.append("疑似出货：风控否决")
        elif label == "资金出货":
            evidence.append("资金共识分过低：仅作风险预警，不构成买入理由")
        return self.build(
            score / 100, score / 100 * (0.5 if flags else 1.0),
            evidence, flags, passed=not flags,
        )


class MultiFactorStrategy(StrategyPlugin):
    strategy_id = "multi_factor"
    name = "基本面多因子复合策略"
    category = ["multi_factor"]
    thesis = "质量、估值、景气、资金、风险五维打分；资金权重低于基本面"
    execution_mode = "候选池自动更新，交易需二次确认"
    entry_rules = ["质量得分达标", "估值具备安全边际", "景气向上", "资金行为不否决",
                   "综合分高于阈值", "相关性检查通过"]
    exit_rules = ["综合分持续下降", "核心因子反向质变", "估值达到止盈目标", "组合风控触发"]
    data_dependencies = ["财务因子", "估值因子", "景气因子", "公募持仓", "量价", "风险因子"]
    known_bias = "因子会在某些市场阶段失效；存在过拟合风险；部分数据滞后"
    risk_constraint = {"max_position_weight": 0.08, "portfolio_max_drawdown": 0.20}

    WEIGHTS = {
        "quality_score": 0.30, "valuation_score": 0.25, "growth_score": 0.25,
        "fund_flow_score": 0.10, "technical_score": 0.10,
    }

    def score(self, row: dict[str, Any], ctx: dict[str, Any] | None = None) -> StrategyOutput:
        evidence: list[str] = []
        total = 0.0
        weights = strategy_weights(ctx, self.strategy_id, self.WEIGHTS)
        for key, weight in weights.items():
            value = number(row, key)
            if value is None:
                evidence.append(f"证据不足：缺少{key}")
                continue
            normalized = value / 100 if value > 1 else value
            total += weight * clamp(normalized)
            evidence.append(f"{key}={value:.4g}")
        flags: list[str] = []
        if row.get("is_st") or row.get("delisting_warning") or row.get("audit_clean") is False:
            flags.append("黑名单：ST/退市/财报非标")
        if row.get("liquidity_ok") is False:
            flags.append("流动性不足")
        confidence = total * _completeness(row, tuple(self.WEIGHTS)) * (0.2 if flags else 1.0)
        if row.get("fund_flow_distribution"):
            confidence *= 0.4
            evidence.append("资金出货，置信大幅下调")
        return self.build(total, confidence, evidence, flags, passed=not flags)


__all__ = [
    "BuffettValueStrategy", "GrowthMomentumStrategy",
    "InstitutionalFlowStrategy", "MultiFactorStrategy",
]

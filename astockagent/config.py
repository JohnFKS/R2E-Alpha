"""全局配置：风控、策略权重、融合权重、运行参数与 LLM 元信息。

配置文件只保存非敏感参数；API Key 始终由环境变量 OPENAI_API_KEY 提供，
不写入文件、不进入 Git、不通过页面回传。
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

from .risk.agent import RiskLimits

DEFAULT_CONFIG_PATH = ".cache/astockagent/config.json"


def _risk_defaults() -> dict[str, float]:
    limits = RiskLimits()
    return {
        "max_position_weight": limits.max_position_weight,
        "buffett_cap": limits.buffett_cap,
        "growth_cap": limits.growth_cap,
        "max_industry_weight": limits.max_industry_weight,
        "drawdown_warn": limits.drawdown_warn,
        "drawdown_halt": limits.drawdown_halt,
        "max_new_orders": limits.max_new_orders,
        "min_samples": limits.min_samples,
        "wilson_min": limits.wilson_min,
        "payoff_min": limits.payoff_min,
        "liquidity_fraction": limits.liquidity_fraction,
        "min_confidence": limits.min_confidence,
    }


def default_config() -> dict[str, Any]:
    """返回一套完整默认值；资金权重始终低于基本面。"""
    return {
        "risk": _risk_defaults(),
        "fusion": {
            "multi_factor": 0.40, "buffett_value": 0.20,
            "growth_momentum": 0.25, "institutional_flow": 0.15,
        },
        "strategies": {
            "buffett_value": {
                "roe": 0.30, "fcf": 0.25, "safety": 0.25,
                "dividend": 0.10, "governance": 0.10,
            },
            "growth_momentum": {
                "revenue": 0.25, "profit": 0.25, "margin": 0.15,
                "peg": 0.15, "expectation": 0.10, "fund_change": 0.10,
            },
            "institutional_flow": {
                "long_term": 0.25, "north": 0.20, "dragon": 0.15,
                "block": 0.20, "price_volume": 0.20,
            },
            "multi_factor": {
                "quality_score": 0.30, "valuation_score": 0.25,
                "growth_score": 0.25, "fund_flow_score": 0.10,
                "technical_score": 0.10,
            },
        },
        "execution": {
            "default_date": "2026-12-10",
            "default_codes": "600519,000001",
            "cash": 1000000.0,
            "fund_period": "2026-Q2",
        },
        "llm": {
            "model": "gpt-4o-mini",
            "base_url": "https://api.openai.com/v1/chat/completions",
        },
    }


PRESETS: dict[str, dict[str, Any]] = {
    "conservative": {
        "risk": {"max_position_weight": 0.15, "buffett_cap": 0.08,
                 "growth_cap": 0.05, "min_samples": 30, "wilson_min": 0.55},
        "fusion": {"multi_factor": 0.45, "buffett_value": 0.30,
                   "growth_momentum": 0.15, "institutional_flow": 0.10},
        "strategies": {"multi_factor": {
            "quality_score": 0.32, "valuation_score": 0.27, "growth_score": 0.26,
            "fund_flow_score": 0.05, "technical_score": 0.10,
        }},
    },
    "balanced": {
        "risk": {"max_position_weight": 0.20, "buffett_cap": 0.10,
                 "growth_cap": 0.07, "min_samples": 30, "wilson_min": 0.50},
        "fusion": {"multi_factor": 0.40, "buffett_value": 0.20,
                   "growth_momentum": 0.25, "institutional_flow": 0.15},
        "strategies": {"multi_factor": {"fund_flow_score": 0.10}},
    },
    "aggressive": {
        "risk": {"max_position_weight": 0.25, "buffett_cap": 0.10,
                 "growth_cap": 0.08, "min_samples": 30, "wilson_min": 0.50},
        "fusion": {"multi_factor": 0.42, "buffett_value": 0.12,
                   "growth_momentum": 0.34, "institutional_flow": 0.12},
        "strategies": {"multi_factor": {
            "quality_score": 0.27, "valuation_score": 0.23, "growth_score": 0.25,
            "fund_flow_score": 0.15, "technical_score": 0.10,
        }},
    },
}

PRESET_LABELS = {
    "conservative": "稳健防守", "balanced": "均衡默认", "aggressive": "成长进取",
}


CONFIG_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "risk", "label": "全局风控（最高否决权）",
        "description": "任一硬规则不满足，信号降级为观察，禁止生成开仓条件单。",
        "fields": [
            {"key": "risk.max_position_weight", "label": "单票最大仓位", "type": "ratio",
             "min": 0.01, "max": 0.50, "step": 0.01},
            {"key": "risk.buffett_cap", "label": "价值策略单票上限", "type": "ratio",
             "min": 0.01, "max": 0.20, "step": 0.01},
            {"key": "risk.growth_cap", "label": "成长策略单票上限", "type": "ratio",
             "min": 0.01, "max": 0.20, "step": 0.01},
            {"key": "risk.max_industry_weight", "label": "单行业最大仓位", "type": "ratio",
             "min": 0.05, "max": 1.0, "step": 0.01},
            {"key": "risk.drawdown_warn", "label": "回撤警戒线", "type": "ratio",
             "min": -0.50, "max": 0.0, "step": 0.01},
            {"key": "risk.drawdown_halt", "label": "回撤熔断线", "type": "ratio",
             "min": -0.50, "max": 0.0, "step": 0.01},
            {"key": "risk.max_new_orders", "label": "单日新增条件单上限", "type": "int",
             "min": 1, "max": 20, "step": 1},
            {"key": "risk.min_samples", "label": "最小信号样本", "type": "int",
             "min": 5, "max": 500, "step": 1},
            {"key": "risk.wilson_min", "label": "胜率 Wilson 下界", "type": "ratio",
             "min": 0.0, "max": 1.0, "step": 0.01},
            {"key": "risk.payoff_min", "label": "最小盈亏比", "type": "number",
             "min": 1.0, "max": 5.0, "step": 0.05},
            {"key": "risk.liquidity_fraction", "label": "委托占成交额上限", "type": "ratio",
             "min": 0.001, "max": 0.05, "step": 0.001},
            {"key": "risk.min_confidence", "label": "最低置信分", "type": "ratio",
             "min": 0.0, "max": 1.0, "step": 0.01},
        ],
    },
    {
        "key": "fusion", "label": "四策略融合权重",
        "description": "资金策略只用于验证，权重不得高于基本面主策略。",
        "fields": [
            {"key": "fusion.multi_factor", "label": "多因子复合", "type": "ratio",
             "min": 0.0, "max": 1.0, "step": 0.01},
            {"key": "fusion.buffett_value", "label": "巴菲特价值", "type": "ratio",
             "min": 0.0, "max": 1.0, "step": 0.01},
            {"key": "fusion.growth_momentum", "label": "景气成长", "type": "ratio",
             "min": 0.0, "max": 1.0, "step": 0.01},
            {"key": "fusion.institutional_flow", "label": "机构资金验证", "type": "ratio",
             "min": 0.0, "max": 1.0, "step": 0.01},
        ],
    },
    {
        "key": "strategies", "label": "策略内部因子权重",
        "description": "每组权重建议合计为 1；系统会实时校验并提示偏差。",
        "groups": [
            ("buffett_value", "巴菲特价值", [
                ("roe", "ROE", 0.30), ("fcf", "自由现金流收益率", 0.25),
                ("safety", "安全边际", 0.25), ("dividend", "股息率", 0.10),
                ("governance", "治理质量", 0.10),
            ]),
            ("growth_momentum", "景气成长", [
                ("revenue", "营收景气", 0.25), ("profit", "扣非增速", 0.25),
                ("margin", "毛利率趋势", 0.15), ("peg", "估值匹配", 0.15),
                ("expectation", "预期上调", 0.10), ("fund_change", "机构增持", 0.10),
            ]),
            ("institutional_flow", "机构资金验证", [
                ("long_term", "长线机构持仓", 0.25), ("north", "北向/龙虎榜机构", 0.20),
                ("dragon", "龙虎榜席位", 0.15), ("block", "大宗交易质量", 0.20),
                ("price_volume", "量价健康度", 0.20),
            ]),
            ("multi_factor", "多因子复合", [
                ("quality_score", "质量", 0.30), ("valuation_score", "估值", 0.25),
                ("growth_score", "景气", 0.25), ("fund_flow_score", "资金行为", 0.10),
                ("technical_score", "技术/风险", 0.10),
            ]),
        ],
    },
    {
        "key": "execution", "label": "每日运行参数",
        "description": "仪表盘首次打开时使用的默认日期、标的池、资金与报告期。",
        "fields": [
            {"key": "execution.default_date", "label": "默认交易日", "type": "text"},
            {"key": "execution.default_codes", "label": "默认标的池", "type": "text"},
            {"key": "execution.cash", "label": "模拟可用资金", "type": "number",
             "min": 0, "max": 1e12, "step": 10000},
            {"key": "execution.fund_period", "label": "公募报告期", "type": "text"},
        ],
    },
    {
        "key": "llm", "label": "Agent 语言模型",
        "description": "API Key 只能由环境变量 OPENAI_API_KEY 提供，页面不保存密钥。",
        "fields": [
            {"key": "llm.model", "label": "模型名称", "type": "text"},
            {"key": "llm.base_url", "label": "接口地址（完整 chat/completions）", "type": "text"},
            {"key": "llm.api_key_configured", "label": "API Key 状态", "type": "status"},
        ],
    },
]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key not in result:
            continue
        if isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def config_path(path: str | Path | None = None) -> Path:
    return Path(path or DEFAULT_CONFIG_PATH)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """加载配置并与默认值合并；文件不存在或损坏时安全回退到默认配置。"""
    target = config_path(path)
    if not target.exists():
        return default_config()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_config()
    if not isinstance(raw, dict):
        return default_config()
    return _deep_merge(default_config(), raw)


def save_config(config: dict[str, Any], path: str | Path | None = None) -> Path:
    target = config_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def get_value(config: dict[str, Any], dotted_key: str) -> Any:
    node: Any = config
    for part in dotted_key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def set_value(config: dict[str, Any], dotted_key: str, value: Any) -> None:
    parts = dotted_key.split(".")
    node = config
    for part in parts[:-1]:
        node = node[part]
    node[parts[-1]] = value


def apply_preset(name: str, base: dict[str, Any] | None = None) -> dict[str, Any]:
    if name not in PRESETS:
        raise ValueError(f"未知配置模板 {name!r}；可选：{', '.join(PRESETS)}")
    config = copy.deepcopy(base or default_config())
    return _deep_merge(config, PRESETS[name])


def llm_key_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY"))


def config_to_risk_limits(config: dict[str, Any]) -> RiskLimits:
    return RiskLimits(**{
        key: float(value) if key not in ("max_new_orders", "min_samples") else int(value)
        for key, value in config["risk"].items()
    })


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    """规则校验：错误阻止保存，警告仅提示；始终返回规范化后的副本。"""
    normalized = _deep_merge(default_config(), config)
    issues: list[dict[str, str]] = []

    def error(path: str, message: str) -> None:
        issues.append({"level": "error", "path": path, "message": message})

    def warn(path: str, message: str) -> None:
        issues.append({"level": "warning", "path": path, "message": message})

    for group in CONFIG_SCHEMA:
        for field in group.get("fields", []):
            key, kind = field["key"], field["type"]
            value = get_value(normalized, key)
            if kind == "status":
                continue
            if kind in ("ratio", "number", "int"):
                number = _numeric(value)
                if number is None:
                    error(key, "必须是数值")
                    continue
                if field.get("min") is not None and number < field["min"]:
                    error(key, f"不能小于 {field['min']}")
                if field.get("max") is not None and number > field["max"]:
                    error(key, f"不能大于 {field['max']}")
                if kind == "ratio":
                    get_value(normalized, ".".join(key.split(".")[:-1]))[
                        key.split(".")[-1]] = number
                elif kind == "int":
                    get_value(normalized, ".".join(key.split(".")[:-1]))[
                        key.split(".")[-1]] = int(number)
                else:
                    get_value(normalized, ".".join(key.split(".")[:-1]))[
                        key.split(".")[-1]] = number
            elif kind == "text" and not str(value or "").strip():
                error(key, "不能为空")

    fusion = normalized["fusion"]
    fusion_sum = sum(float(v or 0) for v in fusion.values())
    if abs(fusion_sum - 1.0) > 0.01:
        warn("fusion", f"融合权重合计为 {fusion_sum:.2f}，建议为 1.00（系统会按比例归一化）")
    if float(fusion.get("institutional_flow", 0)) > 0.25:
        error("fusion.institutional_flow", "资金验证权重不得高于 0.25，资金只能做辅证")
    if float(fusion.get("institutional_flow", 0)) >= float(fusion.get("multi_factor", 0)):
        error("fusion.institutional_flow", "资金验证权重不得高于多因子主策略")

    for name, _label, fields in CONFIG_SCHEMA[2]["groups"]:
        weights = normalized["strategies"][name]
        total = sum(float(weights.get(key, 0) or 0) for key, _label_, _default in fields)
        if abs(total - 1.0) > 0.01:
            warn(f"strategies.{name}", f"因子权重合计为 {total:.2f}，建议为 1.00")
    multi = normalized["strategies"]["multi_factor"]
    fund = float(multi.get("fund_flow_score", 0))
    if fund > 0.20:
        error("strategies.multi_factor.fund_flow_score", "资金因子权重不得高于 0.20，基本面必须占主导")
    fundamentals = min(float(multi[k]) for k in ("quality_score", "valuation_score", "growth_score"))
    if fund >= fundamentals:
        warn("strategies.multi_factor.fund_flow_score", "资金因子不应高于任一基本面因子")

    risk = normalized["risk"]
    if float(risk["drawdown_halt"]) >= float(risk["drawdown_warn"]):
        error("risk.drawdown_halt", "熔断线必须严格低于警戒线")
    if float(risk["max_position_weight"]) < max(
            float(risk["buffett_cap"]), float(risk["growth_cap"])):
        warn("risk.max_position_weight", "总仓位上限低于策略上限时，策略上限不会生效")
    if int(risk["min_samples"]) < 10:
        warn("risk.min_samples", "少于 10 个样本的胜率统计极不稳定")
    if float(risk["payoff_min"]) < 1.0:
        warn("risk.payoff_min", "盈亏比低于 1 时长期期望为负")

    execution = normalized["execution"]
    if not re.fullmatch(r"\d{4}-Q[1-4]", str(execution["fund_period"])):
        error("execution.fund_period", "格式应为 YYYY-Q1~Q4")
    if not any(part.strip() for part in str(execution["default_codes"]).split(",")):
        error("execution.default_codes", "至少填写一个股票代码")

    url = str(normalized["llm"]["base_url"])
    if not url.startswith("https://") and not url.startswith("http://"):
        error("llm.base_url", "必须是 http(s) 地址")
    elif "/chat/completions" not in url:
        warn("llm.base_url", "接口地址通常应以 /chat/completions 结尾")

    return {
        "ok": not any(issue["level"] == "error" for issue in issues),
        "issues": issues,
        "normalized": normalized,
    }


__all__ = [
    "CONFIG_SCHEMA", "PRESETS", "PRESET_LABELS", "apply_preset",
    "config_path", "config_to_risk_limits", "default_config",
    "get_value", "llm_key_configured", "load_config", "save_config",
    "set_value", "validate_config",
]

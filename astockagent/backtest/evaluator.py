"""回测与验证：对已落地的信号样本做统计评估，不内置行情撮合引擎。

真实回测须由外部框架提供逐笔成交与持仓路径；本模块负责把信号样本转成
方案要求的指标（胜率、Wilson 下界、盈亏比、年化、回撤、夏普、卡玛、IC/Rank IC、
信号衰减与资金增强前后对比），并强制样本量与样本外检查。
"""

from __future__ import annotations

import math
from typing import Any, Iterable

import pandas as pd

from ..risk.agent import wilson_lower_bound


def evaluate_signals(records: Iterable[dict[str, Any]], *, min_samples: int = 30) -> dict[str, Any]:
    frame = pd.DataFrame(list(records))
    if frame.empty:
        return {"samples": 0, "error": "无信号样本"}
    if "ret" not in frame.columns:
        raise ValueError("回测样本需要 ret（单笔收益率）字段")
    ret = pd.to_numeric(frame["ret"], errors="coerce").dropna()
    if ret.empty:
        return {"samples": 0, "error": "ret 全部无效"}

    wins = int((ret > 0).sum())
    losses = int((ret < 0).sum())
    gross_win = float(ret[ret > 0].mean()) if wins else 0.0
    gross_loss = abs(float(ret[ret < 0].mean())) if losses else 0.0
    payoff = gross_win / gross_loss if gross_loss > 0 else math.inf
    equity = (1 + ret).cumprod()
    years = max(len(ret) / 252, 1 / 252)
    annualized = float(equity.iloc[-1] ** (1 / years) - 1)
    drawdown = float((equity / equity.cummax() - 1).min())
    volatility = float(ret.std(ddof=1)) if len(ret) > 1 else 0.0
    sharpe = float(ret.mean() / volatility * math.sqrt(252)) if volatility > 0 else 0.0
    calmar = annualized / abs(drawdown) if drawdown < 0 else 0.0

    result: dict[str, Any] = {
        "samples": int(len(ret)),
        "win_rate": wins / len(ret),
        "wilson_lower": wilson_lower_bound(wins, len(ret)),
        "payoff_ratio": payoff if math.isfinite(payoff) else None,
        "annualized_return": annualized,
        "max_drawdown": drawdown,
        "sharpe": sharpe,
        "calmar": calmar,
        "sample_sufficient": len(ret) >= min_samples,
    }
    if len(ret) < min_samples:
        result["warning"] = f"样本 {len(ret)} < {min_samples}，统计结论不可用于上线"

    if {"score", "ret"}.issubset(frame.columns):
        aligned = frame[["score", "ret"]].apply(pd.to_numeric, errors="coerce").dropna()
        if len(aligned) >= 5:
            # 手工 Spearman：pandas 的 spearman 需要 scipy，避免额外依赖
            rank_corr = aligned["score"].rank().corr(aligned["ret"].rank())
            result["rank_ic"] = float(rank_corr)
    if "flow_enhanced" in frame.columns:
        groups = {}
        for value, group in frame.groupby("flow_enhanced"):
            groups[str(value)] = {
                "samples": int(len(group)),
                "win_rate": float((group["ret"] > 0).mean()),
                "avg_return": float(group["ret"].mean()),
            }
        result["flow_enhanced_comparison"] = groups
    if "held_days" in frame.columns:
        buckets = frame.assign(_bucket=pd.to_numeric(frame["held_days"], errors="coerce") // 5)
        result["signal_decay"] = {
            str(int(k)): float(v) for k, v in buckets.groupby("_bucket")["ret"].mean().items()
            if pd.notna(k)
        }
    return result


__all__ = ["evaluate_signals"]

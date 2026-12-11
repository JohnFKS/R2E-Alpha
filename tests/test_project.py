"""完整项目离线测试：外接源 PIT、存储、策略、风控、条件单与编排闭环。"""

from __future__ import annotations

import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock

import pandas as pd
import pytest

from astockagent.__main__ import main
from astockagent.account import AccountLedger, record_fill
from astockagent.config import (
    apply_preset, default_config, load_config, save_config, validate_config,
)
from astockagent.datasource.fund_holding import (
    FundHoldingSource,
    aggregate_announce_date,
    period_from_date,
    period_from_title,
    report_period_end,
)
from astockagent.orchestrator import DailyRunner, render_bundle
from astockagent.risk import RiskAgent, RiskLimits, wilson_lower_bound
from astockagent.signals import generate_order
from astockagent.storage import PITStore
from astockagent.strategies import fuse, run_plugins


def test_period_and_announce_date_helpers():
    assert period_from_title("华夏成长2026年第3季度报告") == "2026-Q3"
    assert period_from_title("华夏成长2026年中期报告") == "2026-Q2"
    assert period_from_title("华夏成长2025年年度报告") == "2025-Q4"
    assert period_from_title("分红公告") is None
    assert report_period_end("2026-Q3") == "2026-09-30"
    assert period_from_date("20261231") == "2026-Q4"
    assert aggregate_announce_date("2026-Q2") == "2026-08-31"
    assert aggregate_announce_date("2025-Q4") == "2026-03-31"


def test_fund_holding_source_uses_real_announce_date():
    fake_ak = MagicMock()
    fake_ak.fund_announcement_report_em.return_value = pd.DataFrame({
        "公告标题": ["某基金2026年第2季度报告", "某基金2026年中期报告"],
        "公告日期": ["2026-07-21", "2026-08-28"],
    })
    fake_ak.stock_report_fund_hold_detail.return_value = pd.DataFrame({
        "股票代码": ["600519"], "股票简称": ["贵州茅台"],
        "持股数": [1000.0], "持股市值": [1500000.0],
        "占总股本比例": [0.1], "占流通股本比例": [0.12],
    })
    src = FundHoldingSource(ak=fake_ak)
    frame = src.fund_detail("000001", "2026-Q2")
    assert frame.announce_date.iloc[0] == "2026-08-28"
    assert frame.announce_date_source.iloc[0] == "fund_periodic_report"
    assert frame.fund_code.iloc[0] == "000001"


def test_fund_holding_aggregate_annotates_conservative_date():
    fake_ak = MagicMock()
    fake_ak.stock_report_fund_hold.return_value = pd.DataFrame({
        "股票代码": ["600519"], "股票简称": ["贵州茅台"],
        "持有基金家数": [1697], "持股总数": [45030370],
        "持股市值": [5.3e10], "持股变化": ["减仓"],
        "持股变动数值": [-20784953], "持股变动比例": [-31.58],
    })
    src = FundHoldingSource(ak=fake_ak)
    frame = src.aggregate("2026-Q2")
    assert frame.announce_date.iloc[0] == "2026-08-31"
    assert frame.announce_date_source.iloc[0] == "statutory_deadline_conservative"
    assert frame.stock_code.iloc[0] == "600519"


def test_pit_store_rejects_report_period_as_announce_date(tmp_path):
    store = PITStore(tmp_path / "pit.duckdb")
    frame = pd.DataFrame({
        "report_period": ["2026-Q2"], "fund_code": ["__AGG__"], "stock_code": ["600519"],
        "announce_date": ["2026-06-30"], "announce_date_source": ["statutory_deadline_conservative"],
        "source": ["test"],
    })
    with pytest.raises(ValueError, match="报告期充当公告日"):
        store.save_fund_holding(frame)
    frame.loc[0, "announce_date"] = "2026-08-31"
    assert store.save_fund_holding(frame) == 1
    assert store.fund_holding_as_of("2026-07-01").empty
    assert len(store.fund_holding_as_of("2026-09-01")) == 1
    store.close()


def test_strategy_outputs_are_unified_and_flow_never_trades():
    row = {
        "stock_code": "600519", "roe": 0.18, "fcf_yield": 0.08, "pe_pct": 0.2,
        "pb_pct": 0.3, "dividend_yield": 0.03, "pledge_ratio": 0.01,
        "revenue_growth": 0.35, "profit_growth": 0.4, "gross_margin_trend": 0.02,
        "peg": 0.8, "expectation_upgrade": 0.1, "fund_holding_change": 0.12,
        "quality_score": 0.85, "valuation_score": 0.8, "growth_score": 0.82,
        "fund_flow_score": 0.75, "technical_score": 0.8,
        "fund_holding_signal": 0.8, "north_signal": 0.7, "dragon_signal": 0.6,
        "block_quality": 0.7, "price_volume_health": 0.8,
    }
    outputs = run_plugins(row)
    assert {o.strategy_id for o in outputs} == {
        "buffett_value", "growth_momentum", "institutional_flow", "multi_factor"
    }
    flow = next(o for o in outputs if o.strategy_id == "institutional_flow")
    assert flow.execution_mode == "signal_only"
    assert 0 <= flow.raw_score <= 1 and 0 <= flow.confidence <= 1
    fused = fuse(outputs)
    assert fused["confidence"] > 0.5
    assert fused["risk_flags"] == []


def test_flow_penalties_and_distribution_veto():
    base = {"fund_holding_signal": 0.8, "north_signal": 0.8, "dragon_signal": 0.8,
            "block_quality": 0.8, "price_volume_health": 0.8}
    outputs = run_plugins(base)
    clean = next(o for o in outputs if o.strategy_id == "institutional_flow")
    penalized_row = {**base, "high_volume_spike": True, "single_day_pulse": True}
    penalized = next(o for o in run_plugins(penalized_row)
                     if o.strategy_id == "institutional_flow")
    assert penalized.raw_score < clean.raw_score
    distribution = next(o for o in run_plugins({**base, "distribution_signature": True})
                        if o.strategy_id == "institutional_flow")
    assert distribution.risk_flags and distribution.precondition_passed is False
    assert any("出货" in f for f in distribution.risk_flags)


def test_risk_agent_vetoes_hard_rules():
    agent = RiskAgent()
    account = {"total_equity": 1000000, "cash": 500000, "drawdown": -0.02,
               "positions": {}, "industry_weights": {}}
    signal = {"stock_code": "600519", "strategy_id": "multi_factor", "confidence": 0.8,
              "signal_samples": 30, "signal_wins": 21, "payoff_ratio": 1.6,
              "target_weight": 0.05, "avg_daily_amount": 1e8, "industry": "食品饮料"}
    assert agent.check(signal, account).passed
    assert not agent.check({**signal, "risk_flags": ["ST"]}, account).passed
    assert not agent.check({**signal, "signal_samples": 10}, account).passed
    assert not agent.check(signal, {**account, "drawdown": -0.13}).passed
    assert wilson_lower_bound(0, 0) == 0.0


def test_ledger_fill_and_snapshot():
    ledger = AccountLedger(cash=200000.0)
    ledger.report_fill("600519", "buy", 100, 1500.0, "2026-12-10", "食品饮料")
    snapshot = ledger.snapshot({"600519": 1600.0})
    assert snapshot["market_value"] == 160000.0
    assert snapshot["total_equity"] == 210000.0  # 50000 现金 + 160000 市值
    assert ledger.cash == 50000.0
    ledger.report_fill("600519", "sell", 100, 1600.0, "2026-12-11")
    assert ledger.cash == 210000.0
    with pytest.raises(ValueError):
        ledger.report_fill("600519", "sell", 100, 1600.0, "2026-12-12")


def test_daily_runner_end_to_end_and_report():
    good = {
        "stock_code": "600519", "name": "贵州茅台", "price": 100.0, "industry": "食品饮料",
        "avg_daily_amount": 5e9, "signal_samples": 30, "signal_wins": 21, "payoff_ratio": 1.6,
        "target_weight": 0.05, "roe": 0.18, "fcf_yield": 0.08, "pe_pct": 0.2,
        "pb_pct": 0.3, "dividend_yield": 0.03, "pledge_ratio": 0.01,
        "revenue_growth": 0.35, "profit_growth": 0.4, "gross_margin_trend": 0.02,
        "peg": 0.8, "expectation_upgrade": 0.1, "fund_holding_change": 0.12,
        "quality_score": 0.85, "valuation_score": 0.8, "growth_score": 0.82,
        "fund_flow_score": 0.75, "technical_score": 0.8,
        "fund_holding_signal": 0.8, "north_signal": 0.7, "dragon_signal": 0.6,
        "block_quality": 0.7, "price_volume_health": 0.8,
    }
    bad = {**good, "stock_code": "000001", "name": "样本", "is_st": True, "price": 10.0}
    ledger = AccountLedger(cash=500000.0)
    bundle = DailyRunner().run([good, bad], "2026-12-10", ledger,
                               ctx={"next_trade_date": "2026-12-11"})
    assert len(bundle.signal_cards) == 2
    assert len(bundle.orders) == 1
    assert bundle.orders[0].stock_code == "600519"
    assert bundle.orders[0].valid_date == "2026-12-11"
    assert any(item["stock_code"] == "000001" for item in bundle.watchlist)
    text = render_bundle(bundle)
    for title in ("策略信号卡", "观察池", "条件单", "资金风险预警"):
        assert title in text


def test_strategy_output_has_full_unified_metadata():
    outputs = run_plugins({"stock_code": "600519"})
    data = outputs[0].to_dict()
    for key in ("precondition", "filter_blacklist", "data_dependencies",
                "known_bias_and_limit", "risk_constraint", "execution_mode"):
        assert key in data
    flow = next(o for o in outputs if o.strategy_id == "institutional_flow")
    assert flow.to_dict()["risk_constraint"]["max_position_weight"] == 0.0


def test_backtest_evaluator_metrics():
    from astockagent.backtest import evaluate_signals
    records = [
        {"score": 0.8, "ret": 0.03, "flow_enhanced": True, "held_days": 6}
        if i % 2 == 0 else
        {"score": 0.3, "ret": -0.01, "flow_enhanced": False, "held_days": 12}
        for i in range(40)
    ]
    result = evaluate_signals(records)
    assert result["samples"] == 40
    assert result["win_rate"] == 0.5
    assert result["sample_sufficient"] is True
    assert result["rank_ic"] > 0
    assert "flow_enhanced_comparison" in result and "signal_decay" in result
    assert evaluate_signals([])["samples"] == 0


def test_llm_prompt_forbids_fabrication():
    from astockagent.prompts import LLM_FORBIDDEN, LLM_SYSTEM_PROMPT, build_prompt
    assert "禁止自行编造" in LLM_SYSTEM_PROMPT
    assert any("编造" in item for item in LLM_FORBIDDEN)
    assert "自定义规则" in build_prompt("自定义规则")


def test_research_collector_keeps_missing_evidence_empty():
    from astockagent.orchestrator import ResearchCollector
    source = MagicMock()
    source.full_valuation.return_value = {}
    source.financial_statements.return_value = []
    source.announcements.return_value = []
    source.dividends.return_value = []
    source.skill.equity_pledge.return_value = pd.DataFrame()
    source.consensus_forecast.return_value = pd.DataFrame()
    source.fund_flow_120d.return_value = []
    source.dragon_tiger.return_value = {}
    source.block_trades.return_value = []
    source.daily_bars.return_value = pd.DataFrame()
    source.realtime_quote.return_value = {
        "600519": {"name": "贵州茅台", "price": 100.0, "amount_wan": 50000.0,
                   "is_stale": False}
    }
    source.digits.return_value = "600519"
    source.valuation_history.return_value = pd.DataFrame({
        "date": ["2026-12-09"], "peTTM": [20.0],
    })
    source.valuation_percentiles.return_value = pd.DataFrame({
        "peTTM_pct": [0.2], "pbMRQ_pct": [0.3], "isST": ["0"],
    })
    source.fund_holding.return_value = pd.DataFrame({
        "stock_code": ["600519"], "change_pct": [-10.0],
    })
    row = ResearchCollector(source).build_row(
        "600519", as_of="2026-12-10", fund_period="2026-Q2")
    assert row["price"] == 100.0
    assert row["pe_pct"] == 0.2
    assert row["valuation_score"] == 0.8
    assert row["fund_holding_signal"] == 0.45
    for key in ("roe", "fcf_yield", "revenue_growth", "north_signal"):
        assert row[key] is None
    assert row["signal_samples"] == 0


def test_financial_announce_date_mapping():
    from astockagent.datasource import annotate_statements, build_announce_map, filter_as_of
    announcements = [
        {"title": "贵州茅台2026年第三季度报告", "date": "2026-10-30"},
        {"title": "贵州茅台2026年半年度报告", "date": "2026-08-14"},
        {"title": "贵州茅台2026年半年度报告摘要", "date": "2026-08-14"},
    ]
    mapping = build_announce_map(announcements)
    assert mapping["2026-09-30"] == "2026-10-30"
    rows = annotate_statements([
        {"报告期": "2026-09-30", "净利润": 100},
        {"报告期": "2026-06-30", "净利润": 80},
    ], mapping)
    assert rows[0]["announce_date_source"] == "cninfo_periodic_report"
    assert filter_as_of(rows, "2026-09-01") == [rows[1]]


def test_store_consensus_history_and_signal_stats(tmp_path):
    store = PITStore(tmp_path / "extra.duckdb")
    store.save_consensus("2026-12-09", "600519", analyst_count=10, eps_mean=60.0, eps_next=65.0)
    store.save_consensus("2026-12-10", "600519", analyst_count=12, eps_mean=66.0, eps_next=70.0)
    history = store.consensus_as_of("600519", "2026-12-10")
    assert len(history) == 2
    assert store.signal_statistics("600519")["samples"] == 0
    for i in range(10):
        store.save_signal_outcome(f"2026-12-{i+1:02d}", "600519", "multi_factor",
                                  100.0, 103.0 if i < 6 else 98.0, 5)
    stats = store.signal_statistics("600519", "multi_factor")
    assert stats["samples"] == 10 and stats["wins"] == 6
    assert stats["payoff_ratio"] > 0
    store.close()


def test_collector_fills_financial_and_flow_factors():
    from astockagent.orchestrator import ResearchCollector
    source = MagicMock()
    source.digits.side_effect = lambda c: c
    source.realtime_quote.return_value = {
        "600519": {"name": "贵州茅台", "price": 1500.0, "amount_wan": 500000.0,
                   "is_stale": False}
    }
    source.announcements.return_value = [
        {"title": "贵州茅台2026年第三季度报告", "date": "2026-10-30"},
        {"title": "贵州茅台2026年半年度报告", "date": "2026-08-14"},
    ]
    source.financial_statements.side_effect = lambda code, kind, num: (
        [{"报告期": "2026-09-30", "营业总收入_同比": 0.15,
          "归属于母公司所有者的净利润_同比": 0.20, "营业收入": 1000.0,
          "营业成本": 500.0, "经营活动产生的现金流量净额": 200.0,
          "购建固定资产、无形资产和其他长期资产所支付的现金": 20.0},
         {"报告期": "2026-06-30", "营业总收入_同比": 0.10,
          "归属于母公司所有者的净利润_同比": 0.12, "营业收入": 800.0,
          "营业成本": 400.0}]
        if kind == "lrb" else
        [{"报告期": "2026-09-30", "经营活动产生的现金流量净额": 200.0,
          "购建固定资产、无形资产和其他长期资产所支付的现金": 20.0}]
    )
    source.full_valuation.return_value = {
        "mcap_yi": 10000.0, "pe_ttm": 25.0, "pb": 5.0, "peg": 1.2,
    }
    source.dividends.return_value = [{"date": "2026-06-26", "bonus_rmb": 300.0}]
    source.skill.equity_pledge.return_value = pd.DataFrame({
        "code": ["600519"], "date": ["2026-12-04"], "pledge_ratio_pct": [2.0],
    })
    source.consensus_forecast.return_value = pd.DataFrame({
        "年度": [2026, 2027], "预测机构数": [30, 28], "均值": [60.0, 66.0],
        "最大值": [70.0, 75.0], "行业平均数": [5.0, 5.5],
    })
    source.valuation_history.return_value = pd.DataFrame()
    source.valuation_percentiles.return_value = pd.DataFrame({
        "peTTM_pct": [0.2], "pbMRQ_pct": [0.3], "isST": ["0"],
    })
    source.fund_holding.return_value = pd.DataFrame({
        "stock_code": ["600519"], "change_pct": [10.0],
    })
    source.fund_holding_detail.return_value = pd.DataFrame()
    source.fund_flow_120d.return_value = [
        {"main_net": 1e6 if i % 2 == 0 else -1e6} for i in range(120)
    ]
    source.dragon_tiger.return_value = {"institution": {
        "buy_amt": 100.0, "sell_amt": 50.0, "net_amt": 50.0,
    }}
    source.block_trades.return_value = [{"premium_pct": -2.0}]
    bars = pd.DataFrame({
        "close": [100 + i for i in range(80)],
        "volume": [1000 + i for i in range(80)],
    })
    source.daily_bars.return_value = bars

    row = ResearchCollector(source).build_row(
        "600519", as_of="2026-12-10", fund_period="2026-Q2")
    assert abs(row["roe"] - 0.2) < 1e-6                 # PB/PE = 5/25
    assert row["fcf_yield"] > 0                          # (200-20)*4/3 / 1e12
    assert row["revenue_growth"] == 0.15
    assert row["profit_growth"] == 0.20
    assert row["gross_margin_trend"] == 0.0
    assert row["peg"] == 1.2
    assert row["pledge_ratio"] == 0.02
    assert row["dividend_yield"] > 0
    assert row["fund_flow_score"] == 0.5
    assert row["dragon_signal"] is not None
    assert row["block_quality"] is not None
    assert row["price_volume_health"] is not None
    assert row["quality_score"] > 0 and row["growth_score"] > 0


def test_agent_orchestrator_and_evidence_whitelist():
    from astockagent.agents import (
        AgentOrchestrator, LLMClient, validate_citations,
    )
    from astockagent.orchestrator.daily import DailyBundle
    from astockagent.signals import ConditionalOrder

    bundle = DailyBundle(trade_date="2026-12-10")
    bundle.signal_cards.append({
        "stock_code": "600519", "strategy_id": "multi_factor",
        "composite_score": 0.7, "confidence": 0.7, "status": "待交易评估",
        "strategy_scores": {"multi_factor": 0.7, "buffett_value": 0.8},
        "evidence": ["ROE=0.2"], "risk_reasons": [], "risk_flags": [],
    })
    bundle.orders.append(ConditionalOrder(
        stock_code="600519", direction="buy", trigger_price=100.0,
        limit_price=100.2, quantity=100, stop_loss=90.0, take_profit=120.0,
        valid_date="2026-12-11", strategy_source="多因子", confidence=0.7,
        evidence=[], risk_note="通过",
    ))
    bundle.risk_log.append({"stock_code": "600519", "passed": True, "reasons": []})
    state = AgentOrchestrator(llm=LLMClient(enabled=False)).run(bundle)
    for name in ("strategy_dispatcher", "investment_director", "risk_officer",
                 "review_evolution", "verifier"):
        assert name in state.outputs
        assert set(("conclusion", "evidence", "risk", "confidence")).issubset(
            state.outputs[name].keys())
    assert state.outputs["verifier"]["passed"] is True
    cleaned, removed = validate_citations("结论 [EV:600519:composite] [EV:BAD]",
                                           state.evidence_ids)
    assert "[EV:600519:composite]" in cleaned
    assert removed == ["[EV:BAD]"]


def test_paper_order_skips_statistics_but_keeps_hard_risk():
    account = {"total_equity": 1000000, "cash": 500000, "drawdown": -0.02,
               "positions": {}, "industry_weights": {}}
    signal = {
        "stock_code": "600519", "strategy_id": "multi_factor", "confidence": 0.3,
        "signal_samples": 0, "signal_wins": 0, "payoff_ratio": 0.0,
        "price": 100.0, "target_weight": 0.05, "avg_daily_amount": 1e8,
        "industry": "食品饮料", "research_passed": False,
        "signal_stats_passed": False, "risk_flags": [], "evidence": ["test"],
    }
    live = RiskAgent().check(signal, account)
    paper = RiskAgent().check(signal, account, statistical_gates=False)
    assert not live.passed and paper.passed
    assert generate_order(signal, account, live) is None
    order = generate_order(signal, account, paper, {"next_trade_date": "2026-12-11"},
                           paper=True)
    assert order is not None and order.status == "paper_candidate"
    assert "禁止直接实盘录入" in order.risk_note
    veto = {**signal, "is_st": True}
    assert not RiskAgent().check(veto, account, statistical_gates=False).passed


def test_html_report_contains_chart_and_sections():
    from astockagent.orchestrator.daily import DailyBundle
    from astockagent.web import render_html
    bundle = DailyBundle(trade_date="2026-12-10")
    bundle.signal_cards.append({
        "stock_code": "600519", "strategy_id": "multi_factor",
        "composite_score": 0.7, "confidence": 0.7, "status": "仅观察",
        "strategy_scores": {"multi_factor": 0.7}, "evidence": [],
        "risk_reasons": ["样本不足"], "risk_flags": [],
    })
    text = render_html(bundle)
    for token in ("策略信号卡", "条件单候选", "观察池", "资金预警", "data:image/png;base64"):
        assert token in text


def test_cold_start_generates_pit_samples(tmp_path):
    from astockagent.backtest import ColdStartEngine
    source = MagicMock()
    source.digits.return_value = "600519"
    dates = pd.date_range("2020-01-01", periods=120).strftime("%Y-%m-%d").tolist()
    bars = pd.DataFrame({
        "date": dates,
        "open": [100 + i * 0.2 for i in range(120)],
        "high": [100.01 + i * 0.2 for i in range(120)],
        "low": [99 + i * 0.2 for i in range(120)],
        "close": [100 + i * 0.2 for i in range(120)],
        "volume": [1000 + i * 100 for i in range(120)],
    })
    source.daily_bars.return_value = bars
    store = PITStore(tmp_path / "cold.duckdb")
    outcomes = ColdStartEngine(source, store).generate("600519", "multi_factor",
                                                        start="2020-01-01", end="2020-04-30")
    assert outcomes
    assert all(o["source"] == "backtest" and o["is_paper"] for o in outcomes)
    assert all(o["trade_date"] > dates[59] for o in outcomes)  # 信号在入场之前
    stats = store.signal_statistics("600519")
    assert stats["backtest_samples"] == len(outcomes)
    assert stats["real_samples"] == 0 and stats["confidence_cap"] == 0.70
    assert ColdStartEngine(source, store).generate(
        "600519", "institutional_flow") == []
    store.close()


def test_newcomer_readiness_and_html_charts():
    from astockagent.guides import readiness, render_guide
    from astockagent.orchestrator.daily import DailyBundle
    from astockagent.web import render_html
    store = MagicMock()
    store.sample_overview.return_value = {
        "real_samples": 5, "backtest_samples": 40, "ready_for_live": False,
        "remaining_real_samples": 25,
    }
    state = readiness(store)
    assert state["stage"] == "模拟盘阶段" and "25" in state["next_action"]
    assert "新手" in render_guide(state)
    bundle = DailyBundle(trade_date="2026-12-11")
    html_text = render_html(bundle, sample_stats={
        "real_samples": 5, "backtest_samples": 40,
        "returns": [0.01, -0.005, 0.02],
    })
    assert html_text.count("data:image/png;base64") == 1  # 样本进度图


def test_review_last_30d_uses_only_recent_window():
    from astockagent.backtest import review_last_30d
    source = MagicMock()
    source.digits.return_value = "300750"
    dates = pd.date_range("2025-08-01", periods=120).strftime("%Y-%m-%d").tolist()
    bars = pd.DataFrame({
        "date": dates,
        "open": [100 + i * 0.2 for i in range(120)],
        "high": [100.01 + i * 0.2 for i in range(120)],
        "low": [99 + i * 0.2 for i in range(120)],
        "close": [100 + i * 0.2 for i in range(120)],
        "volume": [1000 + i * 100 for i in range(120)],
    })
    source.daily_bars.return_value = bars
    report = review_last_30d(source, "300750", as_of=dates[-1])
    assert report.window_days <= 30
    assert report.trades == len(report.trades_detail)
    assert all(t["source"] == "review_30d" and t["is_paper"] for t in report.trades_detail)
    assert all(t["signal_date"] < t["entry_date"] <= t["exit_date"] <= dates[-1]
               for t in report.trades_detail)
    assert 0 <= report.win_rate <= 1
    assert report.cumulative_ret > -1


def test_review_html_contains_summary_and_chart():
    from astockagent.backtest import Review30DReport
    from astockagent.web import render_review_html
    reports = [Review30DReport(
        stock_code="300750", strategy="multi_factor", as_of="2026-12-11",
        window_days=30, evaluated_signals=1, trades=1, wins=1, win_rate=1.0,
        payoff_ratio=2.0, avg_ret=0.02, cumulative_ret=0.02,
        trades_detail=[{
            "signal_date": "2026-12-01", "entry_date": "2026-12-02",
            "exit_date": "2026-12-05", "entry_price": 100.0,
            "exit_price": 102.0, "ret": 0.02, "held_days": 3,
            "source": "review_30d", "is_paper": True,
        }],
    )]
    text = render_review_html(reports)
    for token in ("汇总", "逐笔明细", "data:image/png;base64", "300750"):
        assert token in text


def test_record_fill_updates_ledger_and_order_status(tmp_path):
    store = PITStore(tmp_path / "orders.duckdb")
    store.save_order("2026-12-10", {
        "stock_code": "600519", "direction": "buy", "trigger_price": 100.0,
        "limit_price": 100.2, "quantity": 100, "stop_loss": 90.0,
        "take_profit": 120.0, "confidence": 0.7, "evidence": ["ROE稳定"],
    })
    assert store.orders()[0]["status"] == "pending"
    assert store.orders()[0]["evidence"] == ["ROE稳定"]

    ledger = AccountLedger(cash=200000.0)
    result = record_fill(
        ledger, code="600519", direction="buy", quantity=100, price=100.0,
        trade_date="2026-12-11", industry="食品饮料", store=store,
    )
    assert result["order_status_updated"] == 1
    assert ledger.cash == 190000.0
    assert store.orders()[0]["status"] == "filled"
    sell = record_fill(
        ledger, code="600519", direction="sell", quantity=100, price=110.0,
        trade_date="2026-12-12", store=store,
    )
    assert sell["order_status_updated"] == 0
    assert ledger.cash == 201000.0
    assert ledger.positions["600519"]["industry"] == "食品饮料"
    store.close()


def test_account_cli_init_show_and_fill(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["astockagent", "account", "init",
                                      "--file", "ledger.json", "--cash", "300000"])
    main()
    assert "已初始化台账" in capsys.readouterr().out
    store = PITStore(tmp_path / "pit.duckdb")
    store.save_order("2026-12-10", {
        "stock_code": "000001", "direction": "buy", "trigger_price": 10.0,
        "limit_price": 10.02, "quantity": 100, "stop_loss": 9.0,
        "take_profit": 12.0, "confidence": 0.7, "evidence": [],
    })
    store.close()
    monkeypatch.setattr(sys, "argv", [
        "astockagent", "account", "fill", "--file", "ledger.json",
        "--code", "000001", "--direction", "buy", "--quantity", "100",
        "--price", "10.0", "--date", "2026-12-11", "--store", "pit.duckdb",
    ])
    main()
    assert '"order_status_updated": 1' in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["astockagent", "account", "show",
                                      "--file", "ledger.json", "--store", "pit.duckdb"])
    main()
    text = capsys.readouterr().out
    assert '"total_equity": 300000.0' in text and '"status": "filled"' in text
    ledger = AccountLedger.from_json(tmp_path / "ledger.json")
    assert len(ledger.fills) == 1 and ledger.fills[0]["code"] == "000001"


def test_dashboard_account_view_and_visualization_shell(tmp_path):
    from astockagent.web.dashboard import SHELL, DashboardState

    path = tmp_path / "account.json"
    AccountLedger(cash=120000.0).to_json(path)
    store_path = str(tmp_path / "pit.duckdb")
    state = DashboardState(account_json=str(path), store_path=store_path)
    view = state.account_view(cash=999.0)
    assert view["snapshot"]["total_equity"] == 120000.0
    assert view["account_json"] == str(path) and view["orders"] == []
    for token in ("scoreChart", "orderStatus", "postFill", "accountPath"):
        assert token in SHELL
    assert "{date}" in SHELL and "{codes}" in SHELL
    assert state._account_fingerprint()[0] == "file"


def test_config_default_validation_presets_and_persistence(tmp_path):
    config = default_config()
    result = validate_config(config)
    assert result["ok"] and not [i for i in result["issues"] if i["level"] == "error"]

    flow_heavy = default_config()
    flow_heavy["fusion"]["institutional_flow"] = 0.50
    assert not validate_config(flow_heavy)["ok"]
    fund_heavy = default_config()
    fund_heavy["strategies"]["multi_factor"]["fund_flow_score"] = 0.30
    assert not validate_config(fund_heavy)["ok"]

    conservative = apply_preset("conservative")
    assert conservative["risk"]["max_position_weight"] == 0.15
    assert conservative["fusion"]["institutional_flow"] == 0.10
    path = tmp_path / "config.json"
    save_config(conservative, path)
    assert load_config(path)["fusion"] == conservative["fusion"]
    with pytest.raises(ValueError):
        apply_preset("unknown")


def test_config_overrides_strategy_weights_fusion_and_risk():
    row = {
        "roe": 0.20, "fcf_yield": 0.0, "pe_pct": 0.9, "pb_pct": 0.9,
        "dividend_yield": 0.0, "pledge_ratio": 0.5,
        "quality_score": 0.9, "valuation_score": 0.2, "growth_score": 0.3,
        "fund_flow_score": 0.1, "technical_score": 0.4,
    }
    baseline = run_plugins(row)
    config = default_config()
    config["strategies"]["buffett_value"] = {
        "roe": 1.0, "fcf": 0.0, "safety": 0.0,
        "dividend": 0.0, "governance": 0.0,
    }
    changed = run_plugins(row, {"config": config})
    assert changed[0].raw_score > baseline[0].raw_score

    fused = fuse(baseline, weights={"multi_factor": 1.0})
    assert fused["composite_score"] == round(
        fused["strategy_scores"]["multi_factor"], 4)

    config["risk"]["max_position_weight"] = 0.13
    runner = DailyRunner(config=config)
    assert runner.risk.limits.max_position_weight == 0.13
    assert runner.config is config


def test_config_http_api_validates_saves_and_applies_preset(tmp_path):
    from astockagent.web.config_page import CONFIG_PAGE
    from astockagent.web.dashboard import DashboardState, _Handler

    assert "配置中心" in CONFIG_PAGE and "智能校验" in CONFIG_PAGE
    path = tmp_path / "config.json"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.app_state = DashboardState(config_path=str(path))  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method: str, route: str, body: dict | None = None) -> dict:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        headers = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(method, route, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        data = json.loads(response.read())
        conn.close()
        return data

    try:
        payload = request("GET", "/api/config")
        assert payload["config"]["risk"]["max_position_weight"] == 0.20
        assert payload["api_key_configured"] in (True, False)
        assert len(payload["schema"]) >= 5

        rejected = request("POST", "/api/config", {"fusion.institutional_flow": 0.50})
        assert rejected["ok"] is False and not path.exists()
        saved = request("POST", "/api/config", {"fusion.institutional_flow": 0.10})
        assert saved["ok"] is True and path.exists()
        assert load_config(path)["fusion"]["institutional_flow"] == 0.10
        preset = request("POST", "/api/config", {"preset": "conservative"})
        assert preset["config"]["risk"]["max_position_weight"] == 0.15
        assert load_config(path)["fusion"]["multi_factor"] == 0.45
        checked = request("POST", "/api/config/validate", {"risk.max_position_weight": 0.18})
        assert checked["ok"] is True
        reset = request("POST", "/api/config/reset")
        assert reset["config"]["risk"]["max_position_weight"] == 0.20
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

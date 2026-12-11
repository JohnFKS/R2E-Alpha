"""DuckDB PIT 数据仓库表结构。

每张带披露语义的表都有 announce_date 与 announce_date_source：
- announce_date 是数据**首次可用日**，回测只能用它过滤；
- report_period / trade_date 是事实发生日，不能直接当可用日。
"""

from __future__ import annotations

DDL: dict[str, str] = {
    "trade_calendar": """
        CREATE TABLE IF NOT EXISTS trade_calendar (
            trade_date DATE PRIMARY KEY, is_open BOOLEAN NOT NULL, source VARCHAR
        )""",
    "daily_bar": """
        CREATE TABLE IF NOT EXISTS daily_bar (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, open DOUBLE, high DOUBLE,
            low DOUBLE, close DOUBLE, volume DOUBLE, amount DOUBLE, volume_unit VARCHAR,
            source VARCHAR, ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (trade_date, code)
        )""",
    "valuation_daily": """
        CREATE TABLE IF NOT EXISTS valuation_daily (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, close DOUBLE, pe_ttm DOUBLE,
            pb_mrq DOUBLE, ps_ttm DOUBLE, pcf_ncf_ttm DOUBLE, turnover_pct DOUBLE,
            tradestatus VARCHAR, is_st VARCHAR, source VARCHAR,
            PRIMARY KEY (trade_date, code)
        )""",
    "financial_report": """
        CREATE TABLE IF NOT EXISTS financial_report (
            code VARCHAR NOT NULL, report_period VARCHAR NOT NULL, report_type VARCHAR NOT NULL,
            announce_date DATE, announce_date_source VARCHAR, payload_json VARCHAR,
            PRIMARY KEY (code, report_period, report_type)
        )""",
    "announcement": """
        CREATE TABLE IF NOT EXISTS announcement (
            announce_date DATE NOT NULL, code VARCHAR NOT NULL, title VARCHAR,
            doc_type VARCHAR, url VARCHAR, source VARCHAR,
            PRIMARY KEY (announce_date, code, url)
        )""",
    "dragon_tiger": """
        CREATE TABLE IF NOT EXISTS dragon_tiger (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, reason VARCHAR,
            buy_seat_name VARCHAR, sell_seat_name VARCHAR, buy_amount DOUBLE,
            sell_amount DOUBLE, net_amount DOUBLE, seat_type VARCHAR,
            is_institution BOOLEAN, source VARCHAR,
            PRIMARY KEY (trade_date, code, buy_seat_name, sell_seat_name)
        )""",
    "block_trade": """
        CREATE TABLE IF NOT EXISTS block_trade (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, price DOUBLE, close_price DOUBLE,
            discount_ratio DOUBLE, volume DOUBLE, amount DOUBLE,
            buyer_seat VARCHAR, seller_seat VARCHAR, source VARCHAR,
            PRIMARY KEY (trade_date, code, buyer_seat, seller_seat, amount)
        )""",
    "fund_flow": """
        CREATE TABLE IF NOT EXISTS fund_flow (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, main_net DOUBLE, small_net DOUBLE,
            mid_net DOUBLE, large_net DOUBLE, super_net DOUBLE, source VARCHAR,
            PRIMARY KEY (trade_date, code)
        )""",
    "fund_holding": """
        CREATE TABLE IF NOT EXISTS fund_holding (
            report_period VARCHAR NOT NULL, fund_code VARCHAR NOT NULL,
            stock_code VARCHAR NOT NULL, fund_count BIGINT, hold_shares DOUBLE,
            hold_market_value DOUBLE, change_direction VARCHAR, change_shares DOUBLE,
            change_pct DOUBLE, announce_date DATE NOT NULL,
            announce_date_source VARCHAR NOT NULL, source VARCHAR,
            PRIMARY KEY (report_period, fund_code, stock_code)
        )""",
    "corporate_event": """
        CREATE TABLE IF NOT EXISTS corporate_event (
            event_id VARCHAR PRIMARY KEY, event_type VARCHAR NOT NULL, code VARCHAR NOT NULL,
            report_period VARCHAR, notice_date DATE, announce_date DATE,
            announce_date_source VARCHAR, payload_json VARCHAR, source VARCHAR
        )""",
    "blacklist": """
        CREATE TABLE IF NOT EXISTS blacklist (
            as_of DATE NOT NULL, code VARCHAR NOT NULL, reason VARCHAR NOT NULL,
            PRIMARY KEY (as_of, code, reason)
        )""",
    "strategy_scores": """
        CREATE TABLE IF NOT EXISTS strategy_scores (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, strategy_id VARCHAR NOT NULL,
            raw_score DOUBLE, confidence DOUBLE, evidence_json VARCHAR,
            risk_flags VARCHAR, PRIMARY KEY (trade_date, code, strategy_id)
        )""",
    "institutional_flow_score": """
        CREATE TABLE IF NOT EXISTS institutional_flow_score (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, fund_consensus_score DOUBLE,
            long_term_score DOUBLE, short_term_score DOUBLE, position_location VARCHAR,
            fake_signal_flag VARCHAR, risk_flag VARCHAR,
            PRIMARY KEY (trade_date, code)
        )""",
    "condition_order": """
        CREATE TABLE IF NOT EXISTS condition_order (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, direction VARCHAR NOT NULL,
            trigger_price DOUBLE, limit_price DOUBLE, quantity BIGINT,
            stop_loss DOUBLE, take_profit DOUBLE, confidence DOUBLE,
            evidence_json VARCHAR, status VARCHAR, PRIMARY KEY (trade_date, code, direction)
        )""",
    "consensus_daily": """
        CREATE TABLE IF NOT EXISTS consensus_daily (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, analyst_count BIGINT,
            eps_mean DOUBLE, eps_next DOUBLE, source VARCHAR,
            PRIMARY KEY (trade_date, code)
        )""",
    "signal_outcome": """
        CREATE TABLE IF NOT EXISTS signal_outcome (
            trade_date DATE NOT NULL, code VARCHAR NOT NULL, strategy_id VARCHAR NOT NULL,
            entry_price DOUBLE, exit_price DOUBLE, ret DOUBLE, held_days BIGINT,
            source VARCHAR DEFAULT 'real', is_paper BOOLEAN DEFAULT FALSE,
            PRIMARY KEY (trade_date, code, strategy_id)
        )""",
}

PIT_TABLES = ("financial_report", "announcement", "fund_holding", "corporate_event")

__all__ = ["DDL", "PIT_TABLES"]

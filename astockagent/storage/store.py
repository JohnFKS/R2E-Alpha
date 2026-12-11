"""DuckDB PIT 存储：upsert、as-of 查询与审计字段校验。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from ..datasource.fund_holding import report_period_end
from .schema import DDL, PIT_TABLES


class PITStore:
    def __init__(self, path: str | Path = ".cache/astockagent/pit.duckdb"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        import duckdb  # noqa: PLC0415
        self.con = duckdb.connect(str(self.path))
        self.init_schema()

    def init_schema(self) -> None:
        for ddl in DDL.values():
            self.con.execute(ddl)
        # 兼容早期版本创建的 signal_outcome 表
        self.con.execute(
            "ALTER TABLE signal_outcome ADD COLUMN IF NOT EXISTS source VARCHAR DEFAULT 'real'")
        self.con.execute(
            "ALTER TABLE signal_outcome ADD COLUMN IF NOT EXISTS is_paper BOOLEAN DEFAULT FALSE")

    def close(self) -> None:
        self.con.close()

    def query(self, sql: str, params: list[Any] | None = None) -> pd.DataFrame:
        return self.con.execute(sql, params or []).df()

    def upsert(self, table: str, frame: pd.DataFrame, keys: list[str]) -> int:
        """按主键覆盖写入；只写目标表已有的列，避免源字段变化污染 schema。"""
        if table not in DDL:
            raise ValueError(f"未知表 {table!r}")
        if frame is None or frame.empty:
            return 0
        columns = {row[0] for row in self.con.execute(f"DESCRIBE {table}").fetchall()}
        usecols = [c for c in frame.columns if c in columns]
        missing_keys = [k for k in keys if k not in usecols]
        if missing_keys:
            raise ValueError(f"{table} upsert 缺少主键列: {missing_keys}")
        temp = f"_stg_{table}"
        self.con.register(temp, frame[usecols])
        try:
            condition = " AND ".join(f"t.{k} = s.{k}" for k in keys)
            self.con.execute(f"DELETE FROM {table} AS t USING {temp} AS s WHERE {condition}")
            cols = ", ".join(usecols)
            self.con.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM {temp}")
            return len(frame)
        finally:
            self.con.unregister(temp)

    def as_of(self, table: str, as_of: str, *, date_col: str = "announce_date",
              extra_filter: str = "") -> pd.DataFrame:
        """PIT 查询：只返回 as_of 当天已经公开的数据。"""
        if table not in PIT_TABLES:
            raise ValueError(f"{table} 不是 PIT 表，不能按公告日用 as_of 查询")
        sql = f"SELECT * FROM {table} WHERE {date_col} <= CAST(? AS DATE)"
        if extra_filter:
            sql += f" AND {extra_filter}"
        return self.query(sql, [as_of])

    # ---------- 专项入口 ----------
    def save_fund_holding(self, frame: pd.DataFrame) -> int:
        """公募持仓落库前强制校验 announce_date 映射，禁止用报告期充当可用日。"""
        required = {
            "report_period", "fund_code", "stock_code", "announce_date",
            "announce_date_source", "source",
        }
        missing = required - set(frame.columns)
        if missing:
            raise ValueError(f"fund_holding 缺少必需字段: {sorted(missing)}")
        if frame["announce_date"].isna().any():
            raise ValueError("fund_holding.announce_date 不能为空；请先完成公告日映射")
        if frame["announce_date_source"].isna().any():
            raise ValueError("fund_holding.announce_date_source 不能为空")
        ends = frame["report_period"].map(report_period_end)
        bad = frame[frame["announce_date"].astype(str) <= ends]
        if not bad.empty:
            raise ValueError(
                "检测到 announce_date 不晚于报告期结束日，疑似用报告期充当公告日；"
                "真实公告日必须严格晚于报告期"
            )
        return self.upsert(
            "fund_holding", frame,
            ["report_period", "fund_code", "stock_code"],
        )

    def fund_holding_as_of(self, as_of: str, *, stock_code: str | None = None) -> pd.DataFrame:
        extra = ""
        params: list[Any] = [as_of]
        if stock_code:
            extra = " AND stock_code = ?"
            params.append(stock_code)
        sql = f"SELECT * FROM fund_holding WHERE announce_date <= CAST(? AS DATE){extra}"
        return self.query(sql, params)

    def sample_overview(self, *, include_returns: bool = False) -> dict[str, Any]:
        frame = self.query(
            "SELECT source, COUNT(*) AS n, "
            "SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS wins FROM signal_outcome "
            "GROUP BY source")
        result = {str(row["source"]): {
            "samples": int(row["n"]), "wins": int(row["wins"] or 0),
        } for _, row in frame.iterrows()}
        real = result.get("real", {}).get("samples", 0)
        overview = {
            "by_source": result, "real_samples": real,
            "backtest_samples": result.get("backtest", {}).get("samples", 0),
            "ready_for_live": real >= 30,
            "remaining_real_samples": max(0, 30 - real),
        }
        if include_returns:
            rows = self.query(
                "SELECT ret FROM signal_outcome WHERE ret IS NOT NULL ORDER BY trade_date")
            overview["returns"] = [float(v) for v in rows["ret"]]
        return overview

    def save_scores(self, trade_date: str, scores: list[dict]) -> int:
        if not scores:
            return 0
        rows = []
        for item in scores:
            rows.append({
                "trade_date": trade_date, "code": item.get("stock_code", item.get("code")),
                "strategy_id": item.get("strategy_id"), "raw_score": item.get("raw_score"),
                "confidence": item.get("confidence"),
                "evidence_json": json.dumps(item.get("evidence", []), ensure_ascii=False),
                "risk_flags": json.dumps(item.get("risk_flags", []), ensure_ascii=False),
            })
        return self.upsert("strategy_scores", pd.DataFrame(rows),
                           ["trade_date", "code", "strategy_id"])

    def save_order(self, trade_date: str, order: dict) -> int:
        row = {
            "trade_date": trade_date, "code": order["stock_code"],
            "direction": order["direction"], "trigger_price": order.get("trigger_price"),
            "limit_price": order.get("limit_price"), "quantity": order.get("quantity"),
            "stop_loss": order.get("stop_loss"), "take_profit": order.get("take_profit"),
            "confidence": order.get("confidence"),
            "evidence_json": json.dumps(order.get("evidence", []), ensure_ascii=False),
            "status": order.get("status", "pending"),
        }
        return self.upsert("condition_order", pd.DataFrame([row]),
                           ["trade_date", "code", "direction"])

    def update_order_status(self, trade_date: str, code: str, status: str,
                            direction: str = "buy") -> int:
        """成交上报后回填条件单状态：pending / filled / canceled。"""
        if status not in ("pending", "filled", "canceled"):
            raise ValueError(f"未知条件单状态 {status!r}")
        result = self.con.execute(
            "UPDATE condition_order SET status = ? WHERE trade_date = CAST(? AS DATE) "
            "AND code = ? AND direction = ?",
            [status, trade_date, str(code).zfill(6), direction],
        )
        return result.rowcount or 0

    def mark_order_filled(self, code: str, *, direction: str = "buy",
                          trade_date: str | None = None) -> int:
        """未指定条件单日期时，回填该标的最近一条待成交条件单。"""
        code = str(code).zfill(6)
        if trade_date:
            return self.update_order_status(trade_date, code, "filled", direction)
        row = self.con.execute(
            "SELECT trade_date FROM condition_order WHERE code = ? AND direction = ? "
            "AND status = 'pending' ORDER BY trade_date DESC LIMIT 1",
            [code, direction],
        ).fetchone()
        return self.update_order_status(str(row[0]), code, "filled", direction) if row else 0

    def orders(self, *, trade_date: str | None = None,
               status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM condition_order WHERE 1=1"
        params: list[Any] = []
        if trade_date:
            sql += " AND trade_date = CAST(? AS DATE)"
            params.append(trade_date)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY trade_date DESC, code"
        rows = self.query(sql, params)
        records = rows.to_dict("records")
        for record in records:
            if record.get("trade_date") is not None:
                record["trade_date"] = str(record["trade_date"])[:10]
            evidence = record.get("evidence_json")
            record["evidence"] = json.loads(evidence) if evidence else []
        return records

    # ---------- 一致预期历史：用于计算真实预期上调幅度 ----------
    def save_consensus(self, trade_date: str, code: str, *,
                       analyst_count: int | None, eps_mean: float | None,
                       eps_next: float | None, source: str = "ths") -> int:
        return self.upsert("consensus_daily", pd.DataFrame([{
            "trade_date": trade_date, "code": code, "analyst_count": analyst_count,
            "eps_mean": eps_mean, "eps_next": eps_next, "source": source,
        }]), ["trade_date", "code"])

    def consensus_as_of(self, code: str, as_of: str) -> pd.DataFrame:
        return self.query(
            "SELECT * FROM consensus_daily WHERE code = ? AND trade_date <= ? "
            "ORDER BY trade_date DESC", [code, as_of],
        )

    # ---------- 信号样本台账：用户上报成交后沉淀胜率与盈亏比 ----------
    def save_signal_outcome(self, trade_date: str, code: str, strategy_id: str,
                            entry_price: float, exit_price: float, held_days: int,
                            *, source: str = "real", is_paper: bool = False) -> int:
        ret = exit_price / entry_price - 1 if entry_price > 0 else 0.0
        return self.upsert("signal_outcome", pd.DataFrame([{
            "trade_date": trade_date, "code": code, "strategy_id": strategy_id,
            "entry_price": entry_price, "exit_price": exit_price,
            "ret": ret, "held_days": held_days,
            "source": source, "is_paper": is_paper,
        }]), ["trade_date", "code", "strategy_id"])

    def signal_statistics(self, code: str, strategy_id: str | None = None,
                          as_of: str | None = None) -> dict[str, Any]:
        sql = "SELECT ret, held_days, source FROM signal_outcome WHERE code = ?"
        params: list[Any] = [code]
        if strategy_id:
            sql += " AND strategy_id = ?"
            params.append(strategy_id)
        if as_of:
            sql += " AND trade_date <= ?"
            params.append(as_of)
        frame = self.query(sql, params)
        empty = {
            "samples": 0, "wins": 0, "payoff_ratio": 0.0, "avg_ret": 0.0,
            "real_samples": 0, "backtest_samples": 0,
            "sample_source": "none", "confidence_cap": 1.0,
        }
        if frame.empty:
            return empty
        returns = frame["ret"].dropna()
        if returns.empty:
            return empty
        wins = int((returns > 0).sum())
        losses = int((returns < 0).sum())
        avg_win = float(returns[returns > 0].mean()) if wins else 0.0
        avg_loss = abs(float(returns[returns < 0].mean())) if losses else 0.0
        real = frame[frame["source"] == "real"]
        backtest = frame[frame["source"] == "backtest"]
        real_count, backtest_count = len(real), len(backtest)
        source_label = ("real" if real_count >= 30 else
                        "mixed" if real_count > 0 and backtest_count > 0 else
                        "backtest" if backtest_count > 0 else "none")
        return {
            "samples": int(len(returns)), "wins": wins,
            "payoff_ratio": avg_win / avg_loss if avg_loss > 0 else 0.0,
            "avg_ret": float(returns.mean()),
            "avg_held_days": float(frame["held_days"].mean()),
            "real_samples": real_count, "backtest_samples": backtest_count,
            "sample_source": source_label,
            "confidence_cap": 1.0 if real_count >= 30 else 0.70,
        }


__all__ = ["PITStore"]

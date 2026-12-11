"""项目 CLI：health / fund-holding / daily / run / settle / account / web / html / first-day / cold-start / newcomer / review。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _default(obj: Any) -> Any:
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if hasattr(obj, "empty") and hasattr(obj, "to_dict"):
        return obj.to_dict("records")
    return str(obj)


def _cli_config(args: argparse.Namespace) -> dict | None:
    if not getattr(args, "config", None):
        return None
    from .config import load_config, validate_config  # noqa: PLC0415
    result = validate_config(load_config(args.config))
    if not result["ok"]:
        raise ValueError("配置校验失败：" + "；".join(
            f"{item['path']} {item['message']}"
            for item in result["issues"] if item["level"] == "error"))
    return result["normalized"]


def main() -> None:
    parser = argparse.ArgumentParser(prog="astockagent", description="R2E-Alpha 投研辅助系统")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="数据源自检")

    fh = sub.add_parser("fund-holding", help="公募持仓 PIT 查询")
    fh.add_argument("--period", required=True, help="如 2026-Q2")
    fh.add_argument("--as-of", help="PIT 日期；不传则返回全部")
    fh.add_argument("--code", help="只查单只股票")

    daily = sub.add_parser("daily", help="从研究行 JSON 生成日报")
    daily.add_argument("--input", required=True, help="研究行 JSON 数组")
    daily.add_argument("--date", required=True)
    daily.add_argument("--cash", type=float, default=100000.0)
    daily.add_argument("--account-json", help="账户台账 JSON（优先于 --cash）")
    daily.add_argument("--config", help="配置 JSON 路径（风控/权重/运行参数）")
    daily.add_argument("--output", help="日报输出路径")

    run = sub.add_parser("run", help="从数据源汇聚研究行并生成日报（联网）")
    run.add_argument("--codes", required=True, help="逗号分隔的股票代码")
    run.add_argument("--date", required=True)
    run.add_argument("--fund-period", default="2026-Q2")
    run.add_argument("--fund-codes", default="", help="逗号分隔的基金代码，用于逐基金持仓明细")
    run.add_argument("--store", default=".cache/astockagent/pit.duckdb", help="PIT 仓库路径")
    run.add_argument("--cash", type=float, default=100000.0)
    run.add_argument("--account-json", help="账户台账 JSON（优先于 --cash）")
    run.add_argument("--config", help="配置 JSON 路径（风控/权重/运行参数）")
    run.add_argument("--output", help="日报输出路径")

    settle = sub.add_parser("settle", help="上报信号成交结果，沉淀胜率与盈亏比样本")
    settle.add_argument("--code", required=True)
    settle.add_argument("--strategy", required=True)
    settle.add_argument("--date", required=True)
    settle.add_argument("--entry", type=float, required=True)
    settle.add_argument("--exit", type=float, required=True)
    settle.add_argument("--days", type=int, default=1)
    settle.add_argument("--store", default=".cache/astockagent/pit.duckdb")

    web = sub.add_parser("web", help="启动本地可视化仪表盘")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--date", default="2026-12-10")
    web.add_argument("--codes", default="600519,000001")
    web.add_argument("--account-json", help="账户台账 JSON，仪表盘读取真实持仓并支持成交上报")
    web.add_argument("--store", default=".cache/astockagent/pit.duckdb")
    web.add_argument("--config", help="配置 JSON 路径；前端配置中心会读写该文件")

    html_cmd = sub.add_parser("html", help="生成单文件 HTML 日报")
    html_cmd.add_argument("--codes", required=True)
    html_cmd.add_argument("--date", required=True)
    html_cmd.add_argument("--fund-period", default="2026-Q2")
    html_cmd.add_argument("--cash", type=float, default=1000000.0)
    html_cmd.add_argument("--account-json", help="账户台账 JSON（优先于 --cash）")
    html_cmd.add_argument("--config", help="配置 JSON 路径")
    html_cmd.add_argument("--output", default="report.html")

    first = sub.add_parser("first-day", help="首日模拟盘条件单（禁止直接实盘录入）")
    first.add_argument("--codes", default="600519,000001")
    first.add_argument("--date", default="2026-12-10")
    first.add_argument("--next-date", default="2026-12-11")
    first.add_argument("--fund-period", default="2026-Q2")
    first.add_argument("--cash", type=float, default=1000000.0)
    first.add_argument("--account-json", help="账户台账 JSON（优先于 --cash）")
    first.add_argument("--config", help="配置 JSON 路径")
    first.add_argument("--output")

    account = sub.add_parser("account", help="账户台账：初始化、查看、上报成交")
    account_actions = account.add_subparsers(dest="account_cmd", required=True)
    account_init = account_actions.add_parser("init", help="初始化台账 JSON")
    account_init.add_argument("--file", default=".cache/astockagent/account.json")
    account_init.add_argument("--cash", type=float, required=True)
    account_init.add_argument("--force", action="store_true", help="允许覆盖已有台账")
    account_show = account_actions.add_parser("show", help="查看台账快照与成交记录")
    account_show.add_argument("--file", default=".cache/astockagent/account.json")
    account_show.add_argument("--store", default=".cache/astockagent/pit.duckdb")
    account_fill = account_actions.add_parser("fill", help="上报成交并回填条件单状态")
    account_fill.add_argument("--file", default=".cache/astockagent/account.json")
    account_fill.add_argument("--code", required=True)
    account_fill.add_argument("--direction", choices=["buy", "sell"], required=True)
    account_fill.add_argument("--quantity", type=int, required=True)
    account_fill.add_argument("--price", type=float, required=True)
    account_fill.add_argument("--date", required=True, help="成交日期 YYYY-MM-DD")
    account_fill.add_argument("--industry", default="未知")
    account_fill.add_argument("--order-date", help="对应条件单生成日；不传则自动匹配最近待成交单")
    account_fill.add_argument("--store", default=".cache/astockagent/pit.duckdb")

    config_cmd = sub.add_parser("config", help="查看、校验或保存全局配置（与 Web 配置中心共用）")
    config_actions = config_cmd.add_subparsers(dest="config_cmd", required=True)
    for name in ("show", "validate"):
        item = config_actions.add_parser(name, help="查看配置" if name == "show" else "校验配置")
        item.add_argument("--config", help="配置 JSON 路径")
    preset_cmd = config_actions.add_parser("preset", help="应用预设模板并保存")
    preset_cmd.add_argument("--name", required=True,
                            choices=["conservative", "balanced", "aggressive"])
    preset_cmd.add_argument("--config", help="配置 JSON 路径")

    cold = sub.add_parser("cold-start", help="生成 PIT 回测冷启动样本（非真实成交）")
    cold.add_argument("--codes", required=True)
    cold.add_argument("--strategy", default="multi_factor",
                      choices=["multi_factor", "growth_momentum", "buffett_value"])
    cold.add_argument("--start", default="2018-01-01")
    cold.add_argument("--end", default="2026-12-10")
    cold.add_argument("--store", default=".cache/astockagent/pit.duckdb")

    newcomer = sub.add_parser("newcomer", help="新手引导与样本就绪度检查")
    newcomer.add_argument("--store", default=".cache/astockagent/pit.duckdb")

    review = sub.add_parser("review", help="最近 30 个交易日复盘（无需真实成交样本）")
    review.add_argument("--codes", required=True)
    review.add_argument("--date", default="2026-12-11")
    review.add_argument("--strategy", default="multi_factor",
                        choices=["multi_factor", "growth_momentum", "buffett_value"])
    review.add_argument("--output", help="复盘 HTML 输出路径")

    args = parser.parse_args()

    if args.cmd == "review":
        from .backtest import review_last_30d  # noqa: PLC0415
        from .datasource import AStockDataSource  # noqa: PLC0415
        from .web import save_review_html  # noqa: PLC0415
        source = AStockDataSource(tdx=None)
        reports = [
            review_last_30d(source, code, args.strategy, as_of=args.date)
            for code in [c.strip() for c in args.codes.split(",") if c.strip()]
        ]
        print(json.dumps([r.to_dict() for r in reports], ensure_ascii=False, indent=2))
        if args.output:
            save_review_html(reports, args.output)
            print(f"已写入 {args.output}", file=sys.stderr)
        return

    if args.cmd == "newcomer":
        from .guides import readiness, render_guide  # noqa: PLC0415
        from .storage import PITStore  # noqa: PLC0415
        print(render_guide(readiness(PITStore(args.store))))
        return

    if args.cmd == "cold-start":
        from .backtest import ColdStartEngine  # noqa: PLC0415
        from .datasource import AStockDataSource  # noqa: PLC0415
        from .storage import PITStore  # noqa: PLC0415
        store = PITStore(args.store)
        engine = ColdStartEngine(AStockDataSource(tdx=None), store)
        summary = []
        for code in [c.strip() for c in args.codes.split(",") if c.strip()]:
            outcomes = engine.generate(
                code, args.strategy, start=args.start, end=args.end)
            summary.append({
                "code": code, "strategy": args.strategy, "samples": len(outcomes),
                "win_rate": round(sum(1 for o in outcomes if o["ret"] > 0) / len(outcomes), 4)
                if outcomes else 0,
                "avg_ret": round(sum(o["ret"] for o in outcomes) / len(outcomes), 4)
                if outcomes else 0,
            })
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    if args.cmd == "config":
        from .config import (  # noqa: PLC0415
            apply_preset, load_config, save_config, validate_config,
        )
        config = load_config(getattr(args, "config", None))
        if args.config_cmd == "preset":
            config = apply_preset(args.name, config)
        result = validate_config(config)
        if args.config_cmd == "preset" and result["ok"]:
            path = save_config(result["normalized"], getattr(args, "config", None))
            print(f"已应用模板 {args.name} 并写入 {path}", file=sys.stderr)
        if args.config_cmd == "validate":
            print(json.dumps({"ok": result["ok"], "issues": result["issues"]},
                             ensure_ascii=False, indent=2))
        else:
            print(json.dumps(result["normalized"], ensure_ascii=False, indent=2))
        return

    if args.cmd == "account":
        from .account import AccountLedger, record_fill  # noqa: PLC0415
        from .storage import PITStore  # noqa: PLC0415
        path = Path(args.file)
        if args.account_cmd == "init":
            if path.exists() and not args.force:
                print(f"台账已存在：{path}；如确认重建请加 --force", file=sys.stderr)
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            AccountLedger(cash=args.cash).to_json(path)
            print(f"已初始化台账：{path}")
            return
        if not path.exists():
            print(f"台账不存在：{path}；请先执行 account init", file=sys.stderr)
            return
        ledger = AccountLedger.from_json(path)
        if args.account_cmd == "show":
            store = PITStore(args.store)
            print(json.dumps({
                "snapshot": ledger.snapshot(),
                "orders": store.orders(),
            }, ensure_ascii=False, indent=2, default=_default))
            store.close()
            return
        store = PITStore(args.store)
        result = record_fill(
            ledger, code=args.code, direction=args.direction, quantity=args.quantity,
            price=args.price, trade_date=args.date, industry=args.industry,
            store=store, order_date=args.order_date,
        )
        ledger.to_json(path)
        store.close()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == "health":
        from .datasource import AStockDataSource  # noqa: PLC0415
        result = AStockDataSource(tdx=None).health()
        print(json.dumps(result, ensure_ascii=False, indent=2, default=_default))
        return

    if args.cmd == "web":
        from .web import serve  # noqa: PLC0415
        serve(port=args.port, default_date=args.date, default_codes=args.codes,
              account_json=args.account_json, store_path=args.store,
              config_path=args.config)
        return

    if args.cmd in ("html", "first-day"):
        try:
            config = _cli_config(args)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return
        from .account import AccountLedger  # noqa: PLC0415
        from .datasource import AStockDataSource  # noqa: PLC0415
        from .orchestrator import DailyRunner, ResearchCollector, render_bundle  # noqa: PLC0415
        from .storage import PITStore  # noqa: PLC0415
        from .web.html_report import save_html  # noqa: PLC0415
        codes = [c.strip() for c in args.codes.split(",") if c.strip()]
        source = AStockDataSource(tdx=None)
        store = PITStore(".cache/astockagent/pit.duckdb")
        rows = ResearchCollector(source, store).build_rows(
            codes, as_of=args.date, fund_period=args.fund_period)
        ledger = (AccountLedger.from_json(args.account_json) if args.account_json
                  else AccountLedger(cash=args.cash))
        bundle = DailyRunner(store=store, config=config).run(
            rows, args.date, ledger,
            ctx={"next_trade_date": args.next_date if args.cmd == "first-day" else args.date},
            paper=args.cmd == "first-day",
        )
        report = render_bundle(bundle)
        if args.cmd == "first-day":
            report = (
                "【首日模拟盘条件单候选】仅为系统演示，不构成投资建议，禁止直接实盘录入。\n"
                "统计门槛（30 样本 / Wilson / 盈亏比）在模拟模式下跳过，硬风控仍然执行。\n\n"
                + report
            )
        if args.output:
            save_html(bundle, args.output,
                      sample_stats=store.sample_overview(include_returns=True))
            Path(str(args.output) + ".txt").write_text(report, encoding="utf-8")
            print(f"已写入 {args.output} 与 {args.output}.txt")
        else:
            print(report)
        return

    if args.cmd == "settle":
        from .storage import PITStore  # noqa: PLC0415
        store = PITStore(args.store)
        store.save_signal_outcome(
            args.date, args.code.zfill(6), args.strategy,
            args.entry, args.exit, args.days,
        )
        print(json.dumps(store.signal_statistics(args.code.zfill(6), args.strategy),
                         ensure_ascii=False, indent=2))
        return

    if args.cmd == "fund-holding":
        from .datasource import AStockDataSource  # noqa: PLC0415
        from .storage import PITStore  # noqa: PLC0415
        source = AStockDataSource(tdx=None)
        frame = source.fund_holding(args.period, as_of=args.as_of)
        if args.code:
            frame = frame[frame["stock_code"].astype(str).str.zfill(6) == args.code.zfill(6)]
        print(frame.to_json(orient="records", force_ascii=False, indent=2))
        store = PITStore()
        print(f"# 已落库 {store.save_fund_holding(source.fund_holding(args.period))} 行", file=sys.stderr)
        return

    try:
        config = _cli_config(args)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return
    from .account import AccountLedger  # noqa: PLC0415
    from .orchestrator import DailyRunner, ResearchCollector, render_bundle  # noqa: PLC0415
    from .storage import PITStore  # noqa: PLC0415
    store = PITStore(args.store)
    if args.cmd == "run":
        from .datasource import AStockDataSource  # noqa: PLC0415
        source = AStockDataSource(tdx=None)
        fund_codes = tuple(c.strip() for c in args.fund_codes.split(",") if c.strip())
        rows = ResearchCollector(source, store).build_rows(
            [c.strip() for c in args.codes.split(",") if c.strip()],
            as_of=args.date, fund_period=args.fund_period, fund_codes=fund_codes,
        )
        ledger = (AccountLedger.from_json(args.account_json) if args.account_json
                  else AccountLedger(cash=args.cash))
    else:
        rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
        ledger = (AccountLedger.from_json(args.account_json) if args.account_json
                  else AccountLedger(cash=args.cash))
    bundle = DailyRunner(store=store, config=config).run(
        rows, args.date, ledger, ctx={"next_trade_date": args.date})
    report = render_bundle(bundle)
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"已写入 {args.output}")
    else:
        print(report)


if __name__ == "__main__":
    main()

"""将 a-stock-data 的 SKILL.md 内嵌 Python 代码加载为可 import 的模块。

上游以「一个 Markdown 文件 + 内嵌代码块」分发，测试也是通过抽取代码块执行来验证。
本模块沿用同一抽取契约（按函数名定位唯一代码块、AST 去掉模块级示例调用、
按 marker 取 V3.9/V3.10 实现块），并额外做 SHA256 版本锁定与必需端点校验。
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Iterable

SKILL_SHA256 = "24a445b990cf7aea46399c5f0b0a54c1fbfb157417fe39de3d2249a2b7408d12"
SKILL_VERSION = "V3.10.5"

DEFAULT_SKILL_PATH = (
    Path(__file__).resolve().parents[2] / "third_party" / "a-stock-data" / "SKILL.md"
)

# 前置 helper：必须按此顺序执行（依赖关系与上游 tests/test_v39_sources.py 一致）
PREREQUISITE_NAMES = (
    "get_prefix", "norm_ticker", "em_market_code", "em_secid", "to_joinquant",
    "em_get", "eastmoney_datacenter", "tdx_client", "bs_session", "_rs_to_df",
    "_bs_code", "cn_today",
)

# V3.9/V3.10 带 marker 的独立实现块（顺序固定，不能随意重排）
MARKERS = (
    "v39-helpers", "v39-tencent-kline", "v39-tdx-package", "v39-sina-reports",
    "v39-etf-shares", "v39-wscn-lives", "v39-cctv-news", "v39-st-list",
    "v39-sse-e", "v39-chinabond", "v39-repo-fixing", "v39-lpr",
    "v39-macro-calendar", "official-data-core", "v39-futures", "v39-events",
    "v39-cb", "official-data-backups", "v310-tencent-ticks",
)

# 本系统数据层实际使用的其余端点
ENDPOINT_NAMES = (
    "tencent_quote", "sina_adjust_factor", "apply_adjust",
    "eastmoney_reports", "download_pdf", "ths_eps_forecast", "sina_research_reports",
    "hsgt_realtime", "_northbound_cache_path", "_save_northbound_snapshot",
    "_load_northbound_history",
    "dragon_tiger_board", "daily_dragon_tiger", "dragon_tiger_backup",
    "block_trade", "margin_trading", "holder_num_change", "dividend_history",
    "stock_fund_flow_120d", "board_fund_flow", "lockup_expiry",
    "sina_financial_report", "baostock_stock_basic",
    "sw_industry_history", "sw_industry_as_of",
    "cninfo_announcements", "announcements_backup", "cninfo_irm",
    "eastmoney_stock_info", "chip_distribution",
    "forward_pe", "pe_digestion", "calc_peg", "full_valuation",
    "fund_flow_backup",
)

REQUIRED_CALLABLES = (
    "norm_ticker", "get_prefix", "to_joinquant", "em_get",
    "tencent_quote", "tencent_kline", "tdx_daily_package", "sina_adjust_factor",
    "apply_adjust", "hsgt_realtime", "dragon_tiger_board", "daily_dragon_tiger",
    "block_trade", "stock_fund_flow_120d", "board_fund_flow",
    "sina_financial_report", "baostock_valuation_history", "baostock_stock_basic",
    "sw_industry_history", "sw_industry_as_of", "st_stock_list",
    "cninfo_announcements", "trading_calendar", "earnings_forecast",
    "institution_survey", "holder_trades", "share_buyback", "equity_pledge",
    "ths_eps_forecast", "eastmoney_reports", "full_valuation",
)


def read_skill(path: str | Path | None = None) -> tuple[str, Path]:
    """读取 SKILL.md 并校验版本哈希；哈希不匹配时拒绝加载。"""
    skill_path = Path(path) if path is not None else DEFAULT_SKILL_PATH
    if not skill_path.is_file():
        raise FileNotFoundError(f"找不到 a-stock-data SKILL.md: {skill_path}")
    text = skill_path.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if digest != SKILL_SHA256:
        raise RuntimeError(
            f"SKILL.md 版本不匹配（{SKILL_VERSION} 预期 {SKILL_SHA256[:12]}… "
            f"实际 {digest[:12]}…）。请先审查上游变更，再更新 astockagent.datasource.skill_loader.SKILL_SHA256。"
        )
    return text, skill_path


def _python_blocks(skill: str) -> list[str]:
    return re.findall(r"```python\n(.*?)```", skill, re.S)


def _block_defining(skill: str, name: str) -> str:
    blocks = _python_blocks(skill)
    hits = [b for b in blocks if re.search(rf"^def {re.escape(name)}\(", b, re.M)]
    if len(hits) != 1:
        raise RuntimeError(f"{name}: 在 SKILL.md 中找到 {len(hits)} 处定义，无法唯一抽取")
    return hits[0]


def _marker_code(skill: str, marker: str) -> str:
    start = f"<!-- {marker}:start -->"
    end = f"<!-- {marker}:end -->"
    if start not in skill or end not in skill:
        raise RuntimeError(f"SKILL.md 缺少 marker: {marker}")
    section = skill.split(start, 1)[1].split(end, 1)[0]
    match = re.search(r"```python\n(.*?)\n```", section, re.S)
    if match is None:
        raise RuntimeError(f"SKILL.md marker {marker} 内没有 python 代码块")
    return match.group(1)


def _defs_only(source: str, filename: str) -> str:
    """保留 import / 常量 / 函数定义，去掉教程代码块里的模块级示例调用。"""
    tree = ast.parse(source)
    # 只有被函数体引用的模块级赋值才是真正的常量/会话；其余是教程里的用法数据。
    referenced: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # global 声明（如 _CNINFO_ORGID_MAP）必须保留为模块级变量
            referenced.update(
                name for stmt in ast.walk(node) if isinstance(stmt, ast.Global)
                for name in stmt.names
            )
            local_names = {
                n.arg for n in ast.walk(node) if isinstance(n, ast.arg)
            }
            local_names.update(
                n.id for n in ast.walk(node)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            )
            referenced.update(
                n.id for n in ast.walk(node)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                and n.id not in local_names
            )
    kept = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            kept.append(node)
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {
                t.id for target in targets for t in ast.walk(target)
                if isinstance(t, ast.Name)
            }
            if names & referenced:
                kept.append(node)
        # Expr / If / Try / For / With 等模块级语句一律视为教程示例，不执行
    tree.body = kept
    return compile(ast.fix_missing_locations(tree), filename, "exec")


def _stub_optional_modules() -> dict[str, types.ModuleType]:
    """mootdx / baostock 未安装时用空模块占位；tdx_client 仅在调用时才真正需要它们。"""
    stubs: dict[str, types.ModuleType] = {}
    if importlib.util.find_spec("mootdx") is None:
        mootdx = types.ModuleType("mootdx")
        quotes = types.ModuleType("mootdx.quotes")
        quotes.Quotes = type("Quotes", (), {"factory": staticmethod(lambda *a, **k: None)})
        stubs["mootdx"] = mootdx
        stubs["mootdx.quotes"] = quotes
    if importlib.util.find_spec("baostock") is None:
        stubs["baostock"] = types.ModuleType("baostock")
    return stubs


def _exec_with_stubs(stubs: dict[str, types.ModuleType], codes: Iterable[object],
                     namespace: dict) -> dict:
    added = [name for name in stubs if name not in sys.modules]
    for name in added:
        sys.modules[name] = stubs[name]
    try:
        for code in codes:
            exec(code, namespace)  # noqa: S102 - 上游代码按既定契约抽取执行
    finally:
        for name in added:
            sys.modules.pop(name, None)
    return namespace


def load_skill(path: str | Path | None = None, *, verify: bool = True) -> SimpleNamespace:
    """加载并校验上游端点，返回包含全部函数的命名空间。

    Args:
        path: SKILL.md 路径；默认指向 vendored 的 third_party/a-stock-data。
        verify: 是否校验 SHA256；仅用于本地调试上游变更时关闭。
    """
    skill, skill_path = read_skill(path)
    if not verify:
        skill = skill  # 版本号仅作记录，实际代码仍取自文件

    codes: list[object] = []
    seen: set[str] = set()
    for name in PREREQUISITE_NAMES:
        block = _block_defining(skill, name)
        if block in seen:
            continue
        seen.add(block)
        codes.append(_defs_only(block, f"SKILL.md:prereq:{name}"))
    for marker in MARKERS:
        codes.append(compile(_marker_code(skill, marker), f"SKILL.md:{marker}", "exec"))
    for name in ENDPOINT_NAMES:
        block = _block_defining(skill, name)
        if block in seen:
            continue
        seen.add(block)
        codes.append(_defs_only(block, f"SKILL.md:endpoint:{name}"))

    namespace: dict = {"__file__": str(skill_path), "__name__": "astockagent.skill_shipped"}
    _exec_with_stubs(_stub_optional_modules(), codes, namespace)

    # _defs_only 会丢掉 UA 赋值与 EM_SESSION.headers.update(...) 这类模块级语句，
    # 但众多端点在函数体内引用 UA，这里显式补回。
    default_ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
    namespace.setdefault("UA", default_ua)
    session = namespace.get("EM_SESSION")
    if session is not None:
        session.headers.update({"User-Agent": namespace["UA"]})

    missing = [name for name in REQUIRED_CALLABLES if not callable(namespace.get(name))]
    if missing:
        raise RuntimeError(f"SKILL.md 加载后缺少必需端点: {', '.join(missing)}")
    return SimpleNamespace(**namespace)


__all__ = [
    "DEFAULT_SKILL_PATH", "MARKERS", "REQUIRED_CALLABLES", "SKILL_SHA256",
    "SKILL_VERSION", "load_skill", "read_skill",
]

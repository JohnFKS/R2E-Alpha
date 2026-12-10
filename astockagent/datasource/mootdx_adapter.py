"""mootdxPlus 适配层：只使用它仍然可靠的能力，隔离 2026-09 后失效的行情命令。

可读性边界（见 third_party/mootdxPlus/README.md 与 a-stock-data FAQ #52）：
- 可靠：财务快照 finance()/finance_batch()、除权除息 xdxr()、历史财务 zip Affair、
  离线 vipdoc Reader、GBBQ、技术指标、交易日历、巨潮公告。
- 不可用：bars/quotes/transaction/五档/逐笔等 TCP 行情命令，公开主站自 2026-09 起返回空。
- 谨慎：enhanced.py 中的 auction/fund_flow/boards 等实为东财 HTTP 且没有统一限流，
  本系统统一走 a-stock-data 的 em_get()，不从这里调用。

合规提示：mootdxPlus 的 LICENSE 是 MIT，但 README 声明「只作学习交流，不得用于任何
商业目的」。本适配层默认按非商业研究用途使用；商用前需自行取得授权。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

DEFAULT_PACKAGE_DIR = (
    Path(__file__).resolve().parents[2] / "third_party" / "mootdxPlus"
)

TDX_QUOTE_COMMANDS = (
    "bars", "bars_all", "quotes", "quotes_batch", "quote_depth",
    "transaction", "transactions", "transactions_all", "minute", "minutes",
    "market_stat", "belong_boards",
)


class MootdxPlusAdapter:
    """通达信协议适配：健康探测 + 可靠能力封装。"""

    def __init__(self, package_dir: str | Path | None = None):
        self.package_dir = Path(package_dir) if package_dir else DEFAULT_PACKAGE_DIR
        self._client: Any | None = None
        self._report: dict[str, Any] | None = None

    def _import(self):
        if not (self.package_dir / "mootdx").is_dir():
            raise RuntimeError(
                f"找不到 mootdxPlus 源码目录: {self.package_dir}；"
                "请先 git clone https://github.com/BiomancerGame/mootdxPlus.git"
            )
        path = str(self.package_dir)
        if path not in sys.path:
            sys.path.insert(0, path)
        from mootdx.quotes import Quotes  # type: ignore  # noqa: PLC0415
        return Quotes

    def client(self, *, check: str = "finance"):
        """创建按用途验活的客户端；K 线验活大概率失败，仅用于探测。"""
        if self._client is not None and self._report and self._report.get(check):
            return self._client
        Quotes = self._import()
        kwargs = {"heartbeat": True}
        if check == "bars":
            kwargs["bestip"] = False
        client = Quotes.factory(market="std", **kwargs)
        self._client = client
        return client

    def health_check(self, *, symbol: str = "600519", probe_bars: bool = True) -> dict[str, Any]:
        """真实取数验活：握手成功不等于能取数（a-stock-data FAQ #52）。"""
        report: dict[str, Any] = {
            "package_dir": str(self.package_dir),
            "tcp_reachable": False,
            "bars_available": False,
            "finance_available": False,
            "f10_available": False,
            "notes": [],
        }
        try:
            client = self.client()
        except Exception as exc:  # 网络/协议/导入失败统一降级
            report["notes"].append(f"无法创建通达信客户端: {exc}")
            self._report = report
            return report
        report["tcp_reachable"] = True

        try:
            finance = client.finance(symbol="000001")
            report["finance_available"] = not getattr(finance, "empty", not bool(finance))
        except Exception as exc:
            report["notes"].append(f"finance 探测失败: {exc}")

        try:
            catalog = client.F10C(symbol=symbol)
            names = [str(getattr(row, "name", "")) for row in catalog] if catalog is not None else []
            report["f10_available"] = bool(names)
            if names and "最新提示" not in names:
                report["notes"].append(f"F10 栏目与预期不同: {names[:5]}")
        except Exception as exc:
            report["notes"].append(f"F10 探测失败: {exc}")

        if probe_bars:
            try:
                bars = client.bars(symbol=symbol, frequency=9, offset=1)
                report["bars_available"] = not getattr(bars, "empty", not bool(bars))
            except Exception as exc:
                report["notes"].append(f"bars 探测失败: {exc}")
            if not report["bars_available"]:
                report["notes"].append(
                    "TDX TCP 行情命令不可用（2026-09 服务端变化）；"
                    "K 线请改用 a-stock-data.tencent_kline / tdx_daily_package"
                )
        self._report = report
        return report

    def financial_snapshot(self, code: str) -> Any:
        client = self.client(check="finance")
        return client.finance(symbol=code)

    def financial_batch(self, codes: list[str]) -> Any:
        client = self.client(check="finance")
        return client.finance_batch(codes)

    def f10_latest(self, code: str) -> str:
        client = self.client(check="finance")
        text = client.F10(symbol=code, name="最新提示")
        if isinstance(text, dict):
            return str(text.get("最新提示", ""))
        return str(text or "")

    def xdxr(self, code: str) -> Any:
        client = self.client(check="finance")
        return client.xdxr(symbol=code)

    def financial_archive(self, download_dir: str | Path, filename: str | None = None) -> Any:
        """下载/解析通达信历史财务 zip；filename=None 时下载全部。"""
        path = str(self.package_dir)
        if path not in sys.path:
            sys.path.insert(0, path)
        from mootdx.affair import Affair  # type: ignore  # noqa: PLC0415
        if filename:
            return Affair.fetch(downdir=download_dir, filename=filename)
        return Affair.parse(downdir=download_dir)

    def offline_reader(self, tdxdir: str | Path, market: str = "std"):
        path = str(self.package_dir)
        if path not in sys.path:
            sys.path.insert(0, path)
        from mootdx.reader import Reader  # type: ignore  # noqa: PLC0415
        return Reader.factory(market=market, tdxdir=str(tdxdir))

    def indicators(self, bars: Any, names: list[str]) -> Any:
        path = str(self.package_dir)
        if path not in sys.path:
            sys.path.insert(0, path)
        from mootdx.indicators import compute_indicators  # type: ignore  # noqa: PLC0415
        return compute_indicators(bars, names)


__all__ = ["DEFAULT_PACKAGE_DIR", "MootdxPlusAdapter", "TDX_QUOTE_COMMANDS"]

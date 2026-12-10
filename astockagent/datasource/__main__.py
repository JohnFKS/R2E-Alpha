"""数据源自检 CLI：python -m astockagent.datasource health|quote|bars|calendar"""

from __future__ import annotations

import argparse
import json
from typing import Any


def _default(obj: Any) -> Any:
    if hasattr(obj, "to_dict"):
        return obj.to_dict("records")
    if hasattr(obj, "tolist"):
        return obj.tolist()
    return str(obj)


def main() -> None:
    parser = argparse.ArgumentParser(description="AStockAgent 数据源自检")
    parser.add_argument("command", choices=["health", "quote", "bars", "calendar"])
    parser.add_argument("code", nargs="?", default="600519")
    parser.add_argument("--count", type=int, default=5)
    args = parser.parse_args()

    from .source import build_default_source  # noqa: PLC0415

    source = build_default_source(enable_tdx=False)
    if args.command == "health":
        result = source.health()
    elif args.command == "quote":
        result = source.realtime_quote([args.code])
    elif args.command == "bars":
        result = source.daily_bars(args.code, count=args.count).to_dict("records")
    else:
        from datetime import date  # noqa: PLC0415
        today = date.today()
        result = source.trading_calendar(today.year, today.month).to_dict("records")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=_default))


if __name__ == "__main__":
    main()

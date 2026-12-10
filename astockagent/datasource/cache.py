"""轻量本地缓存：日频数据按「能力 + 参数」落盘，避免重复请求上游。

默认 pickle（stdlib，无额外依赖）；如果安装 pyarrow，可改用 parquet 版本以便
后续 DuckDB / pandas 直接读取。缓存只是加速层，缺失或损坏时自动回源。
"""

from __future__ import annotations

import hashlib
import pickle
from pathlib import Path
from typing import Any, Callable, Hashable


class FileCache:
    def __init__(self, root: str | Path = ".cache/astockagent", *, enabled: bool = True):
        self.root = Path(root)
        self.enabled = enabled

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.root / f"{digest[:2]}" / f"{digest}.pkl"

    @staticmethod
    def make_key(capability: str, *args: Hashable, **kwargs: Hashable) -> str:
        parts = [capability, repr(args), repr(sorted(kwargs.items()))]
        return "|".join(parts)

    def get(self, key: str) -> Any | None:
        if not self.enabled:
            return None
        path = self._path(key)
        if not path.is_file():
            return None
        try:
            with path.open("rb") as fh:
                return pickle.load(fh)
        except (OSError, pickle.UnpicklingError, EOFError):
            return None

    def put(self, key: str, value: Any) -> None:
        if not self.enabled:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as fh:
            pickle.dump(value, fh, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(path)

    def fetch(self, key: str, producer: Callable[[], Any]) -> Any:
        cached = self.get(key)
        if cached is not None:
            return cached
        value = producer()
        self.put(key, value)
        return value


__all__ = ["FileCache"]

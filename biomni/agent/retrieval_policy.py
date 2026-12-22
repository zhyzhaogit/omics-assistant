from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class RetrievalPolicyConfig:
    enabled: bool = True
    max_entries: int = 128


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    items: list[Any]
    cache_hit: bool
    key: str


@dataclass(slots=True)
class RetrievalCache:
    max_entries: int = 128
    _entries: OrderedDict[str, list[Any]] = field(default_factory=OrderedDict)

    def __post_init__(self) -> None:
        if self.max_entries < 1:
            raise ValueError("max_entries must be >= 1")

    def get(self, key: str) -> list[Any] | None:
        if key not in self._entries:
            return None
        value = self._entries.pop(key)
        self._entries[key] = value
        return list(value)

    def set(self, key: str, items: Sequence[Any]) -> None:
        if key in self._entries:
            self._entries.pop(key)
        self._entries[key] = list(items)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


class RetrievalPolicy:
    def __init__(
        self,
        *,
        config: RetrievalPolicyConfig | None = None,
        cache: RetrievalCache | None = None,
    ) -> None:
        self.config = config or RetrievalPolicyConfig()
        self.cache = cache or RetrievalCache(max_entries=self.config.max_entries)

    def get_or_load(
        self,
        kind: str,
        *,
        query: str,
        loader: Callable[[], Sequence[Any]],
        context: Mapping[str, Any] | None = None,
    ) -> RetrievalResult:
        if not kind or not kind.strip():
            raise ValueError("kind is required")
        if not query or not query.strip():
            raise ValueError("query is required")
        key = build_retrieval_cache_key(kind=kind, query=query, context=context)
        if self.config.enabled:
            cached = self.cache.get(key)
            if cached is not None:
                return RetrievalResult(items=cached, cache_hit=True, key=key)
        loaded = list(loader())
        if self.config.enabled:
            self.cache.set(key, loaded)
        return RetrievalResult(items=loaded, cache_hit=False, key=key)


def build_retrieval_cache_key(
    *,
    kind: str,
    query: str,
    context: Mapping[str, Any] | None = None,
) -> str:
    payload = {
        "kind": kind.strip(),
        "query": query.strip(),
        "context": context or {},
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"retrieval:{digest}"

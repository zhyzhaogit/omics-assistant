from __future__ import annotations

from typing import Any

__all__ = ["A1"]


def __getattr__(name: str) -> Any:
    if name == "A1":
        from biomni.agent.a1 import A1

        return A1
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

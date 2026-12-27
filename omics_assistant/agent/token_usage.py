"""Parse counts consistently in the runtime and the evaluation harness."""

from __future__ import annotations

from typing import NamedTuple


class TokenUsage(NamedTuple):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    complete: bool


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def parse_token_usage(usage: dict) -> TokenUsage:
    """Keep reported counts even when the full cost cannot be established."""
    inputs = _count(usage.get("input_tokens", usage.get("prompt_tokens")))
    outputs = _count(usage.get("output_tokens", usage.get("completion_tokens")))
    known = (inputs or 0) + (outputs or 0)
    total = _count(usage.get("total_tokens", known))
    complete = inputs is not None and outputs is not None and total == known
    return TokenUsage(inputs or 0, outputs or 0, known if total is None else total, complete)

"""Grade a private, digest-pinned deck of synthetic CSV tasks on an isolated Fusion stack."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.eval_domain import Check, TaskResult, run_task_live, summarize_scorecard
from scripts.replay_dossier import _unique_object


class Case(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    prompt: str = Field(min_length=1)
    inputs: dict[str, str] = Field(min_length=1)
    output: str
    key: str
    expected: list[dict[str, str | int | float]] = Field(min_length=1)
    atol: float = Field(ge=0, le=1e-5)

    @model_validator(mode="after")
    def validate_table(self):
        if self.output in self.inputs or any(
            not re.fullmatch(r"[\w.-]+\.csv", name) for name in [*self.inputs, self.output]
        ):
            raise ValueError("use distinct CSV filenames without directory components")
        columns = self.expected[0].keys()
        if len(columns) < 2 or self.key not in columns or any(not key.strip() for key in columns):
            raise ValueError("expected a key and at least one result column")
        keys = set()
        for row in self.expected:
            if row.keys() != columns or any(isinstance(v, str) and not v.strip() for v in row.values()):
                raise ValueError("reference rows must have the same columns and nonempty values")
            identity = row[self.key]
            if not isinstance(identity, str) or identity in keys:
                raise ValueError("reference rows must have unique string keys")
            keys.add(identity)
        return self

    def matches(self, raw: bytes) -> bool:
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        if sorted(rows.fieldnames or []) != sorted(self.expected[0]):
            return False
        remaining = {row[self.key]: row for row in self.expected}
        for row in rows:
            if None in row or None in row.values():
                return False
            reference = remaining.pop(row[self.key], None)
            if reference is None:
                return False
            for column, target in reference.items():
                if isinstance(target, str):
                    if row[column] != target:
                        return False
                    continue
                try:
                    value = float(row[column])
                except ValueError:
                    return False
                if not math.isclose(value, target, rel_tol=0, abs_tol=self.atol):
                    return False
        return not remaining

    def grade(self, artifacts, fetch, _answer, _truth) -> list[Check]:
        outputs = [a for a in artifacts if a.get("name") == self.output]
        eligible = len(outputs) == 1 and bool(outputs[0].get("sha256"))
        return [Check("complete reference table", eligible and self.matches(fetch(outputs[0])))]

    def task(self) -> dict:
        files = [(name, data.encode(), "text/csv") for name, data in self.inputs.items()]
        return {"name": self.id, "prompt": self.prompt, "bundle": lambda: (files, None), "grader": self.grade}


class Deck(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    version: Literal[1]
    cases: list[Case] = Field(min_length=1)


def load_deck(path: Path, digest: str) -> Deck:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("holdout digest mismatch")
    deck = Deck.model_validate(json.loads(raw, object_pairs_hook=_unique_object))
    if len({case.id for case in deck.cases}) != len(deck.cases):
        raise ValueError("duplicate holdout case")
    return deck


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--json-out", required=True, type=Path)
    args = parser.parse_args(argv)
    deck = load_deck(args.deck, args.sha256)
    attempts = []
    # Reserve a fresh scorecard before sending requests. A failed run cannot
    # silently replace an earlier first attempt under the same filename.
    with args.json_out.open("x", encoding="utf-8") as output:
        for case in deck.cases:
            start = time.monotonic()
            try:
                result = run_task_live(case.task(), args.base_url, 420)
            except Exception as exc:
                result = TaskResult(case.id, False, time.monotonic() - start, [Check(type(exc).__name__, False)])
            result.answer = ""
            for check in result.checks:
                check.detail = ""
            attempts.append((case.id, [result]))
            print(case.id, "PASS" if result.passed else "FAIL", flush=True)
        card = summarize_scorecard(attempts)
        card.update(
            suite="holdout", suite_version=1, deck_sha256=args.sha256, suite_size=len(deck.cases), runs_per_task=1
        )
        json.dump(card, output, indent=2, allow_nan=False)
    return int(card["tasks_passed"] != len(deck.cases))


if __name__ == "__main__":
    raise SystemExit(main())

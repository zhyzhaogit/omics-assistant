"""Offline, serial Python/Node benchmark of run-scoped event reads."""

import json
import sqlite3
import subprocess
import sys
from collections import defaultdict
from contextlib import closing
from dataclasses import asdict
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.fusion_api.app.db import SQLiteFusionStorage
from services.fusion_api.app.db.base import OWNED_SESSION_EVENTS_SQL

SIZE = 31_000
LIMIT = 50
WARMUP = 4
ARGS = ["s", "u", "r"]
BASE = "SELECT e.* " + OWNED_SESSION_EVENTS_SQL + " AND e.owner_user_id = ? AND e.run_id = ?"
FULL = BASE + " ORDER BY e.sequence"
PAGE = BASE + " AND e.sequence > ? AND e.type != 'assistant_delta' ORDER BY e.sequence LIMIT ?"


def seed(path):
    storage = SQLiteFusionStorage(path)
    stamp = "2026-01-01T00:00:00Z"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO sessions(id,owner_user_id,created_at,updated_at) VALUES ('s','u',?,?)", (stamp, stamp))
        db.execute(
            "INSERT INTO runs(id,session_id,owner_user_id,status,started_at,metadata) VALUES ('r','s','u','completed',?,'{}')",
            (stamp,),
        )
        db.executemany(
            """INSERT INTO events(event_id,run_id,session_id,owner_user_id,sequence,type,payload,metadata,created_at)
               VALUES (?,'r','s','u',?,?,?,'{"source":"fixture"}',?)""",
            (
                (
                    f"e{i}",
                    i,
                    "assistant_delta" if i % 10 else "status",
                    json.dumps({"text": f"合成事件 {i}", "values": [i, None, True]}, ensure_ascii=False),
                    stamp,
                )
                for i in range(1, SIZE + 1)
            ),
        )
    return storage


def cases(storage):
    for after in (0, SIZE - 500, SIZE - 100, SIZE):
        records = storage.list_events_for_user(*ARGS, after_sequence=after, limit=LIMIT + 1, exclude_deltas=True)
        events = [asdict(record) for record in records[:LIMIT]]
        end = min(after + LIMIT * 10, SIZE)
        sequences = list(range(after + 10, end + 1, 10))
        has_more = end < SIZE
        if [row["sequence"] for row in events] != sequences or (len(records) > LIMIT) != has_more:
            raise ValueError(f"unexpected storage page at {after}")
        timed = after in (0, SIZE - 500)
        for name, sql, params, count in (("full", FULL, ARGS, 30), ("page", PAGE, [*ARGS, after, LIMIT + 1], 100)):
            yield {
                "name": name,
                "sql": sql,
                "params": params,
                "after": after,
                "expected": [events, end, has_more],
                "count": count if timed else 0,
            }


def read(db, case):
    rows = [dict(row) for row in db.execute(case["sql"], case["params"])]
    for row in rows:
        row["payload"] = json.loads(row["payload"])
        row["metadata"] = json.loads(row["metadata"])
    after = case["after"]
    if case["name"] == "full":
        rows = [row for row in rows if row["type"] != "assistant_delta" and row["sequence"] > after]
    page = rows[:LIMIT]
    return [page, page[-1]["sequence"] if page else after, len(rows) > LIMIT]


def python_samples(path, queries):
    results = []
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for case in queries:
            samples = []
            for i in range(WARMUP + case["count"]):
                start = perf_counter_ns()
                result = read(db, case)
                elapsed = (perf_counter_ns() - start) / 1e6
                if result != case["expected"]:
                    raise ValueError(f"Python mismatch at {case['after']} ({case['name']})")
                if i >= WARMUP:
                    samples.append(elapsed)
            results.append(samples)
    return results


def node_samples(path, queries):
    output = subprocess.check_output(
        ["node", "--single-threaded", str(Path(__file__).with_suffix(".mjs")), str(path)],
        input=json.dumps({"queries": queries, "limit": LIMIT, "warmup": WARMUP, "sqlite": sqlite3.sqlite_version}),
        text=True,
    )
    return json.loads(output)


def main():
    node = subprocess.check_output(["node", "--version"], text=True).strip()
    print(f"Python {sys.version.split()[0]} / Node {node} / SQLite {sqlite3.sqlite_version} / events {SIZE}")
    samples = defaultdict(list)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "events.sqlite"
        queries = list(cases(seed(path)))
        runners = [("python", python_samples), ("node", node_samples)]
        for _ in range(2):
            for language, run in runners:
                for case, times in zip(queries, run(path, queries), strict=True):
                    if len(times) != case["count"]:
                        raise ValueError("incorrect sample count")
                    if times:
                        samples[case["after"], language, case["name"]].extend(times)
            runners.reverse()
            queries.reverse()
    print("parity OK, after language query n median_ms p95_ms")
    for key, times in sorted(samples.items()):
        print(*key, len(times), f"{median(times):.4f}", f"{sorted(times)[ceil(0.95 * len(times)) - 1]:.4f}")


if __name__ == "__main__":
    main()

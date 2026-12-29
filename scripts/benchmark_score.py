"""Rescore a public benchmark offline, or package local first attempts after code review."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from scripts.benchmark_cases import Case, cases
from scripts.benchmark_collect import INSTRUCTIONS

ARMS = (*INSTRUCTIONS, "base", "candidate")
TOKENS = ("input_tokens", "output_tokens", "total_tokens")

# Only the named synthetic inputs, submitted source and requested output name enter the container.
SANDBOX = """
import json, subprocess, sys
from pathlib import Path
task = json.load(sys.stdin)
for name, content in task["files"].items():
    Path(name).write_text(content)
result = subprocess.run([sys.executable, "-ISB", "-"], input=task["source"], text=True,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
output = Path(task["output"])
if result.returncode or output.is_symlink() or not output.is_file():
    sys.exit(1)
with output.open("rb") as stream:
    sys.stdout.buffer.write(stream.read(65536))
"""


def execute(case: Case, source: str, image: str) -> str:
    payload = {
        "files": {name: data.decode() for name, data in case.files.items()},
        "source": source,
        "output": case.output,
    }
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--pull=never",
            "--network=none",
            "--user=65534:65534",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--pids-limit=16",
            "--memory=96m",
            "--cpus=1",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=1m",
            "--workdir=/tmp",
            "--entrypoint=python",
            image,
            "-ISB",
            "-c",
            SANDBOX,
        ],
        input=json.dumps(payload).encode(),
        capture_output=True,
        timeout=30,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"Docker failed: {result.returncode}")
    return result.stdout.decode(errors="replace") if result.returncode == 0 else ""


def hashes(case: Case) -> dict:
    return {
        "prompt_sha256": hashlib.sha256(case.prompt.encode()).hexdigest(),
        "input_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in case.files.items()},
    }


def package(folder: Path, image: str) -> dict:
    report = {"cases": {}, "python_image": image}
    for case in cases():
        record = hashes(case)
        for arm in ARMS:
            row = json.loads((folder / arm / f"{case.name}.json").read_text())
            if any(row.get(key) != record[key] for key in ("prompt_sha256", "input_sha256")):
                raise ValueError(f"Input mismatch: {case.name}/{arm}")
            usage = row["usage"] or {}
            sample = {
                "csv": row["content"],
                "calls": row.get("calls", 1),
                "usage": {key: usage.get(key) for key in TOKENS},
                "complete": row.get("complete", all(usage.get(key) is not None for key in TOKENS)),
            }
            if arm in INSTRUCTIONS:
                for key in ("model", "temperature"):
                    if report.setdefault(key, row[key]) != row[key]:
                        raise ValueError(f"Inconsistent {key}")
            else:
                sample.update(tools=row["tools"], checks=row["checks"])
            if arm == "python":
                sample["source"] = row["content"]
                sample["csv"] = execute(case, row["content"], image)
            record[arm] = sample
        report["cases"][case.name] = record
    return report


def score(report: dict) -> dict:
    suite = cases()
    if set(report["cases"]) != {case.name for case in suite}:
        raise ValueError("Expected the complete case set")
    totals = {}
    for arm in ARMS:
        failed = []
        unverified = []
        calls = tools = 0
        usage = dict.fromkeys(TOKENS, 0)
        complete = True
        for case in suite:
            record = report["cases"][case.name]
            if any(record.get(k) != v for k, v in hashes(case).items()):
                raise ValueError(f"Case changed: {case.name}")
            sample = record[arm]
            if not case.grade(sample["csv"].encode()):
                failed.append(case.name)
            calls += sample["calls"]
            if arm not in INSTRUCTIONS:
                tools += sample["tools"]
                if sample["checks"].get("verified task execution") is not True:
                    unverified.append(case.name)
            counts = sample["usage"]
            if (
                sample["complete"] is not True
                or sample["calls"] < 1
                or any(type(counts.get(k)) is not int or counts[k] < 0 for k in TOKENS)
                or counts["total_tokens"] == 0
            ):
                complete = False
            elif counts["input_tokens"] + counts["output_tokens"] != counts["total_tokens"]:
                raise ValueError(f"Inconsistent token counts: {case.name}/{arm}")
            else:
                for key in TOKENS:
                    usage[key] += counts[key]
        totals[arm] = {
            "passed": len(suite) - len(failed),
            "failed": failed,
            "calls": calls,
            "usage": usage if complete else None,
        }
        if arm not in INSTRUCTIONS:
            totals[arm].update(tools=tools, unverified=unverified)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument(
        "--package-reviewed",
        type=Path,
        help="Run reviewed Python responses in isolated Docker containers and create a new report",
    )
    parser.add_argument("--image", default="omics-assistant-executor:v3.2.0")
    args = parser.parse_args()
    if args.package_reviewed:
        if args.report.exists():
            parser.error("Choose a new report path")
        report = package(args.package_reviewed, args.image)
        summary = score(report)
        with args.report.open("x") as output:
            json.dump(report, output, indent=2, ensure_ascii=False)
            output.write("\n")
    else:
        summary = score(json.loads(args.report.read_text()))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

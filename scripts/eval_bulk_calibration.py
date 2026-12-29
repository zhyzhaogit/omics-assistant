"""Reproduce the synthetic dual-engine calibration with the project dev Python and Rscript.

From the project root, use a new output directory for each run:
    python -B -m scripts.eval_bulk_calibration --out work
    PYTHONPATH=/path/to/v3.1.1 python -B scripts/eval_bulk_calibration.py --version base --out base

--version labels the imported protocol. Add --repeats 1 for the six-case pilot.
Cutoff 1 runs all three stages. Cutoff 0 is recalculated from the two engine tables.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
from contextlib import chdir, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[variable] = "1"

import numpy as np
import pandas as pd
from scipy.stats import binomtest

from services.fusion_api.app import protocol_catalog

PROTOCOL = "dual_engine_consensus_deg"
GENES = [f"g{i:03d}" for i in range(100)]
SEED = 20261228
FDR = 0.05


def designs(repeats):
    # One continuous stream per scenario, including across sample sizes.
    for scenario, seed in (("null", SEED), ("signal", [SEED, 1])):
        rng = np.random.Generator(np.random.PCG64(seed))
        truth = np.zeros(len(GENES))
        if scenario == "signal":
            truth[:5] = 1
            truth[5:10] = -1
        for n in (2, 4, 10):
            means = np.full((len(GENES), 2 * n), 100.0)
            means[truth == 1, n:] = 250
            means[truth == -1, :n] = 250
            for rep in range(1, repeats + 1):
                yield scenario, n, rep, rng.poisson(means), truth


def write_inputs(counts, n):
    samples = [f"s{i:02d}" for i in range(2 * n)]
    pd.DataFrame(counts, index=GENES, columns=samples).to_csv("counts.csv", index_label="gene")
    groups = ["control"] * n + ["treated"] * n
    pd.DataFrame({"condition": groups}, index=samples).to_csv("metadata.csv", index_label="sample_id")
    params = {
        "condition_col": "condition",
        "ref_level": "control",
        "test_level": "treated",
        "matrix_path": "counts.csv",
        "metadata_path": "metadata.csv",
        "fdr_threshold": FDR,
        "log2fc_threshold": 1.0,
    }
    Path(".protocol_params.json").write_text(json.dumps(params), encoding="utf-8")


def read_table(path):
    table = pd.read_csv(path, index_col="gene", float_precision="round_trip").sort_index()
    if list(table.index) != GENES:
        raise ValueError(f"Unexpected gene set in {path}")
    return table


def score(truth):
    py = read_table("results/py_de_results.csv")
    r = read_table("results/r_de_results.csv")
    flags = read_table("consensus_de_results.csv").consensus_significant
    metrics = json.loads(Path("consensus_metrics.json").read_text(encoding="utf-8"))
    if (
        not np.isfinite(py[["log2FoldChange", "padj"]]).all().all()
        or not np.isfinite(r[["log2FoldChange_r", "padj_r"]]).all().all()
    ):
        raise ValueError("Non-finite effect or adjusted p-value")
    for cutoff in (0, 1):
        left = (py.padj < FDR) & (py.log2FoldChange.abs() >= cutoff)
        right = (r.padj_r < FDR) & (r.log2FoldChange_r.abs() >= cutoff)
        both = left & right & (py.log2FoldChange * r.log2FoldChange_r > 0)
        if cutoff == 1:
            reported = (metrics["py_sig_count"], metrics["r_sig_count"], metrics["consensus_sig_count"])
            if not flags.equals(both) or reported != (left.sum(), right.sum(), both.sum()):
                raise ValueError("Stage 3 disagrees with the engine tables at cutoff 1")
        for method, mask in (("Python", left), ("R", right), ("both", both)):
            direction = truth * (r.log2FoldChange_r if method == "R" else py.log2FoldChange)
            yield (
                cutoff,
                method,
                {
                    "hits": int(mask.sum()),
                    "correct": int((mask & (direction > 0)).sum()),
                    "wrong": int((mask & (direction < 0)).sum()),
                    "false": int((mask & (truth == 0)).sum()),
                },
            )


def summarize(details):
    keys = ["scenario", "n", "version", "cutoff", "method"]
    for group, rows in pd.DataFrame(details).groupby(keys, sort=False):
        runs = len(rows)
        any_hits = int((rows.hits > 0).sum())
        ci = binomtest(any_hits, runs).proportion_ci(confidence_level=0.95, method="exact")
        correct = int(rows.correct.sum())
        yield {
            **dict(zip(keys, group, strict=True)),
            "runs": runs,
            "any_hits": any_hits,
            "rate": any_hits / runs,
            "lo95": ci.low,
            "hi95": ci.high,
            "total_hits": rows.hits.sum(),
            "false": rows["false"].sum(),
            "mean_fdp": (rows["false"] / rows.hits.clip(lower=1)).mean(),
            "correct": correct,
            "wrong": rows.wrong.sum(),
            "sensitivity": correct / (10 * runs) if group[0] == "signal" else "",
            "any_correct": (rows.correct > 0).sum(),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--version", choices=("work", "base"), default="work")
    parser.add_argument("--repeats", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 100:
        parser.error("--repeats must be between 1 and 100")
    stages = protocol_catalog.stage_scripts(PROTOCOL)
    if [lang for lang, _ in stages] != ["python", "r", "python"]:
        raise ValueError("Unexpected bulk protocol stages")
    first = compile(stages[0][1], "dual_engine_deg_stage1.py", "exec")
    third = compile(stages[2][1], "dual_engine_deg_stage3.py", "exec")
    print(f"{args.version}: {protocol_catalog.__file__}", flush=True)
    print("Stage SHA-256", *(hashlib.sha256(code.encode()).hexdigest() for _, code in stages), flush=True)
    if args.out.exists():
        parser.error("--out must be a new directory")
    details = []
    for scenario, n, rep, counts, truth in designs(args.repeats):
        with TemporaryDirectory() as folder, chdir(folder), redirect_stdout(io.StringIO()):
            write_inputs(counts, n)
            exec(first, {"__name__": "__main__"})
            subprocess.run(
                ["Rscript", "--vanilla", "-"], input=stages[1][1], text=True, stdout=subprocess.DEVNULL, check=True
            )
            exec(third, {"__name__": "__main__"})
            qc = pd.read_csv("results/sample_qc.csv")
            if (
                not np.array_equal(qc.library_size, counts.sum(axis=0))
                or not Path("results/consensus_volcano.png").stat().st_size
            ):
                raise ValueError(f"Incomplete or inconsistent output for {scenario}-{n}-{rep}")
            for cutoff, method, counts_by_truth in score(truth):
                details.append(
                    dict(
                        scenario=scenario,
                        n=n,
                        version=args.version,
                        cutoff=cutoff,
                        method=method,
                        rep=rep,
                        **counts_by_truth,
                    )
                )
        if rep % 25 == 0 or rep == args.repeats:
            print(f"{scenario} n={n} {rep}/{args.repeats}", flush=True)

    args.out.mkdir(parents=True)
    for name, rows in (("per_run.csv", details), ("summary.csv", list(summarize(details)))):
        with (args.out / name).open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()

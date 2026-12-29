"""Build a separate public CSV evaluation deck from the local offline R image."""

import argparse
import csv
import hashlib
import io
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.eval_holdout import Case, Deck

DEFAULT_IMAGE = "omics-assistant-executor-r-base:latest"
CSV_SHA256 = {
    "PlantGrowth": "acc6d7a431292801036f27bf3efe21588119ff7812af505750f0c648475134a8",
    "ToothGrowth": "35d9d3e5931ec8679135d84ebe2fadc6a5b3582bb66792e289dd00c45a65ccb7",
}
# Frozen R aggregate results (mean, sample SD, median). See docs/public-growth-deck.md.
REFERENCE = {
    "PlantGrowth": {
        "ctrl": (5.032, 0.58309137839241, 5.155),
        "trt1": (4.661, 0.79367569643470, 4.55),
        "trt2": (5.526, 0.44257328332279, 5.435),
    },
    "ToothGrowth": {
        "OJ_0.5": (13.23, 4.4597085106540, 12.25),
        "OJ_1": (22.70, 3.9109532796437, 23.45),
        "OJ_2": (26.06, 2.6550580659062, 25.95),
        "VC_0.5": (7.98, 2.7466343040165, 7.15),
        "VC_1": (16.77, 2.5153086843920, 16.50),
        "VC_2": (26.14, 4.7977309451680, 25.95),
    },
}


def export_csv(name: str, image: str) -> str:
    raw = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--pull=never",
            "--entrypoint",
            "Rscript",
            image,
            "--vanilla",
            "-e",
            f"write.csv(datasets::{name}, row.names=FALSE)",
        ]
    )
    if hashlib.sha256(raw).hexdigest() != CSV_SHA256[name]:
        raise ValueError(f"{name} CSV digest mismatch")
    return raw.decode("utf-8")


def reference_csv(name: str, data: str) -> bytes:
    groups = defaultdict(list)
    for row in csv.DictReader(io.StringIO(data)):
        if name == "PlantGrowth":
            groups[row["group"]].append(float(row["weight"]))
        else:
            groups[f"{row['supp']}_{float(row['dose']):g}"].append(float(row["len"]))
    result = io.StringIO()
    writer = csv.writer(result)
    writer.writerow(["group", "n", "mean", "sd", "median"])
    for key, values in groups.items():
        writer.writerow(
            [key, len(values), statistics.mean(values), statistics.stdev(values), statistics.median(values)]
        )
    return result.getvalue().encode()


def build_case(name: str, data: str) -> Case:
    instruction = (
        "Group weight by group, keeping the original group labels."
        if name == "PlantGrowth"
        else "Group len by both supp and dose. Use supp_dose as the group label with dose formatted as 0.5, 1 or 2 (e.g. OJ_1)."
    )
    output = f"{name}_summary.csv"
    case = Case(
        id=name,
        prompt=(
            f"Read {name}.csv. {instruction} Use all observations. Save {output} with exactly the columns "
            "group,n,mean,sd,median and one row per group. Report count, arithmetic mean, sample standard "
            "deviation (denominator n-1) and median. Keep at least six decimal places for noninteger statistics."
        ),
        inputs={f"{name}.csv": data},
        output=output,
        key="group",
        expected=[
            {"group": key, "n": 10, "mean": mean, "sd": sd, "median": median}
            for key, (mean, sd, median) in REFERENCE[name].items()
        ],
        atol=1e-6,
    )
    if not case.matches(reference_csv(name, data)):
        raise ValueError(f"{name} independent reference mismatch")
    return case


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", type=Path, required=True)
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="Local R image (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.image.startswith("-"):
        parser.error("expected a Docker image name")
    deck = Deck(version=1, cases=[build_case(name, export_csv(name, args.image)) for name in REFERENCE])
    raw = (deck.model_dump_json(indent=2) + "\n").encode()
    with args.deck.open("xb") as output:
        output.write(raw)
    print(hashlib.sha256(raw).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Make public, upload-safe fixture files from preserved Metabolomics Workbench JSON."""

from __future__ import annotations

import csv
import json
import pathlib
import re
import sys

if len(sys.argv) != 3:
    raise SystemExit("usage: prepare_metabolomics.py <raw-dir> <output-dir>")
raw, out = map(pathlib.Path, sys.argv[1:])
out.mkdir(parents=True, exist_ok=True)
factors = json.loads((raw / "ST000001_factors.json").read_text())
data = json.loads((raw / "ST000001_AN000001_data.json").read_text())
summary = json.loads((raw / "ST000001_summary.json").read_text())
analysis = json.loads((raw / "ST000001_AN000001_analysis.json").read_text())


def parse_factor(text: str, key: str) -> str:
    for part in text.split(" | "):
        if part.startswith(key + ":"):
            return part.split(":", 1)[1]
    raise ValueError(f"{key!r} absent from {text!r}")


# Keep every measured feature and every study sample. No missing-value imputation,
# normalization, transformation, or result-dependent filtering occurs here.
rows = list(data.values())
if not rows:
    raise ValueError("empty Workbench data")
sample_ids = list(rows[0]["DATA"])
if len(sample_ids) != 24 or any(list(row["DATA"]) != sample_ids for row in rows):
    raise ValueError("unexpected or inconsistent data sample order")
if len(set(sample_ids)) != len(sample_ids):
    raise ValueError("duplicate samples")
by_sample = {row["local_sample_id"]: row for row in factors.values()}
if set(by_sample) != set(sample_ids):
    raise ValueError("factor/data sample mismatch")

metadata = []
for sid in sample_ids:
    factor = by_sample[sid]["factors"]
    metadata.append(
        {
            "sample_id": sid,
            "species": summary["species"],
            "arabidopsis_genotype": parse_factor(factor, "Arabidopsis Genotype"),
            "wounding_treatment": parse_factor(factor, "Plant Wounding Treatment"),
        }
    )
if len({(r["arabidopsis_genotype"], r["wounding_treatment"]) for r in metadata}) != 4:
    raise ValueError("expected 2 x 2 design")
for genotype in {r["arabidopsis_genotype"] for r in metadata}:
    for wound in {r["wounding_treatment"] for r in metadata}:
        if sum(r["arabidopsis_genotype"] == genotype and r["wounding_treatment"] == wound for r in metadata) != 6:
            raise ValueError("expected six reported samples per genotype/wounding combination")

with (out / "metabolomics_abundance_matrix.csv").open("w", newline="") as fh:
    writer = csv.writer(fh)
    writer.writerow(["feature_id", "metabolite_name", "refmet_name", "measurement_unit", *sample_ids])
    for row in rows:
        values = [row["DATA"][sid] for sid in sample_ids]
        if any(not re.fullmatch(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", v) for v in values):
            raise ValueError(f"non-numeric abundance in {row['metabolite_id']}")
        writer.writerow([row["metabolite_id"], row["metabolite_name"], row["refmet_name"], row["units"], *values])
with (out / "metabolomics_sample_metadata.csv").open("w", newline="") as fh:
    writer = csv.DictWriter(fh, fieldnames=list(metadata[0]))
    writer.writeheader()
    writer.writerows(metadata)
(out / "README.txt").write_text(
    "Fixture: Metabolomics Workbench ST000001 / AN000001 (CC BY 4.0).\n"
    f"Method: {analysis['analysis_summary']}; {analysis['ms_instrument_type']}, {analysis['ms_type']}, {analysis['ion_mode']}; reported unit: {analysis['units']}.\n"
    "All reported metabolite rows and all 24 samples are retained unchanged as continuous peak-height abundances.\n"
    "Design is a 2 x 2 Arabidopsis genotype-by-wounding study with six samples per combination.\n"
    "This upload fixture is descriptive/exploratory unless the user supplies a valid inferential question and suitable analysis plan.\n"
)
